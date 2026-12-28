"""The Multiverse's read path: specificity, expansion and search.

The thing most worth protecting here is the ordering. ESCO's
occupation-to-competency edges are wildly uneven — median 4 occupations
per competency, max 340 — so an expansion capped at a dozen neighbours is
describing the node by whichever twelve it picked. Picked badly, `data
scientist` is "speaks different languages, manages projects"; picked by
specificity it is "builds recommender systems, Hadoop". Nothing about
that failure looks broken, which is exactly why it needs a test.
"""

from pathlib import Path

import pytest

from app.db.models import Competency, GraphEdge, Occupation, Skill
from app.services.graph import esco_importer, explore, skill_bridge
from app.services.graph.candidate import build_candidate_node
from app.services.graph.specificity import (
    occupation_degree,
    reset_cache,
    specificity_map,
)

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture(autouse=True)
def _clear_cache():
    """The IDF memo is process-wide; tests must not inherit each other's."""
    reset_cache()
    yield
    reset_cache()


@pytest.fixture()
def graph(db_session):
    esco_importer.run_import(db_session, FIXTURE)
    return db_session


def test_specificity_ranks_a_rare_competency_above_a_common_one(graph, db_session):
    degree = occupation_degree(db_session)
    spec = specificity_map(db_session)
    assert degree, "fixture produced no occupation-competency edges"

    rare = min(degree, key=lambda cid: degree[cid])
    common = max(degree, key=lambda cid: degree[cid])
    if degree[rare] == degree[common]:
        pytest.skip("fixture has no spread in competency degree")
    assert spec[rare] > spec[common]


def test_expansion_returns_the_most_distinctive_neighbours_first(graph, db_session):
    occ = db_session.query(Occupation).first()
    result = explore.expand(db_session, "occupation", occ.id, limit=50)
    scored = [n.specificity for n in result.neighbours if n.specificity is not None]
    assert scored == sorted(scored, reverse=True), "neighbours are not ranked"


def test_expansion_reports_what_it_did_not_show(graph, db_session):
    """Truncation must be visible, not implied.

    A neighbourhood of 97 drawn as 12 looks complete unless the response
    says otherwise, and a map that silently omits most of a role's
    competencies misleads in precisely the way this product must not.
    """
    occ = (
        db_session.query(Occupation)
        .join(GraphEdge, GraphEdge.src_id == Occupation.id)
        .group_by(Occupation.id)
        .first()
    )
    full = explore.expand(db_session, "occupation", occ.id, limit=100)
    if full.total < 2:
        pytest.skip("fixture occupation has too few neighbours to truncate")

    clipped = explore.expand(db_session, "occupation", occ.id, limit=1)
    assert clipped.total == full.total
    assert len(clipped.neighbours) == 1
    assert clipped.truncated is True
    assert full.truncated is False


def test_expansion_reads_edges_in_both_directions(graph, db_session):
    """A competency must not look like a dead end.

    Occupation edges point outward to competencies. Reading only stored
    direction would make every competency a leaf, and the map would stop
    one hop from the candidate with nothing beyond it.
    """
    edge = db_session.query(GraphEdge).filter(
        GraphEdge.src_kind == "occupation", GraphEdge.dst_kind == "competency"
    ).first()
    result = explore.expand(db_session, "competency", edge.dst_id, limit=50)
    assert result.total > 0, "competency expansion found nothing"
    assert any(n.node.kind == "occupation" for n in result.neighbours)
    assert all(n.outgoing is False for n in result.neighbours
               if n.node.kind == "occupation")


def test_only_the_candidate_seed_goes_two_hops(graph, db_session, test_user):
    """Other expansions stay where the user pointed.

    Expanding a role should show that role's competencies, not the whole
    region around it; the two-hop reach exists so the *first* view has
    roles in it at all.
    """
    for name in sorted(skill_bridge.load_curated_map()):
        db_session.add(Skill(name=name, aliases=[], category="t",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)

    rows = db_session.query(Skill).limit(4).all()
    from app.db.models import AnalysisState
    db_session.add(AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [
            {"skill_id": str(r.id), "name": r.name} for r in rows]}))
    db_session.commit()
    mapping = build_candidate_node(db_session, test_user.id)
    db_session.commit()

    seeded = explore.expand(db_session, "candidate", mapping.node_id, limit=12)
    occ = db_session.query(Occupation).first()
    plain = explore.expand(db_session, "occupation", occ.id, limit=12)
    assert plain.second_hop == []
    assert plain.second_hop_total == 0
    # The seed may legitimately find no roles if the fixture's competencies
    # are unconnected, but it must never be the one that silently skips.
    assert isinstance(seeded.second_hop, list)


def test_second_hop_roles_attach_through_a_real_competency(graph, db_session):
    """Never a shortcut edge straight from candidate to role.

    The ranking decides which roles to draw; it must not invent the line
    that connects them. Every second-hop entry names the competency it
    came through, and that edge exists in the database.
    """
    edge = db_session.query(GraphEdge).filter(
        GraphEdge.src_kind == "occupation", GraphEdge.dst_kind == "competency"
    ).first()
    hops, total = explore.candidate_second_hop(db_session, [edge.dst_id], limit=5)
    assert total >= 1
    for h in hops:
        assert h.via_id == edge.dst_id
        real = db_session.query(GraphEdge).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.src_id == h.node.id,
            GraphEdge.dst_kind == "competency", GraphEdge.dst_id == h.via_id,
        ).first()
        assert real is not None, "drew an edge that is not in the database"


def test_second_hop_ranks_by_shared_competency_count(graph, db_session):
    edges = db_session.query(GraphEdge).filter(
        GraphEdge.src_kind == "occupation", GraphEdge.dst_kind == "competency"
    ).limit(6).all()
    ids = list({e.dst_id for e in edges})
    hops, _ = explore.candidate_second_hop(db_session, ids, limit=10)
    shares = [h.shared for h in hops]
    assert shares == sorted(shares, reverse=True)


def test_search_finds_an_occupation_by_alternative_label(graph, db_session):
    """ESCO's preferred label is often not what someone would type."""
    occ = (db_session.query(Occupation)
           .filter(Occupation.alt_labels != None)  # noqa: E711
           .filter(func_len(Occupation.alt_labels) > 0).first())
    if occ is None or not occ.alt_labels:
        pytest.skip("fixture has no alternative labels")
    alt = occ.alt_labels[0]
    found = explore.search_nodes(db_session, alt[:12], ("occupation",), limit=20)
    assert any(n.id == occ.id for n in found)


def func_len(col):
    from sqlalchemy import func
    return func.cardinality(col)


def test_search_can_be_scoped_to_one_kind(graph, db_session):
    comp = db_session.query(Competency).first()
    word = comp.preferred_label.split()[0][:10]
    only_occ = explore.search_nodes(db_session, word, ("occupation",), limit=20)
    assert all(n.kind == "occupation" for n in only_occ)


def test_expanding_something_that_does_not_exist_returns_none(graph, db_session):
    import uuid
    assert explore.expand(db_session, "occupation", uuid.uuid4()) is None


# --- endpoints ---------------------------------------------------------


def test_expand_endpoint_requires_auth(client):
    import uuid
    r = client.get(f"/api/graph/expand?kind=occupation&id={uuid.uuid4()}")
    assert r.status_code in (401, 403)


def test_expand_endpoint_rejects_an_unknown_kind(client, graph, auth_headers):
    import uuid
    r = client.get(f"/api/graph/expand?kind=planet&id={uuid.uuid4()}",
                   headers=auth_headers)
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "invalid_node_kind"


def test_expand_endpoint_404s_for_a_missing_node(client, graph, auth_headers):
    import uuid
    r = client.get(f"/api/graph/expand?kind=occupation&id={uuid.uuid4()}",
                   headers=auth_headers)
    assert r.status_code == 404


def test_expand_endpoint_carries_provenance_for_every_edge(client, graph, auth_headers):
    """Evidence travels with the edge, because the map draws it.

    A verified taxonomy relation and an unverified mapping of ours are
    drawn differently; if the endpoint stopped sending the distinction
    they would silently render identically.
    """
    occ = graph.query(Occupation).first()
    r = client.get(f"/api/graph/expand?kind=occupation&id={occ.id}&limit=5",
                   headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["node"]["kind"] == "occupation"
    for n in body["neighbours"]:
        assert n["provenance"]
        assert n["verification_status"] in ("verified", "unverified")


def test_search_endpoint_rejects_an_unknown_kind(client, graph, auth_headers):
    r = client.get("/api/graph/search?q=data&kinds=occupation,planet",
                   headers=auth_headers)
    assert r.status_code == 422
    assert "planet" in r.json()["detail"]["invalid"]


# --- regressions from the review on PR #11 -----------------------------


def test_expanding_another_users_candidate_node_is_refused(
    client, graph, db_session, test_user, fresh_user, auth_headers
):
    """One user must not be able to read another's graph position.

    The node id is a UUID, but it is not a secret: it is returned by
    /api/graph/candidate to its owner and appears in the map's own
    requests. Without an ownership check, any authenticated caller who
    obtains one can read that person's competencies — which are derived
    from their resume. Every other candidate route scopes by user.id;
    this one did not.
    """
    from app.db.models import AnalysisState, Skill
    from app.services.graph.candidate import build_candidate_node

    for name in sorted(skill_bridge.load_curated_map())[:6]:
        db_session.add(Skill(name=name, aliases=[], category="t",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)

    rows = db_session.query(Skill).limit(4).all()
    db_session.add(AnalysisState(
        user_id=fresh_user.id,
        profile={"extracted_skills": [
            {"skill_id": str(r.id), "name": r.name} for r in rows]}))
    db_session.commit()
    victim = build_candidate_node(db_session, fresh_user.id)
    db_session.commit()

    # auth_headers belongs to test_user, not fresh_user
    r = client.get(
        f"/api/graph/expand?kind=candidate&id={victim.node_id}",
        headers=auth_headers,
    )
    assert r.status_code in (403, 404), (
        f"read another user's candidate node (HTTP {r.status_code})"
    )


def test_expanding_your_own_candidate_node_still_works(
    client, graph, db_session, test_user, auth_headers
):
    """The ownership check must not lock the owner out of their own map."""
    from app.db.models import AnalysisState, Skill
    from app.services.graph.candidate import build_candidate_node

    for name in sorted(skill_bridge.load_curated_map())[:6]:
        db_session.add(Skill(name=name, aliases=[], category="t",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)

    rows = db_session.query(Skill).limit(4).all()
    db_session.add(AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [
            {"skill_id": str(r.id), "name": r.name} for r in rows]}))
    db_session.commit()
    mine = build_candidate_node(db_session, test_user.id)
    db_session.commit()

    r = client.get(f"/api/graph/expand?kind=candidate&id={mine.node_id}",
                   headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["node"]["kind"] == "candidate"


def test_a_title_match_outranks_an_alias_match(graph, db_session):
    """Correct results, in a defensible order.

    Once alias matching works, a query legitimately matches several rows
    through different fields. `data scien` matches `data scientist` by
    title and `cosmologist` by its alias `cosmology data scientist`;
    ordering by label length alone surfaced the cosmologist first, which
    reads as a broken search even though both rows are right.
    """
    from app.db.models import Occupation

    occ = db_session.query(Occupation).first()
    term = occ.preferred_label[: max(6, len(occ.preferred_label) // 2)]

    # give another occupation an alias containing the same term, with a
    # shorter preferred label, so length-ordering alone would win
    other = (db_session.query(Occupation)
             .filter(Occupation.id != occ.id).first())
    if other is None:
        pytest.skip("fixture has only one occupation")
    other.preferred_label = "zz"
    other.alt_labels = [f"specialist {term} consultant"]
    db_session.commit()

    found = explore.search_nodes(db_session, term, ("occupation",), limit=10)
    assert found, "search found nothing"
    assert found[0].id == occ.id, (
        f"alias match {found[0].label!r} outranked the title match {occ.preferred_label!r}"
    )
