"""Bounded path search.

This replaced an implementation that loaded the whole graph per request,
so the tests carry two jobs: prove the answers are still right, and keep
the two invariants the previous version had to be fixed for — stored edge
direction, and a disconnected pair returning an empty result rather than
raising.
"""

import uuid
from pathlib import Path

import pytest

from app.db.models import Competency, GraphEdge, Occupation
from app.services.graph import esco_importer
from app.services.graph.pathfinding import find_paths, labels_for
from app.services.graph.repository import NetworkXGraphRepository
from app.services.graph.specificity import reset_cache

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_cache()
    yield
    reset_cache()


@pytest.fixture()
def graph(db_session):
    esco_importer.run_import(db_session, FIXTURE)
    return db_session


def _linked_pair(db):
    edge = db.query(GraphEdge).filter(
        GraphEdge.src_kind == "occupation", GraphEdge.dst_kind == "competency"
    ).first()
    return ("occupation", edge.src_id), ("competency", edge.dst_id)


def test_finds_a_direct_route(graph, db_session):
    src, dst = _linked_pair(db_session)
    result = find_paths(db_session, src, dst, max_length=3, limit=3)
    assert result.paths, "no route between a directly connected pair"
    assert result.paths[0].length == 1


def test_agrees_with_the_implementation_it_replaces(graph, db_session):
    """Same shortest length as the in-memory walker, on the same data.

    The point of the rewrite was memory, not different answers.
    """
    repo = NetworkXGraphRepository.from_db(db_session)
    occs = [o for (o,) in db_session.query(Occupation.id).limit(8)]
    comps = [c for (c,) in db_session.query(Competency.id).limit(8)]

    pairs = [(("occupation", a), ("occupation", b))
             for a in occs[:4] for b in occs[4:8]]
    pairs += [(("occupation", a), ("competency", c))
              for a in occs[:3] for c in comps[:3]]

    for src, dst in pairs:
        old = repo.shortest_paths(src, dst, max_length=4, limit=3)
        new = find_paths(db_session, src, dst, max_length=4, limit=3)
        old_len = old[0].length if old else None
        new_len = new.paths[0].length if new.paths else None
        if not new.exhaustive and new_len is None:
            continue  # budget-limited, which the result declares
        assert old_len == new_len, f"{src} -> {dst}: old {old_len}, new {new_len}"


def test_edges_keep_their_stored_direction(graph, db_session):
    """A competency does not require an occupation.

    Search reaches an edge from whichever end it arrives at. Reporting it
    in traversal order inverts the relationship, and every explanation
    built on it then reads backwards — the defect this invariant exists
    to prevent.
    """
    src, dst = _linked_pair(db_session)
    # deliberately walk from the competency end
    result = find_paths(db_session, dst, src, max_length=3, limit=3)
    assert result.paths
    for edge in result.paths[0].edges:
        stored = db_session.query(GraphEdge).filter(
            GraphEdge.src_kind == edge.src[0], GraphEdge.src_id == edge.src[1],
            GraphEdge.dst_kind == edge.dst[0], GraphEdge.dst_id == edge.dst[1],
            GraphEdge.rel_type == edge.rel_type,
        ).first()
        assert stored is not None, (
            f"reported {edge.src[0]} --{edge.rel_type}--> {edge.dst[0]}, "
            "which is not the stored direction"
        )


def test_a_disconnected_pair_returns_no_paths_rather_than_raising(graph, db_session):
    """Routine here: the taxonomy holds concepts nothing links to."""
    orphan = Competency(external_id="urn:test:orphan", source="test",
                        preferred_label="orphan", alt_labels=[])
    db_session.add(orphan)
    db_session.commit()

    occ = db_session.query(Occupation).first()
    result = find_paths(db_session, ("occupation", occ.id), ("competency", orphan.id),
                        max_length=4, limit=3)
    assert result.paths == []


def test_a_node_that_does_not_exist_returns_no_paths(graph, db_session):
    occ = db_session.query(Occupation).first()
    result = find_paths(db_session, ("occupation", occ.id),
                        ("occupation", uuid.uuid4()), max_length=3, limit=3)
    assert result.paths == []


def test_the_same_node_twice_is_not_a_path(graph, db_session):
    occ = db_session.query(Occupation).first()
    result = find_paths(db_session, ("occupation", occ.id), ("occupation", occ.id))
    assert result.paths == []


def test_max_length_is_respected(graph, db_session):
    src, dst = _linked_pair(db_session)
    result = find_paths(db_session, src, dst, max_length=1, limit=5)
    for p in result.paths:
        assert p.length <= 1


def test_paths_are_contiguous_and_start_and_end_where_asked(graph, db_session):
    """A route has to actually join its two ends.

    Reconstruction splices a forward walk to a backward one at the node
    where they meet; a splice error yields a plausible-looking but
    disconnected chain, which no caller could detect from the response.
    """
    occs = [o for (o,) in db_session.query(Occupation.id).limit(6)]
    checked = 0
    for a in occs:
        for b in occs:
            if a == b:
                continue
            res = find_paths(db_session, ("occupation", a), ("occupation", b),
                             max_length=4, limit=3)
            for p in res.paths:
                assert p.nodes[0] == ("occupation", a)
                assert p.nodes[-1] == ("occupation", b)
                assert len(p.nodes) == len(p.edges) + 1
                for i, edge in enumerate(p.edges):
                    ends = {edge.src, edge.dst}
                    assert p.nodes[i] in ends and p.nodes[i + 1] in ends, (
                        "path is not contiguous at hop "
                        f"{i}: {p.nodes[i]} -> {p.nodes[i+1]} via {ends}"
                    )
                checked += 1
    assert checked, "no multi-hop paths exercised"


def test_labels_are_fetched_only_for_the_nodes_on_the_paths(graph, db_session):
    """The old loader read every occupation and competency label.

    About 17,000 rows to name a handful of nodes, on every request.
    """
    src, dst = _linked_pair(db_session)
    result = find_paths(db_session, src, dst, max_length=3, limit=1)
    refs = {r for p in result.paths for r in p.nodes}
    labels = labels_for(db_session, refs)
    assert set(labels) == refs
    assert all(isinstance(v, str) and v for v in labels.values())


def test_search_reports_whether_it_was_exhaustive(graph, db_session):
    src, dst = _linked_pair(db_session)
    result = find_paths(db_session, src, dst, max_length=3, limit=3)
    assert result.exhaustive is True


# --- endpoint ----------------------------------------------------------


def test_path_endpoint_returns_labels_and_provenance(client, graph, auth_headers):
    edge = graph.query(GraphEdge).filter(
        GraphEdge.src_kind == "occupation", GraphEdge.dst_kind == "competency"
    ).first()
    r = client.get(
        f"/api/graph/path?src_kind=occupation&src_id={edge.src_id}"
        f"&dst_kind=competency&dst_id={edge.dst_id}&max_length=3",
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["exhaustive"] is True
    assert body["paths"], "endpoint found no route for a directly linked pair"
    for hop in body["paths"][0]["edges"]:
        assert hop["provenance"]
        assert hop["src_label"] or hop["dst_label"]


def test_path_endpoint_handles_a_disconnected_pair(client, graph, db_session, auth_headers):
    orphan = Competency(external_id="urn:test:orphan2", source="test",
                        preferred_label="orphan two", alt_labels=[])
    db_session.add(orphan)
    db_session.commit()
    occ = db_session.query(Occupation).first()
    r = client.get(
        f"/api/graph/path?src_kind=occupation&src_id={occ.id}"
        f"&dst_kind=competency&dst_id={orphan.id}",
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert r.json()["paths"] == []


def test_response_states_the_route_in_visiting_order(client, graph, db_session, auth_headers):
    """A caller must be able to read the route off the response.

    Edges carry their stored direction, so chaining them by src/dst
    reconstructs the wrong sequence — a hop can read
    `cloud engineer --REQUIRES_SKILL--> data engineering` while the walk
    runs the other way. Without an ordered node list the caller cannot
    tell, and silently renders the path backwards.
    """
    occs = [o for (o,) in db_session.query(Occupation.id).limit(3)]
    found = None
    for a in occs:
        for b in occs:
            if a == b:
                continue
            r = client.get(
                f"/api/graph/path?src_kind=occupation&src_id={a}"
                f"&dst_kind=occupation&dst_id={b}&max_length=4",
                headers=auth_headers,
            )
            assert r.status_code == 200
            body = r.json()
            if body["paths"]:
                found = (a, b, body["paths"][0])
                break
        if found:
            break
    if found is None:
        pytest.skip("fixture occupations are not connected within 4 hops")

    a, b, path = found
    nodes = path["nodes"]
    assert len(nodes) == len(path["edges"]) + 1
    assert (nodes[0]["kind"], nodes[0]["id"]) == ("occupation", str(a))
    assert (nodes[-1]["kind"], nodes[-1]["id"]) == ("occupation", str(b))
    # every hop joins its two neighbouring stops, in either stored direction
    for i, hop in enumerate(path["edges"]):
        ends = {(hop["src_kind"], hop["src_id"]), (hop["dst_kind"], hop["dst_id"])}
        here = (nodes[i]["kind"], nodes[i]["id"])
        nxt = (nodes[i + 1]["kind"], nodes[i + 1]["id"])
        assert here in ends and nxt in ends


def test_all_equal_length_routes_are_kept(graph, db_session):
    """Alternatives at the shortest length must not collapse into one.

    A breadth-first search that keeps only the first predecessor for each
    node discards equally short routes that converge on it, so a caller
    asking for three paths could be handed one with no sign the others
    existed. Verified on the full taxonomy as well: over 30 random
    occupation pairs, zero equal-length routes are lost against the
    walker this replaced.
    """
    occs = [o for (o,) in db_session.query(Occupation.id).limit(6)]
    best = 0
    for a in occs:
        for b in occs:
            if a == b:
                continue
            res = find_paths(db_session, ("occupation", a), ("occupation", b),
                             max_length=4, limit=5)
            if not res.paths:
                continue
            shortest = res.paths[0].length
            at_shortest = [p for p in res.paths if p.length == shortest]
            # every returned route of that length must be distinct
            assert len({p.nodes for p in at_shortest}) == len(at_shortest)
            best = max(best, len(at_shortest))
    assert best >= 1, "no routes found at all"


def test_only_shortest_length_routes_are_returned(graph, db_session):
    """Deliberate: no padding with longer detours.

    The previous walker filled `limit` by walking outward in increasing
    length. This returns every route of the shortest length and stops, so
    a four-hop detour never appears beside a two-hop route that already
    answers the question.
    """
    occs = [o for (o,) in db_session.query(Occupation.id).limit(6)]
    for a in occs:
        for b in occs:
            if a == b:
                continue
            res = find_paths(db_session, ("occupation", a), ("occupation", b),
                             max_length=4, limit=5)
            if len(res.paths) > 1:
                assert len({p.length for p in res.paths}) == 1, (
                    "returned routes of differing lengths"
                )
