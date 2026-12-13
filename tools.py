"""Tool definitions + executor shared by the Gemini and Groq agents.

The tool schema is written in a neutral JSON-schema shape and converted to
each provider's format in llm.py.
"""
import db

TOOLS = [
    {
        "name": "get_stats",
        "description": "Overall PG summary: total/vacant/occupied beds, active tenants, number of tenants with overdue rent, and how many are vacating in the next 30 days.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "list_beds",
        "description": "List beds with their status and current occupant.",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["all", "vacant", "occupied"],
                    "description": "Filter by bed status (default all).",
                }
            },
        },
    },
    {
        "name": "list_tenants",
        "description": "List tenants with bed, rent, advance status, next rent due date and vacating date.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional name filter."},
                "include_vacated": {"type": "boolean", "description": "Include tenants who already left."},
            },
        },
    },
    {
        "name": "get_tenant",
        "description": "Full details for one tenant, including recent payments.",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Tenant name (partial ok)."}},
            "required": ["name"],
        },
    },
    {
        "name": "add_tenant",
        "description": "Create a new tenant. Only name is mandatory; anything else can be added later.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "phone": {"type": "string"},
                "emergency_contact": {"type": "string"},
                "workplace": {"type": "string"},
                "work_location": {"type": "string"},
                "location": {"type": "string", "description": "Where the tenant is from / local address."},
                "agreed_days": {"type": "integer", "description": "Rent cycle / agreed stay in days (default 30)."},
                "rent_amount": {"type": "number", "description": "Monthly rent in rupees."},
                "advance_amount": {"type": "number"},
                "advance_status": {"type": "string", "enum": ["paid", "pending", "partial"]},
                "join_date": {"type": "string", "description": "YYYY-MM-DD"},
                "vacating_date": {"type": "string", "description": "Expected vacating date, YYYY-MM-DD"},
                "bed": {"type": "string", "description": "Bed label like R1-B1. Created automatically if new."},
                "notes": {"type": "string"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "update_tenant",
        "description": "Change one field of an existing tenant.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "field": {
                    "type": "string",
                    "enum": db.FIELDS,
                    "description": "Field to change.",
                },
                "value": {"type": "string", "description": "New value (dates as YYYY-MM-DD)."},
            },
            "required": ["name", "field", "value"],
        },
    },
    {
        "name": "assign_bed",
        "description": "Move a tenant to a bed (frees their previous bed).",
        "parameters": {
            "type": "object",
            "properties": {
                "tenant_name": {"type": "string"},
                "bed_label": {"type": "string"},
            },
            "required": ["tenant_name", "bed_label"],
        },
    },
    {
        "name": "vacate_tenant",
        "description": "Mark a tenant as left and free their bed. Use when a tenant actually vacates.",
        "parameters": {
            "type": "object",
            "properties": {
                "tenant_name": {"type": "string"},
                "date": {"type": "string", "description": "Vacating date YYYY-MM-DD (default today)."},
            },
            "required": ["tenant_name"],
        },
    },
    {
        "name": "delete_tenant",
        "description": "Archive ONE tenant record (frees their bed while keeping payment history). If a tenant merely left, use vacate_tenant instead.",
        "parameters": {
            "type": "object",
            "properties": {"tenant_name": {"type": "string", "description": "Tenant name (partial ok)."}},
            "required": ["tenant_name"],
        },
    },
    {
        "name": "delete_tenants",
        "description": "Archive SEVERAL tenants at once (keeps payment history). Use when the owner lists multiple names to remove/archive.",
        "parameters": {
            "type": "object",
            "properties": {
                "tenant_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Names to archive (partial names ok).",
                }
            },
            "required": ["tenant_names"],
        },
    },
    {
        "name": "delete_vacated",
        "description": "Archive every tenant who has already vacated (clears old records from the active/vacated list while keeping payment history).",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "record_payment",
        "description": "Record a rent payment for a tenant.",
        "parameters": {
            "type": "object",
            "properties": {
                "tenant_name": {"type": "string"},
                "amount": {"type": "number", "description": "Amount paid (default: their rent)."},
                "month": {"type": "string", "description": "Month covered, e.g. 2026-12 (default current)."},
            },
            "required": ["tenant_name"],
        },
    },
    {
        "name": "rent_report",
        "description": "All active tenants with overdue rent (name, bed, amount, due date, days overdue).",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "vacating_report",
        "description": "Tenants with a vacating date within the next N days.",
        "parameters": {
            "type": "object",
            "properties": {"days": {"type": "integer", "description": "Look-ahead window in days (default 60)."}},
        },
    },
]


MUTATING = {
    "add_tenant", "update_tenant", "assign_bed", "vacate_tenant", "record_payment",
    "delete_tenant", "delete_tenants", "delete_vacated",
}
_pending: dict | None = None


def clear_pending() -> None:
    global _pending
    _pending = None


def _set_pending(pending: dict) -> None:
    global _pending
    _pending = pending


def take_pending() -> dict | None:
    global _pending
    pending, _pending = _pending, None
    return pending


def describe_action(pending: dict) -> str:
    """Short human-readable summary of a pending change."""
    name = pending.get("name", "")
    args = pending.get("args", {})
    tenant = args.get("tenant_name") or args.get("name") or ""

    if name == "add_tenant":
        parts = [str(tenant)]
        if args.get("bed"):
            parts.append(str(args["bed"]))
        if args.get("rent_amount"):
            parts.append(f"Rs.{args['rent_amount']}")
        return " · ".join(parts)

    if name == "update_tenant":
        return f"{tenant} · {args.get('field')} = {args.get('value')}"

    if name == "assign_bed":
        return f"{tenant} → {args.get('bed_label')}"

    if name == "vacate_tenant":
        return f"{tenant} · vacate"

    if name == "record_payment":
        amount = args.get("amount")
        return f"{tenant} · Rs.{amount}" if amount else f"{tenant} · rent paid"

    if name == "delete_tenant":
        return f"{tenant} · ARCHIVE record"

    if name == "delete_tenants":
        names = args.get("tenant_names") or []
        return f"{len(names)} tenants · ARCHIVE records"

    if name == "delete_vacated":
        return "all vacated tenants · ARCHIVE records"

    return str(tenant)


def execute_pending(pending: dict) -> dict:
    args = {k: v for k, v in (pending.get("args") or {}).items() if k != "_confirmed"}
    return run_tool(pending.get("name", ""), args, confirmed=True)


def _tenant_summary(tenant: dict) -> dict:
    keys = [
        "id", "name", "phone", "emergency_contact", "workplace", "work_location",
        "location", "agreed_days", "rent_amount", "advance_amount", "advance_status",
        "join_date", "vacating_date", "bed", "status", "next_due", "days_overdue", "notes",
    ]
    return {key: tenant.get(key) for key in keys}


def _bed_rows(rows):
    return [
        {
            "label": row["label"],
            "room": row["room"],
            "status": row["status"],
            "tenant": row["tenant"],
            "rent": row["rent"],
        }
        for row in rows
    ]


def run_tool(name: str, args: dict, *, confirmed: bool = False) -> dict:
    try:
        args = {k: v for k, v in (args or {}).items() if k != "_confirmed"}
        if name in MUTATING and not confirmed:
            proposed = {"name": name, "args": args}
            _set_pending(proposed)
            return {
                "ok": False,
                "confirmation_required": True,
                "proposed_action": describe_action(proposed),
                "message": (
                    "NOT applied yet. Ask the owner to confirm this change in ONE short "
                    "yes/no question, in their language. Never say it is done."
                ),
            }
        if name == "get_stats":
            return {"ok": True, **db.stats()}

        if name == "list_beds":
            rows = db.list_beds(args.get("status", "all"))
            return {"ok": True, "count": len(rows), "beds": _bed_rows(rows)}

        if name == "list_tenants":
            rows = db.list_tenants(args.get("query"), bool(args.get("include_vacated")))
            return {"ok": True, "count": len(rows), "tenants": [_tenant_summary(t) for t in rows]}

        if name == "get_tenant":
            tenant = db.tenant_info(args["name"])
            if not tenant:
                return {"ok": False, "error": f"No tenant found matching '{args.get('name')}'"}
            return {"ok": True, "tenant": _tenant_summary(tenant), "payments": tenant["payments"]}

        if name == "add_tenant":
            tid = db.add_tenant(dict(args))
            return {"ok": True, "tenant": _tenant_summary(db.tenant_by_id(tid))}

        if name == "update_tenant":
            tenant = db.update_tenant(args["name"], args["field"], args["value"])
            return {"ok": True, "tenant": _tenant_summary(tenant)}

        if name == "assign_bed":
            tenant = db.assign_bed(args["tenant_name"], args["bed_label"])
            return {"ok": True, "tenant": _tenant_summary(tenant)}

        if name == "vacate_tenant":
            return {"ok": True, **db.vacate_tenant(args["tenant_name"], args.get("date"))}

        if name == "delete_tenant":
            return {"ok": True, **db.delete_tenant(args["tenant_name"])}

        if name == "delete_tenants":
            return {"ok": True, **db.delete_tenants(args.get("tenant_names") or [])}

        if name == "delete_vacated":
            return {"ok": True, **db.delete_vacated()}

        if name == "record_payment":
            return {
                "ok": True,
                **db.record_payment(
                    args["tenant_name"], args.get("amount"), args.get("month")
                ),
            }

        if name == "rent_report":
            rows = db.rent_report()
            return {"ok": True, "count": len(rows), "overdue": rows}

        if name == "vacating_report":
            rows = db.vacating_report(int(args.get("days") or 60))
            return {"ok": True, "count": len(rows), "vacating": rows}

        return {"ok": False, "error": f"Unknown tool '{name}'"}
    except Exception as exc:  # keep the LLM loop alive, report the problem
        return {"ok": False, "error": str(exc)}
