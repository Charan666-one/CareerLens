"""
Career-graph endpoints: role detail, the caller's own graph position, and
paths between two nodes.

Thin, like the pipeline routes: validate auth, call one service function,
return a typed response. The graph reasoning lives in
app/services/graph/.
"""
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.database import get_db
from app.db.models import (
    AnalysisState,
    CandidateNode,
    Competency,
    Occupation,
    Opportunity,
    RecommendationFeature,
    User,
)
from app.schemas.graph import (
    CandidateGraphResponse,
    CompetencyOut,
    PathEdgeOut,
    PathNodeOut,
    PathOut,
    DiscoveryResponse,
    ExplanationResponse,
    GraphExpandResponse,
    GraphNodeOut,
    EffortOut,
    ModerationDecision,
    OpportunityOut,
    OpportunitySubmission,
    OpportunitySearchResponse,
    PathwayResponse,
    PathwayStepOut,
    RouteOut,
    SimulateRequest,
    SubmissionOut,
    PathResponse,
    RoleDetailResponse,
    RoleSummaryResponse,
    SuggestionOut,
)
from app.services.graph import discovery, explain, explore, pathways
from app.services.opportunities import ingest as ingest_service
from app.services.opportunities import matching as opportunity_matching
from app.services.graph.candidate import (
    build_candidate_node,
    candidate_competencies,
    profile_is_newer_than_node,
    unmapped_skill_names,
)
from app.services.graph import pathfinding
from app.services.graph.role_intelligence import build_role_intelligence

router = APIRouter()

NODE_KINDS = ("occupation", "competency", "skill", "candidate")


@router.get("/roles", response_model=list[RoleSummaryResponse])
def search_roles(
    q: str | None = Query(None, min_length=2, max_length=80,
                          description="Match against title and alternative titles"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Find roles by title.

    Needed because a role panel is unreachable without a way to name a role,
    and the graph holds 3,039 of them. Alternative labels are searched too:
    ESCO's preferred title is often not the one a person would type.
    """
    query = db.query(Occupation)
    if q:
        pattern = f"%{q}%"
        query = query.filter(
            Occupation.preferred_label.ilike(pattern)
            | explore.alt_label_matches(Occupation.alt_labels, pattern)
        )
    rows = query.order_by(
        explore.label_rank(Occupation.preferred_label, q or "", f"%{q or ''}%"),
        func.length(Occupation.preferred_label),
    ).limit(limit).all()
    return [
        RoleSummaryResponse(
            id=o.id, title=o.preferred_label, isco_group=o.isco_group,
            description=o.description,
        )
        for o in rows
    ]


@router.get("/roles/{occupation_id}", response_model=RoleDetailResponse)
def read_role(
    occupation_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """What this role involves, and which of the caller's competencies reach it."""
    intel = build_role_intelligence(db, occupation_id, user_id=user.id)
    if intel is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such role."},
        )
    return RoleDetailResponse(
        **{k: v for k, v in vars(intel).items()},
        coverage=intel.coverage,
        coverage_knowledge=intel.coverage_knowledge,
        knowledge_held=intel.knowledge_held,
        knowledge_total=intel.knowledge_total,
        activity_total=intel.activity_total,
    )


@router.post("/graph/candidate", response_model=CandidateGraphResponse)
def refresh_candidate_node(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Rebuild the caller's graph position from their current profile.

    A POST because it writes: it rewrites the candidate's node and its
    HAS_COMPETENCY edges from whatever the profile stage currently holds.
    """
    mapping = build_candidate_node(db, user.id)
    return _candidate_response(db, user, mapping.unmapped_skills)


@router.get("/graph/candidate", response_model=CandidateGraphResponse)
def read_candidate_node(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user.id).first()
    if node is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "state_conflict",
                "missing_prerequisite": "candidate_node",
                "message": (
                    "No graph position yet. Run the profile stage, then "
                    "POST /api/graph/candidate."
                ),
            },
        )
    return _candidate_response(db, user, unmapped_skill_names(db, user.id))


def _candidate_response(
    db: Session, user: User, unmapped: list[str]
) -> CandidateGraphResponse:
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user.id).first()
    return CandidateGraphResponse(
        node_id=node.id,
        primary_domain=node.primary_domain,
        experience_level=node.experience_level,
        competencies=[
            CompetencyOut(
                id=c.id,
                label=c.preferred_label,
                kind=c.concept_kind,
                reuse_level=c.reuse_level,
                held_by_candidate=True,
            )
            for c in candidate_competencies(db, user.id)
        ],
        unmapped_skills=unmapped,
        stale=profile_is_newer_than_node(db, user.id),
    )


@router.post("/opportunities/search", response_model=OpportunitySearchResponse)
def search_opportunities(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Real postings that want what the caller has.

    Matched in the taxonomy's vocabulary rather than on raw text: a
    posting's skills were resolved at ingestion with the same normalizer
    the resume stage uses, so this compares like with like.
    """
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user.id).first()
    if node is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "state_conflict",
                "missing_prerequisite": "candidate_node",
                "message": (
                    "No graph position yet. Run the profile stage, then "
                    "POST /api/graph/candidate."
                ),
            },
        )
    held = discovery.candidate_competencies(db, node.id)
    state = db.query(AnalysisState).filter(AnalysisState.user_id == user.id).first()
    matches = opportunity_matching.for_candidate(
        db, held, resume_text=(state.resume_text if state else None), limit=limit
    )
    return OpportunitySearchResponse(
        results=[_opportunity_out(m) for m in matches],
        total_stored=db.query(Opportunity).count(),
        stale=profile_is_newer_than_node(db, user.id),
    )


@router.get("/roles/{occupation_id}/opportunities",
            response_model=OpportunitySearchResponse)
def role_opportunities(
    occupation_id: UUID,
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Real postings that want what this role requires."""
    if db.get(Occupation, occupation_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such role."},
        )
    matches = opportunity_matching.for_role(db, occupation_id, limit=limit)
    return OpportunitySearchResponse(
        results=[_opportunity_out(m) for m in matches],
        total_stored=db.query(Opportunity).count(),
    )


def _opportunity_out(m) -> OpportunityOut:
    o = m.opportunity
    return OpportunityOut(
        id=o.id, title=o.title, organisation=o.organisation, location=o.location,
        job_type=o.job_type, seniority=o.seniority, salary_text=o.salary_text,
        excerpt=o.excerpt, source_url=o.source_url, source=o.source,
        attribution=m.attribution, posted_at=o.posted_at, expires_at=o.expires_at,
        verified_at=o.verified_at, matched=m.matched, gaps=m.gaps,
        graph_score=m.graph_score, text_score=m.text_score, score=m.score,
    )


def _pathway_response(result) -> PathwayResponse:
    return PathwayResponse(
        target_id=result.target_id,
        target_title=result.target_title,
        direct_missing=result.direct_missing,
        simulated=result.simulated,
        simulated_competencies=result.simulated_competencies,
        routes=[
            RouteOut(
                kind=r.kind, total_missing=r.total_missing,
                steps=[
                    PathwayStepOut(
                        occupation_id=s.occupation_id, title=s.title,
                        isco_group=s.isco_group, gained=s.gained,
                        remaining_after=s.remaining_after,
                        effort=EffortOut(
                            missing=s.effort.missing, estimated=s.effort.estimated,
                            weeks=s.effort.weeks, describe=s.effort.describe(),
                        ),
                    )
                    for s in r.steps
                ],
            )
            for r in result.routes
        ],
    )


def _held_for(db: Session, user: User) -> tuple[set, object]:
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user.id).first()
    if node is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "state_conflict",
                "missing_prerequisite": "candidate_node",
                "message": (
                    "No graph position yet. Run the profile stage, then "
                    "POST /api/graph/candidate."
                ),
            },
        )
    return discovery.candidate_competencies(db, node.id), node


@router.get("/pathways", response_model=PathwayResponse)
def read_pathways(
    target_id: UUID = Query(..., description="The occupation to reach"),
    limit: int = Query(3, ge=1, le=6),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Routes from where the caller is to a role they want."""
    held, _ = _held_for(db, user)
    result = pathways.build_pathways(db, held, target_id, limit=limit)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such role."},
        )
    return _pathway_response(result)


@router.post("/pathways/simulate", response_model=PathwayResponse)
def simulate_pathways(
    body: SimulateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Recompute routes as if the caller had acquired some competencies.

    Nothing is written. The hypothetical competencies come back named in
    `simulated_competencies` with `simulated` set, so every surface can
    mark them — a simulation that cannot be told from fact is worse than
    no simulation.
    """
    held, _ = _held_for(db, user)
    extra = set(body.add_competency_ids)
    known = {
        c for (c,) in db.query(Competency.id).filter(Competency.id.in_(list(extra)))
    } if extra else set()
    unknown = extra - known
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "unknown_competency",
                "invalid": [str(u) for u in sorted(unknown, key=str)],
            },
        )
    result = pathways.build_pathways(
        db, held | known, body.target_id, limit=body.limit,
        # Only the ones they do not already hold are a simulation.
        simulated=known - held,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such role."},
        )
    return _pathway_response(result)


@router.post("/opportunities/submit", response_model=SubmissionOut, status_code=201)
def submit_opportunity(
    body: OpportunitySubmission,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Offer a posting for review. It is not searchable until approved.

    Stored as `pending` and excluded from every search until a moderator
    acts: an unreviewed submission is indistinguishable from an invented
    one, and showing it would break the only promise this feature makes.
    """
    url = (body.source_url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "invalid_source_url",
                "message": "A submission needs a link someone can follow.",
            },
        )

    existing = (
        db.query(Opportunity).filter(Opportunity.source_url == url).first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "already_known", "message": "That posting is already here."},
        )

    row = Opportunity(
        id=uuid4(), source="user", external_id=f"user:{uuid4()}", source_url=url,
        title=body.title.strip(), organisation=body.organisation,
        location=body.location, description=body.description,
        moderation_status="pending", submitted_by_user_id=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/opportunities/submissions", response_model=list[SubmissionOut])
def list_submissions(
    status_filter: str = Query("pending", pattern="^(pending|approved|rejected)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """The moderation queue, for moderators; your own submissions otherwise."""
    query = db.query(Opportunity).filter(
        Opportunity.moderation_status == status_filter,
        Opportunity.source == "user",
    )
    if not user.is_admin:
        query = query.filter(Opportunity.submitted_by_user_id == user.id)
    return query.order_by(Opportunity.first_seen_at.desc()).limit(100).all()


@router.post("/opportunities/submissions/{submission_id}/moderate",
             response_model=SubmissionOut)
def moderate_submission(
    submission_id: UUID,
    body: ModerationDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Approve or reject a submission. Moderators only.

    `is_admin` is granted in the database and by no endpoint: a
    self-service route to approving content is a self-service route to
    publishing it.
    """
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "Moderation requires an admin."},
        )
    row = (
        db.query(Opportunity)
        .filter(Opportunity.id == submission_id, Opportunity.source == "user")
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such submission."},
        )

    row.moderation_status = "approved" if body.approve else "rejected"
    row.moderation_note = body.note
    if body.approve:
        # Approval is what makes it real, so that is when it was last
        # confirmed — the card shows this date.
        row.verified_at = datetime.now(timezone.utc)
        resolved = ingest_service.store_submission_skills(db, row)
        row = resolved or row
    db.commit()
    db.refresh(row)
    return row


@router.get("/graph/search", response_model=list[GraphNodeOut])
def search_graph(
    q: str = Query(..., min_length=2, max_length=80),
    kinds: str = Query("occupation,competency,skill",
                       description="Comma-separated node kinds to search"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Find nodes to open on the map."""
    wanted = tuple(k.strip() for k in kinds.split(",") if k.strip())
    bad = [k for k in wanted if k not in explore.NODE_KINDS]
    if bad:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "invalid_node_kind", "invalid": bad,
                    "allowed": list(explore.NODE_KINDS)},
        )
    return explore.search_nodes(db, q, wanted or explore.NODE_KINDS, limit)


@router.get("/graph/expand", response_model=GraphExpandResponse)
def expand_node(
    kind: str = Query(..., description="occupation | competency | skill | candidate"),
    id: UUID = Query(..., description="The node's id"),
    limit: int = Query(12, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """One node's neighbourhood, most distinctive neighbours first.

    Never returns the whole graph, and never hides that it truncated:
    `total` is the real neighbour count so the view can say how much it
    is not showing.
    """
    if kind not in explore.NODE_KINDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "invalid_node_kind", "invalid": [kind],
                    "allowed": list(explore.NODE_KINDS)},
        )
    result = explore.expand(db, kind, id, limit, as_user=user.id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": f"No {kind} with id {id}."},
        )
    return GraphExpandResponse(
        node=result.node, neighbours=result.neighbours,
        total=result.total, truncated=result.truncated,
        second_hop=result.second_hop, second_hop_total=result.second_hop_total,
    )


@router.post("/discovery", response_model=DiscoveryResponse)
def run_discovery(
    per_band: int = Query(5, ge=1, le=10),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Rank and band the roles the caller's competencies reach.

    The score components are persisted per suggestion, so `explain` later
    reports the numbers this ranking actually used rather than a fresh
    calculation that could disagree with what the user saw.
    """
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user.id).first()
    if node is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "state_conflict",
                "missing_prerequisite": "candidate_node",
                "message": (
                    "No graph position yet. Run the profile stage, then "
                    "POST /api/graph/candidate."
                ),
            },
        )

    result = discovery.discover(db, node.id, per_band=per_band)
    # Suggestions ranked from a position built before the current resume
    # are still returned — refusing would be worse — but the caller is
    # told, so the view can say so rather than presenting them as current.
    stale = profile_is_newer_than_node(db, user.id)
    run_id = uuid4()

    rows: list[RecommendationFeature] = []
    out: dict[str, list[SuggestionOut]] = {
        discovery.BAND_CLOSE: [],
        discovery.BAND_ADJACENT: [],
        discovery.BAND_FAR: [],
    }
    for band, items in (
        (discovery.BAND_CLOSE, result.closely_related),
        (discovery.BAND_ADJACENT, result.adjacent),
        (discovery.BAND_FAR, result.unexpected),
    ):
        for rank, s in enumerate(items, start=1):
            # The id is generated here rather than left to the column
            # default, which only fires at flush: the response needs it
            # now so the client can request an explanation for this exact
            # suggestion.
            row = RecommendationFeature(
                id=uuid4(),
                user_id=user.id, run_id=run_id, occupation_id=s.occupation_id,
                band=band, rank=rank, alignment=s.alignment, novelty=s.novelty,
                feasibility=s.feasibility, anchor_degree=s.anchor_degree,
                anchor_label=s.anchor_label, shared_count=len(s.shared_ids),
                knowledge_held=s.knowledge_held, knowledge_total=s.knowledge_total,
                shared_competency_ids=s.shared_ids,
                corroborating_transitions=s.corroborating_transitions,
            )
            db.add(row)
            rows.append(row)
            out[band].append(
                SuggestionOut(
                    id=row.id, occupation_id=s.occupation_id, title=s.title,
                    isco_group=s.isco_group, band=band, rank=rank,
                    alignment=s.alignment, novelty=s.novelty,
                    feasibility=s.feasibility, anchor_label=s.anchor_label,
                    anchor_degree=s.anchor_degree, shared_count=len(s.shared_ids),
                    shared_labels=s.shared_labels,
                    corroborating_transitions=s.corroborating_transitions,
                    knowledge_held=s.knowledge_held,
                    knowledge_total=s.knowledge_total,
                )
            )
    db.commit()

    return DiscoveryResponse(
        run_id=run_id,
        stale=stale,
        closely_related=out[discovery.BAND_CLOSE],
        adjacent=out[discovery.BAND_ADJACENT],
        unexpected=out[discovery.BAND_FAR],
        considered=result.considered,
        dropped_unanchored=result.dropped_unanchored,
    )


@router.get("/discovery/{suggestion_id}/explain", response_model=ExplanationResponse)
def explain_suggestion(
    suggestion_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Why one suggestion appeared, from the stored features and edges."""
    result = explain.build_explanation(db, suggestion_id, user.id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such suggestion."},
        )
    return ExplanationResponse(**result.__dict__)


@router.get("/graph/path", response_model=PathResponse)
def read_paths(
    src_kind: str = Query(..., description=f"one of {NODE_KINDS}"),
    src_id: UUID = Query(...),
    dst_kind: str = Query(..., description=f"one of {NODE_KINDS}"),
    dst_id: UUID = Query(...),
    max_length: int = Query(4, ge=1, le=6),
    limit: int = Query(3, ge=1, le=10),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Routes between two nodes, each hop carrying its provenance.

    This is what makes an answer checkable rather than assertable: the
    caller gets the relationships the claim rests on, not just a score.
    """
    for kind in (src_kind, dst_kind):
        if kind not in NODE_KINDS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "error": "invalid_node_kind",
                    "message": f"{kind!r} is not one of {list(NODE_KINDS)}.",
                },
            )

    # Bounded, SQL-backed search. The previous implementation built the
    # whole graph per request — 4.1s and 430MB peak against the full
    # taxonomy, on a 512MB instance, so two concurrent callers were an
    # out-of-memory kill.
    search = pathfinding.find_paths(
        db, (src_kind, src_id), (dst_kind, dst_id),
        max_length=max_length, limit=limit,
    )
    paths = search.paths

    labels = pathfinding.labels_for(
        db, {ref for p in paths for ref in p.nodes}
    )
    return PathResponse(
        exhaustive=search.exhaustive,
        paths=[
            PathOut(
                length=p.length,
                nodes=[
                    PathNodeOut(kind=k, id=i, label=labels.get((k, i)))
                    for k, i in p.nodes
                ],
                edges=[
                    PathEdgeOut(
                        src_kind=e.src[0],
                        src_id=e.src[1],
                        src_label=labels.get(e.src),
                        dst_kind=e.dst[0],
                        dst_id=e.dst[1],
                        dst_label=labels.get(e.dst),
                        rel_type=e.rel_type,
                        provenance=e.provenance,
                        confidence=e.confidence,
                        verification_status=e.verification_status,
                    )
                    for e in p.edges
                ],
            )
            for p in paths
        ]
    )
