"""Response models for the career-graph endpoints."""
from datetime import datetime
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


class SuggestionOut(BaseModel):
    """One discovered role, with the scores that ranked it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    occupation_id: UUID
    title: str
    isco_group: str | None = None
    band: str
    rank: int
    #: Specificity-weighted sum over the shared competencies.
    alignment: float
    #: 1 - overlap with the candidate's closest matches.
    novelty: float
    #: Share of the role's knowledge areas already held. A floor, not a
    #: readiness score — most ESCO essentials are activities a resume
    #: cannot evidence.
    feasibility: float
    #: The rarest shared competency and how many roles want it. This is
    #: what makes a far-band suggestion meaningful rather than noise.
    anchor_label: str | None = None
    anchor_degree: int
    shared_count: int
    shared_labels: list[str] = []
    corroborating_transitions: int = 0
    knowledge_held: int = 0
    knowledge_total: int = 0


class DiscoveryResponse(BaseModel):
    run_id: UUID
    #: The profile has changed since the candidate node was built, so
    #: these suggestions were ranked from an older resume. Third surface
    #: to need this — the roles page and the map came before it — and the
    #: worst place to omit it, since this one ranks a whole career.
    stale: bool = False
    closely_related: list[SuggestionOut] = []
    adjacent: list[SuggestionOut] = []
    unexpected: list[SuggestionOut] = []
    #: How many roles were scored, and how many cross-field ones were
    #: rejected for resting only on competencies most roles share.
    #: Reported so an empty band reads as "nothing qualified" rather
    #: than as a failure.
    considered: int = 0
    dropped_unanchored: int = 0


class ExplanationResponse(BaseModel):
    suggestion_id: UUID
    occupation_id: UUID
    title: str
    band: str
    band_label: str
    headline: str
    reasons: list[str] = []
    caveats: list[str] = []
    shared: list[dict] = []
    features: dict = {}


class OpportunityOut(BaseModel):
    """A real posting, with everything needed to check it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    organisation: str | None = None
    location: str | None = None
    job_type: str | None = None
    seniority: str | None = None
    salary_text: str | None = None
    excerpt: str | None = None
    #: Where the posting lives. Both feeds require that any apply action
    #: leads here, so it is never optional.
    source_url: str
    source: str
    #: Credit line the feed's terms require wherever the posting appears.
    attribution: str
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    #: When this posting was last seen in its feed. "Real" without "as of
    #: when" is a weaker claim than it looks.
    verified_at: datetime | None = None

    #: Competencies the posting wants that the reference has, and the
    #: ones it wants that are missing.
    matched: list[str] = []
    gaps: list[str] = []
    #: Reported separately so the two arms stay legible, and so the
    #: research evaluation can compare them.
    graph_score: float = 0.0
    text_score: float = 0.0
    score: float = 0.0


class OpportunitySearchResponse(BaseModel):
    results: list[OpportunityOut] = []
    #: How many postings are stored, and when the newest was confirmed.
    #: Shown so an empty result reads as "nothing matched" rather than
    #: "the feature is broken".
    total_stored: int = 0
    stale: bool = False


class EffortOut(BaseModel):
    """What a step costs, with the known part separated from the rest."""

    missing: int = 0
    #: Of those, how many map back to a skill carrying a learn time.
    #: ESCO publishes no effort data, so the remainder is reported as
    #: unestimated rather than guessed at.
    estimated: int = 0
    weeks: float = 0.0
    describe: str = ""


class PathwayStepOut(BaseModel):
    occupation_id: UUID
    title: str
    isco_group: str | None = None
    effort: EffortOut
    gained: list[str] = []
    #: Target gaps still open once this step is reached.
    remaining_after: int = 0


class RouteOut(BaseModel):
    kind: str
    total_missing: int = 0
    steps: list[PathwayStepOut] = []


class PathwayResponse(BaseModel):
    target_id: UUID
    target_title: str
    direct_missing: list[str] = []
    routes: list[RouteOut] = []
    #: True when the routes were computed with competencies the user does
    #: not actually hold. Every surface that renders this must mark it:
    #: a simulation indistinguishable from fact is worse than none.
    simulated: bool = False
    simulated_competencies: list[str] = []


class SimulateRequest(BaseModel):
    target_id: UUID
    #: Competencies to pretend the candidate has acquired.
    add_competency_ids: list[UUID] = []
    limit: int = 3


class OpportunitySubmission(BaseModel):
    """A posting a user wants added. Nothing here is trusted."""

    title: str
    #: Where the posting actually lives. Required for the same reason it
    #: is required on a feed posting: an opportunity nobody can go and
    #: check is not an opportunity.
    source_url: str
    organisation: str | None = None
    location: str | None = None
    description: str | None = None


class ModerationDecision(BaseModel):
    approve: bool
    note: str | None = None


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    organisation: str | None = None
    source_url: str
    moderation_status: str
    moderation_note: str | None = None
    submitted_by_user_id: UUID | None = None
    first_seen_at: datetime | None = None


class AlumniConsent(BaseModel):
    """Creating a profile is an act of consent, so it is stated here."""

    display_name: str
    headline: str | None = None
    university: str | None = None
    graduation_year: int | None = None
    #: Must be true. Not a formality: there is no other path that
    #: creates a profile, so a profile cannot exist without it.
    consent_to_share: bool


class AlumniProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    headline: str | None = None
    university: str | None = None
    graduation_year: int | None = None
    verification_status: str
    moderation_status: str
    consent_given_at: datetime | None = None
    consent_withdrawn_at: datetime | None = None


class TransitionIn(BaseModel):
    from_occupation_id: UUID
    to_occupation_id: UUID
    years_between: int | None = None
    note: str | None = None


class TransitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    from_occupation_id: UUID
    to_occupation_id: UUID
    years_between: int | None = None
    note: str | None = None
    provenance: str
    verification_status: str
    moderation_status: str
    report_count: int


class JourneyOut(BaseModel):
    transition_id: UUID
    display_name: str
    headline: str | None = None
    from_title: str
    to_title: str
    years_between: int | None = None
    note: str | None = None
    verification_status: str
    provenance: str


class AlumniDiscoverOut(BaseModel):
    """What the network knows, including when that is nothing."""

    journeys: list[JourneyOut]
    #: Total usable transitions in the whole network. Served so a client
    #: can say "no journeys contributed yet" rather than rendering an
    #: empty list that looks like a failed request.
    network_size: int
    message: str | None = None


class ReportIn(BaseModel):
    reason: str | None = None
