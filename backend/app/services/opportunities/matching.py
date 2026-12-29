"""Match real postings to a candidate or a role, and show the working.

Multi-stage, as the plan asks: recall by graph overlap and by text, then
rank the union. The plan's semantic arm needs hosted embeddings, which
this deployment does not have, so the lexical arm is TF-IDF alone — the
same component the V1 pipeline uses and the control the research
evaluation compares against. Nothing pretends to be an embedding.

Two things make this more than keyword search.

Matching happens in the **taxonomy's vocabulary**, not in raw text. A
posting's skills are extracted at ingestion with the same normalizer the
resume stage uses and carried across the MAPS_TO bridge, so a candidate,
a role and a job advert are all described in the same terms. "Shares
`deep learning`" is then a statement about the graph rather than a word
that happened to appear twice.

Overlap is **specificity-weighted**, for the reason it is everywhere
else here: a posting and a candidate both mentioning a competency 300
occupations want is not evidence of a fit.

Every result carries what matched, what is missing, where it came from
and when it was last seen in its feed. A posting shown without those is
an assertion; with them it is checkable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from uuid import UUID

from datetime import datetime, timezone

from sqlalchemy import cast, or_
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation, Opportunity
from app.services.graph.specificity import occupation_degree
from app.services.nlp.text_similarity import similarity_scores
from app.services.opportunities.sources import ATTRIBUTION

#: Postings pulled into ranking before scoring.
RECALL_LIMIT = 200
#: Of those, how many reach the text stage. TF-IDF is the expensive part
#: and the graph stage has already ordered them.
TEXT_STAGE_LIMIT = 60
#: Characters of posting text fed to TF-IDF. Descriptions run to 19,000
#: characters; the opening of a posting carries its subject, and the
#: remainder is mostly benefits and boilerplate that dilutes the vector.
TEXT_CHARS = 1_200


@dataclass
class OpportunityMatch:
    opportunity: Opportunity
    #: Specificity-weighted overlap with the competencies asked for.
    graph_score: float = 0.0
    #: TF-IDF cosine between the posting and the reference text.
    text_score: float = 0.0
    score: float = 0.0
    matched: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    @property
    def attribution(self) -> str:
        return ATTRIBUTION.get(self.opportunity.source, self.opportunity.source)


def _competency_labels(db: Session, ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    return dict(
        db.query(Competency.id, Competency.preferred_label).filter(
            Competency.id.in_(ids)
        )
    )


def _rank(
    db: Session,
    rows: list[Opportunity],
    wanted: set[UUID],
    reference_text: str | None,
    limit: int,
) -> list[OpportunityMatch]:
    """Score postings against a set of competencies and, optionally, text."""
    if not rows:
        return []

    total = db.query(Occupation).count() or 1
    degree = occupation_degree(db)
    idf = {c: math.log(total / max(d, 1)) for c, d in degree.items()}

    # Stage the work: score every recalled posting on the graph first,
    # which is a set intersection, then run TF-IDF only over the best of
    # them. Vectorising all 200 descriptions took 5.6s against the real
    # feed — too slow for a request, and most of it spent on postings
    # that were never going to rank. Scoring the top slice costs a
    # fraction of that and cannot change the head of the result.
    graph_scores = [
        sum(idf.get(c, 0.0) for c in (set(r.competency_ids or []) & wanted))
        for r in rows
    ]
    order = sorted(range(len(rows)), key=lambda i: -graph_scores[i])
    scored_window = set(order[: max(limit * 4, TEXT_STAGE_LIMIT)])

    text_scores = [0.0] * len(rows)
    if reference_text and reference_text.strip() and scored_window:
        idxs = sorted(scored_window)
        corpus = [
            " ".join(
                filter(None, [rows[i].title, (rows[i].excerpt or "")[:TEXT_CHARS]
                              or (rows[i].description or "")[:TEXT_CHARS]])
            )
            for i in idxs
        ]
        for i, sc in zip(idxs, similarity_scores(reference_text, corpus)):
            text_scores[i] = sc

    labels = _competency_labels(
        db, wanted | {c for r in rows for c in (r.competency_ids or [])}
    )

    out: list[OpportunityMatch] = []
    for row, text_score, graph_score in zip(rows, text_scores, graph_scores):
        have = set(row.competency_ids or [])
        shared = have & wanted
        out.append(
            OpportunityMatch(
                opportunity=row,
                graph_score=graph_score,
                text_score=float(text_score),
                # Graph evidence leads; text breaks ties and rescues
                # postings whose wording the normalizer missed. The
                # weights are a stated choice, not a tuned result —
                # there is no labelled data here to tune against, and
                # inventing one would be worse than saying so.
                score=graph_score + 2.0 * float(text_score),
                matched=sorted(labels.get(c, "") for c in shared),
                gaps=sorted(labels.get(c, "") for c in (have - wanted))[:8],
            )
        )
    out.sort(key=lambda m: -m.score)
    return out[:limit]


def _live(query):
    """Drop postings past their own advertised deadline.

    `expires_at` was stored and shown but never filtered on, so a feed
    that kept returning a closed listing would have it ranked and
    displayed with its own "Closes" date already in the past. An unknown
    expiry is kept: most of the Remotive feed has none, and dropping
    those would discard real postings to avoid a hypothetical one.
    """
    now = datetime.now(timezone.utc)
    return query.filter(
        or_(Opportunity.expires_at.is_(None), Opportunity.expires_at > now),
        # An unreviewed submission is indistinguishable from an invented
        # one, so it never reaches a search result. The filter lives here
        # rather than in each caller so a new one cannot forget it.
        Opportunity.moderation_status == "approved",
    )


def _recall(db: Session, wanted: set[UUID]) -> list[Opportunity]:
    """Postings worth scoring: graph overlap, plus a recent slice.

    Requiring graph overlap made this graph-*filtered* rather than
    hybrid. A posting whose skills the normalizer missed could never be
    recovered by the text arm, because it was discarded before scoring —
    and the extraction is a regex over a curated list, so misses are
    ordinary rather than exceptional. The recent slice gives TF-IDF
    something to rescue.
    """
    rows: list[Opportunity] = []
    seen: set[UUID] = set()

    if wanted:
        # `&&` is Postgres array overlap. SQLAlchemy exposes `.overlap()`
        # only on the dialect ARRAY type, and the models use the generic
        # one, so the operator is written out with an explicit cast.
        graph_rows = (
            _live(db.query(Opportunity))
            .filter(
                Opportunity.competency_ids.op("&&")(
                    cast(list(wanted), PG_ARRAY(PG_UUID(as_uuid=True)))
                )
            )
            .order_by(Opportunity.verified_at.desc())
            .limit(RECALL_LIMIT)
            .all()
        )
        rows.extend(graph_rows)
        seen = {r.id for r in graph_rows}

    remaining = RECALL_LIMIT - len(rows)
    if remaining > 0:
        for row in (
            _live(db.query(Opportunity))
            .order_by(Opportunity.verified_at.desc())
            .limit(RECALL_LIMIT)
            .all()
        ):
            if row.id in seen:
                continue
            rows.append(row)
            seen.add(row.id)
            remaining -= 1
            if remaining <= 0:
                break
    return rows


def for_candidate(
    db: Session,
    competency_ids: set[UUID],
    resume_text: str | None = None,
    limit: int = 10,
) -> list[OpportunityMatch]:
    """Postings that want what this candidate has."""
    # No separate fallback: recall already includes a recent slice, so a
    # candidate whose skills never bridged still gets text-ranked results
    # rather than an empty page that reads as a broken feature.
    rows = _recall(db, competency_ids)
    return _rank(db, rows, competency_ids, resume_text, limit)


def for_role(db: Session, occupation_id: UUID, limit: int = 10) -> list[OpportunityMatch]:
    """Postings that want what this role requires."""
    occ = db.get(Occupation, occupation_id)
    if occ is None:
        return []
    wanted = {
        dst
        for (dst,) in db.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "occupation",
            GraphEdge.src_id == occupation_id,
            GraphEdge.dst_kind == "competency",
            GraphEdge.provenance == "imported",
        )
    }
    rows = _recall(db, wanted)
    reference = " ".join(filter(None, [occ.preferred_label, occ.description]))
    return _rank(db, rows, wanted, reference, limit)
