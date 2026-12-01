from typing import Annotated

from fastapi import APIRouter, Depends, Query

from src.cache import client
from src.database import pool
from src.domain import contract, decision
from src.enums import Role
from src.models import audit
from src.principal import require


router = APIRouter(tags=["Operations"])


@router.get("/healthz")
def health():
    with pool.connection() as conn:
        conn.execute("SELECT 1").fetchone()
    client.ping()
    return {"status": "healthy", "project": contract.SLUG, "postgres": "ready", "redis": "ready"}


@router.get("/api/workflow")
def workflow():
    return {
        "project": contract.SLUG, "title": contract.TITLE, "method": contract.METHOD,
        "team": contract.TEAM, "workflow": contract.WORKFLOW, "downstream": contract.DOWNSTREAM,
        "resource": f"/api/{contract.RESOURCE}", "sample_file": contract.SAMPLE_FILE,
        "observation": contract.Observation.model_json_schema(),
        "parameters": contract.Parameters.model_json_schema(),
        "handoff_rule": decision.RULE,
        "sign_off": {
            "workflow": contract.SIGNOFF_WORKFLOW, "base_path": contract.SIGNOFF_BASE_PATH,
            "instruments": f"{contract.SIGNOFF_BASE_PATH}/instruments",
            "comparisons": f"{contract.SIGNOFF_BASE_PATH}/comparisons",
            "sign_off": f"{contract.SIGNOFF_BASE_PATH}/runs/{{run_id}}/sign-off",
            "readback": f"{contract.SIGNOFF_BASE_PATH}/runs/{{run_id}}/receipts/{{coupon_id}}",
            "rechecks": f"{contract.SIGNOFF_BASE_PATH}/rechecks",
        },
    }


@router.get("/api/audit")
def recent_audit(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    _user=Depends(require(Role.REVIEWER)),
):
    with pool.connection() as conn:
        return audit.recent(conn, limit)
