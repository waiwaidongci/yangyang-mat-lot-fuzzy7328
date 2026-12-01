from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.enums import AcceptanceStatus, ComparisonStatus, RecheckStatus


class InstrumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    is_baseline: bool = False


class InstrumentItem(BaseModel):
    id: UUID
    code: str
    is_baseline: bool
    created_at: datetime


class ComparisonInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    instrument_a: str = Field(min_length=2, max_length=40)
    instrument_b: str = Field(min_length=2, max_length=40)
    reading_a: Decimal = Field(ge=Decimal("0.02"), le=Decimal("1.6"))
    reading_b: Decimal = Field(ge=Decimal("0.02"), le=Decimal("1.6"))
    tolerance: Decimal = Field(ge=Decimal("0"), le=Decimal("0.5"))


class ComparisonItem(BaseModel):
    id: int
    seq: int
    instrument_a: UUID
    instrument_b: UUID
    reading_a: Decimal
    reading_b: Decimal
    tolerance: Decimal
    status: ComparisonStatus
    void_reason: str | None
    created_at: datetime
    voided_at: datetime | None
    code_a: str | None = None
    code_b: str | None = None


class VoidInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=8, max_length=600)


class AcceptanceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    coupon_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    instrument: str = Field(min_length=2, max_length=40)
    wet_reading: Decimal = Field(ge=Decimal("0.02"), le=Decimal("1.6"))


class ReceiptItem(BaseModel):
    id: UUID
    run_id: UUID
    coupon_id: str
    instrument_id: UUID
    wet_reading: Decimal
    original_grade: int
    status: AcceptanceStatus
    reason: str
    basis: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class RecheckDispatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=8, max_length=600)


class RecheckResolve(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    resolution_note: str = Field(min_length=8, max_length=600)


class RecheckItem(BaseModel):
    id: UUID
    receipt_id: UUID
    status: RecheckStatus
    reason: str
    created_at: datetime
    resolved_at: datetime | None
    resolution_note: str | None


class ReadbackItem(BaseModel):
    """凭签收单回读：原判、最新签收结论与复检状态汇总。"""
    receipt: ReceiptItem
    original_grade: int
    open_recheck: RecheckItem | None
    recheck_history: list[RecheckItem]
