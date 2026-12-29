"""Discovery: which roles are suggested, in which band, and why.

The test that matters most here is the anchor rule. Scored on alignment
alone, a devops profile returns *marine engineering technician* and
*hydropower technician* — real edges, meaningless suggestions, reached
through two competencies that 32 and 46 occupations share. Nothing about
that failure looks broken from the outside, which is exactly why it needs
a test rather than an eyeball.
"""

from pathlib import Path

import pytest

from app.db.models import (
    AnalysisState,
    Competency,
    GraphEdge,
    Occupation,
    RecommendationFeature,
    Skill,
)
from app.services.graph import discovery, esco_importer, skill_bridge
from app.services.graph.candidate import build_candidate_node
from app.services.graph.explain import build_explanation
from app.services.graph.specificity import reset_cache

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_cache()
    yield
    reset_cache()


@pytest.fixture()
def candidate(db_session, test_user):
    """A bridged graph with a candidate holding several competencies."""
    esco_importer.run_import(db_session, FIXTURE)
    for name in sorted(skill_bridge.load_curated_map()):
        db_session.add(Skill(name=name, aliases=[], category="t",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)

    # Pick the skills that actually bridge into the fixture's occupations
    # rather than the first few alphabetically. Taking an arbitrary slice
    # gave a candidate who shared nothing, so the endpoint tests skipped
    # themselves — which looks like passing and tests nothing.
    wanted = {
        d
        for (d,) in db_session.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.dst_kind == "competency"
        )
    }
    bridging = [
        src
        for (src, dst) in db_session.query(GraphEdge.src_id, GraphEdge.dst_id).filter(
            GraphEdge.rel_type == skill_bridge.REL_MAPS_TO
        )
        if dst in wanted
    ]
    rows = db_session.query(Skill).filter(Skill.id.in_(bridging)).all()
    assert rows, "fixture produced no skills that reach any occupation"
    db_session.add(AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [
            {"skill_id": str(r.id), "name": r.name} for r in rows]}))
    db_session.commit()
    mapping = build_candidate_node(db_session, test_user.id)
    db_session.commit()
    return mapping


def test_a_suggestion_needs_more_than_one_shared_competency(candidate, db_session):
    """One shared competency is a coincidence, not a direction."""
    result = discovery.discover(db_session, candidate.node_id)
    for s in result.all():
        assert len(s.shared_ids) >= discovery.MIN_SHARED


def test_far_band_suggestions_rest_on_an_uncommon_competency(candidate, db_session):
    """The rule that stops the far band filling with noise.

    Without it, a devops profile is told it could be a marine engineering
    technician because both involve "data mining" — a competency 32
    occupations share.
    """
    result = discovery.discover(db_session, candidate.node_id)
    for s in result.unexpected:
        assert s.anchor_degree <= discovery.ANCHOR_MAX_DEGREE, (
            f"{s.title!r} reached the far band on a competency wanted by "
            f"{s.anchor_degree} roles"
        )


def test_unanchored_cross_field_roles_are_counted_not_hidden(candidate, db_session):
    """Dropping has to be visible, so an empty band reads honestly.

    A band that is empty because nothing qualified is a different
    statement from one that is empty because nothing was found, and the
    user is owed the difference.
    """
    result = discovery.discover(db_session, candidate.node_id)
    assert result.dropped_unanchored >= 0
    assert result.considered >= len(result.all())


def test_bands_are_ordered_by_novelty(candidate, db_session):
    result = discovery.discover(db_session, candidate.node_id)
    for s in result.closely_related:
        assert s.novelty < discovery.CLOSE_MAX_NOVELTY
    for s in result.adjacent:
        assert discovery.CLOSE_MAX_NOVELTY <= s.novelty < discovery.ADJACENT_MAX_NOVELTY
    for s in result.unexpected:
        assert s.novelty >= discovery.ADJACENT_MAX_NOVELTY


def test_alignment_weights_distinctive_competencies_above_common_ones(
    candidate, db_session, test_user
):
    """Two roles sharing the same number of competencies must not tie.

    Counting is the naive scoring and it is wrong: a role wanting
    "use different communication channels", which 340 occupations share,
    would rank level with one wanting "deep learning", which 2 do. The
    property is asserted directly rather than inferred from whatever the
    fixture happens to produce.
    """
    held = discovery.candidate_competencies(db_session, candidate.node_id)
    assert len(held) >= 2

    by_degree = sorted(
        held, key=lambda c: db_session.query(GraphEdge).filter(
            GraphEdge.dst_kind == "competency", GraphEdge.dst_id == c,
            GraphEdge.src_kind == "occupation").count()
    )
    rare, common = by_degree[0], by_degree[-1]

    # Make `common` genuinely common by attaching it to many occupations,
    # so the two differ in specificity rather than only in name.
    filler = [
        Occupation(external_id=f"urn:test:filler:{i}", source="test",
                   preferred_label=f"filler {i}", alt_labels=[], isco_group="9999")
        for i in range(12)
    ]
    db_session.add_all(filler)
    db_session.flush()
    for f in filler:
        db_session.add(GraphEdge(
            src_kind="occupation", src_id=f.id, dst_kind="competency",
            dst_id=common, rel_type="REQUIRES_SKILL", weight=1.0,
            provenance="imported", evidence_ref="test", confidence=1.0,
            verification_status="verified"))

    # Two probe roles, each sharing exactly two competencies with the
    # candidate: one via the rare competency, one via the common one.
    other = by_degree[1]
    probes = {}
    for name, pair in (("rare", (rare, other)), ("common", (common, other))):
        o = Occupation(external_id=f"urn:test:probe:{name}", source="test",
                       preferred_label=f"probe {name}", alt_labels=[],
                       isco_group="9998")
        db_session.add(o); db_session.flush()
        for c in pair:
            db_session.add(GraphEdge(
                src_kind="occupation", src_id=o.id, dst_kind="competency",
                dst_id=c, rel_type="REQUIRES_SKILL", weight=1.0,
                provenance="imported", evidence_ref="test", confidence=1.0,
                verification_status="verified"))
        probes[name] = o.id
    db_session.commit()
    reset_cache()

    result = discovery.discover(db_session, candidate.node_id, per_band=25)
    scores = {s.occupation_id: s for s in result.all()}
    rare_s, common_s = scores.get(probes["rare"]), scores.get(probes["common"])
    assert rare_s and common_s, "probe roles did not surface"
    assert len(rare_s.shared_ids) == len(common_s.shared_ids) == 2
    assert rare_s.alignment > common_s.alignment, (
        "equal overlap scored equally — alignment is counting, not weighting"
    )


def test_no_suggestions_when_the_candidate_holds_almost_nothing(db_session, test_user):
    esco_importer.run_import(db_session, FIXTURE)
    db_session.commit()
    from app.db.models import CandidateNode
    node = CandidateNode(user_id=test_user.id)
    db_session.add(node)
    db_session.commit()
    result = discovery.discover(db_session, node.id)
    assert result.all() == []


def test_feasibility_is_measured_against_knowledge_only(candidate, db_session):
    """A resume evidences what you know, not what you have done.

    Measuring against every essential would report a well-suited
    candidate as a few percent ready, because most ESCO essentials are
    activities.
    """
    result = discovery.discover(db_session, candidate.node_id)
    for s in result.all():
        assert 0.0 <= s.feasibility <= 1.0
        if s.knowledge_total:
            assert s.feasibility == pytest.approx(
                s.knowledge_held / s.knowledge_total
            )


# --- endpoints ---------------------------------------------------------


def test_discovery_endpoint_persists_the_features_it_ranked_on(
    client, candidate, db_session, test_user, auth_headers
):
    """The numbers must survive, so `explain` cannot drift from them."""
    r = client.post("/api/discovery?per_band=3", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    stored = db_session.query(RecommendationFeature).filter(
        RecommendationFeature.user_id == test_user.id
    ).all()
    returned = body["closely_related"] + body["adjacent"] + body["unexpected"]
    assert len(stored) == len(returned)
    by_id = {str(row.id): row for row in stored}
    for s in returned:
        row = by_id[s["id"]]
        assert row.alignment == pytest.approx(s["alignment"])
        assert row.novelty == pytest.approx(s["novelty"])
        assert row.anchor_degree == s["anchor_degree"]


def test_discovery_requires_a_graph_position(client, db_session, auth_headers):
    esco_importer.run_import(db_session, FIXTURE)
    db_session.commit()
    r = client.post("/api/discovery", headers=auth_headers)
    assert r.status_code == 409
    assert r.json()["detail"]["missing_prerequisite"] == "candidate_node"


def test_explain_reports_the_stored_numbers(client, candidate, auth_headers):
    r = client.post("/api/discovery?per_band=3", headers=auth_headers)
    all_s = sum((r.json()[b] for b in
                 ("closely_related", "adjacent", "unexpected")), [])
    if not all_s:
        pytest.skip("fixture produced no suggestions")
    s = all_s[0]
    e = client.get(f"/api/discovery/{s['id']}/explain", headers=auth_headers)
    assert e.status_code == 200
    body = e.json()
    assert body["features"]["alignment"] == pytest.approx(s["alignment"])
    assert body["reasons"], "an explanation with no reasons explains nothing"
    for c in body["shared"]:
        assert c["wanted_by_roles"] >= 1


def test_explain_refuses_another_users_suggestion(
    client, candidate, db_session, test_user, fresh_user, auth_headers
):
    """A suggestion is derived from someone's resume."""
    r = client.post("/api/discovery?per_band=2", headers=auth_headers)
    all_s = sum((r.json()[b] for b in
                 ("closely_related", "adjacent", "unexpected")), [])
    if not all_s:
        pytest.skip("fixture produced no suggestions")
    from tests.conftest import _auth_headers_for
    other = _auth_headers_for(fresh_user)
    e = client.get(f"/api/discovery/{all_s[0]['id']}/explain", headers=other)
    assert e.status_code == 404


def test_explain_404s_for_an_unknown_suggestion(client, candidate, auth_headers):
    import uuid
    e = client.get(f"/api/discovery/{uuid.uuid4()}/explain", headers=auth_headers)
    assert e.status_code == 404


def test_explanation_does_not_call_a_common_competency_distinctive(
    client, candidate, db_session, auth_headers
):
    """The claim must match the number.

    The anchor rule gates only the far band, so a closely-related
    suggestion can rest on a competency dozens of roles want. Calling
    that "distinctive" is an overclaim, and it is the kind a reader
    cannot check without going and counting.
    """
    r = client.post("/api/discovery?per_band=5", headers=auth_headers)
    all_s = sum((r.json()[b] for b in
                 ("closely_related", "adjacent", "unexpected")), [])
    assert all_s, "no suggestions to inspect"
    for s in all_s:
        e = client.get(f"/api/discovery/{s['id']}/explain", headers=auth_headers)
        body = e.json()
        text = " ".join(body["reasons"]).lower()
        if s["anchor_degree"] > discovery.ANCHOR_MAX_DEGREE:
            assert "distinctive" not in text and "uncommon enough" not in text, (
                f"{s['title']!r} anchors on a competency wanted by "
                f"{s['anchor_degree']} roles but the explanation calls it distinctive"
            )


# --- regressions from the review on PR #13 -----------------------------


def _add_noise_roles(db, held, common_competency, n=14):
    """Roles reachable only through a competency most roles want.

    The fixture has three occupations, so the conditions this suite needs
    — bands filling while unanchored roles remain, and an anchor in the
    middle of the degree range — cannot occur in it. They are built here
    rather than left untested: both bugs were measured on the full
    taxonomy and would pass unnoticed against the fixture alone.
    """
    made = []
    for i in range(n):
        o = Occupation(external_id=f"urn:test:noise:{i}", source="test",
                       preferred_label=f"noise role {i}", alt_labels=[],
                       isco_group="9990")
        db.add(o); db.flush()
        for c in list(held)[:2]:
            db.add(GraphEdge(
                src_kind="occupation", src_id=o.id, dst_kind="competency",
                dst_id=c, rel_type="REQUIRES_SKILL", weight=1.0,
                provenance="imported", evidence_ref="test", confidence=1.0,
                verification_status="verified"))
        # Unrelated competencies of its own, so the role sits far from the
        # candidate's core in competency space. Without these it overlaps
        # the core perfectly and lands in the near band, never reaching
        # the anchor rule this is meant to exercise.
        for j in range(10):
            own = Competency(
                external_id=f"urn:test:own:{i}:{j}", source="test",
                preferred_label=f"own competency {i}-{j}", alt_labels=[],
                concept_kind="knowledge")
            db.add(own); db.flush()
            db.add(GraphEdge(
                src_kind="occupation", src_id=o.id, dst_kind="competency",
                dst_id=own.id, rel_type="REQUIRES_SKILL", weight=1.0,
                provenance="imported", evidence_ref="test", confidence=1.0,
                verification_status="verified"))
        made.append(o.id)
    # Make *both* shared competencies common, so the noise roles have no
    # distinctive link at all and must be rejected. Bulking only one left
    # them anchored on the other at degree 9 — comfortably inside the
    # threshold — and nothing was dropped.
    for idx, c in enumerate(list(held)[:2]):
        for i in range(25):
            o = Occupation(
                external_id=f"urn:test:bulk:{idx}:{i}", source="test",
                preferred_label=f"bulk {idx}-{i}", alt_labels=[],
                isco_group="9991")
            db.add(o); db.flush()
            db.add(GraphEdge(
                src_kind="occupation", src_id=o.id, dst_kind="competency",
                dst_id=c, rel_type="REQUIRES_SKILL", weight=1.0,
                provenance="imported", evidence_ref="test", confidence=1.0,
                verification_status="verified"))
    db.commit()
    return made


def test_dropped_count_does_not_depend_on_how_many_are_shown(
    candidate, db_session
):
    """The count must describe the data, not the page size.

    Classification stopped once every band was full, so roles rejected
    later were never counted. Measured on the full taxonomy the same
    profile reported 0 set aside at per_band=2 and 21 at per_band=5 —
    and 0 reads as "nothing was filtered", the opposite of the truth.
    """
    held = discovery.candidate_competencies(db_session, candidate.node_id)
    assert len(held) >= 2
    _add_noise_roles(db_session, held, list(held)[0], n=8)
    reset_cache()

    dropped = {}
    considered = {}
    for pb in (1, 2, 5, 25):
        r = discovery.discover(db_session, candidate.node_id, per_band=pb)
        dropped[pb] = r.dropped_unanchored
        considered[pb] = r.considered
    assert max(dropped.values()) > 0, "test did not create anything to drop"
    assert len(set(dropped.values())) == 1, (
        f"dropped_unanchored varies with per_band: {dropped}"
    )
    assert len(set(considered.values())) == 1, considered


def test_explanation_says_wanted_not_required(
    client, candidate, db_session, auth_headers
):
    """ESCO marks a relation essential or optional, and degree counts both.

    2,097 competencies in v1.2.1 are only ever *preferred*, never
    required, so "required by N occupations" is simply false for them.
    The mid-range anchor that triggers that wording is constructed here,
    because the fixture's anchors are all rare enough to take a
    different branch.
    """
    held = list(discovery.candidate_competencies(db_session, candidate.node_id))
    assert held
    target = held[0]

    def bulk(competency, n, rel):
        for i in range(n):
            o = Occupation(
                external_id=f"urn:test:{rel}:{competency}:{i}", source="test",
                preferred_label=f"filler {rel} {i}", alt_labels=[],
                isco_group="9992")
            db_session.add(o); db_session.flush()
            db_session.add(GraphEdge(
                src_kind="occupation", src_id=o.id, dst_kind="competency",
                dst_id=competency, rel_type=rel, weight=0.5,
                provenance="imported", evidence_ref="test", confidence=1.0,
                verification_status="verified"))

    # Make every other held competency common, so `target` is reliably the
    # rarest shared one and therefore the anchor...
    for c in held[1:]:
        bulk(c, 30, "REQUIRES_SKILL")
    # ...and push `target` into the 3..20 band using only PREFERS links,
    # so any claim that it is "required" is demonstrably wrong.
    bulk(target, 6, "PREFERS_SKILL")
    db_session.commit()
    reset_cache()

    r = client.post("/api/discovery?per_band=5", headers=auth_headers)
    all_s = sum((r.json()[b] for b in
                 ("closely_related", "adjacent", "unexpected")), [])
    assert all_s, "no suggestions to inspect"
    seen_midrange = False
    for s in all_s:
        if 2 < s["anchor_degree"] <= discovery.ANCHOR_MAX_DEGREE:
            seen_midrange = True
        body = client.get(
            f"/api/discovery/{s['id']}/explain", headers=auth_headers
        ).json()
        text = " ".join(body["reasons"]).lower()
        assert "required by" not in text, (
            f"{s['title']!r}: explanation claims competencies are required when "
            f"the count includes occupations that merely prefer them"
        )
    assert seen_midrange, "test did not exercise the mid-range anchor wording"


def test_discovery_reports_a_stale_candidate_position(
    client, candidate, db_session, test_user, auth_headers
):
    """Suggestions built from an outdated resume must say so.

    The same omission has now appeared on three surfaces: the roles page
    honoured `stale`, the map did not, and discovery did not either.
    Ranking a user's whole career on edges from a previous resume without
    saying so is the worst of the three.
    """
    from datetime import datetime, timezone

    state = db_session.query(AnalysisState).filter(
        AnalysisState.user_id == test_user.id
    ).first()
    state.profile_updated_at = datetime.now(timezone.utc)
    db_session.commit()

    r = client.post("/api/discovery", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["stale"] is True, "discovery did not report the stale position"
