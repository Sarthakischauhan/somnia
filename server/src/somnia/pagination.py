"""Shared pagination query parameter types."""

from typing import Annotated

from fastapi import Query

from somnia.database import MAX_OFFSET

Offset = Annotated[int, Query(ge=0, le=MAX_OFFSET)]
