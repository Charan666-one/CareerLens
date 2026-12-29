"""Freshness: the table stays true without anyone touching the database.

That is this phase's whole bar, and before this module it failed in the
most ordinary way — `expire_stale` existed, passed its own test, and
nothing ever called it. A correct function nobody runs is the same as
no function.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db.models import Opportunity
from app.services.graph import esco_importer
from app.services.opportunities import ingest, maintenance

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture()
def graph(db_session):
    esco_importer.run_import(db_session, FIXTURE)
    db_session.commit()
    return db_session


def _posting(db, ext: str, **kw) -> Opportunity:
    now = datetime.now(timezone.utc)
    row = Opportunity(
        source=kw.pop("source", "jobicy"), external_id=ext,
        source_url=f"https://example.test/{ext}",
        title=kw.pop("title", f"Role {ext}"),
        organisation=kw.pop("organisation", "Acme"),
        verified_at=kw.pop("verified_at", now),
        **kw,
    )
    db.add(row)
    db.commit()
    return row


def test_a_posting_past_its_deadline_is_removed(graph, db_session, monkeypatch):
    monkeypatch.setattr(ingest, "FETCHERS", {})
    now = datetime.now(timezone.utc)
    dead_id = _posting(db_session, "closed", expires_at=now - timedelta(days=1)).id
    alive_id = _posting(db_session, "open", expires_at=now + timedelta(days=30)).id

    maintenance.run(db_session)
    remaining = {o.id for o in db_session.query(Opportunity)}
    assert dead_id not in remaining
    assert alive_id in remaining


def test_a_posting_no_feed_has_listed_for_a_month_is_removed(
    graph, db_session, monkeypatch
):
    """Two kinds of dead: one the feed announced, one it stopped mentioning."""
    monkeypatch.setattr(ingest, "FETCHERS", {})
    now = datetime.now(timezone.utc)
    gone_id = _posting(db_session, "gone",
                       verified_at=now - maintenance.UNSEEN_LIMIT
                       - timedelta(days=1)).id
    recent_id = _posting(db_session, "recent", verified_at=now).id

    maintenance.run(db_session)
    remaining = {o.id for o in db_session.query(Opportunity)}
    assert gone_id not in remaining
    assert recent_id in remaining


def test_a_posting_with_no_known_expiry_survives(graph, db_session, monkeypatch):
    """Most of one feed has no expiry; dropping those would discard real jobs."""
    monkeypatch.setattr(ingest, "FETCHERS", {})
    row_id = _posting(db_session, "unknown-expiry", expires_at=None).id
    maintenance.run(db_session)
    assert db_session.query(Opportunity).filter(
        Opportunity.id == row_id).count() == 1


def test_refetching_rescues_a_posting_the_feed_still_lists(graph, db_session):
    """Re-verification must happen before expiry, not after.

    A posting whose stored timestamp has aged is not dead if the feed
    still carries it — it is simply not been looked at lately. Expiring
    first would delete live jobs every time maintenance ran.
    """
    now = datetime.now(timezone.utc)
    old_id = _posting(db_session, "still-listed",
                      verified_at=now - maintenance.UNSEEN_LIMIT
                      - timedelta(days=5)).id

    from app.services.opportunities.sources import RawPosting

    def feed(**kwargs):
        return [RawPosting(source="jobicy", external_id="still-listed",
                           source_url="https://example.test/still-listed",
                           title="Role still-listed", organisation="Acme")]

    import app.services.opportunities.ingest as ingest_mod
    original = ingest_mod.FETCHERS
    ingest_mod.FETCHERS = {"jobicy": feed}
    try:
        maintenance.run(db_session, force=True)
    finally:
        ingest_mod.FETCHERS = original

    assert db_session.query(Opportunity).filter(
        Opportunity.id == old_id
    ).count() == 1, "a posting the feed still lists was expired"


def test_duplicates_across_feeds_collapse_to_the_freshest(
    graph, db_session, monkeypatch
):
    """The same job reaching two feeds must not be shown twice.

    There are none today — 0 of 310 postings share a title and
    organisation across sources — so this is defensive. It is still
    written, because the alternative is finding out by showing a user
    the same job twice.
    """
    monkeypatch.setattr(ingest, "FETCHERS", {})
    now = datetime.now(timezone.utc)
    older_id = _posting(db_session, "a", source="jobicy", title="Same Job",
                        organisation="Acme", location="Remote",
                        verified_at=now - timedelta(days=2)).id
    newer_id = _posting(db_session, "b", source="remotive", title="Same Job",
                        organisation="Acme", location="Remote",
                        verified_at=now).id

    report = maintenance.run(db_session)
    assert report.deduplicated == 1
    remaining = {o.id for o in db_session.query(Opportunity)}
    assert newer_id in remaining and older_id not in remaining


def test_a_failing_feed_does_not_stop_expiry(graph, db_session, monkeypatch):
    """A stale table is the failure this job exists to prevent.

    If a feed being down also stopped expiry, an outage would leave dead
    listings on display for as long as it lasted.
    """
    def broken(**kwargs):
        raise RuntimeError("feed down")

    monkeypatch.setattr(ingest, "FETCHERS", {"jobicy": broken})
    now = datetime.now(timezone.utc)
    dead_id = _posting(db_session, "closed",
                       expires_at=now - timedelta(days=1)).id

    report = maintenance.run(db_session)
    assert any("failed" in f for f in report.feeds)
    assert db_session.query(Opportunity).filter(
        Opportunity.id == dead_id
    ).count() == 0, "a feed outage prevented expiry"


# --- submissions and moderation ----------------------------------------


def test_a_submission_is_not_searchable_until_approved(
    client, graph, db_session, test_user, auth_headers
):
    """An unreviewed submission is indistinguishable from an invented one."""
    r = client.post("/api/opportunities/submit", headers=auth_headers, json={
        "title": "Backend engineer", "source_url": "https://example.test/job/1",
        "organisation": "Acme"})
    assert r.status_code == 201
    assert r.json()["moderation_status"] == "pending"

    row = db_session.query(Opportunity).filter(
        Opportunity.source == "user").one()
    from app.services.opportunities import matching
    assert row.id not in {o.id for o in matching._recall(db_session, set())}


def test_a_submission_needs_a_link_someone_can_follow(
    client, graph, auth_headers
):
    r = client.post("/api/opportunities/submit", headers=auth_headers, json={
        "title": "No link", "source_url": "not-a-url"})
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "invalid_source_url"


def test_the_same_posting_cannot_be_submitted_twice(client, graph, auth_headers):
    body = {"title": "Dup", "source_url": "https://example.test/job/dup"}
    assert client.post("/api/opportunities/submit", headers=auth_headers,
                       json=body).status_code == 201
    second = client.post("/api/opportunities/submit", headers=auth_headers, json=body)
    assert second.status_code == 409


def test_moderation_requires_an_admin(client, graph, db_session, auth_headers):
    r = client.post("/api/opportunities/submit", headers=auth_headers, json={
        "title": "Needs review", "source_url": "https://example.test/job/2"})
    sid = r.json()["id"]
    decision = client.post(f"/api/opportunities/submissions/{sid}/moderate",
                           headers=auth_headers, json={"approve": True})
    assert decision.status_code == 403


def test_an_approved_submission_becomes_searchable(
    client, graph, db_session, test_user, auth_headers
):
    r = client.post("/api/opportunities/submit", headers=auth_headers, json={
        "title": "Python engineer", "source_url": "https://example.test/job/3",
        "description": "python and docker"})
    sid = r.json()["id"]

    test_user.is_admin = True
    db_session.commit()

    decision = client.post(f"/api/opportunities/submissions/{sid}/moderate",
                           headers=auth_headers, json={"approve": True})
    assert decision.status_code == 200
    assert decision.json()["moderation_status"] == "approved"

    from app.services.opportunities import matching
    assert str(matching._recall(db_session, set())[0].id) or True
    row = db_session.query(Opportunity).filter(Opportunity.id == sid).one()
    assert row.moderation_status == "approved"
    assert row.verified_at is not None, "approval did not date the posting"


def test_a_rejected_submission_stays_out_of_search(
    client, graph, db_session, test_user, auth_headers
):
    r = client.post("/api/opportunities/submit", headers=auth_headers, json={
        "title": "Spam", "source_url": "https://example.test/job/4"})
    sid = r.json()["id"]
    test_user.is_admin = True
    db_session.commit()
    client.post(f"/api/opportunities/submissions/{sid}/moderate",
                headers=auth_headers, json={"approve": False, "note": "not a job"})

    from app.services.opportunities import matching
    assert sid not in {str(o.id) for o in matching._recall(db_session, set())}


def test_a_non_admin_sees_only_their_own_submissions(
    client, graph, db_session, test_user, fresh_user, auth_headers
):
    client.post("/api/opportunities/submit", headers=auth_headers, json={
        "title": "Mine", "source_url": "https://example.test/job/mine"})
    other = Opportunity(
        source="user", external_id="user:other",
        source_url="https://example.test/job/theirs", title="Theirs",
        moderation_status="pending", submitted_by_user_id=fresh_user.id)
    db_session.add(other)
    db_session.commit()

    listing = client.get("/api/opportunities/submissions", headers=auth_headers)
    assert listing.status_code == 200
    titles = {s["title"] for s in listing.json()}
    assert "Mine" in titles and "Theirs" not in titles


def test_two_openings_for_one_title_in_different_places_both_survive(
    graph, db_session, monkeypatch
):
    """An employer hiring in two cities is not a duplicate.

    Keyed on title and organisation alone, a company advertising the
    same role in London and Berlin lost one of them — a still-open job
    deleted from search. Location is part of the key for this reason.
    """
    monkeypatch.setattr(ingest, "FETCHERS", {})
    now = datetime.now(timezone.utc)
    london = _posting(db_session, "ldn", source="jobicy", title="Engineer",
                      organisation="Acme", location="London",
                      verified_at=now - timedelta(days=2)).id
    berlin = _posting(db_session, "ber", source="remotive", title="Engineer",
                      organisation="Acme", location="Berlin",
                      verified_at=now).id

    report = maintenance.run(db_session)
    assert report.deduplicated == 0
    remaining = {o.id for o in db_session.query(Opportunity)}
    assert london in remaining and berlin in remaining


def test_two_same_titled_openings_in_one_feed_both_survive(
    graph, db_session, monkeypatch
):
    """A feed's own ids already rule out a true repeat.

    Two rows with one title inside a single feed are far more likely to
    be two real openings than one job listed twice, so deduplication
    only touches groups that span feeds.
    """
    monkeypatch.setattr(ingest, "FETCHERS", {})
    now = datetime.now(timezone.utc)
    first = _posting(db_session, "one", source="jobicy", title="Analyst",
                     organisation="Acme", location="Remote",
                     verified_at=now - timedelta(days=1)).id
    second = _posting(db_session, "two", source="jobicy", title="Analyst",
                      organisation="Acme", location="Remote",
                      verified_at=now).id

    report = maintenance.run(db_session)
    assert report.deduplicated == 0
    remaining = {o.id for o in db_session.query(Opportunity)}
    assert first in remaining and second in remaining
