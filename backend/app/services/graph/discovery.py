"""Career discovery: which roles to suggest, and why.

The pipeline is candidate representation -> graph exploration -> alignment
-> novelty -> feasibility -> ranking, and every score it produces is a
function of stored edges rather than a model output, so each suggestion
can be explained by pointing at the data it came from.

Three decisions shaped this, each made after looking at what the real
taxonomy does rather than at what sounded principled.

**Alignment is specificity-weighted.** Counting shared competencies makes
a role that wants "use different communication channels" look as relevant
as one that wants "deep learning". Alignment sums IDF over the shared
competencies instead, so evidence is weighted by how much each shared
competency actually narrows the field.

**A suggestion must rest on a distinctive link.** This is the rule that
stops the whole thing degenerating. Scored on alignment alone, a devops
profile returns *marine engineering technician*, *hydropower technician*
and *electromechanical drafter*, all tied, all reached through the same
two competencies — `data mining` and `cloud technologies` — which 32 and
46 occupations share. Those are real edges and a meaningless suggestion.
So a role only qualifies as a cross-field discovery if at least one
shared competency is wanted by no more than `ANCHOR_MAX_DEGREE`
occupations. That number is the measured 90th percentile of the degree
distribution, not a guess: median 4, p90 20, p99 104, max 340.

**Novelty is competency distance, not ISCO distance.** ISCO major groups
encode skill level, not field — 1 is managers, 2 professionals, 3
technicians — so ISCO distance rates "financial analyst -> financial
manager" as a leap into another field when it is an ordinary promotion.
Novelty is measured as distance in competency space instead.

The similarity underneath it is an IDF-weighted *overlap coefficient*,
not cosine or Jaccard. ESCO role sizes vary enormously — `software
developer` carries 108 competencies, most of them a list of programming
languages, while `cloud engineer` carries 45 — and both cosine and
Jaccard read that size gap as distance, rating `cloud engineer` as more
remote from `software developer` than `artificial intelligence engineer`
is. Overlap divides by the smaller profile, so it compares the roles
rather than their verbosity.

A known characteristic, stated rather than hidden: a role can land in the
far band while looking obvious to a practitioner, because ESCO models its
day-to-day work as sharing little with the user's closest matches. The
band is therefore presented as "further afield" rather than as a claim
that the suggestion is surprising.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation
from app.services.graph.candidate import REL_HAS_COMPETENCY
from app.services.alumni import service as alumni_service
from app.services.graph.specificity import occupation_degree

#: A cross-field suggestion must share at least one competency wanted by
#: no more than this many occupations. The measured p90 of the degree
#: distribution — above it, a competency is in the most common tenth of
#: the taxonomy and cannot carry a suggestion on its own.
ANCHOR_MAX_DEGREE = 20

#: Below this, a role is doing much the same work as the candidate's
#: closest matches.
CLOSE_MAX_NOVELTY = 0.55
#: Above this, its work overlaps little with them.
ADJACENT_MAX_NOVELTY = 0.80

#: How many of the best-aligned roles define "where the candidate already
#: is". Novelty is distance from these.
CORE_SIZE = 5

#: A suggestion needs at least this many shared competencies. One shared
#: competency is a coincidence, not a career direction.
MIN_SHARED = 2

BAND_CLOSE = "closely_related"
BAND_ADJACENT = "adjacent"
BAND_FAR = "unexpected"


@dataclass
class Suggestion:
    occupation_id: UUID
    title: str
    isco_group: str | None
    band: str
    #: Specificity-weighted sum over shared competencies.
    alignment: float
    #: 1 - overlap with the candidate's closest matches.
    novelty: float
    #: Share of the role's knowledge areas the candidate already holds.
    feasibility: float
    #: The rarest shared competency: how many occupations want it.
    anchor_degree: int
    anchor_label: str
    shared_ids: list[UUID] = field(default_factory=list)
    shared_labels: list[str] = field(default_factory=list)
    knowledge_held: int = 0
    knowledge_total: int = 0
    #: How many people are documented as having actually made this move.
    #: Almost always 0 — see the alumni service. When it is not, it is
    #: the one signal here that is observed rather than inferred from
    #: the taxonomy, so it is reported rather than folded into a score.
    corroborating_transitions: int = 0

    def features(self) -> dict[str, float | int | str]:
        """Everything the ranking used, for persistence and explanation."""
        return {
            "alignment": round(self.alignment, 4),
            "novelty": round(self.novelty, 4),
            "feasibility": round(self.feasibility, 4),
            "corroborating_transitions": self.corroborating_transitions,
            "anchor_degree": self.anchor_degree,
            "anchor_label": self.anchor_label,
            "shared_count": len(self.shared_ids),
            "knowledge_held": self.knowledge_held,
            "knowledge_total": self.knowledge_total,
        }


@dataclass
class DiscoveryResult:
    closely_related: list[Suggestion] = field(default_factory=list)
    adjacent: list[Suggestion] = field(default_factory=list)
    unexpected: list[Suggestion] = field(default_factory=list)
    #: Cross-field roles rejected for resting only on common competencies.
    #: Counted over every scored role, not only those reached before the
    #: bands filled: the number is presented to the user as how many were
    #: set aside, so it has to describe the data rather than the page
    #: size. Classification used to stop once all three bands were full,
    #: which reported 0 at per_band=2 and 21 at per_band=5 for the same
    #: profile — and 0 reads as "nothing was filtered".
    dropped_unanchored: int = 0
    considered: int = 0

    def all(self) -> list[Suggestion]:
        return self.closely_related + self.adjacent + self.unexpected


def _role_competencies(db: Session) -> dict[UUID, set[UUID]]:
    out: dict[UUID, set[UUID]] = defaultdict(set)
    for src, dst in db.query(GraphEdge.src_id, GraphEdge.dst_id).filter(
        GraphEdge.src_kind == "occupation",
        GraphEdge.dst_kind == "competency",
        GraphEdge.provenance == "imported",
    ):
        out[src].add(dst)
    return out


def candidate_competencies(db: Session, node_id: UUID) -> set[UUID]:
    """What the candidate's graph node declares they hold."""
    return {
        dst
        for (dst,) in db.query(GraphEdge.dst_id).filter(
            GraphEdge.src_kind == "candidate",
            GraphEdge.src_id == node_id,
            GraphEdge.rel_type == REL_HAS_COMPETENCY,
        )
    }


def discover(
    db: Session,
    node_id: UUID,
    per_band: int = 5,
) -> DiscoveryResult:
    """Rank and band the roles a candidate's competencies reach."""
    held = candidate_competencies(db, node_id)
    result = DiscoveryResult()
    if len(held) < MIN_SHARED:
        return result

    total_occupations = db.query(Occupation).count() or 1
    degree = occupation_degree(db)
    idf = {c: math.log(total_occupations / max(d, 1)) for c, d in degree.items()}
    roles = _role_competencies(db)

    labels = dict(db.query(Competency.id, Competency.preferred_label))
    kinds = dict(db.query(Competency.id, Competency.concept_kind))

    scored: list[tuple[float, UUID, set[UUID]]] = []
    for role_id, comps in roles.items():
        shared = comps & held
        if len(shared) < MIN_SHARED:
            continue
        scored.append((sum(idf.get(c, 0.0) for c in shared), role_id, shared))
    scored.sort(key=lambda t: -t[0])
    result.considered = len(scored)
    if not scored:
        return result

    # Squared IDF mass per role, for the overlap measure.
    mass = {
        r: sum(idf.get(c, 0.0) ** 2 for c in comps) for r, comps in roles.items()
    }

    def similarity(a: UUID, b: UUID) -> float:
        smaller = min(mass.get(a, 0.0), mass.get(b, 0.0))
        if not smaller:
            return 0.0
        return sum(idf.get(c, 0.0) ** 2 for c in roles[a] & roles[b]) / smaller

    core = [r for _, r, _ in scored[:CORE_SIZE]]

    def novelty(role_id: UUID) -> float:
        best = max(
            (similarity(role_id, h) for h in core if h != role_id), default=0.0
        )
        return 1.0 - best

    occupations = {
        o.id: o
        for o in db.query(Occupation).filter(
            Occupation.id.in_([r for _, r, _ in scored])
        )
    }
    # Observed moves into any role under consideration. Consent,
    # moderation and disputes are all enforced inside this call, so
    # discovery never has to know the rules — it only has to ask.
    corroboration = alumni_service.transitions_into(
        db, {r for _, r, _ in scored}
    )

    for alignment, role_id, shared in scored:
        occ = occupations.get(role_id)
        if occ is None:
            continue
        nov = novelty(role_id)
        anchor = min(shared, key=lambda c: degree.get(c, 0))
        anchor_degree = degree.get(anchor, 0)

        if nov < CLOSE_MAX_NOVELTY:
            band = BAND_CLOSE
        elif nov < ADJACENT_MAX_NOVELTY:
            band = BAND_ADJACENT
        else:
            band = BAND_FAR
            # The rule that keeps the far band meaningful — unless
            # somebody has actually made this move. The anchor rule is a
            # heuristic standing in for "is this move real?", and a
            # documented transition answers that question directly, with
            # better evidence than a degree count. The suggestion
            # carries the count, so a rescued role says why it is here
            # rather than appearing unexplained.
            if anchor_degree > ANCHOR_MAX_DEGREE and not corroboration.get(role_id):
                result.dropped_unanchored += 1
                continue

        bucket = {
            BAND_CLOSE: result.closely_related,
            BAND_ADJACENT: result.adjacent,
            BAND_FAR: result.unexpected,
        }[band]
        if len(bucket) >= per_band:
            continue  # already enough to show; the counts above still stand

        knowledge = [c for c in roles[role_id] if kinds.get(c) == "knowledge"]
        knowledge_held = [c for c in knowledge if c in held]
        bucket.append(
            Suggestion(
                occupation_id=role_id,
                title=occ.preferred_label,
                isco_group=occ.isco_group,
                band=band,
                alignment=alignment,
                novelty=nov,
                feasibility=(len(knowledge_held) / len(knowledge)) if knowledge else 0.0,
                anchor_degree=anchor_degree,
                anchor_label=labels.get(anchor, ""),
                shared_ids=sorted(shared, key=lambda c: degree.get(c, 0)),
                shared_labels=[
                    labels.get(c, "")
                    for c in sorted(shared, key=lambda c: degree.get(c, 0))
                ],
                knowledge_held=len(knowledge_held),
                knowledge_total=len(knowledge),
                corroborating_transitions=corroboration.get(role_id, 0),
            )
        )
    return result
