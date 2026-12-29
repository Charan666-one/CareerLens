"""Alumni journeys: consent, moderation, disputes, and effect on discovery.

The phase's own bar is that real transitions measurably change discovery
output and every profile belongs to a consenting person. There are no
real contributors, so the second half is the one that can be proved
today in full; the first is proved mechanically here — a transition
inserted through the real contribution and moderation path changes what
discovery returns — while the live system has none and its output is
therefore unchanged. Said in the commit and the docs too, because a
"deliverable" nobody can use yet is easy to imply and dishonest to.
"""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.db.models import AlumniProfile, CareerTransition, Occupation
from app.services.alumni import service as alumni
from app.services.graph import discovery, esco_importer

# The candidate fixture builds a bridged graph with competencies that
# actually reach the fixture's occupations. Reused rather than rebuilt:
# an arbitrary slice of skills gave a candidate who shared nothing, and
# tests that then skip themselves look like passing.
from tests.test_discovery import candidate  # noqa: F401

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture()
def graph(db_session):
    esco_importer.run_import(db_session, FIXTURE)
    db_session.commit()
    return db_session


def _consenting_profile(db, user, **kw) -> AlumniProfile:
    profile = AlumniProfile(
        user_id=user.id, display_name=kw.pop("display_name", "A. Patel"),
        headline=kw.pop("headline", "moved into data work"),
        consent_given_at=datetime.now(timezone.utc),
        moderation_status=kw.pop("moderation_status", "approved"),
        **kw,
    )
    db.add(profile)
    db.commit()
    return profile


def _transition(db, profile, src, dst, **kw) -> CareerTransition:
    row = CareerTransition(
        profile_id=profile.id, from_occupation_id=src, to_occupation_id=dst,
        provenance="contributed",
        moderation_status=kw.pop("moderation_status", "approved"),
        verification_status=kw.pop("verification_status", "unverified"),
        **kw,
    )
    db.add(row)
    db.commit()
    return row


# --- consent -----------------------------------------------------------


def test_a_profile_cannot_be_created_without_consent(client, graph, auth_headers):
    """There is no other route that creates one, so this is the gate."""
    r = client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "No Consent", "consent_to_share": False})
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "consent_required"


def test_consent_is_dated_when_a_profile_is_created(client, graph, auth_headers):
    r = client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A. Patel", "consent_to_share": True})
    assert r.status_code == 201
    assert r.json()["consent_given_at"] is not None


def test_withdrawing_consent_hides_the_person_everywhere(
    graph, db_session, test_user
):
    """One timestamp, every surface. The check lives in one query so a
    new surface cannot forget it."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, occs[0].id, occs[1].id)
    assert alumni.usable_transitions(db_session).count() == 1

    alumni.withdraw_consent(db_session, profile)
    assert alumni.usable_transitions(db_session).count() == 0
    assert alumni.shareable_profiles(db_session).count() == 0
    assert alumni.journeys_into(db_session, occs[1].id) == []


def test_withdrawal_keeps_the_rows_for_the_moderation_record(
    graph, db_session, test_user
):
    """Deleting would also delete the record of the consent itself."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, occs[0].id, occs[1].id)
    alumni.withdraw_consent(db_session, profile)

    assert db_session.query(AlumniProfile).count() == 1
    assert db_session.query(CareerTransition).count() == 1


def test_an_unapproved_profile_is_shown_to_nobody(graph, db_session, test_user):
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user,
                                  moderation_status="pending")
    _transition(db_session, profile, occs[0].id, occs[1].id)
    assert alumni.usable_transitions(db_session).count() == 0


# --- contribution and moderation ----------------------------------------


def test_a_contribution_is_not_usable_until_approved(
    client, graph, db_session, auth_headers
):
    client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A. Patel", "consent_to_share": True})
    db_session.query(AlumniProfile).update({"moderation_status": "approved"})
    db_session.commit()

    occs = db_session.query(Occupation).limit(2).all()
    r = client.post("/api/alumni/transitions", headers=auth_headers, json={
        "from_occupation_id": str(occs[0].id),
        "to_occupation_id": str(occs[1].id)})
    assert r.status_code == 201
    assert r.json()["moderation_status"] == "pending"
    assert alumni.usable_transitions(db_session).count() == 0


def test_a_move_needs_two_different_roles(
    client, graph, db_session, auth_headers
):
    client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A", "consent_to_share": True})
    occ = db_session.query(Occupation).first()
    r = client.post("/api/alumni/transitions", headers=auth_headers, json={
        "from_occupation_id": str(occ.id), "to_occupation_id": str(occ.id)})
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "not_a_transition"


def test_approving_is_not_verifying(client, graph, db_session, test_user,
                                   auth_headers):
    """"Allowed to show" and "was checked" must not collapse into one."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    row = _transition(db_session, profile, occs[0].id, occs[1].id,
                      moderation_status="pending")
    test_user.is_admin = True
    db_session.commit()

    r = client.post(f"/api/alumni/transitions/{row.id}/moderate?approve=true",
                    headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["moderation_status"] == "approved"
    assert r.json()["verification_status"] == "unverified", (
        "approval silently marked a contributed claim as verified"
    )


def test_moderation_requires_an_admin(graph, db_session, test_user,
                                      client, auth_headers):
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    row = _transition(db_session, profile, occs[0].id, occs[1].id)
    r = client.post(f"/api/alumni/transitions/{row.id}/moderate?approve=true",
                    headers=auth_headers)
    assert r.status_code == 403


# --- disputes ------------------------------------------------------------


def test_one_report_takes_a_contribution_out_of_discovery(
    graph, db_session, test_user, client, auth_headers
):
    """Being wrong in public about someone's career costs more than
    missing one true data point for a day."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    row = _transition(db_session, profile, occs[0].id, occs[1].id)
    assert alumni.usable_transitions(db_session).count() == 1

    r = client.post(f"/api/alumni/transitions/{row.id}/report",
                    headers=auth_headers, json={"reason": "not true"})
    assert r.status_code == 202
    assert alumni.usable_transitions(db_session).count() == 0


def test_one_person_cannot_bury_a_contribution_by_reporting_twice(
    graph, db_session, test_user, client, auth_headers
):
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    row = _transition(db_session, profile, occs[0].id, occs[1].id)
    client.post(f"/api/alumni/transitions/{row.id}/report",
                headers=auth_headers, json={})
    second = client.post(f"/api/alumni/transitions/{row.id}/report",
                         headers=auth_headers, json={})
    assert second.status_code == 409
    db_session.refresh(row)
    assert row.report_count == 1


def test_approving_a_disputed_contribution_clears_the_reports(
    graph, db_session, test_user, client, auth_headers
):
    """The moderator has now looked at what the reports asked them to."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    row = _transition(db_session, profile, occs[0].id, occs[1].id)
    client.post(f"/api/alumni/transitions/{row.id}/report",
                headers=auth_headers, json={})
    test_user.is_admin = True
    db_session.commit()

    client.post(f"/api/alumni/transitions/{row.id}/moderate?approve=true",
                headers=auth_headers)
    db_session.refresh(row)
    assert row.report_count == 0
    assert alumni.usable_transitions(db_session).count() == 1


# --- effect on discovery -------------------------------------------------


def test_discovery_reports_corroboration_from_a_real_move(
    db_session, candidate, test_user
):
    """The phase's bar, proved through the real path.

    A documented move into a role makes discovery say so. With no
    contributors the count is 0 everywhere, which is the live state;
    this inserts one through the same consent-and-moderation path a
    person would and shows the output change.
    """
    before = discovery.discover(db_session, candidate.node_id)
    all_before = (before.closely_related + before.adjacent + before.unexpected)
    assert all_before, "fixture produced no suggestions to corroborate"
    assert all(s.corroborating_transitions == 0 for s in all_before)

    target = all_before[0].occupation_id
    other = (
        db_session.query(Occupation)
        .filter(Occupation.id != target)
        .first()
    )
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, other.id, target)

    after = discovery.discover(db_session, candidate.node_id)
    match = [
        s
        for s in (after.closely_related + after.adjacent + after.unexpected)
        if s.occupation_id == target
    ]
    assert match and match[0].corroborating_transitions == 1, (
        "a documented move did not reach discovery"
    )


def test_a_withdrawn_contributor_stops_affecting_discovery(
    db_session, candidate, test_user
):
    """Consent governs the intelligence layer too, not just the listing."""
    before = discovery.discover(db_session, candidate.node_id)
    target = (before.closely_related + before.adjacent + before.unexpected)[0]
    other = db_session.query(Occupation).filter(
        Occupation.id != target.occupation_id).first()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, other.id, target.occupation_id)

    # Assert both states in one test. Asserting only the zero afterwards
    # would also pass against a wholly broken integration, where every
    # count is zero — which is exactly how a test ends up proving
    # nothing.
    during = discovery.discover(db_session, candidate.node_id)
    seen = [s for s in (during.closely_related + during.adjacent + during.unexpected)
            if s.occupation_id == target.occupation_id]
    assert seen and seen[0].corroborating_transitions == 1

    alumni.withdraw_consent(db_session, profile)
    after = discovery.discover(db_session, candidate.node_id)
    match = [s for s in (after.closely_related + after.adjacent + after.unexpected)
             if s.occupation_id == target.occupation_id]
    assert match and match[0].corroborating_transitions == 0


# --- the endpoint --------------------------------------------------------


def test_discover_says_the_network_is_empty_rather_than_returning_blank(
    client, graph, auth_headers
):
    """An empty list alone reads as a failed request."""
    r = client.get("/api/alumni/discover", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["journeys"] == []
    assert body["network_size"] == 0
    assert body["message"] and "contributed" in body["message"]


def test_discover_never_serves_the_account_behind_a_profile(
    client, graph, db_session, test_user, auth_headers
):
    """A career history is sensitive in a way a job posting is not."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, occs[0].id, occs[1].id, note="a note")

    r = client.get("/api/alumni/discover", headers=auth_headers)
    assert r.status_code == 200
    serialized = r.text
    assert str(test_user.id) not in serialized
    assert test_user.email not in serialized
    assert "A. Patel" in serialized


def test_a_contributed_journey_always_carries_its_provenance(
    client, graph, db_session, test_user, auth_headers
):
    """So a client cannot show a contributed claim as a checked fact
    without doing so against the data."""
    occs = db_session.query(Occupation).limit(2).all()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, occs[0].id, occs[1].id)

    body = client.get("/api/alumni/discover", headers=auth_headers).json()
    assert body["journeys"]
    for j in body["journeys"]:
        assert j["provenance"] == "contributed"
        assert j["verification_status"] == "unverified"


def test_a_documented_move_rescues_a_role_the_anchor_rule_would_drop(
    db_session, candidate, test_user, monkeypatch
):
    """The one case where a contribution changes *whether* a role shows.

    The far-band anchor rule drops a suggestion whose rarest shared
    competency is too common to mean anything — a heuristic standing in
    for "is this move real?". A documented move answers that question
    directly, so it overrides the heuristic.

    Constructing the condition took three attempts and each failure was
    informative. It cannot occur in this fixture naturally: with three
    occupations no competency reaches a degree above three against a
    real threshold of 20, and none is novel enough for the far band. The
    first version therefore skipped itself, which reads as passing and
    proves nothing — the same way two tests in the discovery phase did.
    Moving all three thresholds reaches it.

    The second failure was the more interesting one: a transition into a
    role discovery never scores does not rescue it, because corroboration
    only overrides the anchor rule for a role already in contention on
    competency overlap. That is correct — an observed move is evidence
    about a role's reachability, not a licence to inject an unrelated
    one — so the target here is a role the fixture really does score.
    """
    # At the real thresholds, find a role discovery actually scores.
    real = discovery.discover(db_session, candidate.node_id)
    scored = [
        s.occupation_id
        for s in (real.closely_related + real.adjacent + real.unexpected)
    ]
    assert scored, "fixture produced no scored roles"
    target = scored[0]

    # Now make every role far-band and every anchor too common, so the
    # rule drops what it previously showed. The degree threshold goes to
    # -1, not 0: the fixture's shared competencies come back with degree
    # 0, so "> 0" never fired and nothing was dropped.
    monkeypatch.setattr(discovery, "ANCHOR_MAX_DEGREE", -1)
    monkeypatch.setattr(discovery, "CLOSE_MAX_NOVELTY", -1.0)
    monkeypatch.setattr(discovery, "ADJACENT_MAX_NOVELTY", -1.0)

    baseline = discovery.discover(db_session, candidate.node_id)
    assert baseline.dropped_unanchored, (
        "the anchor rule dropped nothing, so there is nothing to rescue"
    )
    assert target not in {
        s.occupation_id
        for s in (baseline.closely_related + baseline.adjacent
                  + baseline.unexpected)
    }, "the target was not dropped, so the rescue would prove nothing"

    other = db_session.query(Occupation).filter(
        Occupation.id != target).first()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, other.id, target)

    after = discovery.discover(db_session, candidate.node_id)
    rescued = [s for s in after.unexpected if s.occupation_id == target]
    assert rescued, "a documented move did not rescue the role"
    assert rescued[0].corroborating_transitions == 1
    assert after.dropped_unanchored < baseline.dropped_unanchored


def test_corroboration_does_not_inject_a_role_discovery_never_scored(
    db_session, candidate, test_user
):
    """Evidence about reachability is not a licence to add any role.

    A documented move into a role the candidate shares nothing with
    must not put it in front of them. Found while writing the rescue
    test above, where exactly this happened and was mistaken for a bug.
    """
    before = {
        s.occupation_id
        for s in (lambda r: r.closely_related + r.adjacent + r.unexpected)(
            discovery.discover(db_session, candidate.node_id)
        )
    }
    unscored = [
        o.id for o in db_session.query(Occupation) if o.id not in before
    ]
    if not unscored:
        pytest.skip("fixture scores every occupation; nothing to exclude")

    target = unscored[0]
    other = db_session.query(Occupation).filter(
        Occupation.id != target).first()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, other.id, target)

    after = discovery.discover(db_session, candidate.node_id)
    assert target not in {
        s.occupation_id
        for s in (after.closely_related + after.adjacent + after.unexpected)
    }, "a contribution injected a role the candidate shares nothing with"


def test_two_moves_into_one_role_both_appear_once(
    client, graph, db_session, test_user, auth_headers
):
    """The unfiltered list must not repeat a journey or hide one.

    Looping over transitions and asking for the newest journey into each
    destination returned the same row once per transition sharing that
    destination — so two moves into one role produced one journey twice,
    with duplicate keys in the UI and the other move invisible.
    """
    occs = db_session.query(Occupation).limit(3).all()
    profile = _consenting_profile(db_session, test_user)
    a = _transition(db_session, profile, occs[0].id, occs[2].id, note="first")
    b = _transition(db_session, profile, occs[1].id, occs[2].id, note="second")

    body = client.get("/api/alumni/discover", headers=auth_headers).json()
    ids = [j["transition_id"] for j in body["journeys"]]
    assert len(ids) == len(set(ids)), f"a journey was repeated: {ids}"
    assert {str(a.id), str(b.id)} == set(ids), "a documented move was hidden"


def test_a_withdrawn_contributor_can_consent_again(
    client, graph, db_session, auth_headers
):
    """Withdrawal was a dead end.

    The row is kept deliberately, so every later attempt to create a
    profile returned 409 — while the contribution route told withdrawn
    people to restore a profile they had no way to restore.
    """
    first = client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A. Patel", "consent_to_share": True})
    assert first.status_code == 201
    assert client.delete("/api/alumni/profile",
                         headers=auth_headers).status_code == 204

    again = client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A. Patel", "consent_to_share": True})
    assert again.status_code == 201, (
        f"a withdrawn person could not come back: {again.json()}"
    )
    assert again.json()["consent_withdrawn_at"] is None
    # Consenting again is a new act of consent, so it is moderated again.
    assert again.json()["moderation_status"] == "pending"


def test_consenting_again_still_requires_consent(
    client, graph, auth_headers
):
    client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A", "consent_to_share": True})
    client.delete("/api/alumni/profile", headers=auth_headers)
    r = client.post("/api/alumni/profile", headers=auth_headers, json={
        "display_name": "A", "consent_to_share": False})
    assert r.status_code == 422


def test_the_corroboration_count_reaches_the_reader(
    client, db_session, candidate, test_user, auth_headers
):
    """It was computed, then dropped before anyone could see it.

    The count was set on the in-memory suggestion and included in a
    dict the API never serves, while the response was built from stored
    rows that had no such column. So a rescued far-band role appeared
    with nothing to explain it — the exact unexplained output the
    design claims to rule out, and the code comment asserting otherwise
    was simply false.
    """
    before = client.post("/api/discovery", headers=auth_headers).json()
    flat = (before["closely_related"] + before["adjacent"]
            + before["unexpected"])
    assert flat, "no suggestions to corroborate"
    assert all(s["corroborating_transitions"] == 0 for s in flat)

    target = flat[0]
    other = db_session.query(Occupation).filter(
        Occupation.id != target["occupation_id"]).first()
    profile = _consenting_profile(db_session, test_user)
    _transition(db_session, profile, other.id, target["occupation_id"])

    after = client.post("/api/discovery", headers=auth_headers).json()
    match = [
        s
        for s in (after["closely_related"] + after["adjacent"]
                  + after["unexpected"])
        if s["occupation_id"] == target["occupation_id"]
    ]
    assert match and match[0]["corroborating_transitions"] == 1, (
        "the corroboration count never reached the API response"
    )

    # And the explanation says so in words.
    expl = client.get(f"/api/discovery/{match[0]['id']}/explain",
                      headers=auth_headers)
    assert expl.status_code == 200
    reasons = " ".join(expl.json()["reasons"]).lower()
    assert "made this move" in reasons, (
        f"the explanation omitted the observed evidence: {reasons[:300]}"
    )
    assert "not verified" in reasons, "contributed evidence read as checked"
