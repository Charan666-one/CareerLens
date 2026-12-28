"""
Phase 2: candidate-to-graph mapping, the skill bridge, and role intelligence.

The bridge is the piece everything else rests on. ESCO describes what people
do, not what they use — it has `cloud technologies` and no `Docker` — so
without a bridge a resume full of tools reaches none of the occupational
graph and every graph answer for that candidate is silently empty.

Several of these lock in defects found during Phase 2:

  many-to-one          `competencies.local_skill_id` was a single foreign
                       key, but ESCO lists `matlab`, `tensorflow` and
                       `openCV` as alternative labels of the one competency
                       `computer vision`. Each write overwrote the last, so
                       of 24 matches only 21 survived. Phase 1's test
                       asserted no local skill linked twice, which passes —
                       it never checked the direction that breaks.

  coverage split       Most ESCO essentials are activities ("apply for
                       research funding"); a resume evidences knowledge.
                       One coverage number reads as "1.6% ready".
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func

from app.db.models import (
    AnalysisState,
    CandidateNode,
    Competency,
    GraphEdge,
    Occupation,
    Skill,
)
from app.services.graph import esco_importer, skill_bridge
from app.services.graph.candidate import (
    REL_HAS_COMPETENCY,
    build_candidate_node,
    candidate_competencies,
)
from app.services.graph.repository import NetworkXGraphRepository
from app.services.graph.role_intelligence import build_role_intelligence

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture()
def local_skills(db_session):
    """Local skill rows named exactly as the shipped curated map keys.

    conftest's `skills` fixture is hand-built and independent of
    data/seed/*.json by design, but the bridge's value is precisely that
    the *shipped* map resolves against the *real* dataset. Building the
    rows from the map file keeps the test deterministic while still
    exercising the real configuration, so a mapping that drifts from the
    taxonomy fails here rather than in production.

    `verilog` is added on purpose: ESCO v1.2.1 has no
    hardware-description-language concept, so it is the unmappable case.
    """
    names = sorted(skill_bridge.load_curated_map()) + ["verilog"]
    for name in names:
        db_session.add(Skill(name=name, aliases=[], category="test",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    return names


@pytest.fixture()
def graph(db_session, local_skills):
    """Imported taxonomy plus local skills, bridged."""
    esco_importer.run_import(db_session, FIXTURE)
    skill_bridge.build_bridge(db_session)
    return db_session


# ------------------------------------------------------------------ bridge


def test_bridge_connects_tools_that_esco_does_not_name(graph):
    """The whole reason the bridge exists.

    `docker` is not an ESCO concept. If it reaches nothing, a devops resume
    reaches nothing.
    """
    docker = graph.query(Skill).filter(Skill.name == "docker").first()
    assert docker is not None, "the seed no longer has docker"

    edge = (
        graph.query(GraphEdge)
        .filter(
            GraphEdge.rel_type == skill_bridge.REL_MAPS_TO,
            GraphEdge.src_kind == "skill",
            GraphEdge.src_id == docker.id,
        )
        .first()
    )
    assert edge is not None, "docker reaches no competency"
    target = graph.query(Competency).get(edge.dst_id)
    assert target.preferred_label == "cloud technologies"


def test_curated_mappings_are_never_marked_verified(graph):
    """Spec rule 7: an editorial judgement must not read as a published fact."""
    curated = (
        graph.query(GraphEdge)
        .filter(GraphEdge.evidence_ref == skill_bridge.EVIDENCE_CURATED)
        .all()
    )
    assert curated, "no curated mappings were written"
    for e in curated:
        assert e.provenance == "curated"
        assert e.verification_status == "unverified"
        assert e.confidence < 1.0


def test_label_matches_are_marked_imported_and_verified(graph):
    """A local skill named exactly as an ESCO concept is the taxonomy's own
    mapping, not an editorial judgement, so it is verified."""
    concept = graph.query(Competency).first()
    graph.add(Skill(name=concept.preferred_label, aliases=[], category="test",
                    market_demand=0.5, avg_learn_weeks=4))
    graph.commit()

    skill_bridge.build_bridge(graph)

    matched = (
        graph.query(GraphEdge)
        .filter(GraphEdge.evidence_ref == skill_bridge.EVIDENCE_MATCHED)
        .all()
    )
    assert matched, "an exact ESCO label did not match"
    for e in matched:
        assert e.provenance == "imported"
        assert e.verification_status == "verified"


def test_several_skills_may_share_one_competency(graph):
    """The regression for the defect that replaced the foreign key.

    A one-to-one column kept only the last writer, losing 3 of 24 links.
    Edges must let every local skill keep its mapping.
    """
    edges = (
        graph.query(GraphEdge)
        .filter(GraphEdge.rel_type == skill_bridge.REL_MAPS_TO)
        .all()
    )
    per_target: dict = {}
    for e in edges:
        per_target.setdefault(e.dst_id, set()).add(e.src_id)

    shared = {k: v for k, v in per_target.items() if len(v) > 1}
    assert shared, "the map no longer exercises the many-to-one case"
    # docker, kubernetes, aws and gcp all file under cloud technologies
    assert max(len(v) for v in shared.values()) >= 3

    # and no skill was dropped on the way
    assert len({e.src_id for e in edges}) == len(edges), "a skill mapped twice"


def test_bridge_is_idempotent(graph):
    before = (
        graph.query(GraphEdge)
        .filter(GraphEdge.rel_type == skill_bridge.REL_MAPS_TO)
        .count()
    )
    skill_bridge.build_bridge(graph)
    after = (
        graph.query(GraphEdge)
        .filter(GraphEdge.rel_type == skill_bridge.REL_MAPS_TO)
        .count()
    )
    assert before == after


def test_unmappable_skills_are_reported_not_hidden(graph):
    """ESCO v1.2.1 has no hardware-description-language concept.

    Leaving `verilog` unmapped is correct; losing track of it is not. A
    wrong mapping would be worse than a missing one, so the importer has to
    say which skills it could not place.
    """
    report = skill_bridge.build_bridge(graph)
    assert "verilog" in report.unmapped
    assert report.total > 0


def test_a_curated_target_that_no_longer_exists_fails_loudly(graph, monkeypatch):
    """A silently shrunken bridge is indistinguishable from a thin resume."""
    monkeypatch.setattr(
        skill_bridge, "load_curated_map", lambda: {"docker": "no such esco concept"}
    )
    with pytest.raises(ValueError, match="not in the imported dataset"):
        skill_bridge.build_bridge(graph)


# --------------------------------------------------------------- candidate


def _profile(db, tool_names: list[str]) -> list[Skill]:
    rows = db.query(Skill).filter(Skill.name.in_(tool_names)).all()
    return rows


@pytest.fixture()
def candidate(graph, test_user):
    tools = _profile(graph, ["docker", "kubernetes", "aws", "react", "pytorch"])
    graph.add(
        AnalysisState(
            user_id=test_user.id,
            profile={
                "primary_domain": "devops",
                "experience_level": "mid-level",
                "extracted_skills": [
                    {"skill_id": str(r.id), "name": r.name, "category": r.category}
                    for r in tools
                ],
            },
        )
    )
    graph.commit()
    return test_user


def test_a_tool_only_resume_reaches_the_occupational_graph(graph, candidate):
    mapping = build_candidate_node(graph, candidate.id)

    assert mapping.mapped > 0, "a resume of tools reached no competency"
    assert mapping.unmapped_skills == []
    labels = {c.preferred_label for c in candidate_competencies(graph, candidate.id)}
    assert "cloud technologies" in labels


def test_tools_sharing_a_competency_are_not_double_counted(graph, candidate):
    """docker, kubernetes and aws all map to `cloud technologies`."""
    mapping = build_candidate_node(graph, candidate.id)
    assert len(mapping.competency_ids) == len(set(mapping.competency_ids))


def test_rebuilding_replaces_rather_than_accumulates(graph, candidate):
    build_candidate_node(graph, candidate.id)
    first = graph.query(GraphEdge).filter(
        GraphEdge.rel_type == REL_HAS_COMPETENCY
    ).count()

    build_candidate_node(graph, candidate.id)
    second = graph.query(GraphEdge).filter(
        GraphEdge.rel_type == REL_HAS_COMPETENCY
    ).count()

    assert first == second
    assert graph.query(CandidateNode).filter(
        CandidateNode.user_id == candidate.id
    ).count() == 1


def test_unbridged_skills_are_counted_on_the_node(graph, test_user):
    """A candidate whose skills all fail to map must not look skill-less."""
    verilog = graph.query(Skill).filter(Skill.name == "verilog").first()
    graph.add(
        AnalysisState(
            user_id=test_user.id,
            profile={"extracted_skills": [{"skill_id": str(verilog.id),
                                           "name": verilog.name}]},
        )
    )
    graph.commit()

    mapping = build_candidate_node(graph, test_user.id)

    assert mapping.mapped == 0
    assert mapping.unmapped_skills == ["verilog"]
    node = graph.query(CandidateNode).filter(CandidateNode.user_id == test_user.id).first()
    assert node.unmapped_skill_count == 1


def test_candidate_edges_are_the_users_own_claim(graph, candidate):
    """From their resume: not published, not a model's guess."""
    build_candidate_node(graph, candidate.id)
    for e in graph.query(GraphEdge).filter(
        GraphEdge.rel_type == REL_HAS_COMPETENCY
    ):
        assert e.provenance == "user_declared"
        assert e.verification_status == "unverified"


def test_candidate_node_is_reachable_in_the_graph(graph, candidate):
    """The point of the node: traversal, which a JSON column cannot do."""
    build_candidate_node(graph, candidate.id)
    node = graph.query(CandidateNode).filter(
        CandidateNode.user_id == candidate.id
    ).first()

    repo = NetworkXGraphRepository.from_db(graph)
    edges = repo.neighbours(("candidate", node.id))

    assert edges, "the candidate node is isolated in the graph"
    assert all(e.rel_type == REL_HAS_COMPETENCY for e in edges)


# -------------------------------------------------------- role intelligence


def test_essential_and_preferred_stay_separate(graph, candidate):
    """The distinction ESCO was chosen for must survive assembly."""
    occ = graph.query(Occupation).filter(
        Occupation.preferred_label == "data scientist"
    ).first()
    intel = build_role_intelligence(graph, occ.id, user_id=candidate.id)

    assert intel is not None
    assert intel.essential, "no essential competencies assembled"
    overlap = {c.id for c in intel.essential} & {c.id for c in intel.preferred}
    assert overlap == set(), "a competency is both essential and preferred"


def test_coverage_is_split_because_one_number_misleads(graph, candidate):
    """Resumes evidence knowledge; most ESCO essentials are activities.

    Reporting a single figure would tell a user they are 1.6% ready for a
    role when the honest claim concerns only the knowledge areas a resume
    can show.
    """
    build_candidate_node(graph, candidate.id)
    occ = graph.query(Occupation).filter(
        Occupation.preferred_label == "data scientist"
    ).first()
    intel = build_role_intelligence(graph, occ.id, user_id=candidate.id)

    assert intel.knowledge_total + intel.activity_total == len(intel.essential)
    assert 0.0 <= intel.coverage <= 1.0
    assert 0.0 <= intel.coverage_knowledge <= 1.0
    assert intel.knowledge_held <= intel.knowledge_total


def test_held_competencies_are_flagged_and_sorted_first(graph, candidate):
    build_candidate_node(graph, candidate.id)
    occ = graph.query(Occupation).filter(
        Occupation.preferred_label == "computer vision engineer"
    ).first()
    intel = build_role_intelligence(graph, occ.id, user_id=candidate.id)

    flags = [c.held_by_candidate for c in intel.essential]
    assert flags == sorted(flags, reverse=True), "held competencies are not first"


def test_related_roles_come_from_the_graph_ranked_by_overlap(graph, candidate):
    occ = graph.query(Occupation).filter(
        Occupation.preferred_label == "data scientist"
    ).first()
    intel = build_role_intelligence(graph, occ.id, user_id=candidate.id)

    assert occ.id not in {r.id for r in intel.related_roles}, "role related to itself"
    counts = [r.shared_competencies for r in intel.related_roles]
    assert counts == sorted(counts, reverse=True)
    assert all(n > 0 for n in counts)


def test_role_intelligence_without_a_user_holds_nothing(graph):
    """Anonymous role lookup must not claim the caller holds anything."""
    occ = graph.query(Occupation).first()
    intel = build_role_intelligence(graph, occ.id, user_id=None)

    assert intel.matched_competency_ids == []
    assert all(not c.held_by_candidate for c in intel.essential)
    assert intel.coverage == 0.0


def test_unknown_role_is_absent_rather_than_empty(graph):
    from uuid import uuid4

    assert build_role_intelligence(graph, uuid4()) is None


# ---------------------------------------------------------------- endpoints


@pytest.fixture()
def api(graph, client):
    return client


def test_role_endpoint_requires_auth(api, graph):
    occ = graph.query(Occupation).first()
    assert api.get(f"/api/roles/{occ.id}").status_code == 401


def test_role_endpoint_returns_the_split_not_one_number(api, graph, auth_headers):
    occ = graph.query(Occupation).filter(
        Occupation.preferred_label == "data scientist"
    ).first()

    r = api.get(f"/api/roles/{occ.id}", headers=auth_headers)

    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "data scientist"
    assert body["essential"] and body["preferred"]
    # the UI must be able to say "n of m knowledge areas", not "1.6% ready"
    for key in ("coverage", "coverage_knowledge", "knowledge_held",
                "knowledge_total", "activity_total"):
        assert key in body
    assert body["knowledge_total"] + body["activity_total"] == len(body["essential"])


def test_unknown_role_is_404(api, auth_headers):
    from uuid import uuid4

    r = api.get(f"/api/roles/{uuid4()}", headers=auth_headers)
    assert r.status_code == 404
    assert r.json()["detail"]["error"] == "not_found"


def test_candidate_endpoint_409s_before_a_profile_exists(api, auth_headers):
    """Matches the pipeline's own prerequisite contract."""
    r = api.get("/api/graph/candidate", headers=auth_headers)

    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["error"] == "state_conflict"
    assert detail["missing_prerequisite"] == "candidate_node"


def test_posting_the_candidate_builds_and_returns_the_position(
    api, graph, candidate, auth_headers
):
    r = api.post("/api/graph/candidate", headers=auth_headers)

    assert r.status_code == 200
    body = r.json()
    assert body["competencies"], "no competencies returned for a tool resume"
    assert "cloud technologies" in {c["label"] for c in body["competencies"]}
    assert body["primary_domain"] == "devops"
    assert all(c["held_by_candidate"] for c in body["competencies"])


def test_path_endpoint_returns_provenance_per_hop(api, graph, auth_headers):
    """A score is assertable; a path with provenance is checkable."""
    edge = (
        graph.query(GraphEdge)
        .filter(GraphEdge.rel_type == "REQUIRES_SKILL")
        .first()
    )

    r = api.get(
        "/api/graph/path",
        params={
            "src_kind": "competency", "src_id": str(edge.dst_id),
            "dst_kind": "occupation", "dst_id": str(edge.src_id),
            "max_length": 3, "limit": 1,
        },
        headers=auth_headers,
    )

    assert r.status_code == 200
    paths = r.json()["paths"]
    assert paths, "no path between an occupation and a competency it requires"
    for hop in paths[0]["edges"]:
        assert hop["provenance"]
        assert hop["verification_status"]
        # a path of bare UUIDs cannot be checked by a reader
        assert hop["src_label"] and hop["dst_label"]


def test_path_endpoint_rejects_an_unknown_node_kind(api, graph, auth_headers):
    from uuid import uuid4

    r = api.get(
        "/api/graph/path",
        params={"src_kind": "wormhole", "src_id": str(uuid4()),
                "dst_kind": "occupation", "dst_id": str(uuid4())},
        headers=auth_headers,
    )
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "invalid_node_kind"


def test_path_endpoint_returns_empty_for_a_disconnected_pair(
    api, graph, auth_headers
):
    """Must not 500 — the Phase 1 crash, now reachable through the API."""
    from uuid import uuid4

    orphan = Competency(external_id=f"urn:test:{uuid4()}", source="test",
                        preferred_label="concept no occupation requires")
    graph.add(orphan)
    graph.commit()
    other = graph.query(Competency).filter(Competency.id != orphan.id).first()

    r = api.get(
        "/api/graph/path",
        params={"src_kind": "competency", "src_id": str(other.id),
                "dst_kind": "competency", "dst_id": str(orphan.id)},
        headers=auth_headers,
    )

    assert r.status_code == 200
    assert r.json()["paths"] == []


# --- regressions from the Phase 2 review (PR #9) ------------------------


def test_get_candidate_reports_unmapped_skills_not_an_empty_list(
    client, graph, test_user, auth_headers
):
    """GET must report unmapped skills, as POST does.

    The names are not stored on the node — only a count — so a GET that
    does not recompute them silently returns []. The UI then hides its
    unmapped-skills notice on every page load after the first, which is
    exactly when a user would look for it.
    """
    rows = _profile(graph, ["docker", "verilog"])
    graph.add(
        AnalysisState(
            user_id=test_user.id,
            profile={
                "extracted_skills": [
                    {"skill_id": str(r.id), "name": r.name} for r in rows
                ]
            },
        )
    )
    graph.commit()

    posted = client.post("/api/graph/candidate", headers=auth_headers)
    assert posted.status_code == 200
    assert posted.json()["unmapped_skills"] == ["verilog"]

    fetched = client.get("/api/graph/candidate", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["unmapped_skills"] == ["verilog"], (
        "GET dropped the unmapped skills that POST reported"
    )


def test_candidate_node_reports_itself_stale_after_the_profile_moves_on(
    client, graph, test_user, auth_headers
):
    """A rebuilt profile leaves the node stale; the API has to say so.

    Uploading a new resume rewrites the profile but does not touch the
    candidate node, so role highlights keep answering from the previous
    resume. Both timestamps exist, so this is detectable rather than
    something the user has to know to re-run.
    """
    rows = _profile(graph, ["docker"])
    state = AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [{"skill_id": str(r.id), "name": r.name} for r in rows]},
        profile_updated_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    graph.add(state)
    graph.commit()

    assert client.post("/api/graph/candidate", headers=auth_headers).status_code == 200
    assert client.get("/api/graph/candidate", headers=auth_headers).json()["stale"] is False

    # a new resume arrives
    state.profile_updated_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    graph.commit()

    assert client.get("/api/graph/candidate", headers=auth_headers).json()["stale"] is True


def test_rebuilding_clears_the_stale_flag(
    client, graph, test_user, auth_headers
):
    """A rebuild must actually clear staleness.

    `built_at` carries a server_default, which fires only on INSERT, so a
    node reused across rebuilds would keep its original timestamp. The
    stale flag would then latch on permanently and the rebuild button
    would appear to do nothing.
    """
    rows = _profile(graph, ["docker"])
    state = AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [{"skill_id": str(r.id), "name": r.name} for r in rows]},
        profile_updated_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
    graph.add(state)
    graph.commit()
    client.post("/api/graph/candidate", headers=auth_headers)

    # a new resume lands, dated now — as a real profile-stage run would be
    state.profile_updated_at = datetime.now(timezone.utc)
    graph.commit()
    assert client.get("/api/graph/candidate", headers=auth_headers).json()["stale"] is True

    client.post("/api/graph/candidate", headers=auth_headers)
    assert client.get("/api/graph/candidate", headers=auth_headers).json()["stale"] is False, (
        "rebuild did not refresh built_at, so the warning never clears"
    )


def test_role_search_finds_a_role_by_its_alternative_title(
    client, graph, auth_headers
):
    """ESCO's preferred title is often not what a person would type.

    `data scientist` carries the alternative label `data expert`, and a
    search for it returned nothing: the predicate rendered as
    `pattern LIKE ANY(alt_labels)`, using the stored labels as patterns.
    Nothing errored — the taxonomy was simply unreachable by most of the
    words people actually use for it.
    """
    from app.db.models import Occupation

    occ = (
        graph.query(Occupation)
        .filter(func.cardinality(Occupation.alt_labels) > 0)
        .first()
    )
    if occ is None:
        pytest.skip("fixture has no alternative labels")
    alt = occ.alt_labels[0]

    r = client.get(f"/api/roles?q={alt}", headers=auth_headers)
    assert r.status_code == 200
    assert any(row["id"] == str(occ.id) for row in r.json()), (
        f"searching for the alternative title {alt!r} did not find {occ.preferred_label!r}"
    )
