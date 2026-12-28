"""
Career-graph endpoints: role detail, the caller's own graph position, and
paths between two nodes.

Thin, like the pipeline routes: validate auth, call one service function,
return a typed response. The graph reasoning lives in
app/services/graph/.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.database import get_db
from app.db.models import CandidateNode, Competency, Occupation, User
from app.schemas.graph import (
    CandidateGraphResponse,
    CompetencyOut,
    PathEdgeOut,
    PathOut,
    GraphExpandResponse,
    GraphNodeOut,
    PathResponse,
    RoleDetailResponse,
    RoleSummaryResponse,
)
from app.services.graph import explore
from app.services.graph.candidate import (
    build_candidate_node,
    candidate_competencies,
    profile_is_newer_than_node,
    unmapped_skill_names,
)
from app.services.graph.repository import NetworkXGraphRepository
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

    repo = NetworkXGraphRepository.from_db(db)
    paths = repo.shortest_paths(
        (src_kind, src_id), (dst_kind, dst_id), max_length=max_length, limit=limit
    )

    labels = _labels(db)
    return PathResponse(
        paths=[
            PathOut(
                length=p.length,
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


def _labels(db: Session) -> dict[tuple[str, UUID], str]:
    """Human-readable labels for path endpoints.

    A path of bare UUIDs is useless to a reader, and the whole purpose of
    returning a path is that a person can check it.
    """
    out: dict[tuple[str, UUID], str] = {}
    for occ_id, title in db.query(Occupation.id, Occupation.preferred_label):
        out[("occupation", occ_id)] = title
    for comp_id, label in db.query(Competency.id, Competency.preferred_label):
        out[("competency", comp_id)] = label
    return out
