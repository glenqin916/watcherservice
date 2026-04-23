"""
Pydantic schemas for WatcherService REST API.
"""

from __future__ import annotations
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, EmailStr, Field


# ---------- Enums ----------

class Operator(str, Enum):
    lt = "lt"
    gt = "gt"
    lte = "lte"
    gte = "gte"
    eq = "eq"


class DataSourceType(str, Enum):
    crypto = "crypto"
    weather = "weather"


# ---------- Watcher Schemas ----------

class WatcherCreate(BaseModel):
    """POST /watchers body."""
    data_source: str = Field(
        ...,
        description=(
            "Data source identifier. "
            "Crypto: 'crypto:<COIN_ID>' e.g. 'crypto:bitcoin'. "
            "Weather: 'weather:<LAT>,<LON>:<METRIC>' e.g. 'weather:40.01,-105.27:wind_speed_10m'"
        ),
        examples=["crypto:bitcoin", "weather:40.01,-105.27:wind_speed_10m"],
    )
    operator: Operator
    threshold: float
    notification_email: str = Field(..., description="Email address for alerts")

    model_config = {"json_schema_extra": {
        "examples": [{
            "data_source": "crypto:bitcoin",
            "operator": "lt",
            "threshold": 90000,
            "notification_email": "user@example.com",
        }]
    }}


class WatcherUpdate(BaseModel):
    """PATCH /watchers/{id} body."""
    operator: Optional[Operator] = None
    threshold: Optional[float] = None
    notification_email: Optional[str] = None
    is_active: Optional[bool] = None


class WatcherResponse(BaseModel):
    id: str
    data_source: str
    operator: str
    threshold: float
    notification_email: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ---------- Alert Schemas ----------

class AlertResponse(BaseModel):
    id: str
    watcher_id: str
    triggered_value: float
    message: Optional[str] = None
    notified: bool
    created_at: datetime

    model_config = {"from_attributes": True}


# ---------- Health ----------

class HealthResponse(BaseModel):
    status: str
    postgres: str
    redis: str
    rabbitmq: str
