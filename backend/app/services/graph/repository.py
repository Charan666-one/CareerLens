"""
Access to the career knowledge graph.

Everything that reasons over the graph goes through `GraphRepository`, so
the storage engine stays a detail. Today that is NetworkX over rows loaded
from Postgres, which is the right answer while the whole graph fits in
memory comfortably — at ~17k nodes and ~126k edges it does, by orders of
magnitude. A Neo4j implementation can be dropped in behind the same
interface if the graph ever outgrows that, without touching callers.

Nodes are addressed as `(kind, id)` pairs rather than bare ids, because one
graph holds occupations, competencies and candidates and their ids are only
unique within a kind.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable, Sequence
from uuid import UUID

import networkx as nx
from sqlalchemy.orm import Session

from app.db.models import CandidateNode, Competency, GraphEdge, Occupation, Skill

NodeRef = tuple[str, UUID]


@dataclass(frozen=True)
class EdgeView:
    """One relationship, with the metadata that justifies trusting it."""

    src: NodeRef
    dst: NodeRef
    rel_type: str
    weight: float
    provenance: str
    confidence: float
    verification_status: str


@dataclass(frozen=True)
class PathView:
    """A route through the graph, kept as alternating nodes and edges.

    Every ranked answer the product gives is expected to carry the path
    that produced it, so this is the unit explanations are built from.
    """

    nodes: tuple[NodeRef, ...]
    edges: tuple[EdgeView, ...]

    @property
    def length(self) -> int:
        return len(self.edges)


class GraphRepository(ABC):
    """What the intelligence layer is allowed to ask of the graph."""

    @abstractmethod
    def neighbours(
        self, node: NodeRef, rel_types: Sequence[str] | None = None
    ) -> list[EdgeView]:
        """Edges leaving or entering one node, optionally filtered by type."""

    @abstractmethod
    def shortest_paths(
        self, src: NodeRef, dst: NodeRef, max_length: int = 4, limit: int = 3
    ) -> list[PathView]:
        """Up to `limit` shortest routes between two nodes."""

    @abstractmethod
    def reachable(
        self, src: NodeRef, kind: str, max_hops: int = 2
    ) -> dict[NodeRef, int]:
        """Nodes of `kind` within `max_hops`, mapped to their hop distance."""

    @abstractmethod
    def node_count(self) -> int: ...

    @abstractmethod
    def edge_count(self) -> int: ...


class NetworkXGraphRepository(GraphRepository):
    """In-memory implementation, loaded once from the database.

    The graph is built undirected. A prerequisite points one way, but
    discovery needs to walk from a candidate's competencies *back* to the
    occupations that require them, so traversal has to cross edges in both
    directions. Direction is preserved on each edge for callers that care.
    """

    def __init__(self, graph: nx.MultiGraph) -> None:
        self._g = graph
        self._simple: nx.Graph | None = None

    @property
    def _paths_graph(self) -> nx.Graph:
        """A collapsed view used only by the path algorithms.

        The graph is a MultiGraph because two nodes can be joined by more
        than one kind of relationship, and each needs its own metadata.
        NetworkX's k-shortest-paths refuses a multigraph, so path finding
        runs over a simple projection where parallel edges collapse to the
        cheapest one. Edge metadata is still read from the MultiGraph when
        the path is turned into a PathView, so nothing is lost — only the
        choice of which parallel edge to traverse, which `_best_edge`
        resolves consistently.

        Built once on first use; the graph is immutable after loading.
        """
        if self._simple is None:
            simple = nx.Graph()
            simple.add_nodes_from(self._g.nodes(data=True))
            for u, v, data in self._g.edges(data=True):
                # Lower cost for a stronger link, so the shortest path is
                # also the best-evidenced one rather than merely the fewest
                # hops through weak associations.
                cost = 1.0 / max(data.get("weight", 1.0), 0.01)
                if not simple.has_edge(u, v) or simple[u][v]["cost"] > cost:
                    simple.add_edge(u, v, cost=cost)
            self._simple = simple
        return self._simple

    # ---------------------------------------------------------------- load

    @classmethod
    def from_db(cls, db: Session) -> "NetworkXGraphRepository":
        g = nx.MultiGraph()

        for occ_id, label in db.query(Occupation.id, Occupation.preferred_label):
            g.add_node(("occupation", occ_id), label=label)
        for comp_id, label, reuse in db.query(
            Competency.id, Competency.preferred_label, Competency.reuse_level
        ):
            g.add_node(("competency", comp_id), label=label, reuse_level=reuse)

        # The local curated skills and the candidates are nodes too. They
        # must be loaded even though nothing in the imported taxonomy
        # mentions them: their edges (MAPS_TO, HAS_COMPETENCY) are dropped
        # as dangling if an endpoint is missing, which would silently
        # disconnect every candidate from the graph.
        for skill_id, name in db.query(Skill.id, Skill.name):
            g.add_node(("skill", skill_id), label=name)
        for cand_id, domain in db.query(
            CandidateNode.id, CandidateNode.primary_domain
        ):
            g.add_node(("candidate", cand_id), label=domain or "candidate")

        for e in db.query(GraphEdge).all():
            src, dst = (e.src_kind, e.src_id), (e.dst_kind, e.dst_id)
            if src not in g or dst not in g:
                # The importer refuses to write dangling edges and the
                # integrity tests assert none exist; skip rather than
                # inventing a node for one that slipped through.
                continue
            g.add_edge(
                src,
                dst,
                key=e.rel_type,
                rel_type=e.rel_type,
                weight=e.weight or 1.0,
                provenance=e.provenance,
                confidence=e.confidence if e.confidence is not None else 1.0,
                verification_status=e.verification_status,
                # The graph is undirected so discovery can walk from a
                # candidate's competencies back to the occupations wanting
                # them, but the relationship itself has a direction: an
                # occupation REQUIRES_SKILL a competency, never the reverse.
                # Keeping the stored endpoints here means a reverse
                # traversal reports the edge as it is, rather than inverting
                # the claim an explanation would go on to make.
                stored_src=src,
                stored_dst=dst,
            )
        return cls(g)

    # ------------------------------------------------------------- queries

    def _edge_view(self, u: NodeRef, v: NodeRef, data: dict) -> EdgeView:
        """Build a view of the edge between u and v.

        `u` and `v` are the order this edge was *traversed* in, which for an
        undirected graph says nothing about the relationship's direction.
        The view reports the stored direction where the loader recorded it,
        so `REQUIRES_SKILL` always reads occupation → competency however the
        caller arrived at it.
        """
        src = data.get("stored_src", u)
        dst = data.get("stored_dst", v)
        return EdgeView(
            src=src,
            dst=dst,
            rel_type=data["rel_type"],
            weight=data.get("weight", 1.0),
            provenance=data.get("provenance", "unknown"),
            confidence=data.get("confidence", 1.0),
            verification_status=data.get("verification_status", "unverified"),
        )

    def neighbours(
        self, node: NodeRef, rel_types: Sequence[str] | None = None
    ) -> list[EdgeView]:
        if node not in self._g:
            return []
        wanted = set(rel_types) if rel_types else None
        out: list[EdgeView] = []
        for _, other, data in self._g.edges(node, data=True):
            if wanted and data["rel_type"] not in wanted:
                continue
            out.append(self._edge_view(node, other, data))
        return out

    def _best_edge(self, u: NodeRef, v: NodeRef) -> EdgeView:
        """The strongest parallel edge between two nodes.

        Two nodes can be joined more than once — an occupation may both
        require and prefer the same competency across dataset revisions —
        so a path reports the one that justifies it most strongly.
        """
        datas = self._g.get_edge_data(u, v).values()
        best = max(datas, key=lambda d: (d.get("weight", 1.0), d.get("confidence", 1.0)))
        return self._edge_view(u, v, best)

    def shortest_paths(
        self, src: NodeRef, dst: NodeRef, max_length: int = 4, limit: int = 3
    ) -> list[PathView]:
        if src not in self._g or dst not in self._g:
            return []
        found: list[PathView] = []
        # shortest_simple_paths is lazy: for two nodes that exist but are not
        # connected it raises NetworkXNoPath on the first item pulled from it,
        # not when it is called. The iteration has to sit inside the try, or
        # a disconnected pair escapes as an exception instead of an empty
        # result — and disconnected pairs are routine here, since the graph
        # holds concepts no occupation in the dataset links to.
        try:
            walker = nx.shortest_simple_paths(self._paths_graph, src, dst, weight="cost")
            for nodes in walker:
                if len(nodes) - 1 > max_length:
                    break
                edges = tuple(
                    self._best_edge(nodes[i], nodes[i + 1])
                    for i in range(len(nodes) - 1)
                )
                found.append(PathView(nodes=tuple(nodes), edges=edges))
                if len(found) >= limit:
                    break
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return []
        return found

    def reachable(
        self, src: NodeRef, kind: str, max_hops: int = 2
    ) -> dict[NodeRef, int]:
        if src not in self._g:
            return {}
        lengths = nx.single_source_shortest_path_length(
            self._paths_graph, src, cutoff=max_hops
        )
        return {n: d for n, d in lengths.items() if n[0] == kind and n != src}

    def node_count(self) -> int:
        return self._g.number_of_nodes()

    def edge_count(self) -> int:
        return self._g.number_of_edges()

    # --------------------------------------------------------- discovery

    def occupations_sharing_competencies(
        self,
        competencies: Iterable[NodeRef],
        exclude: Iterable[NodeRef] = (),
        limit: int = 20,
    ) -> list[tuple[NodeRef, list[NodeRef]]]:
        """Occupations reachable from a set of competencies, most overlap first.

        This is the primitive the discovery engine is built on: hand it what
        a candidate can do, and it returns the roles that want those same
        competencies, together with which ones matched. The shared
        competencies are returned rather than just a count, because they are
        the evidence an explanation has to cite.
        """
        excluded = set(exclude)
        hits: dict[NodeRef, list[NodeRef]] = {}
        for comp in competencies:
            if comp not in self._g:
                continue
            for _, other, data in self._g.edges(comp, data=True):
                if other[0] != "occupation" or other in excluded:
                    continue
                if data["rel_type"] not in ("REQUIRES_SKILL", "PREFERS_SKILL"):
                    continue
                hits.setdefault(other, []).append(comp)
        ranked = sorted(hits.items(), key=lambda kv: len(kv[1]), reverse=True)
        return ranked[:limit]
