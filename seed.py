"""Seed the database with demo beds and tenants so you can test the bot."""
import sys
from datetime import date, timedelta

import config
import db

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def days(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


def main() -> None:
    if not config.SEED_DEMO:
        print("SEED_DEMO is not true — skipping seed.")
        return
    db.init_db()
    if db.stats()["beds_total"]:
        print("Database already has beds — skipping seed.")
        return

    for room, rent in (("R1", 6000), ("R2", 5500), ("R3", 5000)):
        for number in range(1, 5):
            db.add_bed(f"{room}-B{number}", room, rent)

    ravi = db.add_tenant({
        "name": "Ravi Kumar", "phone": "9876500001", "emergency_contact": "9876590001",
        "workplace": "Infosys", "work_location": "Sholinganallur", "location": "Chennai",
        "agreed_days": 30, "rent_amount": 6000, "advance_amount": 6000,
        "advance_status": "paid", "join_date": days(-60), "bed": "R1-B1",
    })
    db.record_payment("Ravi Kumar")
    db.record_payment("Ravi Kumar")

    db.add_tenant({
        "name": "Kumar S", "phone": "9876500002", "emergency_contact": "9876590002",
        "workplace": "TCS", "work_location": "Siruseri", "location": "Chennai",
        "agreed_days": 30, "rent_amount": 5500, "advance_amount": 5500,
        "advance_status": "paid", "join_date": days(-40), "bed": "R1-B2",
        "vacating_date": days(45),
    })

    db.add_tenant({
        "name": "Priya N", "phone": "9876500003", "emergency_contact": "9876590003",
        "workplace": "Zoho", "work_location": "Guindy", "location": "Madurai",
        "agreed_days": 30, "rent_amount": 5500, "advance_amount": 3000,
        "advance_status": "partial", "join_date": days(-10), "bed": "R2-B1",
        "vacating_date": days(12),
    })
    db.record_payment("Priya N")

    db.add_tenant({
        "name": "Arjun M", "phone": "9876500004", "emergency_contact": "9876590004",
        "workplace": "Freshworks", "work_location": "Taramani", "location": "Trichy",
        "agreed_days": 30, "rent_amount": 5500, "advance_amount": 0,
        "advance_status": "pending", "join_date": days(-15), "bed": "R2-B2",
    })

    db.add_tenant({
        "name": "Sunil Raj", "phone": "9876500005", "emergency_contact": "9876590005",
        "workplace": "Wipro", "work_location": "Perungudi", "location": "Kerala",
        "agreed_days": 30, "rent_amount": 5500, "advance_status": "paid",
        "join_date": days(-120), "bed": "R3-B4",
    })
    db.record_payment("Sunil Raj", 5500)
    db.vacate_tenant("Sunil Raj", days(-20))

    stats = db.stats()
    print("✅ Seeded database")
    print(f"   Beds: {stats['beds_total']} ({stats['beds_occupied']} occupied, {stats['beds_vacant']} vacant)")
    print(f"   Active tenants: {stats['active_tenants']}")
    print(f"   Overdue rent: {stats['rent_overdue']}")
    print(f"   Vacating in 30 days: {stats['vacating_30d']}")


if __name__ == "__main__":
    main()
