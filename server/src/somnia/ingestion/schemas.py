"""HTTP request/response schemas for event ingestion."""

from pydantic import BaseModel, Field

from somnia.ingestion.event_models import EventIn


class EventBatch(BaseModel):
    events: list[EventIn] = Field(min_length=1, max_length=500)
