"""Find routes between two nodes without loading the graph.

Why this exists
---------------
`NetworkXGraphRepository.from_db` builds the entire graph to answer one
question: measured at 4.14s and 430 MB peak against the full taxonomy.
`/api/graph/path` did that on every request, on an instance with 512 MB —
so two concurrent callers were an out-of-memory kill, and one caller was
four seconds of CPU to answer a question about a handful of nodes.

This walks outward from both ends instead, one hop at a time, touching
only the rows around the frontier.

What it guarantees, and what it does not
----------------------------------------
Within `max_length` and the frontier cap, it returns genuinely shortest
routes: it is a breadth-first search from each end, so the first meeting
is the shortest meeting.

The cap is the honest caveat. ESCO has competencies on 340 occupations
each, so a frontier can grow by orders of magnitude per hop, and an
uncapped search would reintroduce the memory problem it is meant to fix.
When a cap bites, the search is no longer exhaustive and the result says
so — `exhaustive=False` — rather than presenting a possibly-incomplete
answer as definitive.

Expansion order matters when the cap bites: the most *specific*
neighbours go first. A route through "use different communication
channels" — a competency 340 occupations share — connects almost
anything to anything and explains nothing, so it is the least useful
thing to spend the budget on.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation, Skill
from app.services.graph.repository import EdgeView, PathView
from app.services.graph.specificity import occupation_degree

NodeRef = tuple[str, UUID]

#: Most nodes to hold in one side's frontier. Past this the search stops
#: widening and reports itself non-exhaustive. Sized so a pathological
#: hub cannot drag the whole taxonomy into memory.
FRONTIER_CAP = 1_500

#: Hard ceiling on rows pulled per hop, independent of the frontier cap.
EDGE_CAP = 20_000


@dataclass
class PathSearch:
    paths: list[PathView]
    #: False when a cap stopped the search widening, so "no path" means
    #: "none found within the budget", not "none exists".
    exhaustive: bool = True


def _edges_touching(db: Session, frontier: set[NodeRef]):
    """Every edge with one end in the frontier, in one query.

    Grouped by kind so the predicate is a handful of `IN` clauses rather
    than one per node.
    """
    by_kind: dict[str, list[UUID]] = {}
    for kind, node_id in frontier:
        by_kind.setdefault(kind, []).append(node_id)

    clauses = []
    for kind, ids in by_kind.items():
        clauses.append(and_(GraphEdge.src_kind == kind, GraphEdge.src_id.in_(ids)))
        clauses.append(and_(GraphEdge.dst_kind == kind, GraphEdge.dst_id.in_(ids)))
    return db.query(GraphEdge).filter(or_(*clauses)).limit(EDGE_CAP).all()


def _edge_view(e: GraphEdge) -> EdgeView:
    """Keep the edge's stored direction.

    Traversal reaches an edge from whichever end it happens to arrive at,
    but the relationship has one direction and reporting it backwards
    inverts its meaning — a competency does not require an occupation.
    """
    return EdgeView(
        src=(e.src_kind, e.src_id),
        dst=(e.dst_kind, e.dst_id),
        rel_type=e.rel_type,
        weight=e.weight if e.weight is not None else 1.0,
        provenance=e.provenance,
        confidence=e.confidence if e.confidence is not None else 1.0,
        verification_status=e.verification_status,
    )


def _expand(
    db: Session,
    frontier: set[NodeRef],
    seen: dict[NodeRef, tuple[NodeRef, GraphEdge] | None],
    specificity: dict[UUID, int],
) -> tuple[set[NodeRef], bool]:
    """One breadth-first hop. Returns the new frontier and whether it fit."""
    if not frontier:
        return set(), True

    rows = _edges_touching(db, frontier)
    capped = len(rows) >= EDGE_CAP

    # Discriminating neighbours first, so a cap costs the least useful
    # part of the search rather than an arbitrary part of it.
    def cost(e: GraphEdge) -> int:
        far = e.dst_id if (e.src_kind, e.src_id) in frontier else e.src_id
        return specificity.get(far, 0)

    rows.sort(key=cost)

    nxt: set[NodeRef] = set()
    for e in rows:
        src, dst = (e.src_kind, e.src_id), (e.dst_kind, e.dst_id)
        for near, far in ((src, dst), (dst, src)):
            if near not in frontier or far in seen:
                continue
            if len(nxt) >= FRONTIER_CAP:
                capped = True
                continue
            seen[far] = (near, e)
            nxt.add(far)
    return nxt, not capped


def _walk_back(node: NodeRef, seen: dict[NodeRef, tuple[NodeRef, GraphEdge] | None]):
    """Edges from `node` back to the root this side started from."""
    chain: list[tuple[NodeRef, GraphEdge]] = []
    cur = node
    while True:
        step = seen.get(cur)
        if step is None:
            break
        prev, edge = step
        chain.append((prev, edge))
        cur = prev
    return chain


def find_paths(
    db: Session,
    src: NodeRef,
    dst: NodeRef,
    max_length: int = 4,
    limit: int = 3,
) -> PathSearch:
    """Shortest routes between two nodes, searched from both ends."""
    if src == dst:
        return PathSearch(paths=[], exhaustive=True)

    # Forward and backward search state. `None` marks each root.
    fwd: dict[NodeRef, tuple[NodeRef, GraphEdge] | None] = {src: None}
    bwd: dict[NodeRef, tuple[NodeRef, GraphEdge] | None] = {dst: None}
    f_front, b_front = {src}, {dst}
    f_depth = b_depth = 0
    exhaustive = True
    spec = occupation_degree(db)

    meetings: list[NodeRef] = []
    while f_depth + b_depth < max_length and (f_front or b_front):
        # Always widen the smaller side: the work is dominated by the
        # larger frontier, and in a graph this uneven the two sides differ wildly.
        if f_front and (len(f_front) <= len(b_front) or not b_front):
            f_front, ok = _expand(db, f_front, fwd, spec)
            f_depth += 1
        else:
            b_front, ok = _expand(db, b_front, bwd, spec)
            b_depth += 1
        exhaustive = exhaustive and ok

        meetings = [n for n in (f_front | b_front) if n in fwd and n in bwd]
        if meetings:
            break

    if not meetings:
        # Either genuinely disconnected, or beyond the budget. The caller
        # is told which by `exhaustive`; conflating them would let a
        # truncated search read as proof that no route exists.
        return PathSearch(paths=[], exhaustive=exhaustive)

    out: list[PathView] = []
    seen_signatures: set[tuple[NodeRef, ...]] = set()
    for meet in meetings:
        front = list(reversed(_walk_back(meet, fwd)))
        back = _walk_back(meet, bwd)

        nodes: list[NodeRef] = [src]
        edges: list[EdgeView] = []
        for _prev, edge in front:
            edges.append(_edge_view(edge))
        node_chain = [n for n, _ in front] + [meet]
        nodes = node_chain if node_chain and node_chain[0] == src else [src] + node_chain

        for prev, edge in back:
            edges.append(_edge_view(edge))
            nodes.append(prev)

        signature = tuple(nodes)
        if signature in seen_signatures or len(edges) > max_length:
            continue
        seen_signatures.add(signature)
        out.append(PathView(nodes=tuple(nodes), edges=tuple(edges)))

    out.sort(key=lambda p: p.length)
    return PathSearch(paths=out[:limit], exhaustive=exhaustive)


def labels_for(db: Session, refs: set[NodeRef]) -> dict[NodeRef, str]:
    """Labels for just the nodes on the returned paths.

    The previous version loaded every occupation and competency label in
    the database — about 17,000 rows — to name a handful of nodes.
    """
    wanted: dict[str, list[UUID]] = {}
    for kind, node_id in refs:
        wanted.setdefault(kind, []).append(node_id)

    out: dict[NodeRef, str] = {}
    if wanted.get("occupation"):
        for oid, label in db.query(Occupation.id, Occupation.preferred_label).filter(
            Occupation.id.in_(wanted["occupation"])
        ):
            out[("occupation", oid)] = label
    if wanted.get("competency"):
        for cid, label in db.query(Competency.id, Competency.preferred_label).filter(
            Competency.id.in_(wanted["competency"])
        ):
            out[("competency", cid)] = label
    if wanted.get("skill"):
        for sid, name in db.query(Skill.id, Skill.name).filter(
            Skill.id.in_(wanted["skill"])
        ):
            out[("skill", sid)] = name
    return out
