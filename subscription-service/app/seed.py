"""Insert the 3 sample plans. Safe to run many times: existing plans are skipped.

Run from subscription-service/:   python -m app.seed
"""

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Plan

PLANS = [
    {"name": "Basic", "price_inr": 199, "billing_cycle_days": 30},
    {"name": "Standard", "price_inr": 499, "billing_cycle_days": 30},
    {"name": "Premium", "price_inr": 799, "billing_cycle_days": 30},
]


def main() -> None:
    with SessionLocal() as db:
        for data in PLANS:
            exists = db.scalar(select(Plan).where(Plan.name == data["name"]))
            if exists:
                print(f"skip   {data['name']} (already exists)")
                continue
            db.add(Plan(**data))
            print(f"added  {data['name']} ₹{data['price_inr']}")
        db.commit()


if __name__ == "__main__":
    main()
