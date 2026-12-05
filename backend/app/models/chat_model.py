from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from uuid import UUID


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)

    @field_validator("message")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message cannot be blank")
        return value
    session_id: str | None = None
    # maintained for backward compatibility but ignored if session_id is used for persistence
    history: list[dict[str, Any]] = []
    # When "US_IRC_BASELINE", runs parallel Gemini JSON extraction + IRC baseline screening (see compliance in response).
    jurisdiction: str | None = None
    previous_image_url: str | None = None


class ChatResponse(BaseModel):
    session_id: str
    message_id: str | None = None  # ID of the created assistant message (for feedback)
    original_prompt: str
    ollama_response: str
    validated_response: str
    image_url: str
    remaining_minutes: float  # Legacy field
    request_balance: dict[str, Any] | None = None  # New request-based balance
    compliance: dict[str, Any] | None = None  # Present when jurisdiction requests US IRC screening
    generation_mode: Literal["live", "synthetic_qa", "native_measured"] = "live"

class DxfRequest(BaseModel):
    message_id: UUID | None = None
    image_url: str
    prompt: str | None = None

class DesignFileRequest(BaseModel):
    message_id: UUID | None = None
    image_url: str
    file_type: str  # "dxf" | "dwg"
    prompt: str | None = None

class CreateSessionRequest(BaseModel):
    title: str | None = Field(default="New Chat", max_length=200)
    project_id: UUID | None = None

class UpdateSessionTitleRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

class MessageFeedbackRequest(BaseModel):
    reaction: str  # 'up' | 'down'
    reason: str | None = None