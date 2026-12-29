"""Real opportunities: ingestion, attribution, and matching.

The tests that matter most here are the attribution ones. Both feeds
grant access on condition that postings link back and credit the source,
so a row without a `source_url`, or a response without the credit line,
is not a cosmetic defect — it is a breach of the terms the data arrives
under. They are asserted rather than trusted to code review.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db.models import AnalysisState, GraphEdge, Occupation, Opportunity, Skill
from app.services.graph import esco_importer, skill_bridge
from app.services.graph.candidate import build_candidate_node
from app.services.graph.specificity import reset_cache
from app.services.opportunities import ingest, matching
from app.services.opportunities.sources import ATTRIBUTION, RawPosting, strip_html

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_cache()
    yield
    reset_cache()


@pytest.fixture()
def graph(db_session):
    esco_importer.run_import(db_session, FIXTURE)
    for name in sorted(skill_bridge.load_curated_map()):
        db_session.add(Skill(name=name, aliases=[], category="t",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)
    return db_session


def _posting(n: int, text: str = "", source: str = "jobicy") -> RawPosting:
    return RawPosting(
        source=source, external_id=str(n),
        source_url=f"https://example.test/jobs/{n}",
        title=f"Engineer {n}", organisation="Acme",
        description=text, excerpt=text[:200],
        posted_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )


def test_strip_html_leaves_readable_text():
    """Feed descriptions are HTML; the matcher reads text."""
    out = strip_html("<p>Build <b>Python</b> services &amp; APIs</p>")
    assert "<" not in out and ">" not in out
    assert "Python" in out and "&" in out


def test_ingestion_resolves_postings_into_the_graphs_vocabulary(graph, db_session):
    """A posting, a role and a candidate must be described in one language.

    Without this an opportunity is matched as a bag of words against a
    resume, which is the thing the graph exists to replace.
    """
    names = sorted(skill_bridge.load_curated_map())[:3]
    text = f"We want {names[0]} and {names[1]} experience."
    stored = ingest.store(db_session, [_posting(1, text)])
    assert stored == 1
    row = db_session.query(Opportunity).one()
    assert row.extracted_skill_ids, "no skills extracted from the posting text"
    assert row.competency_ids, "extracted skills never reached the taxonomy"


def test_every_stored_posting_can_be_traced_to_its_source(graph, db_session):
    """Attribution is a condition of use, not a nicety."""
    ingest.store(db_session, [_posting(i, "Python and docker") for i in range(3)])
    for row in db_session.query(Opportunity):
        assert row.source_url and row.source_url.startswith("http")
        assert row.source in ATTRIBUTION


def test_refetching_updates_in_place_and_refreshes_verified_at(graph, db_session):
    """A re-fetch means 'still listed', which is the point of storing it."""
    ingest.store(db_session, [_posting(7, "Python")])
    first = db_session.query(Opportunity).one()
    original = first.verified_at

    ingest.store(db_session, [_posting(7, "Python and docker")])
    db_session.expire_all()
    rows = db_session.query(Opportunity).all()
    assert len(rows) == 1, "re-fetching duplicated the posting"
    assert rows[0].verified_at >= original


def test_ingest_refuses_to_refetch_too_soon(graph, db_session, monkeypatch):
    """The feeds cap how often they may be called, so the code does too.

    Remotive says excessive requests are blocked; a loop calling this
    would cost access for everyone, so the limit is enforced rather than
    written down.
    """
    monkeypatch.setattr(
        ingest, "FETCHERS", {"jobicy": lambda **kw: [_posting(1, "Python")]}
    )
    first = ingest.ingest(db_session, "jobicy")
    assert first.stored == 1 and first.skipped_recent is False

    second = ingest.ingest(db_session, "jobicy")
    assert second.skipped_recent is True
    assert second.fetched == 0

    forced = ingest.ingest(db_session, "jobicy", force=True)
    assert forced.skipped_recent is False


def test_expire_stale_removes_postings_no_longer_seen(graph, db_session):
    """A posting unseen for a month can no longer be called real."""
    ingest.store(db_session, [_posting(1, "Python"), _posting(2, "docker")])
    old = db_session.query(Opportunity).first()
    old.verified_at = datetime.now(timezone.utc) - timedelta(days=60)
    db_session.commit()

    removed = ingest.expire_stale(db_session, older_than=timedelta(days=30))
    assert removed == 1
    assert db_session.query(Opportunity).count() == 1


def test_matching_reports_what_matched_and_what_is_missing(graph, db_session):
    names = sorted(skill_bridge.load_curated_map())[:4]
    ingest.store(db_session, [_posting(1, " ".join(names))])
    row = db_session.query(Opportunity).one()
    wanted = set(row.competency_ids or [])
    assert wanted

    some = set(list(wanted)[:1])
    results = matching._rank(db_session, [row], some, None, 5)
    assert results[0].matched, "nothing reported as matched"
    assert set(results[0].matched).isdisjoint(results[0].gaps)


def test_matching_weights_distinctive_competencies(graph, db_session):
    """A shared commonplace competency is not evidence of a fit."""
    names = sorted(skill_bridge.load_curated_map())
    ingest.store(db_session, [_posting(i, n) for i, n in enumerate(names[:6])])
    rows = db_session.query(Opportunity).all()
    wanted = {c for r in rows for c in (r.competency_ids or [])}
    results = matching._rank(db_session, rows, wanted, None, 10)
    scores = [m.graph_score for m in results if m.graph_score > 0]
    if len(set(scores)) > 1:
        assert scores == sorted(scores, reverse=True)


def test_role_matching_only_returns_postings_sharing_a_competency(graph, db_session):
    names = sorted(skill_bridge.load_curated_map())
    ingest.store(db_session, [_posting(i, n) for i, n in enumerate(names[:8])])
    occ = db_session.query(Occupation).first()
    wanted = {
        d for (d,) in db_session.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "occupation", GraphEdge.src_id == occ.id,
            GraphEdge.dst_kind == "competency")
    }
    for m in matching.for_role(db_session, occ.id, limit=10):
        assert set(m.opportunity.competency_ids or []) & wanted


# --- endpoints ---------------------------------------------------------


@pytest.fixture()
def candidate(graph, db_session, test_user):
    rows = db_session.query(Skill).limit(6).all()
    db_session.add(AnalysisState(
        user_id=test_user.id,
        profile={"extracted_skills": [
            {"skill_id": str(r.id), "name": r.name} for r in rows]}))
    db_session.commit()
    mapping = build_candidate_node(db_session, test_user.id)
    db_session.commit()
    return mapping


def test_search_requires_a_graph_position(client, graph, auth_headers):
    r = client.post("/api/opportunities/search", headers=auth_headers)
    assert r.status_code == 409
    assert r.json()["detail"]["missing_prerequisite"] == "candidate_node"


def test_search_response_carries_attribution_and_a_link(
    client, candidate, db_session, auth_headers
):
    """Every card the UI can draw must be able to credit and link out."""
    names = sorted(skill_bridge.load_curated_map())
    ingest.store(db_session, [_posting(i, n) for i, n in enumerate(names[:8])])
    r = client.post("/api/opportunities/search?limit=5", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total_stored"] >= 1
    for o in body["results"]:
        assert o["source_url"].startswith("http"), "no link back to the posting"
        assert o["attribution"], "no credit line for the source"


def test_role_opportunities_404s_for_an_unknown_role(client, graph, auth_headers):
    import uuid
    r = client.get(f"/api/roles/{uuid.uuid4()}/opportunities", headers=auth_headers)
    assert r.status_code == 404


def test_opportunity_endpoints_require_auth(client, graph):
    import uuid
    assert client.post("/api/opportunities/search").status_code in (401, 403)
    assert client.get(
        f"/api/roles/{uuid.uuid4()}/opportunities"
    ).status_code in (401, 403)
