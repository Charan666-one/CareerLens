"""Routes from where a candidate is to a role they want.

What a pathway is here
----------------------
A sequence of real occupations ending at the target, where each step is
an employable position in its own right, not a milestone invented to
make a chart. The value of a route is not that it costs less in total —
usually it costs more — but that it breaks an impossible leap into
stages you can actually be hired at.

The naive version of this does not work, and it fails loudly enough to
be worth recording. Ranking stepping stones by how little they cost to
reach produces: *become a bricklayer, then an artificial intelligence
engineer*. Bricklayer requires one knowledge area the candidate lacks,
so it looks like the cheapest possible first step — and reaching it
closes nothing at all, leaving the same 61 gaps as going direct.

A stepping stone earns its place by what it **closes**, not by what it
costs. Measured against the real taxonomy, filtering on overlap with the
target discards 2,835 of 3,038 occupations as teaching nothing toward
it, and the survivors are the ones a person would name: knowledge
engineer closes 50 of 61 gaps to AI engineer, ICT system architect 42,
software architect 40.

Closure alone is still not enough, and the second failure is subtler.
Ranked that way, *3D modeller* comes second on the route to artificial
intelligence engineer, "closing" 37 gaps. Inspect them and they are
COBOL, Common Lisp, Erlang, Haskell, PHP — ESCO attaches a long list of
programming languages to many ICT occupations, so any two of them
overlap heavily on a list that distinguishes neither. Weighting by
specificity barely helps: those languages sit at a median of 44
occupations each, so sheer count still wins.

So a stone must also *resemble* the target, measured with the same
IDF-weighted overlap coefficient Phase 4 uses for novelty. At a
similarity floor of 0.45, five of 203 surviving stones remain for that
target — knowledge engineer at 0.63, ICT system architect at 0.45,
database designer at 0.51 — while 3D modeller (0.43) and
telecommunications engineer (0.37) drop out. The floor is a judgement,
not a derived constant, and it is written here with the numbers it
admits and excludes so the next person can move it knowingly.

Why knowledge only
------------------
Gaps are counted over `knowledge` competencies, as everywhere else in
this codebase. ESCO's other essentials are activities — "apply for
research funding" — which a resume cannot evidence and a course cannot
teach, so counting them would inflate every gap with things nobody can
tick off.

Effort
------
Reported as a count of knowledge areas, plus weeks where the taxonomy
can be bridged back to a curated skill that carries a learn time. ESCO
has no effort data of its own and none is invented: a route says "17 to
learn, 9 of them with an estimate totalling 34 weeks" rather than
guessing at the other 8.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation, Skill
from app.services.graph.skill_bridge import REL_MAPS_TO
from app.services.graph.specificity import occupation_degree

#: Stepping stones considered before ranking.
CANDIDATE_STONES = 400

#: How much a stone must resemble the target, as an IDF-weighted overlap
#: coefficient. Below this, a role can still "close" many of the target's
#: gaps while having nothing to do with it — see the module docstring.
MIN_TARGET_SIMILARITY = 0.45


@dataclass
class Effort:
    """What a step costs, with the part that is actually known marked."""

    missing: int = 0
    #: Of those, how many map back to a skill with a published learn time.
    estimated: int = 0
    weeks: float = 0.0

    def describe(self) -> str:
        if not self.missing:
            return "nothing further to learn"
        if not self.estimated:
            return f"{self.missing} knowledge areas, no learn-time estimates available"
        return (
            f"{self.missing} knowledge areas; {self.estimated} of them carry an "
            f"estimate totalling about {self.weeks:.0f} weeks"
        )


@dataclass
class Step:
    occupation_id: UUID
    title: str
    isco_group: str | None
    #: Knowledge areas to acquire before this step is reachable.
    effort: Effort = field(default_factory=Effort)
    gained: list[str] = field(default_factory=list)
    #: Target gaps still open once this step is reached.
    remaining_after: int = 0


@dataclass
class Route:
    steps: list[Step] = field(default_factory=list)
    #: Sum of each step's missing count. Stated, but not the point: a
    #: staged route is usually larger in total and better in practice.
    total_missing: int = 0
    kind: str = "direct"  # direct | staged


@dataclass
class PathwayResult:
    target_id: UUID
    target_title: str
    #: Knowledge areas the target wants that the candidate lacks.
    direct_missing: list[str] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    #: True when any competency in `held` was supplied hypothetically.
    simulated: bool = False
    #: The hypothetical competencies, named so every surface can mark
    #: them. A simulation that cannot be told from fact is worse than no
    #: simulation at all.
    simulated_competencies: list[str] = field(default_factory=list)


def _knowledge_by_role(db: Session) -> dict[UUID, set[UUID]]:
    """Essential knowledge per occupation — what a role actually requires.

    Essential only, matching what the role panel counts. Including
    optional links as well is not a rounding difference on this data:
    artificial intelligence engineer has 19 essential knowledge areas
    and 64 once optional ones are added, database designer 11 against
    78. Counting both made the same role two different sizes on two
    screens, and inflated every route several-fold.
    """
    kinds = dict(db.query(Competency.id, Competency.concept_kind))
    out: dict[UUID, set[UUID]] = defaultdict(set)
    for src, dst in db.query(GraphEdge.src_id, GraphEdge.dst_id).filter(
        GraphEdge.src_kind == "occupation",
        GraphEdge.dst_kind == "competency",
        GraphEdge.provenance == "imported",
        GraphEdge.rel_type == "REQUIRES_SKILL",
    ):
        if kinds.get(dst) == "knowledge":
            out[src].add(dst)
    return out


def _all_competencies(
    db: Session, only: set[UUID] | None = None
) -> dict[UUID, set[UUID]]:
    """Every competency per occupation, knowledge and activity alike.

    Resemblance is measured over the whole profile — essential and
    optional, knowledge and activity. Two roles doing the same work
    share their activities too, and an optional link still says
    something about what a job involves. That is a different question
    from "what must I learn", which counts essentials only.
    """
    out: dict[UUID, set[UUID]] = defaultdict(set)
    query = db.query(GraphEdge.src_id, GraphEdge.dst_id).filter(
        GraphEdge.src_kind == "occupation",
        GraphEdge.dst_kind == "competency",
        GraphEdge.provenance == "imported",
    )
    if only is not None:
        query = query.filter(GraphEdge.src_id.in_(list(only)))
    for src, dst in query:
        out[src].add(dst)
    return out


def _learn_weeks(db: Session) -> dict[UUID, float]:
    """Weeks per competency, where a curated skill supplies one.

    Only competencies reachable through the MAPS_TO bridge have an
    estimate; the rest are reported as unestimated rather than guessed.
    """
    weeks = dict(db.query(Skill.id, Skill.avg_learn_weeks))
    out: dict[UUID, float] = {}
    for src, dst in db.query(GraphEdge.src_id, GraphEdge.dst_id).filter(
        GraphEdge.rel_type == REL_MAPS_TO, GraphEdge.src_kind == "skill"
    ):
        w = weeks.get(src)
        if w:
            out[dst] = min(out.get(dst, float(w)), float(w))
    return out


def _effort(missing: set[UUID], weeks: dict[UUID, float]) -> Effort:
    known = [weeks[c] for c in missing if c in weeks]
    return Effort(missing=len(missing), estimated=len(known), weeks=sum(known))


def build_pathways(
    db: Session,
    held: set[UUID],
    target_id: UUID,
    limit: int = 3,
    simulated: set[UUID] | None = None,
) -> PathwayResult | None:
    """Routes to `target_id`, direct and staged."""
    target = db.get(Occupation, target_id)
    if target is None:
        return None

    simulated = simulated or set()
    know = _knowledge_by_role(db)
    weeks = _learn_weeks(db)
    total_occupations = db.query(Occupation).count() or 1
    idf = {
        c: math.log(total_occupations / max(d, 1))
        for c, d in occupation_degree(db).items()
    }
    labels = dict(db.query(Competency.id, Competency.preferred_label))

    target_know = know.get(target_id, set())
    gap = target_know - held

    result = PathwayResult(
        target_id=target_id,
        target_title=target.preferred_label,
        direct_missing=sorted(labels.get(c, "") for c in gap),
        simulated=bool(simulated),
        simulated_competencies=sorted(labels.get(c, "") for c in simulated),
    )

    titles = dict(db.query(Occupation.id, Occupation.preferred_label))
    iscos = dict(db.query(Occupation.id, Occupation.isco_group))

    direct = Route(kind="direct", total_missing=len(gap))
    direct.steps = [
        Step(
            occupation_id=target_id,
            title=target.preferred_label,
            isco_group=iscos.get(target_id),
            effort=_effort(gap, weeks),
            gained=sorted(labels.get(c, "") for c in gap)[:12],
            remaining_after=0,
        )
    ]
    result.routes.append(direct)

    if not gap:
        return result

    # Two filters, each earned by a failure. Ranking by cost alone
    # recommends a bricklayer on the way to AI engineer; requiring
    # closure alone recommends a 3D modeller, on the strength of a shared
    # programming-language list.
    # Closure first: it is a set intersection and discards roughly 93%
    # of the taxonomy. Resemblance is only measured for what survives,
    # because computing it for all 3,039 occupations took 2.5s to answer
    # a question about two hundred of them.
    shortlist: list[tuple[float, int, int, UUID]] = []
    for rid, rk in know.items():
        if rid == target_id or not rk:
            continue
        closes = rk & gap
        if not closes:
            continue
        cost = len(rk - held)
        weighted = sum(idf.get(c, 0.0) for c in closes)
        shortlist.append((weighted / max(cost, 1), cost, len(closes), rid))
    shortlist.sort(key=lambda t: (-t[0], t[1]))
    shortlist = shortlist[:CANDIDATE_STONES]

    all_comp = _all_competencies(db, {target_id} | {t[3] for t in shortlist})
    target_mass = sum(idf.get(c, 0.0) ** 2 for c in all_comp.get(target_id, ()))

    def resembles(rid: UUID) -> float:
        own = sum(idf.get(c, 0.0) ** 2 for c in all_comp.get(rid, ()))
        smaller = min(own, target_mass)
        if not smaller:
            return 0.0
        shared = all_comp[rid] & all_comp[target_id]
        return sum(idf.get(c, 0.0) ** 2 for c in shared) / smaller

    stones = [t for t in shortlist if resembles(t[3]) >= MIN_TARGET_SIMILARITY]

    for _, cost, closes, rid in stones[:CANDIDATE_STONES][:limit]:
        reach = know[rid] - held
        after = held | know[rid]
        left = target_know - after
        route = Route(kind="staged", total_missing=len(reach) + len(left))
        route.steps = [
            Step(
                occupation_id=rid,
                title=titles.get(rid, ""),
                isco_group=iscos.get(rid),
                effort=_effort(reach, weeks),
                gained=sorted(labels.get(c, "") for c in (know[rid] & gap))[:12],
                remaining_after=len(left),
            ),
            Step(
                occupation_id=target_id,
                title=target.preferred_label,
                isco_group=iscos.get(target_id),
                effort=_effort(left, weeks),
                gained=sorted(labels.get(c, "") for c in left)[:12],
                remaining_after=0,
            ),
        ]
        result.routes.append(route)

    return result
