from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from app.db.session import SessionLocal
from app.db.models.core import Workforce, Project
from app.core.security import decode_token

router = APIRouter()


class WorkforceCreate(BaseModel):
    first_name: str
    last_name: str
    role: str
    skills: Optional[str] = None
    project_id: Optional[int] = None
    is_active: Optional[bool] = None


def _resolve_project_id(db, raw, company_id):
    """Return a validated integer project id owned by this company, or None."""
    if raw is None:
        return None
    if isinstance(raw, str) and not raw.strip():
        return None
    try:
        pid = int(str(raw).strip())
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="project_id must reference a valid project.")
    proj = db.query(Project).filter(Project.id == pid, Project.company_id == company_id).first()
    if not proj:
        raise HTTPException(status_code=400, detail=f"Project {pid} not found for your company.")
    return pid


class WorkforceResponse(WorkforceCreate):
    id: int
    is_active: bool


@router.post("", response_model=WorkforceResponse)
def create_worker(worker: WorkforceCreate, token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        company_id = token.get("company_id")
        pid = _resolve_project_id(db, worker.project_id, company_id)
        new_worker = Workforce(
            first_name=worker.first_name,
            last_name=worker.last_name,
            role=worker.role,
            skills=worker.skills,
            project_id=pid,
            company_id=company_id
        )
        db.add(new_worker)
        db.commit()
        db.refresh(new_worker)
        return {
            "id": new_worker.id,
            "first_name": new_worker.first_name,
            "last_name": new_worker.last_name,
            "role": new_worker.role,
            "skills": new_worker.skills,
            "is_active": new_worker.is_active,
            "project_id": new_worker.project_id
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@router.get("", response_model=List[WorkforceResponse])
def get_workforce(token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        company_id = token.get("company_id")
        workers = db.query(Workforce).filter(Workforce.company_id == company_id).all()
        return [
            {
                "id": w.id,
                "first_name": w.first_name,
                "last_name": w.last_name,
                "role": w.role,
                "skills": w.skills,
                "is_active": w.is_active,
                "project_id": w.project_id
            } for w in workers
        ]
    finally:
        db.close()


@router.put("/{worker_id}", response_model=WorkforceResponse)
def update_worker(worker_id: int, worker: WorkforceCreate, token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        existing = db.query(Workforce).filter(Workforce.id == worker_id, Workforce.company_id == token.get("company_id")).first()
        if not existing:
            raise HTTPException(status_code=404, detail="Worker not found")
        company_id = token.get("company_id")
        pid = _resolve_project_id(db, worker.project_id, company_id)
        existing.first_name = worker.first_name
        existing.last_name = worker.last_name
        existing.role = worker.role
        existing.skills = worker.skills
        existing.project_id = pid
        if worker.is_active is not None:
            existing.is_active = worker.is_active
        db.commit()
        db.refresh(existing)
        return {
            "id": existing.id, "first_name": existing.first_name, "last_name": existing.last_name,
            "role": existing.role, "skills": existing.skills, "is_active": existing.is_active,
            "project_id": existing.project_id
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@router.delete("/{worker_id}")
def delete_worker(worker_id: int, token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        worker = db.query(Workforce).filter(Workforce.id == worker_id, Workforce.company_id == token.get("company_id")).first()
        if not worker:
            raise HTTPException(status_code=404, detail="Worker not found")
        db.delete(worker)
        db.commit()
        return {"detail": "Worker deleted"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@router.get("/{worker_id}", response_model=WorkforceResponse)
def get_worker(worker_id: int, token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        worker = db.query(Workforce).filter(Workforce.id == worker_id, Workforce.company_id == token.get("company_id")).first()
        if not worker:
            raise HTTPException(status_code=404, detail="Worker not found")
        return {
            "id": worker.id, "first_name": worker.first_name, "last_name": worker.last_name,
            "role": worker.role, "skills": worker.skills, "is_active": worker.is_active,
            "project_id": worker.project_id
        }
    finally:
        db.close()
