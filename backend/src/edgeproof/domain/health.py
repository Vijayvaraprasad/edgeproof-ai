"""Health response types owned by the domain boundary."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class LivenessResponse(BaseModel):
    """Process liveness result."""

    model_config = ConfigDict(frozen=True)

    status: Literal["alive"] = "alive"


class ReadinessResponse(BaseModel):
    """Core dependency readiness result."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ready"] = "ready"
    dependencies: dict[str, Literal["ready"]]
