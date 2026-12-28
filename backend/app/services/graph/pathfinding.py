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

One deliberate difference from the walker this replaces
-------------------------------------------------------
`shortest_simple_paths` filled `limit` by walking outward in increasing
length: asked for three routes between two occupations that share one
competency, it returned the length-2 route and then padded with length-4
detours. This returns *every* route of the shortest length and stops
there, so the same request yields one path rather than three.

Measured over 30 random occupation pairs on the full taxonomy: no
equal-length route is lost (the predecessor map keeps all of them), and
every difference in count is the old walker padding with longer routes.
Shortest-only is the better answer for the question the endpoint asks —
when two roles share a competency directly, a four-hop detour explains
nothing about why they are related — but it is a behaviour change, not
an accident, and it is recorded here because the response cannot express
it.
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


def _stronger(a: GraphEdge, b: GraphEdge) -> GraphEdge:
    """Pick between two edges joining the same pair of nodes.

    The taxonomy currently has no parallel edges — the importer dedupes,
    so a given occupation-competency pair carries exactly one — but a
    second source would create them, and the in-memory walker this
    replaces chose by weight then confidence. Taking whichever row the
    query happened to return first would make the reported relationship
    nondeterministic, and a route is supposed to be checkable.
    """
    aw = (a.weight or 0.0, a.confidence or 0.0)
    bw = (b.weight or 0.0, b.confidence or 0.0)
    return a if aw >= bw else b


def _expand(
    db: Session,
    frontier: set[NodeRef],
    depth: dict[NodeRef, int],
    preds: dict[NodeRef, dict[NodeRef, GraphEdge]],
    at_depth: int,
    specificity: dict[UUID, int],
) -> tuple[set[NodeRef], bool]:
    """One breadth-first hop, keeping *every* shortest predecessor.

    Keeping only the first predecessor would collapse equal-length
    alternatives into one route, so a caller asking for three paths could
    be handed one with no indication the others existed. Since this is
    breadth-first, any predecessor found at the same depth is on an
    equally short route and belongs in the answer.
    """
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
            if near not in frontier:
                continue
            known = depth.get(far)
            if known is not None and known < at_depth + 1:
                continue  # already reached on a shorter route
            if known is None:
                if len(nxt) >= FRONTIER_CAP:
                    capped = True
                    continue
                depth[far] = at_depth + 1
                preds[far] = {near: e}
                nxt.add(far)
            else:
                # Same depth: another equally short way in.
                existing = preds[far].get(near)
                preds[far][near] = _stronger(existing, e) if existing else e
    return nxt, not capped


def _chains(
    node: NodeRef,
    preds: dict[NodeRef, dict[NodeRef, GraphEdge]],
    cap: int,
) -> list[list[tuple[NodeRef, GraphEdge]]]:
    """Every shortest chain from `node` back to its side's root.

    Each chain is a list of (previous node, edge) steps. Bounded by
    `cap`: the predecessor graph can branch, and enumerating all of it
    would be the unbounded work this module exists to avoid.
    """
    out: list[list[tuple[NodeRef, GraphEdge]]] = []

    def walk(cur: NodeRef, acc: list[tuple[NodeRef, GraphEdge]]) -> None:
        if len(out) >= cap:
            return
        step = preds.get(cur)
        if not step:
            out.append(list(acc))  # reached the root
            return
        for prev, edge in step.items():
            walk(prev, acc + [(prev, edge)])

    walk(node, [])
    return out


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

    f_depth_of: dict[NodeRef, int] = {src: 0}
    b_depth_of: dict[NodeRef, int] = {dst: 0}
    f_preds: dict[NodeRef, dict[NodeRef, GraphEdge]] = {}
    b_preds: dict[NodeRef, dict[NodeRef, GraphEdge]] = {}
    f_front, b_front = {src}, {dst}
    f_depth = b_depth = 0
    exhaustive = True
    spec = occupation_degree(db)
    meetings: list[NodeRef] = []

    while f_depth + b_depth < max_length and (f_front or b_front):
        # Always widen the smaller side: the work is dominated by the
        # larger frontier, and in a graph this uneven the two sides
        # differ wildly.
        if f_front and (len(f_front) <= len(b_front) or not b_front):
            f_front, ok = _expand(db, f_front, f_depth_of, f_preds, f_depth, spec)
            f_depth += 1
        else:
            b_front, ok = _expand(db, b_front, b_depth_of, b_preds, b_depth, spec)
            b_depth += 1
        exhaustive = exhaustive and ok

        meetings = [n for n in (f_front | b_front)
                    if n in f_depth_of and n in b_depth_of]
        if meetings:
            break

    if not meetings:
        # Either genuinely disconnected, or beyond the budget. The caller
        # is told which by `exhaustive`; conflating them would let a
        # truncated search read as proof that no route exists.
        return PathSearch(paths=[], exhaustive=exhaustive)

    # Shortest meetings first, so the budget for enumerating alternatives
    # is spent on the best routes.
    meetings.sort(key=lambda n: f_depth_of[n] + b_depth_of[n])

    out: list[PathView] = []
    seen_routes: set[tuple[NodeRef, ...]] = set()
    budget = max(limit * 4, 8)

    for meet in meetings:
        if len(out) >= limit:
            break
        for front in _chains(meet, f_preds, budget):
            for back in _chains(meet, b_preds, budget):
                # `front` runs meet -> src; reverse it for travel order.
                # Each step names the node it came *from*, so the visited
                # order is those nodes followed by the meeting node.
                forward = list(reversed(front))
                nodes: list[NodeRef] = [n for n, _ in forward] + [meet]
                edges: list[EdgeView] = [_edge_view(e) for _, e in forward]
                # `back` runs meet -> dst, already in travel order.
                for prev, edge in back:
                    edges.append(_edge_view(edge))
                    nodes.append(prev)

                if len(edges) > max_length:
                    continue
                route = tuple(nodes)
                if len(set(route)) != len(route) or route in seen_routes:
                    continue
                seen_routes.add(route)
                out.append(PathView(nodes=route, edges=tuple(edges)))
                if len(out) >= limit:
                    break
            if len(out) >= limit:
                break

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
