"""Alumni journeys: observed moves, kept distinct from inferred ones.

Everything else in this graph says two roles *resemble* each other,
derived from a published taxonomy. A career transition says somebody
actually went from one role to the other. That is a different kind of
claim, from a different source, and conflating the two would be the
exact failure the spec names — letting an inferred relationship pass for
a verified fact.

So three rules hold throughout, and the tests pin each:

**No profile without consent.** A row exists because a person asked for
one. Withdrawal removes them from every surface in the same call, and
`shareable_profiles` is the only way anything reads them.

**A contribution is evidence, shown as evidence.** A transition never
silently moves a role up a ranking. It appears as a stated corroboration
with its own provenance, so a reader can tell where it came from and
weigh it themselves.

**Disputed means inert.** One report is enough to stop a contribution
influencing discovery until a moderator rules. Being wrong in public
about somebody's career costs more than missing one true data point.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import AlumniProfile, CareerTransition, Occupation

#: A single unresolved report takes a contribution out of discovery. Not
#: a threshold: the cost of repeating a false claim about a person's
#: career is higher than the cost of ignoring a true one for a day.
REPORT_THRESHOLD = 1


@dataclass
class Journey:
    """A transition as it is shown to someone else. Deliberately thin.

    Carries no user id, no email and no candidate data. A career history
    is sensitive in a way a job posting is not, so the endpoint serves a
    chosen display name and nothing that identifies the account behind
    it.
    """

    transition_id: UUID
    display_name: str
    headline: str | None
    from_title: str
    to_title: str
    years_between: int | None
    note: str | None
    verification_status: str
    provenance: str

    def as_dict(self) -> dict:
        return {
            "transition_id": str(self.transition_id),
            "display_name": self.display_name,
            "headline": self.headline,
            "from_title": self.from_title,
            "to_title": self.to_title,
            "years_between": self.years_between,
            "note": self.note,
            # Always sent, never implied. A client that shows a
            # contributed claim as fact has to do so against the data.
            "verification_status": self.verification_status,
            "provenance": self.provenance,
        }


def shareable_profiles(db: Session):
    """The only query that may read profiles for anyone but their owner.

    Every alumni surface goes through this. Written once so that adding
    a surface cannot accidentally omit the consent check — the mistake
    this phase cannot afford.
    """
    return db.query(AlumniProfile).filter(
        AlumniProfile.consent_withdrawn_at.is_(None),
        AlumniProfile.moderation_status == "approved",
    )


def usable_transitions(db: Session):
    """Transitions that may influence anything.

    Approved, from a consenting profile, and undisputed. A transition
    failing any of these is still stored — withdrawing consent is not a
    reason to lose the moderation history — but it reaches no reader.
    """
    return (
        db.query(CareerTransition)
        .join(AlumniProfile, CareerTransition.profile_id == AlumniProfile.id)
        .filter(
            CareerTransition.moderation_status == "approved",
            CareerTransition.report_count < REPORT_THRESHOLD,
            AlumniProfile.consent_withdrawn_at.is_(None),
            AlumniProfile.moderation_status == "approved",
        )
    )


def withdraw_consent(db: Session, profile: AlumniProfile) -> None:
    """Stop sharing this person, everywhere, now.

    One timestamp does the work, because every read goes through
    `shareable_profiles` or `usable_transitions`. The rows stay: a
    moderator may need to see what was contributed and when, and
    deleting the history would also delete the record of the consent
    itself.
    """
    profile.consent_withdrawn_at = datetime.now(timezone.utc)
    db.commit()


def transitions_into(db: Session, occupation_ids: set[UUID]) -> dict[UUID, int]:
    """How many people are known to have moved into each role.

    The count that discovery reads. Zero for almost everything, which is
    the honest state of a network with no contributors yet.
    """
    if not occupation_ids:
        return {}
    counts: dict[UUID, int] = {}
    for row in usable_transitions(db).filter(
        CareerTransition.to_occupation_id.in_(occupation_ids)
    ):
        counts[row.to_occupation_id] = counts.get(row.to_occupation_id, 0) + 1
    return counts


def journeys_into(db: Session, occupation_id: UUID, limit: int = 10) -> list[Journey]:
    """The documented moves into one role, for its detail view."""
    titles = dict(db.query(Occupation.id, Occupation.preferred_label))
    out: list[Journey] = []
    rows = (
        usable_transitions(db)
        .filter(CareerTransition.to_occupation_id == occupation_id)
        .order_by(CareerTransition.created_at.desc())
        .limit(limit)
    )
    for row in rows:
        out.append(
            Journey(
                transition_id=row.id,
                display_name=row.profile.display_name,
                headline=row.profile.headline,
                from_title=titles.get(row.from_occupation_id, "unknown role"),
                to_title=titles.get(row.to_occupation_id, "unknown role"),
                years_between=row.years_between,
                note=row.note,
                verification_status=row.verification_status,
                provenance=row.provenance,
            )
        )
    return out


def recent_journeys(db: Session, limit: int = 10) -> list[Journey]:
    """The most recent documented moves, each appearing once.

    Built from distinct transition rows. The first version iterated
    transitions and asked for the newest journey into each destination,
    so two moves into one role returned that same journey twice while
    hiding the other.
    """
    titles = dict(db.query(Occupation.id, Occupation.preferred_label))
    rows = (
        usable_transitions(db)
        .order_by(CareerTransition.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        Journey(
            transition_id=row.id,
            display_name=row.profile.display_name,
            headline=row.profile.headline,
            from_title=titles.get(row.from_occupation_id, "unknown role"),
            to_title=titles.get(row.to_occupation_id, "unknown role"),
            years_between=row.years_between,
            note=row.note,
            verification_status=row.verification_status,
            provenance=row.provenance,
        )
        for row in rows
    ]


def report(db: Session, transition: CareerTransition) -> int:
    """Record a dispute and recount. Caller stores the TransitionReport."""
    transition.report_count = (transition.report_count or 0) + 1
    db.commit()
    return transition.report_count
