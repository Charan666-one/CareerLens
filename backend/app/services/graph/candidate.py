"""
Project a candidate's profile onto the career graph.

`AnalysisState.profile` stays the pipeline's own record of what was
extracted from a resume. This builds the graph-side view of the same thing:
a `candidate_nodes` row with HAS_COMPETENCY edges reaching the ESCO
competencies the candidate's skills map to.

The duplication is deliberate and is the point. A per-user JSON column
answers "what are this user's skills" and can never answer "which users
have this competency", or "which occupations want what this user already
has" — and both of those are traversals, which is what the graph is for.

Reaching the occupational graph goes through two hops:

    candidate --HAS_COMPETENCY--> competency
    skill     --MAPS_TO-->        competency

A candidate's extracted skills are local `skills` rows (tools). The bridge
in skill_bridge.py is what connects a tool to a competency an occupation
actually asks for; without it a profile full of Docker and React reaches
nothing. Skills with no bridge are counted rather than dropped, because a
candidate whose skills are all unmapped otherwise looks identical to one
with no skills at all.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import AnalysisState, CandidateNode, Competency, GraphEdge, Skill
from app.services.graph.skill_bridge import REL_MAPS_TO

REL_HAS_COMPETENCY = "HAS_COMPETENCY"
EVIDENCE_PROFILE = "careerlens:profile-stage"


@dataclass
class CandidateMapping:
    node_id: UUID | None = None
    mapped: int = 0
    unmapped_skills: list[str] = field(default_factory=list)
    competency_ids: list[UUID] = field(default_factory=list)

    def __str__(self) -> str:
        return (
            f"candidate node {self.node_id}: {self.mapped} competencies, "
            f"{len(self.unmapped_skills)} skills with no bridge"
        )


def _extracted_skill_ids(profile: dict | None) -> list[UUID]:
    """Pull skill ids out of the profile stage's JSON.

    skill_normalizer.extract_skills produces
    {skill_id, name, category, matched_on}; the profile stage stores that
    list verbatim. Ids arrive as strings through JSON.
    """
    if not profile:
        return []
    out: list[UUID] = []
    for entry in profile.get("extracted_skills") or []:
        raw = entry.get("skill_id") if isinstance(entry, dict) else None
        if raw is None:
            continue
        try:
            out.append(raw if isinstance(raw, UUID) else UUID(str(raw)))
        except (ValueError, AttributeError, TypeError):
            continue
    return out


def _resolve_against_bridge(
    db: Session, skill_ids: list[UUID]
) -> tuple[dict[UUID, UUID], list[str]]:
    """Split the profile's skills into bridged and unmapped.

    Read-only, and shared by the write path and the read path. The node
    stores only a *count* of unmapped skills, so the read path has to
    recompute the names rather than read them back. Recomputing is also
    the correct choice: the profile is the source of truth, and names
    persisted at build time would go stale the moment a resume changed.
    """
    if not skill_ids:
        return {}, []

    bridged: dict[UUID, UUID] = {}
    for edge in (
        db.query(GraphEdge)
        .filter(
            GraphEdge.rel_type == REL_MAPS_TO,
            GraphEdge.src_kind == "skill",
            GraphEdge.src_id.in_(skill_ids),
        )
        .all()
    ):
        bridged[edge.src_id] = edge.dst_id

    names = dict(db.query(Skill.id, Skill.name).filter(Skill.id.in_(skill_ids)).all())
    unmapped = sorted(
        names.get(sid, str(sid)) for sid in skill_ids if sid not in bridged
    )
    return bridged, unmapped


def unmapped_skill_names(db: Session, user_id: UUID) -> list[str]:
    """The caller's extracted skills that reach no competency.

    Recomputed from the current profile, so a read reports the same list
    a rebuild would. Returns [] when there is no profile yet.
    """
    state = db.query(AnalysisState).filter(AnalysisState.user_id == user_id).first()
    return _resolve_against_bridge(db, _extracted_skill_ids(state.profile if state else None))[1]


def profile_is_newer_than_node(db: Session, user_id: UUID) -> bool:
    """Whether the profile has moved on since the node was last built.

    Uploading a new resume rewrites the profile but leaves the candidate
    node alone, so every role highlight keeps answering from the previous
    resume. Both timestamps are already stored, so this is detectable
    rather than something a user has to think to re-run.
    """
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user_id).first()
    if node is None or node.built_at is None:
        return False
    state = db.query(AnalysisState).filter(AnalysisState.user_id == user_id).first()
    updated = state.profile_updated_at if state else None
    return bool(updated and updated > node.built_at)


def build_candidate_node(db: Session, user_id: UUID) -> CandidateMapping:
    """Create or refresh the candidate's node and its competency edges.

    Idempotent: the node is reused and its HAS_COMPETENCY edges are
    rewritten, so re-running after a new resume upload replaces the
    projection rather than accumulating a second one.
    """
    mapping = CandidateMapping()

    state = (
        db.query(AnalysisState).filter(AnalysisState.user_id == user_id).first()
    )
    profile = state.profile if state else None
    skill_ids = _extracted_skill_ids(profile)

    node = db.query(CandidateNode).filter(CandidateNode.user_id == user_id).first()
    if node is None:
        node = CandidateNode(user_id=user_id)
        db.add(node)
        db.flush()
    mapping.node_id = node.id

    bridged, mapping.unmapped_skills = _resolve_against_bridge(db, skill_ids)

    db.query(GraphEdge).filter(
        GraphEdge.rel_type == REL_HAS_COMPETENCY,
        GraphEdge.src_kind == "candidate",
        GraphEdge.src_id == node.id,
    ).delete(synchronize_session=False)

    competency_ids = sorted(set(bridged.values()), key=str)
    db.bulk_insert_mappings(
        GraphEdge,
        [
            {
                "src_kind": "candidate",
                "src_id": node.id,
                "dst_kind": "competency",
                "dst_id": comp_id,
                "rel_type": REL_HAS_COMPETENCY,
                "weight": 1.0,
                # Derived from the user's own resume, so it is their claim,
                # not a published fact and not a model's guess.
                "provenance": "user_declared",
                "evidence_ref": EVIDENCE_PROFILE,
                "confidence": 1.0,
                "verification_status": "unverified",
            }
            for comp_id in competency_ids
        ],
    )

    mapping.competency_ids = competency_ids
    mapping.mapped = len(competency_ids)

    node.primary_domain = (profile or {}).get("primary_domain")
    node.experience_level = (profile or {}).get("experience_level")
    node.mapped_skill_count = len(bridged)
    node.unmapped_skill_count = len(mapping.unmapped_skills)
    # built_at carries a server_default, which fires only on INSERT. Without
    # this the column would record the *first* build for ever, so once a
    # profile overtook it the node would report itself stale permanently and
    # rebuilding would not clear the warning.
    node.built_at = datetime.now(timezone.utc)
    db.commit()
    return mapping


def candidate_competencies(db: Session, user_id: UUID) -> list[Competency]:
    """The competencies currently hanging off this candidate's node."""
    node = db.query(CandidateNode).filter(CandidateNode.user_id == user_id).first()
    if node is None:
        return []
    ids = [
        e.dst_id
        for e in db.query(GraphEdge).filter(
            GraphEdge.rel_type == REL_HAS_COMPETENCY,
            GraphEdge.src_kind == "candidate",
            GraphEdge.src_id == node.id,
        )
    ]
    if not ids:
        return []
    return db.query(Competency).filter(Competency.id.in_(ids)).all()
