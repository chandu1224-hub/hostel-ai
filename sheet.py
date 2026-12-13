"""Read a tenant list from an Excel (.xlsx) or CSV file.

The owner keeps the register in a spreadsheet, so drag-and-drop import is the
fastest way to fill the database. This module turns any reasonable layout into
the same entry dicts that `vision.extract_entries` produces, so the rest of the
import pipeline (preview -> confirm -> write) is shared.

Header names are matched loosely and in English/Tamil/Hindi, e.g. "Name",
"Tenant Name", "பெயர்", "नाम" all mean the same column.
"""
import csv
import os
import re
from datetime import date, datetime

HEADER_ALIASES = {
    "name": {
        "name", "tenant", "tenant name", "full name", "student name", "guest name",
        "பெயர்", "வாடகையாளர்", "पெயர்", "नाम", "किरायेदार", "किरायेदार का नाम",
    },
    "phone": {
        "phone", "mobile", "mobile no", "phone no", "contact", "contact no",
        "whatsapp", "number", "ph", "cell",
        "தொலைபேசி", "கைபேசி", "फोन", "मोबाइल",
    },
    "emergency_contact": {
        "emergency", "emergency contact", "emergency no", "alternate no",
        "alternate contact", "parent contact", "guardian contact",
    },
    "workplace": {
        "workplace", "work place", "company", "office", "employer", "job",
        "college", "வேலை", "நிறுவனம்", "कंपनी", "नौकरी",
    },
    "work_location": {
        "work location", "office location", "company location", "work area",
    },
    "location": {
        "location", "home", "home town", "hometown", "native", "native place",
        "address", "city", "place", "ஊர்", "முகவரி", "गांव", "पता", "शहर",
    },
    "agreed_days": {
        "days", "agreed days", "stay days", "no of days", "duration",
    },
    "rent_amount": {
        "rent", "rent amount", "monthly rent", "amount", "fees", "room rent",
        "வாடகை", "வாடகை தொகை", "किराया", "किराया राशि",
    },
    "advance_amount": {
        "advance", "advance amount", "deposit", "advance paid amount",
        "முன்பணம்", "अग्रिम", "एडवांस",
    },
    "advance_status": {
        "advance status", "advance paid", "advance?", "deposit status",
    },
    "join_date": {
        "join", "joining", "join date", "joining date", "date joined", "doj",
        "from", "check in", "checkin", "start date",
        "சேர்ந்த தேதி", "जॉइनिंग तारीख", "प्रवेश तिथि",
    },
    "vacating_date": {
        "vacating", "vacating date", "vacate", "vacate date", "leave date",
        "leaving date", "check out", "checkout", "end date",
        "காலி தேதி", "खाली तारीख",
    },
    "bed": {
        "bed", "bed no", "bed number", "bed no.", "seat", "seat no", "cot",
        "room", "room no", "படுக்கை", "அறை", "बेड", "कमरा",
    },
    "notes": {"notes", "note", "remarks", "remark", "comment", "comments"},
}

FIELDS = [
    "name", "phone", "emergency_contact", "workplace", "work_location",
    "location", "agreed_days", "rent_amount", "advance_amount",
    "advance_status", "join_date", "vacating_date", "bed", "notes",
]

# If a sheet has no recognisable header, assume this column order.
DEFAULT_ORDER = ["name", "phone", "workplace", "bed", "rent_amount", "advance_status", "join_date"]

_DATE_FORMATS = (
    "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%Y/%m/%d",
    "%d-%m-%y", "%d/%m/%y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y",
    "%b %d, %Y", "%B %d, %Y",
)


def _clean_header(value) -> str:
    text = str(value or "").strip().lower()
    text = text.replace("\n", " ").replace("_", " ")
    text = re.sub(r"[^\w\s.?அ-ஹ஀-௿ऀ-ॿ]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _map_header(value) -> str | None:
    """Return the database field a header cell means, or None."""
    text = _clean_header(value)
    if not text:
        return None
    for field, aliases in HEADER_ALIASES.items():
        if text in aliases:
            return field
    # Loose match: "tenant name (full)" -> name, "bed no." -> bed
    for field, aliases in HEADER_ALIASES.items():
        if any(alias in text for alias in aliases if len(alias) > 2):
            return field
    return None


def _text(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def _money(value) -> float | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = re.sub(r"(?i)(rs\.?|inr|₹|/-|,|\s)", "", str(value)).strip()
    try:
        return float(text)
    except ValueError:
        return None


def _days(value) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = re.search(r"\d+", str(value))
    return int(match.group()) if match else None


def _date(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and 20000 < float(value) < 60000:
        # Excel stores dates as days since 1899-12-30.
        from datetime import timedelta

        return (date(1899, 12, 30) + timedelta(days=int(value))).isoformat()
    text = str(value).strip().split(" ")[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return text or None


def _advance(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return "paid" if value > 0 else "pending"
    text = str(value).strip().lower()
    if text in {"paid", "yes", "y", "done", "received", "given", "true", "1",
                "செலுத்தப்பட்டது", "दिया", "हाँ", "हां"}:
        return "paid"
    if text in {"no", "n", "not paid", "unpaid", "pending", "due", "false", "0",
                "இல்லை", "नहीं", "बाकी"}:
        return "pending"
    if text in {"partial", "half", "partly", "பாதி", "आधा"}:
        return "partial"
    return text


CONVERTERS = {
    "name": _text,
    "phone": _text,
    "emergency_contact": _text,
    "workplace": _text,
    "work_location": _text,
    "location": _text,
    "agreed_days": _days,
    "rent_amount": _money,
    "advance_amount": _money,
    "advance_status": _advance,
    "join_date": _date,
    "vacating_date": _date,
    "bed": lambda v: (_text(v) or "").upper() or None,
    "notes": _text,
}


def _rows_from_xlsx(path: str) -> list[list]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, data_only=True, read_only=True)
    rows: list[list] = []
    try:
        for worksheet in workbook.worksheets:
            for row in worksheet.iter_rows(values_only=True):
                if any(cell not in (None, "") for cell in row):
                    rows.append(list(row))
    finally:
        workbook.close()
    return rows


def _rows_from_csv(path: str) -> list[list]:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            with open(path, newline="", encoding=encoding) as handle:
                sample = handle.read(4096)
                handle.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
                return [list(row) for row in csv.reader(handle, dialect) if any(row)]
        except UnicodeDecodeError:
            continue
    raise ValueError("Could not read the CSV file")


def _find_header(rows: list[list]) -> tuple[int, dict[int, str]]:
    """Locate the header row and map column index -> database field."""
    best: tuple[int, dict[int, str]] = (-1, {})
    for index, row in enumerate(rows[:15]):
        mapping: dict[int, str] = {}
        for column, cell in enumerate(row):
            field = _map_header(cell)
            if field and field not in mapping.values():
                mapping[column] = field
        if "name" in mapping.values() and len(mapping) > len(best[1]):
            best = (index, mapping)
        if len(mapping) >= 3 and "name" in mapping.values():
            return index, mapping
    return best


def read_sheet(path: str) -> list[dict]:
    """Return tenant entries found in the file (empty list if none)."""
    extension = os.path.splitext(path)[1].lower()
    if extension == ".xlsx":
        rows = _rows_from_xlsx(path)
    elif extension in (".csv", ".txt"):
        rows = _rows_from_csv(path)
    elif extension == ".xls":
        raise ValueError("Old .xls format is not supported — save the sheet as .xlsx or .csv")
    else:
        raise ValueError(f"Unsupported file type: {extension or 'unknown'}")

    if not rows:
        return []

    header_index, mapping = _find_header(rows)
    if header_index >= 0 and "name" in mapping.values():
        body = rows[header_index + 1:]
    else:
        # No header row: trust the usual register order, name first.
        header_index = -1
        mapping = {index: field for index, field in enumerate(DEFAULT_ORDER)}
        body = rows

    entries: list[dict] = []
    for row in body:
        entry: dict = {}
        for column, field in mapping.items():
            if column >= len(row):
                continue
            try:
                value = CONVERTERS[field](row[column])
            except Exception:  # noqa: BLE001 - a bad cell must not stop the import
                value = None
            if value not in (None, ""):
                entry[field] = value
        if entry.get("name"):
            entries.append(entry)
    return entries
