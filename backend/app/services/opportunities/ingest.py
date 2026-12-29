"""Store fetched postings, and keep them honest about their age.

Upserts on (source, external_id), so a re-fetch updates a posting in
place and refreshes `verified_at` rather than creating a second copy.
That timestamp is the point: a posting is only known real as of the last
time it was seen in its feed, and the UI says so.

Each posting's text is run through the same skill normalizer the resume
stage uses, then across the MAPS_TO bridge into the taxonomy. That is
deliberate — it means a candidate, a role and a job posting are all
described in one vocabulary, so matching compares like with like instead
of comparing a resume to a job advert as two bags of words.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import FeedFetch, GraphEdge, Opportunity
from app.services.nlp.skill_normalizer import build_skill_lookup, extract_skills
from app.services.opportunities.sources import FETCHERS, MIN_FETCH_INTERVAL, RawPosting
from app.services.graph.skill_bridge import REL_MAPS_TO

BATCH = 200


@dataclass
class IngestReport:
    source: str
    fetched: int = 0
    stored: int = 0
    skipped_recent: bool = False

    def __str__(self) -> str:
        if self.skipped_recent:
            return f"{self.source}: fetched too recently, skipped"
        return f"{self.source}: {self.fetched} fetched, {self.stored} stored"


def _skill_to_competency(db: Session) -> dict:
    return {
        src: dst
        for src, dst in db.query(GraphEdge.src_id, GraphEdge.dst_id).filter(
            GraphEdge.rel_type == REL_MAPS_TO, GraphEdge.src_kind == "skill"
        )
    }


def last_fetch(db: Session, source: str) -> datetime | None:
    """When this feed was last *called*, successful or not.

    Read from `feed_fetches` rather than inferred from stored postings.
    Inferring it meant a feed that failed or returned nothing left no
    trace, so the interval had nothing to measure from and every retry
    went back out — in precisely the situation where the feed was down.
    """
    row = db.get(FeedFetch, source)
    return row.last_attempt_at if row else None


def _record_attempt(
    db: Session, source: str, count: int = 0, error: str | None = None
) -> None:
    """Stamp the attempt. Written before the call, updated after it."""
    now = datetime.now(timezone.utc)
    row = db.get(FeedFetch, source)
    if row is None:
        row = FeedFetch(source=source, last_attempt_at=now)
        db.add(row)
    row.last_attempt_at = now
    row.last_error = error
    if error is None:
        row.last_success_at = now
        row.last_count = count
    db.commit()


def store(db: Session, postings: list[RawPosting]) -> int:
    """Upsert postings and resolve their skills into the graph's terms."""
    if not postings:
        return 0

    lookup = build_skill_lookup(db)
    bridge = _skill_to_competency(db)
    now = datetime.now(timezone.utc)

    rows = []
    for p in postings:
        text = " ".join(filter(None, [p.title, p.excerpt, p.description,
                                      " ".join(p.tags)]))
        found = extract_skills(text, lookup, db)
        skill_ids = [f["skill_id"] for f in found]
        rows.append({
            "source": p.source, "external_id": p.external_id,
            "source_url": p.source_url, "title": p.title,
            "organisation": p.organisation, "description": p.description,
            "excerpt": p.excerpt, "location": p.location,
            "job_type": p.job_type, "seniority": p.seniority,
            "industries": p.industries, "tags": p.tags,
            "salary_text": p.salary_text, "posted_at": p.posted_at,
            "expires_at": p.expires_at, "verified_at": now,
            "extracted_skill_ids": skill_ids,
            "competency_ids": sorted(
                {bridge[s] for s in skill_ids if s in bridge}, key=str
            ),
        })

    stored = 0
    for start in range(0, len(rows), BATCH):
        chunk = rows[start:start + BATCH]
        stmt = insert(Opportunity).values(chunk)
        db.execute(stmt.on_conflict_do_update(
            constraint="uq_opportunity_source_ext",
            set_={
                "title": stmt.excluded.title,
                "source_url": stmt.excluded.source_url,
                "organisation": stmt.excluded.organisation,
                "description": stmt.excluded.description,
                "excerpt": stmt.excluded.excerpt,
                "location": stmt.excluded.location,
                "job_type": stmt.excluded.job_type,
                "seniority": stmt.excluded.seniority,
                "industries": stmt.excluded.industries,
                "tags": stmt.excluded.tags,
                "salary_text": stmt.excluded.salary_text,
                "posted_at": stmt.excluded.posted_at,
                "expires_at": stmt.excluded.expires_at,
                # The whole reason to re-fetch: this posting was still
                # in its feed just now.
                "verified_at": stmt.excluded.verified_at,
                "extracted_skill_ids": stmt.excluded.extracted_skill_ids,
                "competency_ids": stmt.excluded.competency_ids,
            },
        ))
        stored += len(chunk)
    db.commit()
    return stored


def ingest(db: Session, source: str, force: bool = False, **kwargs) -> IngestReport:
    """Fetch one feed and store it, respecting its rate guidance."""
    report = IngestReport(source=source)
    seen = last_fetch(db, source)
    if not force and seen and datetime.now(timezone.utc) - seen < MIN_FETCH_INTERVAL:
        # Refused rather than documented. Remotive asks for at most about
        # four calls a day and says excessive requests are blocked, so a
        # loop that calls this would lose access for everyone.
        report.skipped_recent = True
        return report

    # Stamped before the call: a feed that raises has still been called,
    # and must not be called again inside the interval.
    _record_attempt(db, source)
    try:
        postings = FETCHERS[source](**kwargs)
    except Exception as exc:
        _record_attempt(db, source, error=f"{type(exc).__name__}: {exc}"[:500])
        raise

    report.fetched = len(postings)
    report.stored = store(db, postings)
    _record_attempt(db, source, count=report.stored)
    return report


def expire_stale(db: Session, older_than: timedelta = timedelta(days=30)) -> int:
    """Drop postings whose feed stopped listing them.

    A posting that has not been seen in a month is no longer something
    the product can call real, and showing it would break the only
    promise this feature makes.
    """
    cutoff = datetime.now(timezone.utc) - older_than
    removed = db.query(Opportunity).filter(Opportunity.verified_at < cutoff).delete(
        synchronize_session=False
    )
    db.commit()
    return removed


if __name__ == "__main__":  # pragma: no cover
    import sys

    from app.db.database import SessionLocal

    session = SessionLocal()
    try:
        wanted = sys.argv[1:] or list(FETCHERS)
        for name in wanted:
            print(" ", ingest(session, name, force="--force" in sys.argv))
    finally:
        session.close()


def store_submission_skills(db: Session, row) -> object:
    """Resolve an approved submission into the graph's vocabulary.

    A user submission skips ingestion, so its skills were never
    extracted. Without this it would be searchable but match nothing,
    which looks like the moderation silently failing.
    """
    lookup = build_skill_lookup(db)
    bridge = _skill_to_competency(db)
    text = " ".join(filter(None, [row.title, row.organisation, row.description]))
    found = extract_skills(text, lookup, db)
    skill_ids = [f["skill_id"] for f in found]
    row.extracted_skill_ids = skill_ids
    row.competency_ids = sorted(
        {bridge[s] for s in skill_ids if s in bridge}, key=str
    )
    return row
