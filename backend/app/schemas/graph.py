"""Response models for the career-graph endpoints."""
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CompetencyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    kind: str | None = None
    reuse_level: str | None = None
    held_by_candidate: bool = False


class RelatedRoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    shared_competencies: int


class RoleDetailResponse(BaseModel):
    """What a role actually involves, and how the caller connects to it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str | None = None
    definition: str | None = None
    isco_group: str | None = None
    source: str
    essential: list[CompetencyOut] = []
    preferred: list[CompetencyOut] = []
    related_roles: list[RelatedRoleOut] = []
    matched_competency_ids: list[UUID] = []

    # Split deliberately. `coverage` counts every essential competency and
    # is a floor, because most ESCO essentials are activities that no
    # resume evidences. `coverage_knowledge` counts only the knowledge
    # areas a resume can actually show, and is the figure to display.
    coverage: float = 0.0
    coverage_knowledge: float = 0.0
    knowledge_held: int = 0
    knowledge_total: int = 0
    activity_total: int = 0


class CandidateGraphResponse(BaseModel):
    """The caller's own position in the graph."""

    node_id: UUID
    primary_domain: str | None = None
    experience_level: str | None = None
    competencies: list[CompetencyOut] = []
    # Extracted skills with no bridge to the taxonomy. Surfaced rather than
    # hidden: a profile whose skills are all unmapped is indistinguishable
    # from an empty one unless this is reported.
    unmapped_skills: list[str] = []
    #: The profile has changed since this node was built, so the
    #: competencies below answer from an older resume.
    stale: bool = False


class PathEdgeOut(BaseModel):
    """One hop, with the metadata that justifies trusting it."""

    src_kind: str
    src_id: UUID
    src_label: str | None = None
    dst_kind: str
    dst_id: UUID
    dst_label: str | None = None
    rel_type: str
    provenance: str
    confidence: float
    verification_status: str


class PathOut(BaseModel):
    length: int
    edges: list[PathEdgeOut] = []


class PathResponse(BaseModel):
    paths: list[PathOut] = []


class RoleSummaryResponse(BaseModel):
    """Enough to list and pick a role, without assembling its full detail."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    isco_group: str | None = None
    description: str | None = None
