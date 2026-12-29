"""Routes to a target role, and the counterfactual.

Two failures shaped this module and both are pinned here, because each
produced advice that looked structured and was nonsense.

Ranking stepping stones by how little they cost recommends a bricklayer
on the way to artificial intelligence engineer: bricklayer needs one
knowledge area the candidate lacks, so it is the cheapest possible first
step, and reaching it closes nothing at all.

Ranking by closure alone recommends a 3D modeller, "closing" 37 gaps
that turn out to be COBOL, Common Lisp, Erlang and Haskell — ESCO
attaches a long programming-language list to many ICT occupations, so
any two of them overlap on a list that distinguishes neither.
"""

from pathlib import Path

import pytest

from app.db.models import AnalysisState, Competency, GraphEdge, Occupation, Skill
from app.services.graph import esco_importer, pathways, skill_bridge
from app.services.graph.candidate import build_candidate_node
from app.services.graph.discovery import candidate_competencies
from app.services.graph.specificity import reset_cache

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_cache()
    yield
    reset_cache()


@pytest.fixture()
def candidate(db_session, test_user):
    esco_importer.run_import(db_session, FIXTURE)
    for name in sorted(skill_bridge.load_curated_map()):
        db_session.add(Skill(name=name, aliases=[], category="t",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)
    rows = db_session.query(Skill).limit(6).all()
    db_session.add(AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [
            {"skill_id": str(r.id), "name": r.name} for r in rows]}))
    db_session.commit()
    mapping = build_candidate_node(db_session, test_user.id)
    db_session.commit()
    return mapping


def _target(db):
    """An occupation with knowledge requirements to aim at."""
    kinds = dict(db.query(Competency.id, Competency.concept_kind))
    for occ in db.query(Occupation):
        knows = [
            d for (d,) in db.query(GraphEdge.dst_id).filter(
                GraphEdge.src_kind == "occupation", GraphEdge.src_id == occ.id,
                GraphEdge.dst_kind == "competency")
            if kinds.get(d) == "knowledge"
        ]
        if knows:
            return occ
    return None


def test_a_direct_route_is_always_offered(candidate, db_session):
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    result = pathways.build_pathways(db_session, held, occ.id)
    assert result is not None
    assert result.routes and result.routes[0].kind == "direct"
    assert result.routes[0].steps[-1].occupation_id == occ.id


def test_every_route_ends_at_the_target(candidate, db_session):
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    result = pathways.build_pathways(db_session, held, occ.id, limit=5)
    for route in result.routes:
        assert route.steps[-1].occupation_id == occ.id
        assert route.steps[-1].remaining_after == 0


def test_a_stepping_stone_must_close_part_of_the_gap(candidate, db_session):
    """The bricklayer rule.

    A stone that teaches nothing toward the target is the cheapest
    possible first step and completely useless, which is exactly how it
    wins when cost is the only criterion.
    """
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    result = pathways.build_pathways(db_session, held, occ.id, limit=5)
    for route in result.routes:
        if route.kind != "staged":
            continue
        stone = route.steps[0]
        assert stone.gained, (
            f"{stone.title!r} was offered as a stepping stone while closing "
            "nothing toward the target"
        )
        assert stone.remaining_after < len(result.direct_missing), (
            "a stepping stone left as much to learn as going direct"
        )


def test_a_stepping_stone_must_resemble_the_target(candidate, db_session):
    """The 3D modeller rule.

    Closure alone is satisfied by any role sharing ESCO's programming
    language list, which distinguishes nothing.
    """
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    result = pathways.build_pathways(db_session, held, occ.id, limit=5)
    all_comp = pathways._all_competencies(db_session)
    import math
    total = db_session.query(Occupation).count() or 1
    from app.services.graph.specificity import occupation_degree
    idf = {c: math.log(total / max(d, 1)) for c, d in occupation_degree(db_session).items()}

    def sim(a, b):
        ma = sum(idf.get(c, 0) ** 2 for c in all_comp.get(a, ()))
        mb = sum(idf.get(c, 0) ** 2 for c in all_comp.get(b, ()))
        smaller = min(ma, mb)
        if not smaller:
            return 0.0
        return sum(idf.get(c, 0) ** 2 for c in all_comp[a] & all_comp[b]) / smaller

    for route in result.routes:
        if route.kind != "staged":
            continue
        assert sim(route.steps[0].occupation_id, occ.id) >= pathways.MIN_TARGET_SIMILARITY


def test_effort_never_invents_a_learn_time(candidate, db_session):
    """ESCO publishes no effort data, so the unknown part stays unknown."""
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    result = pathways.build_pathways(db_session, held, occ.id, limit=5)
    for route in result.routes:
        for step in route.steps:
            assert step.effort.estimated <= step.effort.missing
            if step.effort.estimated == 0:
                assert step.effort.weeks == 0


def test_an_unknown_target_returns_none(candidate, db_session):
    import uuid
    held = candidate_competencies(db_session, candidate.node_id)
    assert pathways.build_pathways(db_session, held, uuid.uuid4()) is None


def test_a_simulation_shrinks_the_gap_and_says_it_is_simulated(
    candidate, db_session
):
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    before = pathways.build_pathways(db_session, held, occ.id)
    assert before.simulated is False
    assert before.simulated_competencies == []

    missing_id = next(
        d for (d,) in db_session.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.src_id == occ.id,
            GraphEdge.dst_kind == "competency")
        if d not in held
    )
    after = pathways.build_pathways(
        db_session, held | {missing_id}, occ.id, simulated={missing_id}
    )
    assert after.simulated is True
    assert after.simulated_competencies, "simulation did not name what it assumed"
    assert len(after.direct_missing) <= len(before.direct_missing)


def test_a_simulation_writes_nothing(candidate, db_session):
    """A 'what if' must leave no trace in the user's real position."""
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    missing_id = next(
        d for (d,) in db_session.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.src_id == occ.id,
            GraphEdge.dst_kind == "competency")
        if d not in held
    )
    pathways.build_pathways(db_session, held | {missing_id}, occ.id,
                            simulated={missing_id})
    assert candidate_competencies(db_session, candidate.node_id) == held


# --- endpoints ---------------------------------------------------------


def test_pathways_requires_a_graph_position(client, db_session, auth_headers):
    esco_importer.run_import(db_session, FIXTURE)
    db_session.commit()
    occ = db_session.query(Occupation).first()
    r = client.get(f"/api/pathways?target_id={occ.id}", headers=auth_headers)
    assert r.status_code == 409


def test_simulate_rejects_a_competency_that_does_not_exist(
    client, candidate, db_session, auth_headers
):
    import uuid
    occ = _target(db_session)
    r = client.post("/api/pathways/simulate", headers=auth_headers, json={
        "target_id": str(occ.id), "add_competency_ids": [str(uuid.uuid4())]})
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "unknown_competency"


def test_simulate_response_marks_itself(client, candidate, db_session, auth_headers):
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    missing_id = next(
        d for (d,) in db_session.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.src_id == occ.id,
            GraphEdge.dst_kind == "competency")
        if d not in held
    )
    r = client.post("/api/pathways/simulate", headers=auth_headers, json={
        "target_id": str(occ.id), "add_competency_ids": [str(missing_id)]})
    assert r.status_code == 200
    body = r.json()
    assert body["simulated"] is True
    assert body["simulated_competencies"], (
        "a simulated response that does not name its assumptions cannot be "
        "distinguished from fact by any client"
    )


def test_pathway_endpoints_require_auth(client, candidate, db_session):
    occ = _target(db_session)
    assert client.get(f"/api/pathways?target_id={occ.id}").status_code in (401, 403)
    assert client.post("/api/pathways/simulate", json={
        "target_id": str(occ.id)}).status_code in (401, 403)


def test_gaps_count_required_knowledge_only(candidate, db_session):
    """The same role must not have two different sizes.

    Gaps were counted over every imported knowledge link, essential and
    optional alike, while the role panel counts essentials. On the real
    taxonomy that is not a rounding difference: artificial intelligence
    engineer has 19 essential knowledge areas and 64 including optional
    ones, database designer 11 against 78. A user comparing the two
    screens saw contradictory numbers, and every route looked several
    times more daunting than it is.
    """
    occ = _target(db_session)
    held = candidate_competencies(db_session, candidate.node_id)
    result = pathways.build_pathways(db_session, held, occ.id, limit=5)

    kinds = dict(db_session.query(Competency.id, Competency.concept_kind))
    essential = {
        d
        for (d, rel) in db_session.query(GraphEdge.dst_id, GraphEdge.rel_type).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.src_id == occ.id,
            GraphEdge.dst_kind == "competency", GraphEdge.provenance == "imported")
        if rel == "REQUIRES_SKILL" and kinds.get(d) == "knowledge"
    }
    expected = len(essential - held)
    assert len(result.direct_missing) == expected, (
        f"pathways reported {len(result.direct_missing)} gaps where the role's "
        f"essential knowledge implies {expected}"
    )
