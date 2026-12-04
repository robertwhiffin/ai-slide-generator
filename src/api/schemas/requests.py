"""Request schemas for the API."""

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

# Cap on user chat input length. The 8192 cap from the 2026-06 security
# hardening materially hurt usability (pasting source material into the
# prompt), so it is disabled; set an int here to re-enable it end-to-end
# (MCP_PROMPT_LIMIT in src/api/mcp_server.py mirrors this value).
CHAT_MESSAGE_MAX_LENGTH: Optional[int] = None


class SlideContext(BaseModel):
    """Context about selected slides for editing."""

    indices: list[int] = Field(
        ...,
        description="Contiguous list of slide indices (0-based) to edit",
        min_length=1,
    )
    slide_htmls: list[str] = Field(
        ...,
        description="HTML content of selected slides in order",
        min_length=1,
    )

    @field_validator("indices")
    @classmethod
    def validate_contiguous(cls, value: list[int]) -> list[int]:
        """Ensure indices are contiguous and sorted."""
        if not value:
            raise ValueError("At least one slide index is required")

        sorted_indices = sorted(value)
        for idx in range(len(sorted_indices) - 1):
            if sorted_indices[idx + 1] - sorted_indices[idx] != 1:
                raise ValueError("Slide indices must be contiguous")

        if value != sorted_indices:
            raise ValueError("Slide indices must be provided in ascending order")

        return value

    @model_validator(mode="after")
    def validate_lengths(self) -> "SlideContext":
        """Ensure number of slide HTML blocks matches number of indices."""
        if len(self.indices) != len(self.slide_htmls):
            raise ValueError("Number of slide_htmls must match number of indices")
        return self


class StageSlideContext(BaseModel):
    """The slide that was on stage when the user pressed send (Agent mode only).

    ``slide_number`` is the 1-based number shown to the user; ``slide_id`` is the
    slide's stable identity when the browser has one (older slide data has none).
    """

    slide_number: int = Field(
        ...,
        strict=True,
        gt=0,
        description="1-based number of the slide on stage",
    )
    slide_id: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=256,
        description="Stable identity of the slide on stage, when known",
    )


PointLabel = Literal["Title", "Text", "List", "Table", "Chart", "Image", "Shape", "Box"]


class StageElement(BaseModel):
    """One part of the slide on stage that the user pointed at (Agent mode only).

    ``path`` and ``tag`` locate the element for the server; only ``label`` and
    ``text`` ever reach the model.  ``name`` (the element's first line of words)
    is for the chat chip alone: it is stored on the user's row and never seeds
    the graph.
    """

    path: str = Field(..., pattern=r"^\d{1,4}(\.\d{1,4}){0,63}$")
    tag: str = Field(..., pattern=r"^[a-z][a-z0-9-]{0,31}$")
    label: PointLabel
    text: str = Field(default="", max_length=120)
    name: str = Field(default="", max_length=60)


class ChatRequest(BaseModel):
    """Request model for chat endpoint.

    Attributes:
        session_id: Optional session ID. If not provided, a new session is created.
        message: User's natural language message
        slide_context: Optional context for slide editing
        stage_slide: Optional snapshot of the slide on stage (Agent mode only)
        stage_elements: Optional parts of the stage slide the user pointed at
        agent_config: Optional agent configuration for session creation
    """

    session_id: Optional[str] = Field(
        default=None,
        description="Session ID. If not provided, a new session is created on the fly.",
    )
    message: str = Field(
        ...,
        description="Natural language message to the AI agent",
        min_length=1,
        max_length=CHAT_MESSAGE_MAX_LENGTH,
    )
    slide_context: Optional[SlideContext] = Field(
        default=None,
        description="Optional context containing the slides to edit",
    )
    stage_slide: Optional[StageSlideContext] = Field(
        default=None,
        description=(
            "The slide on stage when the message was sent. Forwarded to the "
            "graph engine only; Legacy turns ignore it."
        ),
    )
    stage_elements: Optional[list[StageElement]] = Field(
        default=None,
        max_length=20,
        description=(
            "The parts of the stage slide the user pointed at. Agent mode only; "
            "ignored without a stage_slide that carries a slide_id."
        ),
    )
    image_ids: Optional[list[str]] = Field(
        default=None,
        description="Opaque tokens of images attached to this message (SDR-4437 F-TM-7)",
    )
    agent_config: Optional[dict] = Field(
        default=None,
        description="Agent configuration for session creation (tools, style, prompts)",
    )
    deck_mode: Optional[Literal["agent", "legacy"]] = Field(
        default=None,
        description=(
            "Deck Mode to lock the deck to with its first message. Ignored once the "
            "deck is locked, unless it differs from the stored mode (then 409)."
        ),
    )

    @field_validator("session_id", mode="before")
    @classmethod
    def empty_session_id_to_none(cls, value):
        """Treat empty string session_id as None (missing)."""
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("message")
    @classmethod
    def validate_message_not_whitespace(cls, value: str) -> str:
        """Validate message is not just whitespace."""
        if not value.strip():
            raise ValueError("Message cannot be empty or whitespace only")
        return value

    class Config:
        """Pydantic model configuration."""

        json_schema_extra = {
            "example": {
                "session_id": "abc123xyz",
                "message": "Create slides about Q3 sales performance",
                "slide_context": {
                    "indices": [1, 2],
                    "slide_htmls": [
                        "<div class=\"slide\">...</div>",
                        "<div class=\"slide\">...</div>",
                    ],
                },
            }
        }


class CreateSessionRequest(BaseModel):
    """Request model for creating a new session.

    Note: ``created_by`` is set server-side from the authenticated user
    identity and is not accepted in the request body.
    """

    session_id: Optional[str] = Field(
        default=None,
        description="Optional client-generated session ID (UUID). If not provided, server generates one.",
        max_length=64,
    )
    title: Optional[str] = Field(
        default=None,
        description="Optional session title",
        max_length=255,
    )
    graph_capable: bool = Field(
        # True since 2026-10-12: a session created with no message resolves to
        # the graph engine (the default), and a graph turn needs a pin.
        default=True,
        description="Whether this explicit root session pins the active graph release",
    )


class DuplicateSessionRequest(BaseModel):
    """Request model for duplicating an existing slide deck session."""

    title: Optional[str] = Field(
        default=None,
        description="Optional title for the duplicated deck (default: Copy of {source title})",
        max_length=255,
    )
    version_number: Optional[int] = Field(
        default=None,
        ge=1,
        description="Optional save point version to copy instead of the live deck",
    )
