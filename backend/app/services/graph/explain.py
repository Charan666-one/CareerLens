"""Turn a stored suggestion back into an account of why it appeared.

A note on wording. ESCO marks each occupation-competency link as
essential or optional, and the degree behind these numbers counts both —
2,097 competencies in v1.2.1 are only ever *preferred*, never required.
So the text says a competency is "wanted by" or "asked for by" N
occupations, never "required by" them. The looser verb is the accurate
one, and the stronger one would be a claim the reader cannot check
without counting.

Everything here is assembled from the persisted features and the real
graph edges behind them. Nothing is generated: if a sentence claims the
candidate shares a competency, there is a `HAS_COMPETENCY` edge and a
`REQUIRES_SKILL` edge to point at, and the path endpoint will return them.

That is the difference between an explanation and a plausible story, and
it is the whole reason the score components are stored per suggestion
rather than recomputed. A recomputed number can quietly disagree with the
ranking the user actually saw.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import Competency, Occupation, RecommendationFeature
from app.services.graph.discovery import (
    ADJACENT_MAX_NOVELTY,
    ANCHOR_MAX_DEGREE,
    BAND_ADJACENT,
    BAND_CLOSE,
    BAND_FAR,
)
from app.services.graph.specificity import occupation_degree

BAND_LABELS = {
    BAND_CLOSE: "Closely related",
    BAND_ADJACENT: "Adjacent",
    # Deliberately not "unexpected" in the user's words. The band means
    # the work overlaps least with their closest matches, which is not
    # the same as the suggestion being surprising to someone who knows
    # the field.
    BAND_FAR: "Further afield",
}


@dataclass
class Explanation:
    suggestion_id: UUID
    occupation_id: UUID
    title: str
    band: str
    band_label: str
    headline: str
    reasons: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    shared: list[dict] = field(default_factory=list)
    features: dict = field(default_factory=dict)


def _why_band(row: RecommendationFeature) -> str:
    if row.band == BAND_CLOSE:
        return (
            "Its day-to-day work overlaps substantially with the roles you "
            "already match most closely."
        )
    if row.band == BAND_ADJACENT:
        return (
            "Its work overlaps partly with the roles you match most closely — "
            "related, but not the same job."
        )
    return (
        "Its work overlaps little with the roles you match most closely, which "
        "is why it is listed further afield rather than as a close match."
    )


def build_explanation(
    db: Session, suggestion_id: UUID, user_id: UUID
) -> Explanation | None:
    """Assemble the account of one stored suggestion.

    Scoped to the owner: a suggestion is derived from someone's resume.
    """
    row = (
        db.query(RecommendationFeature)
        .filter(
            RecommendationFeature.id == suggestion_id,
            RecommendationFeature.user_id == user_id,
        )
        .first()
    )
    if row is None:
        return None

    occ = db.get(Occupation, row.occupation_id)
    if occ is None:
        return None

    degree = occupation_degree(db)
    shared_rows = (
        db.query(Competency)
        .filter(Competency.id.in_(row.shared_competency_ids or []))
        .all()
    )
    shared_rows.sort(key=lambda c: degree.get(c.id, 0))
    shared = [
        {
            "id": str(c.id),
            "label": c.preferred_label,
            "kind": c.concept_kind,
            "wanted_by_roles": degree.get(c.id, 0),
        }
        for c in shared_rows
    ]

    reasons: list[str] = []

    # Observed evidence first, when there is any. It is the only thing
    # here that is not inferred from the taxonomy, and on a far-band
    # suggestion it can be the reason the role appears at all — the
    # anchor rule would otherwise have dropped it. A rescued role that
    # cannot say why it is there is the unexplained output this design
    # exists to rule out.
    corroborated = row.corroborating_transitions or 0
    if corroborated:
        people = "person has" if corroborated == 1 else "people have"
        reasons.append(
            f"{corroborated} {people} told us they made this move. That is "
            f"contributed, not verified, and it is the only signal here that "
            f"was observed rather than derived from the taxonomy."
        )
        if row.band == BAND_FAR and row.anchor_degree > ANCHOR_MAX_DEGREE:
            reasons.append(
                f"Nothing you hold is distinctive enough to link you to this "
                f"role on its own — your rarest shared competency is wanted by "
                f"{row.anchor_degree} occupations. It is shown because somebody "
                f"has actually made the move, not because the overlap argues "
                f"for it."
            )

    if row.anchor_label and not (
        corroborated and row.band == BAND_FAR
        and row.anchor_degree > ANCHOR_MAX_DEGREE
    ):
        # The claim has to match the number. The anchor rule only gates
        # the far band, so a closely-related suggestion can legitimately
        # rest on a common competency — and saying it is "distinctive"
        # when 32 occupations want it is exactly the kind of overclaim
        # this product cannot make.
        if row.anchor_degree <= 2:
            reasons.append(
                f"You hold {row.anchor_label}, which only {row.anchor_degree} "
                f"occupation{'s' if row.anchor_degree != 1 else ''} in the whole "
                f"taxonomy ask for. That is the strongest single link to this role."
            )
        elif row.anchor_degree <= ANCHOR_MAX_DEGREE:
            reasons.append(
                f"You hold {row.anchor_label}, wanted by {row.anchor_degree} "
                f"occupations — uncommon enough to point at this role specifically "
                f"rather than at the labour market in general."
            )
        else:
            reasons.append(
                f"Your rarest link here is {row.anchor_label}, which "
                f"{row.anchor_degree} occupations want. That is common enough "
                f"that it says little on its own — this suggestion rests on the "
                f"combination of what you share, and on how much of the role's "
                f"work resembles the roles you already match."
            )
    if row.shared_count > 1:
        reasons.append(
            f"In total you share {row.shared_count} of the competencies this "
            f"role asks for."
        )
    reasons.append(_why_band(row))

    caveats: list[str] = []
    if row.knowledge_total:
        caveats.append(
            f"You hold {row.knowledge_held} of its {row.knowledge_total} knowledge "
            f"areas. A resume evidences what you know, not what you have done, so "
            f"this is a floor rather than a readiness score."
        )
    if row.band == BAND_FAR:
        caveats.append(
            f"Suggestions this far out are only shown when they rest on a "
            f"competency wanted by at most {ANCHOR_MAX_DEGREE} occupations. "
            f"Without that rule this list fills with roles that merely share "
            f"something common."
        )

    headline = (
        f"{occ.preferred_label} shares {row.shared_count} of your competencies, "
        f"anchored on {row.anchor_label or 'a shared competency'}."
    )

    return Explanation(
        suggestion_id=row.id,
        occupation_id=row.occupation_id,
        title=occ.preferred_label,
        band=row.band,
        band_label=BAND_LABELS.get(row.band, row.band),
        headline=headline,
        reasons=reasons,
        caveats=caveats,
        shared=shared,
        features={
            "alignment": row.alignment,
            "novelty": row.novelty,
            "feasibility": row.feasibility,
            "anchor_degree": row.anchor_degree,
            "shared_count": row.shared_count,
            "knowledge_held": row.knowledge_held,
            "knowledge_total": row.knowledge_total,
            "rank": row.rank,
            "novelty_thresholds": {
                "closely_related_below": 0.55,
                "adjacent_below": ADJACENT_MAX_NOVELTY,
            },
        },
    )
