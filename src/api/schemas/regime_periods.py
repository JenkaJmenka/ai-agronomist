"""Request and response schemas for /api/greenhouses/{id}/regime-periods (ADR-107 D10)."""

from __future__ import annotations

import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RegimePeriodBody(BaseModel):
    """Create or replace one regime period.

    ``end_date`` None is an open period. Any date is accepted, past or future;
    an end before the start is refused (422).
    """

    tenant_id: str = Field(..., min_length=1)
    kind: Literal["empty", "no_crop"]
    start_date: datetime.date
    end_date: Optional[datetime.date] = None

    @model_validator(mode="after")
    def _end_not_before_start(self) -> "RegimePeriodBody":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class RegimePeriodItem(BaseModel):
    """One stored regime period; ``end_date`` None is an open period."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: Literal["empty", "no_crop"]
    start_date: datetime.date
    end_date: Optional[datetime.date] = None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class RegimePeriodsResponse(BaseModel):
    """The regime periods of one greenhouse, newest start first."""

    tenant_id: str
    greenhouse_id: str
    periods: list[RegimePeriodItem]
