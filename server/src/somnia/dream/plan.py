"""The dream agent's output: a plan of new memories, checkpoints and curation actions.

Every entry is validated on its own, so one malformed action is rejected and logged
without discarding the rest of the plan. A memory is referenced by its id or, for a memory
the same plan creates, by its `new:<n>` ref. Evidence ids are `memory:<uuid>`,
`event:<id>` or `conflict:<uuid>` and must name something the user owns.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError

from somnia.memories.models import MemoryScope, MemoryType, ProfileSection


class NewMemory(BaseModel):
    """A durable memory taken from one session of this run (replaces summarize)."""

    ref: str = Field(pattern=r"^new:\d+$")
    session_id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    evidence: list[str] = Field(default_factory=list)


class SessionCheckpoint(BaseModel):
    """Where one session of this run left off."""

    session_id: UUID
    goal: str = Field(min_length=1)
    state: str = Field(min_length=1)
    next_steps: list[str] = Field(default_factory=list)
    files_touched: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class MergeAction(BaseModel):
    """Fold merge_ids into keep_id (somnia_merge_memories), optionally rewording the keeper."""

    kind: Literal["merge"]
    keep_id: str
    merge_ids: list[str] = Field(min_length=1)
    content: str | None = Field(default=None, min_length=1)
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)


class SupersedeAction(BaseModel):
    """new_id replaces old_id, which stays as superseded history."""

    kind: Literal["supersede"]
    old_id: str
    new_id: str
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)


class LinkAction(BaseModel):
    """Two related memories that both hold (recorded as a resolved coexist conflict)."""

    kind: Literal["link"]
    a_id: str
    b_id: str
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)


class PromoteAction(BaseModel):
    """Make a memory a project learning: a branch memory is lifted to its repo, and the
    learning's section is set after the profile rebuild (unless the user pinned one)."""

    kind: Literal["promote_to_learning"]
    memory_id: str
    section: ProfileSection
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)


class FlagAction(BaseModel):
    """A contradiction the agent cannot settle: an open conflict for a human."""

    kind: Literal["flag"]
    existing_id: str
    candidate_id: str
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)


DreamAction = Annotated[
    MergeAction | SupersedeAction | LinkAction | PromoteAction | FlagAction,
    Field(discriminator="kind"),
]
ACTION_ADAPTER: TypeAdapter[DreamAction] = TypeAdapter(DreamAction)


class RawPlan(BaseModel):
    """The agent's final JSON object before each entry is validated."""

    checkpoints: list[JsonValue] = Field(default_factory=list)
    new_memories: list[JsonValue] = Field(default_factory=list)
    actions: list[JsonValue] = Field(default_factory=list)


class Rejection(BaseModel):
    """One plan entry that was not applied, and why."""

    section: Literal["plan", "checkpoints", "new_memories", "actions"]
    index: int
    kind: str
    reason: str


class DreamPlan(BaseModel):
    """The entries that passed shape validation, plus the shape rejections."""

    checkpoints: list[SessionCheckpoint] = Field(default_factory=list)
    new_memories: list[NewMemory] = Field(default_factory=list)
    # (index in the agent's actions list, action), so later rejections name the same entry
    actions: list[tuple[int, DreamAction]] = Field(default_factory=list)
    rejected: list[Rejection] = Field(default_factory=list)


def _first_error(exc: ValidationError) -> str:
    error = exc.errors()[0]
    where = ".".join(str(part) for part in error["loc"])
    return f"invalid {where}: {error['msg']}" if where else f"invalid: {error['msg']}"


def _kind(item: JsonValue) -> str:
    kind = item.get("kind") if isinstance(item, dict) else None
    return kind if isinstance(kind, str) else "?"


def parse_plan(output_text: str) -> DreamPlan:
    """The plan in the agent's final reply (the outermost JSON object). A reply that is not
    a JSON object yields an empty plan with one plan-level rejection."""
    start, end = output_text.find("{"), output_text.rfind("}")
    try:
        raw = RawPlan.model_validate_json(output_text[start : end + 1] if start >= 0 else "")
    except ValidationError as exc:
        return DreamPlan(
            rejected=[Rejection(section="plan", index=0, kind="plan", reason=_first_error(exc))]
        )
    plan = DreamPlan()
    for index, item in enumerate(raw.checkpoints):
        try:
            plan.checkpoints.append(SessionCheckpoint.model_validate(item))
        except ValidationError as exc:
            plan.rejected.append(
                Rejection(
                    section="checkpoints", index=index, kind="checkpoint", reason=_first_error(exc)
                )
            )
    for index, item in enumerate(raw.new_memories):
        try:
            plan.new_memories.append(NewMemory.model_validate(item))
        except ValidationError as exc:
            plan.rejected.append(
                Rejection(
                    section="new_memories", index=index, kind="memory", reason=_first_error(exc)
                )
            )
    for index, item in enumerate(raw.actions):
        try:
            plan.actions.append((index, ACTION_ADAPTER.validate_python(item)))
        except ValidationError as exc:
            plan.rejected.append(
                Rejection(
                    section="actions", index=index, kind=_kind(item), reason=_first_error(exc)
                )
            )
    return plan
