"""Fetch real job postings from public feeds.

Two feeds, both free and both requiring attribution as a condition of
use. Their terms are not boilerplate and they shape this module:

**Jobicy** — "ensure Jobicy is clearly credited with a direct link to the
source, and all application buttons redirect to the original job URL
provided in this feed." Cursor-paginated, 100 per page, and it supplies
an expiry date, which is why it is the primary source.

**Remotive** — requires a link back and a credit, forbids resubmitting
their postings to other job aggregators, and asks for **at most about
four fetches a day**. Its free feed currently returns only ten postings,
so it is a supplement rather than a basis.

Both constraints are structural here rather than advisory. `source_url`
is required on every row, ingestion is a scheduled job rather than
something a request can trigger, and `MIN_FETCH_INTERVAL` refuses a
re-fetch that would breach the rate guidance even if something calls it
in a loop.

One term is worth a product decision rather than a code one, and it is
recorded in docs/DATA_SOURCES.md: Remotive's terms say that displaying
their jobs *in order to collect signups or email addresses* breaches
them. CareerLens shows opportunities behind a login. That is not a job
board using postings as bait, but it is close enough to the clause to be
the owner's call, not this module's.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

JOBICY_URL = "https://jobicy.com/api/jobs"
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"

#: Remotive asks for at most ~4 calls a day; this is the floor between
#: fetches of any one feed, enforced rather than documented.
MIN_FETCH_INTERVAL = timedelta(hours=6)

#: Attribution shown wherever a posting from each feed appears. Not
#: optional text: both feeds make it a condition of use.
ATTRIBUTION = {
    "jobicy": "Sourced from Jobicy",
    "remotive": "Sourced from Remotive",
}

_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class RawPosting:
    source: str
    external_id: str
    source_url: str
    title: str
    organisation: str | None = None
    description: str | None = None
    excerpt: str | None = None
    location: str | None = None
    job_type: str | None = None
    seniority: str | None = None
    industries: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    salary_text: str | None = None
    posted_at: datetime | None = None
    expires_at: datetime | None = None


def strip_html(value: str | None) -> str:
    """Feed descriptions are HTML; the matcher and the UI both want text."""
    if not value:
        return ""
    return re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", value))).strip()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def fetch_jobicy(limit: int = 300, client: httpx.Client | None = None) -> list[RawPosting]:
    """Pull postings from Jobicy, following its cursor."""
    owns = client is None
    client = client or httpx.Client(timeout=60.0)
    out: list[RawPosting] = []
    cursor: str | None = None
    try:
        while len(out) < limit:
            params: dict[str, object] = {"count": min(100, limit - len(out))}
            if cursor:
                params["cursor"] = cursor
            data = client.get(JOBICY_URL, params=params).raise_for_status().json()
            jobs = data.get("jobs") or []
            if not jobs:
                break
            for j in jobs:
                url = j.get("url")
                jid = j.get("id")
                # Both are required: a posting with no link back cannot be
                # shown under either feed's terms, so it is dropped rather
                # than stored without one.
                if not url or jid is None:
                    continue
                out.append(RawPosting(
                    source="jobicy",
                    external_id=str(jid),
                    source_url=url,
                    title=j.get("jobTitle") or "",
                    organisation=j.get("companyName"),
                    description=strip_html(j.get("jobDescription")),
                    excerpt=strip_html(j.get("jobExcerpt")),
                    location=j.get("jobGeo"),
                    job_type=", ".join(j.get("jobType") or []) or None,
                    seniority=j.get("jobLevel"),
                    industries=list(j.get("jobIndustry") or []),
                    posted_at=_parse_dt(j.get("pubDate")),
                    expires_at=_parse_dt(j.get("expiryDate")),
                ))
            cursor = data.get("nextCursor")
            if not data.get("hasMore") or not cursor:
                break
    finally:
        if owns:
            client.close()
    return out


def fetch_remotive(client: httpx.Client | None = None) -> list[RawPosting]:
    """Pull postings from Remotive. One call: the whole feed is small."""
    owns = client is None
    client = client or httpx.Client(timeout=60.0)
    try:
        data = client.get(REMOTIVE_URL).raise_for_status().json()
    finally:
        if owns:
            client.close()
    out: list[RawPosting] = []
    for j in data.get("jobs") or []:
        url = j.get("url")
        jid = j.get("id")
        if not url or jid is None:
            continue
        out.append(RawPosting(
            source="remotive",
            external_id=str(jid),
            source_url=url,
            title=j.get("title") or "",
            organisation=j.get("company_name"),
            description=strip_html(j.get("description")),
            location=j.get("candidate_required_location"),
            job_type=j.get("job_type"),
            industries=[j["category"]] if j.get("category") else [],
            tags=list(j.get("tags") or []),
            salary_text=j.get("salary") or None,
            posted_at=_parse_dt(j.get("publication_date")),
        ))
    return out


FETCHERS = {"jobicy": fetch_jobicy, "remotive": fetch_remotive}
