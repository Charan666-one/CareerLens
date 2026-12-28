"""Read the graph a neighbourhood at a time, for the Multiverse view.

Deliberately SQL-backed rather than going through NetworkXGraphRepository.
That class loads the whole graph to answer one question — measured at 4.1s
and 430 MB peak against the full taxonomy — which is fine for a one-off
pathfinding call and completely wrong for a view that expands a node every
time a user clicks one. These queries touch only the rows around the node
asked for.

Nothing here renders the whole graph, and nothing silently drops what it
cannot show: every expansion reports how many neighbours exist against how
many it returned, so the UI can say "showing 12 of 97" rather than quietly
presenting a partial picture as complete.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from app.db.models import CandidateNode, Competency, GraphEdge, Occupation, Skill
from app.services.graph.specificity import describe, occupation_degree, specificity_map

#: The node kinds the view can address. Mirrors the graph's own kinds.
NODE_KINDS = ("occupation", "competency", "skill", "candidate")


@dataclass
class NodeView:
    kind: str
    id: UUID
    label: str
    #: Free-form, kind-specific: ISCO group, concept kind, reuse level.
    detail: str | None = None
    #: How many neighbours this node has in total, so the UI can show that
    #: a node is expandable without expanding it.
    degree: int | None = None


@dataclass
class NeighbourView:
    node: NodeView
    rel_type: str
    provenance: str
    verification_status: str
    confidence: float
    #: True when the stored edge points from the expanded node outward.
    outgoing: bool
    specificity: float | None = None
    specificity_note: str | None = None


@dataclass
class SecondHopView:
    """A role reached through one of the candidate's own competencies.

    Both ends and the edge are real stored relations — the only thing
    decided here is *which* of them to draw. That distinction matters: a
    candidate's 6 competencies reach 102 occupations, so something has to
    choose, but nothing is invented to make the choice.
    """

    via_id: UUID
    node: NodeView
    rel_type: str
    provenance: str
    verification_status: str
    #: How many of the candidate's competencies this role wants. This is
    #: the ranking, and it is a count of real edges, not a score.
    shared: int


@dataclass
class Expansion:
    node: NodeView
    neighbours: list[NeighbourView] = field(default_factory=list)
    total: int = 0
    second_hop: list[SecondHopView] = field(default_factory=list)
    #: Distinct roles reachable through those competencies, against the
    #: number drawn. Reported for the same reason `total` is.
    second_hop_total: int = 0

    @property
    def truncated(self) -> bool:
        return self.total > len(self.neighbours)


def alt_label_matches(column, pattern: str):
    """Match a substring against any element of a text[] column.

    Not `column.any(pattern, operator=ILIKE)`, which looks right and is
    backwards: SQLAlchemy renders it as `pattern LIKE ANY(column)`, so the
    *array elements* are used as LIKE patterns against the search string.
    With no wildcards in the stored labels that matches nothing, silently
    — searching ESCO for "data expert" returned no occupation even though
    `data scientist` carries exactly that alternative label.

    Joining with a newline instead: a search term cannot contain one, so
    two adjacent labels cannot be matched across their boundary.
    """
    return func.array_to_string(column, "\n").ilike(pattern)


def label_rank(preferred, q: str, pattern: str):
    """Order an exact title first, then a title match, then an alias match.

    Needed once alias matching actually works. `data scien` legitimately
    matches `data scientist` by title and `cosmologist` by its alias
    `cosmology data scientist`; ordering by label length alone put the
    cosmologist first, which reads as a broken search even though both
    rows are correct.
    """
    return case(
        (func.lower(preferred) == func.lower(q), 0),
        (preferred.ilike(f"{q}%"), 1),
        (preferred.ilike(pattern), 2),
        else_=3,
    )


def _occupation_view(o: Occupation, degree: int | None = None) -> NodeView:
    return NodeView("occupation", o.id, o.preferred_label,
                    f"ISCO {o.isco_group}" if o.isco_group else None, degree)


def _competency_view(c: Competency, degree: int | None = None) -> NodeView:
    return NodeView("competency", c.id, c.preferred_label, c.concept_kind, degree)


def _skill_view(s: Skill) -> NodeView:
    return NodeView("skill", s.id, s.name, s.category)


def search_nodes(
    db: Session, q: str, kinds: tuple[str, ...] = NODE_KINDS, limit: int = 20
) -> list[NodeView]:
    """Find nodes by label across the kinds asked for.

    Alternative labels are searched too: ESCO's preferred label is often
    not the words someone would type, and a search that missed them would
    make most of the taxonomy unreachable from the map.
    """
    pattern = f"%{q}%"
    out: list[NodeView] = []

    if "occupation" in kinds:
        rows = (
            db.query(Occupation)
            .filter(or_(Occupation.preferred_label.ilike(pattern),
                        alt_label_matches(Occupation.alt_labels, pattern)))
            .order_by(label_rank(Occupation.preferred_label, q, pattern),
                      func.length(Occupation.preferred_label))
            .limit(limit).all()
        )
        out += [_occupation_view(o) for o in rows]

    if "competency" in kinds:
        rows = (
            db.query(Competency)
            .filter(or_(Competency.preferred_label.ilike(pattern),
                        alt_label_matches(Competency.alt_labels, pattern)))
            .order_by(label_rank(Competency.preferred_label, q, pattern),
                      func.length(Competency.preferred_label))
            .limit(limit).all()
        )
        degree = occupation_degree(db)
        out += [_competency_view(c, degree.get(c.id, 0)) for c in rows]

    if "skill" in kinds:
        rows = (db.query(Skill).filter(Skill.name.ilike(pattern))
                .order_by(func.length(Skill.name)).limit(limit).all())
        out += [_skill_view(s) for s in rows]

    # Re-rank across the mixed result, preserving the same precedence the
    # per-kind queries used. Sorting the merged list by length alone would
    # undo it and hand an alias match back to the top.
    lowered = q.lower()

    def rank(n: NodeView) -> tuple[int, int]:
        label = n.label.lower()
        if label == lowered:
            return (0, len(n.label))
        if label.startswith(lowered):
            return (1, len(n.label))
        if lowered in label:
            return (2, len(n.label))
        return (3, len(n.label))

    out.sort(key=rank)
    return out[:limit]


def _edges_touching(db: Session, kind: str, node_id: UUID):
    """Every edge with this node at either end.

    Both directions matter. An occupation's edges point outward to its
    competencies, but a competency's point *inward* from the occupations
    that want it, and a view that read only one direction would show
    competencies as leaves with nothing beyond them.
    """
    return db.query(GraphEdge).filter(
        or_(
            (GraphEdge.src_kind == kind) & (GraphEdge.src_id == node_id),
            (GraphEdge.dst_kind == kind) & (GraphEdge.dst_id == node_id),
        )
    )


def _load_node(
    db: Session, kind: str, node_id: UUID, as_user: UUID | None = None
) -> NodeView | None:
    if kind == "occupation":
        o = db.get(Occupation, node_id)
        return _occupation_view(o) if o else None
    if kind == "competency":
        c = db.get(Competency, node_id)
        return _competency_view(c, occupation_degree(db).get(node_id, 0)) if c else None
    if kind == "skill":
        s = db.get(Skill, node_id)
        return _skill_view(s) if s else None
    if kind == "candidate":
        # Scoped to the caller. A candidate node holds competencies
        # derived from someone's resume, and its id is not a secret — it
        # is returned to its owner by /api/graph/candidate and appears in
        # the map's own request URLs. Without this filter any
        # authenticated caller holding one could read that person's
        # position. Every other candidate route scopes by user_id; this
        # one is no different.
        q = db.query(CandidateNode).filter(CandidateNode.id == node_id)
        if as_user is not None:
            q = q.filter(CandidateNode.user_id == as_user)
        n = q.first()
        if n is None:
            return None
        return NodeView("candidate", n.id, n.primary_domain or "You",
                        n.experience_level)
    return None


def candidate_second_hop(
    db: Session, competency_ids: list[UUID], limit: int = 8
) -> tuple[list[SecondHopView], int]:
    """The roles worth drawing beyond a candidate's competencies.

    A map that stops at the candidate's own competencies shows them
    nothing about work, which fails the only test that matters for this
    view: being useful at first load. Going one hop further is what turns
    it into a career map.

    Ranked by how many of *this* candidate's competencies each role wants.
    That is a count of stored edges rather than a model output, so the
    ordering can be explained in one line and cannot drift.
    """
    if not competency_ids:
        return [], 0

    counts = (
        db.query(
            GraphEdge.src_id.label("occ"),
            func.count(func.distinct(GraphEdge.dst_id)).label("shared"),
        )
        .filter(
            GraphEdge.src_kind == "occupation",
            GraphEdge.dst_kind == "competency",
            GraphEdge.dst_id.in_(competency_ids),
            GraphEdge.provenance == "imported",
        )
        .group_by(GraphEdge.src_id)
        .subquery()
    )
    total = db.query(func.count()).select_from(counts).scalar() or 0

    rows = (
        db.query(Occupation, counts.c.shared)
        .join(counts, counts.c.occ == Occupation.id)
        .order_by(counts.c.shared.desc(), func.length(Occupation.preferred_label))
        .limit(limit)
        .all()
    )
    if not rows:
        return [], total

    chosen = {o.id: shared for o, shared in rows}
    # Attach each chosen role through the real edges that reached it,
    # so the drawn line is the stored relation and not a summary of one.
    edges = (
        db.query(GraphEdge)
        .filter(
            GraphEdge.src_kind == "occupation",
            GraphEdge.src_id.in_(list(chosen)),
            GraphEdge.dst_kind == "competency",
            GraphEdge.dst_id.in_(competency_ids),
            GraphEdge.provenance == "imported",
        )
        .all()
    )
    occ_by_id = {o.id: o for o, _ in rows}
    out = [
        SecondHopView(
            via_id=e.dst_id,
            node=_occupation_view(occ_by_id[e.src_id]),
            rel_type=e.rel_type,
            provenance=e.provenance,
            verification_status=e.verification_status,
            shared=chosen[e.src_id],
        )
        for e in edges
        if e.src_id in occ_by_id
    ]
    out.sort(key=lambda h: (-h.shared, h.node.label))
    return out, total


def expand(
    db: Session,
    kind: str,
    node_id: UUID,
    limit: int = 12,
    as_user: UUID | None = None,
) -> Expansion | None:
    """One node's neighbourhood, most distinctive first.

    Ordering is the whole point. `data scientist` has 97 neighbours; the
    first twelve by specificity are things like *build recommender
    systems* and *Hadoop*, while the last are *speak different languages*
    and *perform project management*. Taking an arbitrary twelve would
    describe the role as a generic professional job.
    """
    node = _load_node(db, kind, node_id, as_user=as_user)
    if node is None:
        return None

    edges = _edges_touching(db, kind, node_id).all()
    spec = specificity_map(db)
    degree = occupation_degree(db)
    total_occupations = db.query(Occupation).count() or 1

    # Resolve the far end of every edge in three bulk queries rather than
    # one per edge.
    wanted: dict[str, set[UUID]] = {k: set() for k in NODE_KINDS}
    far: list[tuple[GraphEdge, str, UUID, bool]] = []
    for e in edges:
        if e.src_kind == kind and e.src_id == node_id:
            far_kind, far_id, outgoing = e.dst_kind, e.dst_id, True
        else:
            far_kind, far_id, outgoing = e.src_kind, e.src_id, False
        if far_kind in wanted:
            wanted[far_kind].add(far_id)
            far.append((e, far_kind, far_id, outgoing))

    occs = {o.id: o for o in db.query(Occupation).filter(
        Occupation.id.in_(wanted["occupation"]))} if wanted["occupation"] else {}
    coms = {c.id: c for c in db.query(Competency).filter(
        Competency.id.in_(wanted["competency"]))} if wanted["competency"] else {}
    sks = {s.id: s for s in db.query(Skill).filter(
        Skill.id.in_(wanted["skill"]))} if wanted["skill"] else {}

    neighbours: list[NeighbourView] = []
    for e, far_kind, far_id, outgoing in far:
        if far_kind == "occupation" and far_id in occs:
            view = _occupation_view(occs[far_id])
            score = None
        elif far_kind == "competency" and far_id in coms:
            d = degree.get(far_id, 0)
            view = _competency_view(coms[far_id], d)
            score = spec.get(far_id)
        elif far_kind == "skill" and far_id in sks:
            view = _skill_view(sks[far_id])
            score = None
        else:
            continue
        neighbours.append(NeighbourView(
            node=view, rel_type=e.rel_type, provenance=e.provenance,
            verification_status=e.verification_status,
            confidence=e.confidence if e.confidence is not None else 1.0,
            outgoing=outgoing, specificity=score,
            specificity_note=(describe(degree.get(far_id, 0), total_occupations)
                              if far_kind == "competency" else None),
        ))

    # Most distinctive first; unscored kinds keep a stable label order
    # after them rather than being silently dropped or floated to the top.
    neighbours.sort(key=lambda n: (-(n.specificity or -1.0), n.node.label))
    shown = neighbours[:limit]

    # Only the candidate seed goes two hops. Every other expansion stays
    # one hop, because the user asked for that node and not its region.
    hop2: list[SecondHopView] = []
    hop2_total = 0
    if kind == "candidate":
        hop2, hop2_total = candidate_second_hop(
            db, [n.node.id for n in shown if n.node.kind == "competency"]
        )

    return Expansion(
        node=node, neighbours=shown, total=len(neighbours),
        second_hop=hop2, second_hop_total=hop2_total,
    )
