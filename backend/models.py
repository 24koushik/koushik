from time import time
from typing import Literal
from pydantic import BaseModel, Field


class Position(BaseModel):
    zone: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Command(BaseModel):
    command_id: str
    action: Literal["deploy"] = "deploy"
    card: str
    position: Position
    confidence: float = Field(default=1.0, ge=0, le=1)
    original_text: str
    timestamp: float = Field(default_factory=time)


class HandCard(BaseModel):
    slot: int
    card: str | None
    cost: int | None
    confidence: float = Field(ge=0, le=1)


class EnemyThreat(BaseModel):
    zone: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    lane: Literal["left", "right", "center"]
    severity: Literal["high", "medium", "low"] = "medium"


class GameState(BaseModel):
    timestamp: float
    match_active: bool
    connected: bool
    simulated: bool = False
    elixir: float = Field(ge=0, le=10)
    elixir_confidence: float = Field(ge=0, le=1)
    hand: list[HandCard] = Field(min_length=4, max_length=4)
    screen_width: int
    screen_height: int
    enemy_left_destroyed: bool = False
    enemy_right_destroyed: bool = False
    enemy_threats: list[EnemyThreat] = Field(default_factory=list)


class ExecutionResult(BaseModel):
    command_id: str
    status: Literal[
        "simulated",
        "success",
        "rejected",
        "cancelled",
        "input_sent",
        "unconfirmed",
        "failed",
    ]
    card: str
    slot: int | None = None
    execution_latency_ms: float | None = None
    total_latency_ms: float
    message: str


class CalibrationConfig(BaseModel):
    arena: list[float] = Field(min_length=4, max_length=4)
    slots: list[list[float]] = Field(min_length=4, max_length=4)
    elixir: list[float] = Field(min_length=4, max_length=4)
    card_threshold: float = Field(default=0.88, ge=0, le=1)
    elixir_hsv: list[list[int]] = Field(
        default=[[125, 90, 90], [179, 255, 255]], min_length=2, max_length=2
    )
