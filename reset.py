"""Wipe demo data so you can start with real rooms, beds and tenants."""
import sys

import db

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    stats = db.stats()
    print(
        f"Current database: {stats['beds_total']} beds, "
        f"{stats['active_tenants']} active tenants, "
        f"{stats['rent_overdue']} rent-overdue."
    )
    print("This deletes ALL beds, tenants and payments. This cannot be undone.")
    answer = input("Type DELETE to confirm: ").strip()
    if answer != "DELETE":
        print("Cancelled — nothing was deleted.")
        return

    with db.connection() as conn:
        conn.execute("DELETE FROM payments")
        conn.execute("DELETE FROM tenants")
        conn.execute("DELETE FROM beds")

    print("✅ Database cleared. Add your first bed with:")
    print("   /add Name | phone | workplace | R1-B1 | 6000 | paid")


if __name__ == "__main__":
    main()
