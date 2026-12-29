"""Keep the opportunity table true without anyone touching the database.

That is the whole bar for this phase: an expired posting disappears on
its own. Until now `expire_stale` existed and nothing ever called it,
which is the same as not having it — the function passed its tests and
the table still filled up with dead listings.

Four jobs, run together and reported together:

**fetch / re-verify** — pull each feed and upsert. A posting still in
its feed gets a fresh `verified_at`, which is the only evidence that it
is still real. `ingest` refuses a call inside its own interval, so
running this often is cheap and safe.

**deduplicate** — the same job can reach two feeds. There are none today
(0 of 310 postings share a title and organisation across sources), so
this is defensive; it is written anyway because the alternative is
discovering it by showing a user the same job twice.

**expire** — drop postings past their advertised deadline, and postings
no feed has listed for a month. Two different kinds of dead: one the
feed told us about, one it simply stopped mentioning.

Scheduled in-process rather than from a queue or an external runner.
The plan called for scheduled Actions; a worker inside the app needs no
secret, no second service and no configuration, and the instance is
already kept awake for most of the day. `docs/DATA_SOURCES.md` records
how to drive the same entry point from a scheduled Action instead, for
a deployment that would rather do it that way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import Opportunity
from app.services.opportunities.ingest import FETCHERS, ingest

#: A posting unseen in any feed for this long is no longer something the
#: product can call real.
UNSEEN_LIMIT = timedelta(days=30)


@dataclass
class MaintenanceReport:
    feeds: list[str] = field(default_factory=list)
    deduplicated: int = 0
    expired_by_deadline: int = 0
    expired_unseen: int = 0

    def __str__(self) -> str:
        parts = list(self.feeds)
        if self.deduplicated:
            parts.append(f"{self.deduplicated} duplicates removed")
        if self.expired_by_deadline:
            parts.append(f"{self.expired_by_deadline} past their deadline")
        if self.expired_unseen:
            parts.append(f"{self.expired_unseen} unseen for {UNSEEN_LIMIT.days} days")
        return "; ".join(parts) or "nothing to do"


def deduplicate(db: Session) -> int:
    """Collapse one job that reached more than one feed.

    Keeps the most recently verified copy. Matched on title,
    organisation and location rather than URL, because two feeds
    carrying one job give it two different URLs — the URL is what
    differs, not what identifies.

    Location is part of the key, and only groups spanning more than one
    feed are touched. Both guards are for the same mistake: one employer
    advertising the same role in two cities, or genuinely hiring two
    people for it, is not a duplicate, and collapsing it would delete an
    open job from search. Within a single feed `external_id` already
    rules out a true repeat, so a same-titled pair there is far more
    likely to be two real openings than one listed twice.
    """
    groups = (
        db.query(
            Opportunity.title,
            Opportunity.organisation,
            Opportunity.location,
        )
        .filter(Opportunity.organisation.isnot(None))
        .group_by(Opportunity.title, Opportunity.organisation, Opportunity.location)
        .having(func.count(func.distinct(Opportunity.source)) > 1)
        .all()
    )
    removed = 0
    for title, org, location in groups:
        rows = (
            db.query(Opportunity)
            .filter(
                Opportunity.title == title,
                Opportunity.organisation == org,
                Opportunity.location.is_(None)
                if location is None
                else Opportunity.location == location,
            )
            .order_by(Opportunity.verified_at.desc())
            .all()
        )
        for row in rows[1:]:
            db.delete(row)
            removed += 1
    if removed:
        db.commit()
    return removed


def expire(db: Session) -> tuple[int, int]:
    """Remove dead listings. Returns (past deadline, unseen too long)."""
    now = datetime.now(timezone.utc)

    by_deadline = (
        db.query(Opportunity)
        .filter(Opportunity.expires_at.isnot(None), Opportunity.expires_at < now)
        .delete(synchronize_session=False)
    )
    unseen = (
        db.query(Opportunity)
        .filter(Opportunity.verified_at < now - UNSEEN_LIMIT)
        .delete(synchronize_session=False)
    )
    db.commit()
    return by_deadline, unseen


def run(db: Session, force: bool = False) -> MaintenanceReport:
    """Everything that keeps the table honest, in one call."""
    report = MaintenanceReport()
    for source in FETCHERS:
        try:
            report.feeds.append(str(ingest(db, source, force=force)))
        except Exception as exc:
            # A feed being down must never stop expiry running: a stale
            # table is the failure this job exists to prevent.
            db.rollback()
            report.feeds.append(f"{source}: failed ({type(exc).__name__})")

    report.deduplicated = deduplicate(db)
    report.expired_by_deadline, report.expired_unseen = expire(db)
    return report


if __name__ == "__main__":  # pragma: no cover
    import sys

    from app.db.database import SessionLocal

    session = SessionLocal()
    try:
        print(" ", run(session, force="--force" in sys.argv))
    finally:
        session.close()
