"""Data layer for the PG (paying-guest) manager bot.

Two backends, same code:
  * SQLite   - used on your PC (DB_URL empty -> hostel.db next to the code)
  * Postgres - used in the cloud (DB_URL set, e.g. a free Neon database)

Tables
------
beds     : one row per physical bed
tenants  : one row per tenant (active or vacated)
payments : rent payments recorded against a tenant
"""
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from config import DB_PATH, DB_URL

SCHEMA = """
CREATE TABLE IF NOT EXISTS beds (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    label   TEXT UNIQUE NOT NULL,
    room    TEXT,
    rent    REAL,
    status  TEXT NOT NULL DEFAULT 'vacant'   -- vacant | occupied
);

CREATE TABLE IF NOT EXISTS tenants (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT NOT NULL,
    phone             TEXT,
    emergency_contact TEXT,
    workplace         TEXT,
    work_location     TEXT,
    location          TEXT,
    agreed_days       INTEGER,               -- rent cycle / agreed stay in days
    rent_amount       REAL,
    advance_amount    REAL,
    advance_status    TEXT DEFAULT 'pending',-- paid | pending | partial
    join_date         TEXT,
    vacating_date     TEXT,
    bed_id            INTEGER REFERENCES beds(id),
    status            TEXT NOT NULL DEFAULT 'active',  -- active | vacated | archived
    notes             TEXT,
    created_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at        TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payments (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    amount    REAL NOT NULL,
    month     TEXT,
    paid_on   TEXT,
    note      TEXT
);

CREATE INDEX IF NOT EXISTS idx_tenants_status ON tenants(status);
CREATE INDEX IF NOT EXISTS idx_payments_tenant ON payments(tenant_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_bed ON tenants(bed_id) WHERE status = 'active' AND bed_id IS NOT NULL;
"""

# Same tables, Postgres spelling (used when DB_URL is set).
PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS beds (
    id      BIGSERIAL PRIMARY KEY,
    label   TEXT UNIQUE NOT NULL,
    room    TEXT,
    rent    DOUBLE PRECISION,
    status  TEXT NOT NULL DEFAULT 'vacant'
);

CREATE TABLE IF NOT EXISTS tenants (
    id                BIGSERIAL PRIMARY KEY,
    name              TEXT NOT NULL,
    phone             TEXT,
    emergency_contact TEXT,
    workplace         TEXT,
    work_location     TEXT,
    location          TEXT,
    agreed_days       INTEGER,
    rent_amount       DOUBLE PRECISION,
    advance_amount    DOUBLE PRECISION,
    advance_status    TEXT DEFAULT 'pending',
    join_date         TEXT,
    vacating_date     TEXT,
    bed_id            BIGINT REFERENCES beds(id),
    status            TEXT NOT NULL DEFAULT 'active',
    notes             TEXT,
    created_at        TEXT DEFAULT (now()::text),
    updated_at        TEXT DEFAULT (now()::text)
);

CREATE TABLE IF NOT EXISTS payments (
    id        BIGSERIAL PRIMARY KEY,
    tenant_id BIGINT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    amount    DOUBLE PRECISION NOT NULL,
    month     TEXT,
    paid_on   TEXT,
    note      TEXT
);

CREATE INDEX IF NOT EXISTS idx_tenants_status ON tenants(status);
CREATE INDEX IF NOT EXISTS idx_payments_tenant ON payments(tenant_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_bed ON tenants(bed_id) WHERE status = 'active' AND bed_id IS NOT NULL;
"""

# Columns the owner (or the AI) is allowed to write.
FIELDS = [
    "name",
    "phone",
    "emergency_contact",
    "workplace",
    "work_location",
    "location",
    "agreed_days",
    "rent_amount",
    "advance_amount",
    "advance_status",
    "join_date",
    "vacating_date",
    "notes",
]


# --------------------------------------------------------------------------
# connection helpers (SQLite on the PC, Postgres in the cloud)
# --------------------------------------------------------------------------
class _PgCursor:
    """Make a psycopg cursor look like the sqlite3 one used everywhere else."""

    def __init__(self, cur):
        self._cur = cur

    def fetchone(self):
        row = self._cur.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(r) for r in self._cur.fetchall()]

    def __iter__(self):
        for row in self._cur:
            yield dict(row)


_pool = None


def _get_pool():
    """One shared pool of Postgres connections.

    Opening a Neon connection takes ~1.5s, so connections are reused instead of
    opened per helper call.
    """
    global _pool
    if _pool is None:
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        _pool = ConnectionPool(
            DB_URL,
            min_size=0,
            max_size=4,
            timeout=30,
            kwargs={
                "row_factory": dict_row,
                "prepare_threshold": None,  # safe with poolers
                "connect_timeout": 20,      # Neon cold start
            },
            check=ConnectionPool.check_connection,
            open=True,
        )
    return _pool


class _PgConnection:
    """Small shim so the rest of the code can keep writing `?` placeholders."""

    def __init__(self, raw, owns: bool = False):
        self._conn = raw
        self._owns = owns
        self.lastrowid = None

    # -- SQL dialect translation ------------------------------------------
    @staticmethod
    def _translate(sql: str) -> str:
        sql = sql.strip()
        conflict = ""
        if "INSERT OR IGNORE" in sql:
            sql = sql.replace("INSERT OR IGNORE INTO", "INSERT INTO")
            conflict = " ON CONFLICT DO NOTHING"
        sql = sql.replace(" COLLATE NOCASE", "")
        sql = re.sub(r"\bLIKE\b", "ILIKE", sql)
        sql = sql.replace("CURRENT_TIMESTAMP", "(now()::text)")
        sql = sql.replace("?", "%s")
        return sql + conflict

    # -- sqlite-compatible API --------------------------------------------
    def execute(self, sql: str, params=None):
        cur = self._conn.cursor()
        cur.execute(self._translate(sql), list(params) if params else None)
        self.lastrowid = None
        return _PgCursor(cur)

    def insert_id(self, sql: str, params) -> int:
        cur = self._conn.cursor()
        cur.execute(self._translate(sql) + " RETURNING id", list(params))
        self.lastrowid = int(cur.fetchone()["id"])
        return self.lastrowid

    def executescript(self, script: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(script)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        if self._owns:
            self._conn.close()


def _insert_id(conn, sql: str, params) -> int:
    """INSERT that returns the new row id on both backends."""
    if isinstance(conn, _PgConnection):
        return conn.insert_id(sql, params)
    return conn.execute(sql, params).lastrowid


@contextmanager
def connection():
    if DB_URL:
        # pool.connection() commits on success and rolls back on error.
        with _get_pool().connection() as raw:
            yield _PgConnection(raw)
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connection() as conn:
        conn.executescript(PG_SCHEMA if DB_URL else SCHEMA)


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
# One query that carries the bed label and payment count, so listing tenants
# does not turn into 2 queries per tenant (slow on a cloud database).
TENANT_SELECT = (
    "SELECT t.*, b.label AS bed_label, "
    "(SELECT COUNT(*) FROM payments p WHERE p.tenant_id = t.id) AS paid_count "
    "FROM tenants t LEFT JOIN beds b ON b.id = t.bed_id"
)


def _bed_label(conn, tenant) -> str | None:
    try:
        if "bed_label" in tenant.keys():
            return tenant["bed_label"]
    except AttributeError:
        pass
    if not tenant["bed_id"]:
        return None
    row = conn.execute("SELECT label FROM beds WHERE id=?", (tenant["bed_id"],)).fetchone()
    return row["label"] if row else None


def _due(conn, tenant, paid_count=None):
    """Return (next_due_iso, days_overdue) for one tenant."""
    if not tenant["join_date"]:
        return None, 0
    try:
        joined = date.fromisoformat(str(tenant["join_date"])[:10])
    except ValueError:
        return None, 0
    cycle = int(tenant["agreed_days"] or 30)
    if paid_count is None:
        paid_count = conn.execute(
            "SELECT COUNT(*) AS n FROM payments WHERE tenant_id=?", (tenant["id"],)
        ).fetchone()["n"]
    due = joined + timedelta(days=cycle * int(paid_count))
    overdue = max(0, (date.today() - due).days)
    return due.isoformat(), overdue


def _tenant_dict(conn, tenant) -> dict:
    data = dict(tenant)
    paid_count = data.pop("paid_count", None)
    bed_label = data.pop("bed_label", None)
    data["bed"] = bed_label if bed_label is not None else _bed_label(conn, tenant)
    if tenant["status"] == "active":
        data["next_due"], data["days_overdue"] = _due(conn, tenant, paid_count)
    else:
        data["next_due"], data["days_overdue"] = None, 0
    return data


# --------------------------------------------------------------------------
# beds
# --------------------------------------------------------------------------
def add_bed(label: str, room: str | None = None, rent: float | None = None) -> str:
    label = str(label).strip().upper()
    if not label:
        raise ValueError("Bed label is required")
    with connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO beds (label, room, rent) VALUES (?,?,?)",
            (label, room, rent),
        )
    return label


def list_beds(status: str | None = None) -> list[dict]:
    sql = (
        "SELECT b.id, b.label, b.room, b.rent, b.status, t.name AS tenant "
        "FROM beds b "
        "LEFT JOIN tenants t ON t.bed_id = b.id AND t.status = 'active'"
    )
    params: list = []
    if status and status != "all":
        sql += " WHERE b.status = ?"
        params.append(status)
    sql += " ORDER BY b.label"
    with connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------
# tenants
# --------------------------------------------------------------------------
def find_tenant(name: str, active_only: bool = False, include_archived: bool = False):
    name = (name or "").strip()
    if not name:
        return None
    sql = TENANT_SELECT + " WHERE t.name LIKE ?"
    params: list = [f"%{name}%"]
    if active_only:
        sql += " AND t.status = 'active'"
    elif not include_archived:
        sql += " AND t.status <> 'archived'"
    sql += " ORDER BY CASE t.status WHEN 'active' THEN 0 ELSE 1 END, t.id DESC LIMIT 1"
    with connection() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def list_tenants(query: str | None = None, include_vacated: bool = False) -> list[dict]:
    where, params = [], []
    if not include_vacated:
        where.append("t.status = 'active'")
    else:
        where.append("t.status <> 'archived'")
    if query:
        where.append("t.name LIKE ?")
        params.append(f"%{query}%")
    sql = TENANT_SELECT
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY LOWER(t.name)"
    with connection() as conn:
        return [_tenant_dict(conn, t) for t in conn.execute(sql, params).fetchall()]


def tenant_by_id(tid: int):
    with connection() as conn:
        row = conn.execute(TENANT_SELECT + " WHERE t.id=?", (tid,)).fetchone()
        return _tenant_dict(conn, row) if row else None


def tenant_info(name: str):
    tenant = find_tenant(name)
    if not tenant:
        return None
    with connection() as conn:
        data = _tenant_dict(conn, tenant)
        data["payments"] = [
            dict(r)
            for r in conn.execute(
                "SELECT amount, month, paid_on FROM payments "
                "WHERE tenant_id=? ORDER BY id DESC LIMIT 10",
                (tenant["id"],),
            ).fetchall()
        ]
        return data


def add_tenant(data: dict) -> int:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Tenant name is required")

    bed = data.pop("bed", None)
    cols, values = [], []
    for field in FIELDS:
        if field in data and data[field] not in (None, ""):
            cols.append(field)
            values.append(data[field])

    with connection() as conn:
        tid = _insert_id(
            conn,
            f"INSERT INTO tenants ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            values,
        )
        if bed:
            _assign(conn, tid, bed)
        return tid


def update_tenant(name: str, field: str, value) -> dict:
    if field not in FIELDS:
        raise ValueError(f"'{field}' is not an editable field")
    tenant = find_tenant(name)
    if not tenant:
        raise ValueError(f"No tenant found matching '{name}'")
    with connection() as conn:
        conn.execute(
            f"UPDATE tenants SET {field}=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (value, tenant["id"]),
        )
    return tenant_by_id(tenant["id"])


def _assign(conn, tenant_id: int, bed_label: str) -> str:
    label = str(bed_label).strip().upper()
    row = conn.execute("SELECT * FROM beds WHERE label=?", (label,)).fetchone()
    if not row:  # auto-create unknown beds so the owner can just say "R4-B2"
        room = label.split("-")[0] if "-" in label else None
        conn.execute("INSERT INTO beds (label, room) VALUES (?,?)", (label, room))
        row = conn.execute("SELECT * FROM beds WHERE label=?", (label,)).fetchone()
    holder = conn.execute(
        "SELECT id, name FROM tenants WHERE bed_id=? AND status='active'", (row["id"],)
    ).fetchone()
    if holder and holder["id"] != tenant_id:
        raise ValueError(f"Bed {label} is already occupied (occupied by {holder['name']})")
    if row["status"] == "occupied" and not holder:
        raise ValueError(f"Bed {label} is already occupied")
    conn.execute("UPDATE beds SET status='occupied' WHERE id=?", (row["id"],))
    conn.execute("UPDATE tenants SET bed_id=? WHERE id=?", (row["id"], tenant_id))
    return label


def assign_bed(tenant_name: str, bed_label: str) -> dict:
    tenant = find_tenant(tenant_name, active_only=True)
    if not tenant:
        raise ValueError(f"No active tenant found matching '{tenant_name}'")
    label = str(bed_label).strip().upper()
    with connection() as conn:
        target = conn.execute("SELECT id FROM beds WHERE label=?", (label,)).fetchone()
        if target and target["id"] == tenant["bed_id"]:
            return tenant_by_id(tenant["id"])
        holder = (
            conn.execute(
                "SELECT name FROM tenants WHERE bed_id=? AND status='active'", (target["id"],)
            ).fetchone()
            if target
            else None
        )
        if holder:
            raise ValueError(f"Bed {label} is already occupied (occupied by {holder['name']})")
        if tenant["bed_id"]:
            conn.execute("UPDATE beds SET status='vacant' WHERE id=?", (tenant["bed_id"],))
        _assign(conn, tenant["id"], bed_label)
    return tenant_by_id(tenant["id"])


def vacate_tenant(tenant_name: str, when: str | None = None) -> dict:
    tenant = find_tenant(tenant_name)
    if not tenant:
        raise ValueError(f"No tenant found matching '{tenant_name}'")
    when = when or date.today().isoformat()
    with connection() as conn:
        if tenant["bed_id"]:
            conn.execute("UPDATE beds SET status='vacant' WHERE id=?", (tenant["bed_id"],))
        conn.execute(
            "UPDATE tenants SET status='vacated', bed_id=NULL, vacating_date=?, "
            "updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (when, tenant["id"]),
        )
        freed = conn.execute("SELECT label FROM beds WHERE id=?", (tenant["bed_id"],)).fetchone()
    return {"tenant": tenant["name"], "vacating_date": when, "bed_freed": freed["label"] if freed else None}


def record_payment(tenant_name: str, amount: float | None = None, month: str | None = None) -> dict:
    tenant = find_tenant(tenant_name, active_only=True)
    if not tenant:
        raise ValueError(f"No active tenant found matching '{tenant_name}'")
    amount = float(amount) if amount is not None else float(tenant["rent_amount"] or 0)
    month = month or date.today().strftime("%Y-%m")
    with connection() as conn:
        conn.execute(
            "INSERT INTO payments (tenant_id, amount, month, paid_on) VALUES (?,?,?,?)",
            (tenant["id"], amount, month, date.today().isoformat()),
        )
    return {"tenant": tenant["name"], "amount": amount, "month": month}


# --------------------------------------------------------------------------
# reports
# --------------------------------------------------------------------------
def stats() -> dict:
    with connection() as conn:
        beds = {
            r["status"]: r["n"]
            for r in conn.execute("SELECT status, COUNT(*) AS n FROM beds GROUP BY status")
        }
        active = conn.execute(
            "SELECT COUNT(*) AS n FROM tenants WHERE status='active'"
        ).fetchone()["n"]
    dues = rent_report()
    soon = vacating_report(30)
    return {
        "beds_total": sum(beds.values()),
        "beds_vacant": beds.get("vacant", 0),
        "beds_occupied": beds.get("occupied", 0),
        "active_tenants": active,
        "rent_overdue": len(dues),
        "vacating_30d": len(soon),
    }


def rent_report() -> list[dict]:
    """Active tenants whose current rent cycle looks unpaid / overdue."""
    out = []
    with connection() as conn:
        rows = conn.execute(TENANT_SELECT + " WHERE t.status='active'").fetchall()
        for tenant in rows:
            due, overdue = _due(conn, tenant, tenant["paid_count"])
            if due and overdue > 0:
                out.append(
                    {
                        "name": tenant["name"],
                        "bed": tenant["bed_label"],
                        "rent": tenant["rent_amount"],
                        "due_date": due,
                        "days_overdue": overdue,
                    }
                )
    out.sort(key=lambda item: -item["days_overdue"])
    return out


def vacating_report(days: int = 60) -> list[dict]:
    """Tenants with a vacating date on or before today + `days`."""
    horizon = date.today() + timedelta(days=days)
    out = []
    with connection() as conn:
        rows = conn.execute(
            TENANT_SELECT + " WHERE t.status='active' "
            "AND t.vacating_date IS NOT NULL AND t.vacating_date <> ''"
        ).fetchall()
        for tenant in rows:
            try:
                when = date.fromisoformat(str(tenant["vacating_date"])[:10])
            except ValueError:
                continue
            if when <= horizon:
                out.append(
                    {
                        "name": tenant["name"],
                        "bed": _bed_label(conn, tenant),
                        "vacating_date": when.isoformat(),
                        "days_left": (when - date.today()).days,
                    }
                )
    out.sort(key=lambda item: item["vacating_date"])
    return out


def payments_for(tenant_name: str) -> list[dict]:
    tenant = find_tenant(tenant_name)
    if not tenant:
        raise ValueError(f"No tenant found matching '{tenant_name}'")
    with connection() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT amount, month, paid_on FROM payments WHERE tenant_id=? ORDER BY id DESC",
                (tenant["id"],),
            ).fetchall()
        ]

# --------------------------------------------------------------------------
# backup
# --------------------------------------------------------------------------
def dump() -> dict:
    """Everything in the database, as plain JSON-friendly data."""
    with connection() as conn:
        return {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "backend": "postgres" if DB_URL else "sqlite",
            "beds": [dict(r) for r in conn.execute("SELECT * FROM beds ORDER BY id")],
            "tenants": [
                dict(r) for r in conn.execute("SELECT * FROM tenants ORDER BY id")
            ],
            "payments": [
                dict(r) for r in conn.execute("SELECT * FROM payments ORDER BY id")
            ],
        }

# --------------------------------------------------------------------------
# archiving records (keep payment history)
# --------------------------------------------------------------------------
def delete_tenant(tenant_name: str) -> dict:
    """Archive one tenant and free their bed while keeping payment history."""
    tenant = find_tenant(tenant_name)
    if not tenant:
        raise ValueError(f"No tenant found matching '{tenant_name}'")
    bed = tenant.get("bed_label")
    with connection() as conn:
        if tenant["bed_id"]:
            conn.execute("UPDATE beds SET status='vacant' WHERE id=?", (tenant["bed_id"],))
        conn.execute(
            "UPDATE tenants SET status='archived', bed_id=NULL, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (tenant["id"],),
        )
    return {"tenant": tenant["name"], "bed_freed": bed, "archived": True}


def delete_tenants(names: list[str]) -> dict:
    """Archive several tenants in one go. Returns what worked and what did not."""
    deleted, failed = [], []
    for name in names:
        try:
            deleted.append(delete_tenant(str(name))["tenant"])
        except Exception as exc:  # noqa: BLE001 - report per name
            failed.append(f"{name}: {exc}")
    return {"deleted": deleted, "failed": failed, "count": len(deleted)}


def delete_vacated() -> dict:
    """Archive every tenant who has already vacated, keeping their payment history."""
    deleted = []
    with connection() as conn:
        rows = conn.execute(
            "SELECT id, name, bed_id FROM tenants WHERE status = 'vacated'"
        ).fetchall()
        for row in rows:
            if row["bed_id"]:
                conn.execute("UPDATE beds SET status='vacant' WHERE id=?", (row["bed_id"],))
            conn.execute(
                "UPDATE tenants SET status='archived', bed_id=NULL, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (row["id"],),
            )
            deleted.append(row["name"])
    return {"deleted": deleted, "count": len(deleted)}
