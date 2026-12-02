from __future__ import annotations

import re
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
CLOCK_VALUE_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
INPUT_DOMAIN = "binary_sensor"
OUTPUT_DOMAINS = {"switch", "light"}


def entity_domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0].lower() if "." in entity_id else ""


class AssociationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    input_entity_id: str = Field(min_length=3, max_length=255)
    output_entity_id: str = Field(min_length=3, max_length=255)
    delay_seconds: int = Field(default=30, ge=0, le=86400)
    enabled: bool = True
    schedule_enabled: bool = False
    schedule_start: str = "18:00"
    schedule_end: str = "05:00"

    @field_validator("name", "input_entity_id", "output_entity_id")
    @classmethod
    def trim_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("o campo não pode ficar vazio")
        return value

    @field_validator("input_entity_id", "output_entity_id")
    @classmethod
    def validate_entity_id(cls, value: str) -> str:
        value = value.lower()
        if not ENTITY_ID_RE.fullmatch(value):
            raise ValueError("entity_id inválido")
        return value

    @field_validator("schedule_start", "schedule_end")
    @classmethod
    def validate_schedule_time(cls, value: str) -> str:
        value = value.strip()
        if not CLOCK_VALUE_RE.fullmatch(value):
            raise ValueError("o horário deve usar o formato HH:MM")
        return value

    @model_validator(mode="after")
    def validate_domains(self) -> AssociationPayload:
        if entity_domain(self.input_entity_id) != INPUT_DOMAIN:
            raise ValueError("a entidade de entrada deve ser um binary_sensor")
        if entity_domain(self.output_entity_id) not in OUTPUT_DOMAINS:
            raise ValueError("a entidade de saída deve ser switch ou light")
        return self


class Association(AssociationPayload):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)


class PersistedRuntimeState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_input_state: str | None = None
    deadline_at: float | None = None


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 2
    associations: list[Association] = Field(default_factory=list)
    runtime: dict[str, PersistedRuntimeState] = Field(default_factory=dict)


class AssociationForm(AssociationPayload):
    pass


def as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return dict(value)
