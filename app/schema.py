from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

Label = Literal["access", "network", "hardware", "software"]
LABELS = ["access", "network", "hardware", "software"]


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, StringConstraints(strict=True, strip_whitespace=True,
                                           min_length=3, max_length=500)]

    @field_validator("text")
    @classmethod
    def check_controls(cls, text: str) -> str:
        if any(ord(c) < 32 and c not in "\t\n\r" for c in text):
            raise ValueError("control characters are not allowed")
        return text


class Prediction(BaseModel):
    label: Label
    confidence: float
    version: str
    request_id: str
