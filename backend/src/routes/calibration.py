from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.enums import ComparisonStatus, RecheckStatus, Role
from src.principal import current_user, require
from src.schemas.calibration import (
    AcceptanceInput,
    ComparisonInput,
    ComparisonItem,
    InstrumentInput,
    InstrumentItem,
    ReadbackItem,
    ReceiptItem,
    RecheckDispatch,
    RecheckItem,
    RecheckResolve,
    VoidInput,
)
from src.services import acceptance, calibration


router = APIRouter(prefix="/calibration", tags=["Wet-friction calibration and sign-off"])


@router.post("/instruments", response_model=InstrumentItem, status_code=201)
def register_instrument(data: InstrumentInput, user=Depends(require(Role.REVIEWER))):
    return calibration.register_instrument(data, user["id"])


@router.get("/instruments", response_model=list[InstrumentItem])
def list_instruments(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return calibration.list_instruments(limit, offset)


@router.post("/comparisons", response_model=ComparisonItem, status_code=201)
def add_comparison(data: ComparisonInput, user=Depends(require(Role.REVIEWER))):
    return calibration.add_comparison(data, user["id"])


@router.get("/comparisons", response_model=list[ComparisonItem])
def list_comparisons(
    status: ComparisonStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return calibration.list_comparisons(status, limit, offset)


@router.post("/comparisons/{comparison_id}/void")
def void_comparison(comparison_id: int, data: VoidInput, user=Depends(require(Role.REVIEWER))):
    return calibration.void_comparison(comparison_id, data, user["id"])


@router.post("/runs/{run_id}/sign-off", response_model=ReceiptItem, status_code=201)
def sign_off(run_id: UUID, data: AcceptanceInput, user=Depends(require(Role.REVIEWER))):
    return acceptance.accept(run_id, data, user["id"])


@router.get("/runs/{run_id}/receipts", response_model=list[ReceiptItem])
def list_receipts(
    run_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return acceptance.list_receipts(run_id, limit, offset)


@router.get("/runs/{run_id}/receipts/{coupon_id}", response_model=ReadbackItem)
def readback(run_id: UUID, coupon_id: str, _user=Depends(current_user)):
    return acceptance.readback(run_id, coupon_id)


@router.get("/receipts/{receipt_id}", response_model=ReadbackItem)
def readback_by_id(receipt_id: UUID, _user=Depends(current_user)):
    return acceptance.readback_by_id(receipt_id)


@router.post("/receipts/{receipt_id}/rechecks", response_model=RecheckItem, status_code=201)
def dispatch_recheck(receipt_id: UUID, data: RecheckDispatch, user=Depends(require(Role.REVIEWER))):
    return acceptance.dispatch_recheck(receipt_id, data, user["id"])


@router.get("/rechecks", response_model=list[RecheckItem])
def list_rechecks(
    status: RecheckStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return acceptance.list_rechecks(status, limit, offset)


@router.post("/rechecks/{recheck_id}/resolve", response_model=RecheckItem)
def resolve_recheck(recheck_id: UUID, data: RecheckResolve, user=Depends(require(Role.REVIEWER))):
    return acceptance.resolve_recheck(recheck_id, data, user["id"])
