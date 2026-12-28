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


class PathNodeOut(BaseModel):
    """One stop on the route, in the order the route visits it."""

    kind: str
    id: UUID
    label: str | None = None


class PathOut(BaseModel):
    length: int
    #: The route in visiting order, from the requested source to the
    #: requested destination. Needed because `edges` carry their *stored*
    #: direction, not the direction of travel: a hop can legitimately
    #: read `cloud engineer --REQUIRES_SKILL--> data engineering` while
    #: the walk goes the other way. Chaining edges by src/dst therefore
    #: reconstructs the wrong sequence, and a caller has no way to tell.
    #: Both are reported so the order is unambiguous and each hop still
    #: states the relationship the way the data holds it.
    nodes: list[PathNodeOut] = []
    edges: list[PathEdgeOut] = []


class PathResponse(BaseModel):
    #: False when a search bound stopped the walk widening. An empty
    #: `paths` with `exhaustive=False` means "none found within the
    #: budget", which is not the same claim as "no route exists".
    exhaustive: bool = True

    paths: list[PathOut] = []


class RoleSummaryResponse(BaseModel):
    """Enough to list and pick a role, without assembling its full detail."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    isco_group: str | None = None
    description: str | None = None


class GraphNodeOut(BaseModel):
    """A node as the Multiverse view draws it."""

    model_config = ConfigDict(from_attributes=True)

    kind: str
    id: UUID
    label: str
    detail: str | None = None
    #: Total neighbours, so the UI can mark a node expandable without
    #: having expanded it.
    degree: int | None = None


class GraphNeighbourOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    node: GraphNodeOut
    rel_type: str
    #: imported | curated | llm_inferred | alumni_reported | user_declared
    provenance: str
    #: verified | unverified — drawn differently, never silently merged
    verification_status: str
    confidence: float
    outgoing: bool
    specificity: float | None = None
    specificity_note: str | None = None


class GraphSecondHopOut(BaseModel):
    """A role reached through one of the candidate's competencies."""

    model_config = ConfigDict(from_attributes=True)

    #: The competency this role attaches through, so the view can draw
    #: the real edge rather than a line straight from the candidate.
    via_id: UUID
    node: GraphNodeOut
    rel_type: str
    provenance: str
    verification_status: str
    #: Count of the candidate's competencies this role wants. The
    #: ranking, and a count of stored edges rather than a score.
    shared: int


class GraphExpandResponse(BaseModel):
    node: GraphNodeOut
    neighbours: list[GraphNeighbourOut]
    #: How many neighbours exist in total, against how many are returned.
    #: Surfaced so the view can say "showing 12 of 97" rather than
    #: presenting a truncated neighbourhood as the whole of it.
    total: int
    truncated: bool
    #: Populated only for the candidate seed, which goes one hop further
    #: so the first view shows roles and not just the user's own skills.
    second_hop: list[GraphSecondHopOut] = []
    second_hop_total: int = 0
