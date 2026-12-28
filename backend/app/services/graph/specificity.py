"""How much a competency tells you about which occupation you are looking at.

The problem this solves is the one that decides whether a graph view is
readable. ESCO's occupation-to-competency edges are wildly uneven: the
median competency sits on 4 occupations, but the top of the distribution
sits on 300+. Measured on v1.2.1:

    median 4 · mean 9.4 · p90 20 · p99 104 · max 340

and the biggest hubs are things like *use different communication
channels* (340), *create solutions to problems* (339), *have computer
literacy* (318). Those are real relations, not noise in the data — but
they carry almost no information about *which* occupation you are looking
at, and a map that draws them turns into the hairball of arbitrary lines
the product is explicitly not supposed to be.

`reuse_level` looks like the natural filter and is not: ESCO's transversal
concepts have **no** occupation relations at all (0 of 126,051 edges), so
the hubs are all `cross-sector` and the field cannot separate them.

So specificity is measured from the graph itself, as inverse document
frequency over occupations:

    specificity(c) = ln(total_occupations / occupations_requiring(c))

A competency on 2 occupations scores ~7.3; one on 278 scores ~2.4. It is
the standard IDF term, it needs no tuning, and it is explainable to a
user in one sentence: *how many other roles also want this*.
"""

from __future__ import annotations

import math
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import GraphEdge, Occupation

#: Computed once per process. The taxonomy is static for the life of a
#: deployment — it changes only when a new seed is loaded at boot — so
#: recomputing per request would be a GROUP BY over 126k edges for an
#: answer that cannot have changed. Roughly 14k floats, a couple of MB.
_CACHE: dict[str, object] = {}


def occupation_degree(db: Session) -> dict[UUID, int]:
    """How many occupations require or prefer each competency."""
    cached = _CACHE.get("degree")
    if cached is None:
        cached = {
            cid: n
            for cid, n in db.query(GraphEdge.dst_id, func.count())
            .filter(
                GraphEdge.src_kind == "occupation",
                GraphEdge.dst_kind == "competency",
                GraphEdge.provenance == "imported",
            )
            .group_by(GraphEdge.dst_id)
            .all()
        }
        _CACHE["degree"] = cached
    return cached  # type: ignore[return-value]


def specificity_map(db: Session) -> dict[UUID, float]:
    """competency id -> IDF score. Higher means more distinctive."""
    cached = _CACHE.get("specificity")
    if cached is None:
        total = db.query(Occupation).count() or 1
        cached = {
            cid: math.log(total / n)
            for cid, n in occupation_degree(db).items()
            if n > 0
        }
        _CACHE["specificity"] = cached
    return cached  # type: ignore[return-value]


def reset_cache() -> None:
    """Drop the memo. For tests, and after loading a new taxonomy."""
    _CACHE.clear()


def describe(degree: int, total_occupations: int) -> str:
    """One plain sentence a user can read, rather than a bare number.

    The score itself means nothing to anyone outside the codebase; the
    count it comes from means something immediately.
    """
    if degree <= 1:
        return "Wanted by only this role"
    if degree <= 5:
        return f"Wanted by {degree} roles — highly distinctive"
    if degree <= 25:
        return f"Wanted by {degree} roles"
    if degree <= 100:
        return f"Wanted by {degree} roles — common across the sector"
    return f"Wanted by {degree} roles — near-universal, says little about fit"
