from fastapi import APIRouter, Depends
from typing import List, Optional

from app.core.security import decode_token
from app.db.models.core import Equipment
from app.db.session import SessionLocal

router = APIRouter()


def _iso(value) -> Optional[str]:
    return value.isoformat() if value else None


@router.get("", response_model=List[dict])
def list_equipment(token: dict = Depends(decode_token)):
    """Return real equipment records for the caller's company. No mocks; empty list when none."""
    db = SessionLocal()
    try:
        company_id = token.get("company_id")
        items = db.query(Equipment).filter(Equipment.company_id == company_id).order_by(Equipment.id).all()
        return [
            {
                "id": e.id,
                "equipment_type": e.equipment_type,
                "serial_number": e.serial_number,
                "project_id": e.project_id,
                "purchase_date": _iso(e.purchase_date),
                "last_maintenance_date": _iso(e.last_maintenance_date),
                "runtime_hours": e.runtime_hours or 0.0,
            }
            for e in items
        ]
    finally:
        db.close()
