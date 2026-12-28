"""
Assemble what a career role actually involves.

The V2 promise is that a user can open any role and read what the work is,
rather than see a title and a match percentage. Everything here is read from
the imported taxonomy, so a role's description is ESCO's, not a model's.

Three things the panel needs, and why each is separate:

  essential vs preferred   ESCO labels every occupation-to-skill link
                           `essential` or `optional`. Collapsing them into
                           one "required skills" list throws away the single
                           most useful distinction in the dataset.

  related roles            Occupations sharing the most competencies. This
                           is the graph answering, not a hand-written list.

  your connection          Which of *this* candidate's competencies reach
                           the role, and by which relation. Without it the
                           panel is an encyclopedia entry; with it, it is
                           about them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation
from app.services.graph.candidate import candidate_competencies

REL_REQUIRES = "REQUIRES_SKILL"
REL_PREFERS = "PREFERS_SKILL"


@dataclass
class CompetencyRef:
    id: UUID
    label: str
    kind: str | None          # ESCO skillType: skill/competence | knowledge
    reuse_level: str | None   # transversal .. occupation-specific
    held_by_candidate: bool = False


@dataclass
class RelatedRole:
    id: UUID
    title: str
    shared_competencies: int


@dataclass
class RoleIntelligence:
    id: UUID
    title: str
    description: str | None
    definition: str | None
    isco_group: str | None
    source: str
    essential: list[CompetencyRef] = field(default_factory=list)
    preferred: list[CompetencyRef] = field(default_factory=list)
    related_roles: list[RelatedRole] = field(default_factory=list)
    matched_competency_ids: list[UUID] = field(default_factory=list)

    # Coverage is reported split by ESCO concept kind, not as one number,
    # because one number is misleading here and measurably so.
    #
    # ESCO essentials are mostly `skill/competence`: verb phrases naming
    # activities ("build recommender systems", "apply for research
    # funding"). A resume names tools and knowledge areas, so of the 67
    # bridged local skills, 65 point at `knowledge` concepts and 2 at
    # activities. `data scientist` has 18 knowledge and 45 activity
    # essentials, which puts its realistic ceiling near 18/63, not 63/63.
    #
    # A single figure therefore reads as "1.6% ready for this role" when
    # the honest claim is "1 of the 18 knowledge areas a resume can
    # evidence". Ranking in a later phase needs the split, and a UI needs
    # it even more.

    def _share(self, kind: str | None) -> tuple[int, int]:
        pool = [c for c in self.essential if kind is None or c.kind == kind]
        return sum(1 for c in pool if c.held_by_candidate), len(pool)

    @property
    def knowledge_held(self) -> int:
        return self._share("knowledge")[0]

    @property
    def knowledge_total(self) -> int:
        return self._share("knowledge")[1]

    @property
    def activity_total(self) -> int:
        return self._share("skill/competence")[1]

    @property
    def coverage_knowledge(self) -> float:
        """Share of the knowledge essentials held — what a resume can show."""
        held, total = self._share("knowledge")
        return round(held / total, 4) if total else 0.0

    @property
    def coverage(self) -> float:
        """Share of ALL essential competencies held.

        A floor, not a readiness score: most essentials are activities no
        resume evidences. Prefer coverage_knowledge for anything a user
        reads. Kept because a later ranking phase will want the raw figure.
        """
        held, total = self._share(None)
        return round(held / total, 4) if total else 0.0


def _refs(db: Session, comp_ids: list[UUID], held: set[UUID]) -> list[CompetencyRef]:
    if not comp_ids:
        return []
    rows = db.query(Competency).filter(Competency.id.in_(comp_ids)).all()
    refs = [
        CompetencyRef(
            id=c.id,
            label=c.preferred_label,
            kind=c.concept_kind,
            reuse_level=c.reuse_level,
            held_by_candidate=c.id in held,
        )
        for c in rows
    ]
    # Competencies the candidate already holds come first: the panel's job is
    # to show them where they stand before what they are missing.
    refs.sort(key=lambda r: (not r.held_by_candidate, r.label))
    return refs


def build_role_intelligence(
    db: Session,
    occupation_id: UUID,
    user_id: UUID | None = None,
    related_limit: int = 8,
) -> RoleIntelligence | None:
    occupation = db.query(Occupation).filter(Occupation.id == occupation_id).first()
    if occupation is None:
        return None

    held: set[UUID] = set()
    if user_id is not None:
        held = {c.id for c in candidate_competencies(db, user_id)}

    edges = (
        db.query(GraphEdge)
        .filter(
            GraphEdge.src_kind == "occupation",
            GraphEdge.src_id == occupation_id,
            GraphEdge.rel_type.in_([REL_REQUIRES, REL_PREFERS]),
        )
        .all()
    )
    essential_ids = [e.dst_id for e in edges if e.rel_type == REL_REQUIRES]
    preferred_ids = [e.dst_id for e in edges if e.rel_type == REL_PREFERS]

    intel = RoleIntelligence(
        id=occupation.id,
        title=occupation.preferred_label,
        description=occupation.description,
        definition=occupation.definition,
        isco_group=occupation.isco_group,
        source=occupation.source,
        essential=_refs(db, essential_ids, held),
        preferred=_refs(db, preferred_ids, held),
        related_roles=related_roles(db, occupation_id, essential_ids + preferred_ids,
                                   limit=related_limit),
    )
    intel.matched_competency_ids = sorted(
        (set(essential_ids) | set(preferred_ids)) & held, key=str
    )
    return intel


def related_roles(
    db: Session, occupation_id: UUID, comp_ids: list[UUID], limit: int = 8
) -> list[RelatedRole]:
    """Occupations that want the most of the same competencies.

    Answered in SQL rather than by loading the graph, because a role panel
    should not pay for a 17k-node in-memory build on every request.
    """
    if not comp_ids:
        return []
    rows = (
        db.query(GraphEdge.src_id, Occupation.preferred_label)
        .join(Occupation, Occupation.id == GraphEdge.src_id)
        .filter(
            GraphEdge.src_kind == "occupation",
            GraphEdge.src_id != occupation_id,
            GraphEdge.dst_id.in_(comp_ids),
            GraphEdge.rel_type.in_([REL_REQUIRES, REL_PREFERS]),
        )
        .all()
    )
    counts: dict[UUID, tuple[str, int]] = {}
    for occ_id, title in rows:
        title_, n = counts.get(occ_id, (title, 0))
        counts[occ_id] = (title_, n + 1)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1][1], kv[1][0]))
    return [
        RelatedRole(id=occ_id, title=title, shared_competencies=n)
        for occ_id, (title, n) in ranked[:limit]
    ]
