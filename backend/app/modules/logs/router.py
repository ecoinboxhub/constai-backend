from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import Optional, Union

from app.core.security import decode_token
from app.db.models.core import Project, SafetyFinding
from app.db.session import SessionLocal

router = APIRouter()


class LogCreate(BaseModel):
    project_id: Optional[Union[int, str]] = None
    log_text: str
    severity: Optional[str] = None
    location: Optional[str] = None


def _resolve_project_id(db, raw, company_id):
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        pid = int(str(raw).strip())
    except (ValueError, TypeError):
        return None
    proj = db.query(Project).filter(Project.id == pid, Project.company_id == company_id).first()
    return proj.id if proj else None


class MobileTelemetryIn(BaseModel):
    sync_latency_ms: Optional[int] = 0
    upload_failures: Optional[int] = 0
    retry_count: Optional[int] = 0
    offline_duration_seconds: Optional[float] = 0.0
    battery_level: Optional[float] = 1.0
    queue_size: Optional[int] = 0
    device_platform: Optional[str] = "unknown"


@router.post("")
def create_log(log: LogCreate, token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        company_id = token.get("company_id")
        pid = _resolve_project_id(db, log.project_id, company_id)
        severity = (log.severity or "medium").lower()
        finding = SafetyFinding(
            project_id=pid,
            log_text=log.log_text,
            findings_json={"location": log.location or "", "severity": severity},
            overall_risk_level=severity,
            model_version="manual",
            company_id=company_id,
        )
        db.add(finding)
        db.commit()
        db.refresh(finding)
        return {
            "status": "success",
            "detail": "Log created successfully",
            "id": finding.id,
            "project_id": finding.project_id,
            "log_text": finding.log_text,
            "severity": finding.overall_risk_level,
            "location": (finding.findings_json or {}).get("location", ""),
            "created_at": finding.created_at.isoformat() if finding.created_at else None,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("")
def get_logs(token: dict = Depends(decode_token)):
    db = SessionLocal()
    try:
        company_id = token.get("company_id")
        findings = (
            db.query(SafetyFinding)
            .filter(SafetyFinding.company_id == company_id)
            .order_by(SafetyFinding.id.desc())
            .all()
        )
        return [
            {
                "id": f.id,
                "project_id": f.project_id,
                "log_text": f.log_text,
                "severity": f.overall_risk_level,
                "location": (f.findings_json or {}).get("location", ""),
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in findings
        ]
    finally:
        db.close()


@router.post("/error")
def log_client_error(payload: dict, token: dict = Depends(decode_token)):
    import logging
    logging.getLogger(__name__).error(f"Client error: {payload.get('type')} - {payload.get('message')}")
    return {"status": "logged"}


@router.post("/mobile-telemetry")
def submit_mobile_telemetry(payload: MobileTelemetryIn):
    import logging
    logger = logging.getLogger("constai.telemetry")
    logger.info(f"Telemetry payload received from {payload.device_platform} device: sync_latency={payload.sync_latency_ms}ms, queue_size={payload.queue_size}, battery={payload.battery_level * 100}%")
    return {"status": "success", "detail": "Telemetry record registered."}
