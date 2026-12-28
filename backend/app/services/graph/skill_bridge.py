"""
Bridge the hand-curated local skills onto the ESCO competency graph.

A resume names tools. ESCO names competencies: it has `cloud technologies`
and no `Docker`. Without a bridge, a candidate's extracted skills reach
none of the 126k-edge occupational graph, and every graph-based answer for
that candidate is empty.

The bridge is built from two sources, kept apart because they are not the
same kind of claim:

  matched   The local skill's name or an alias is exactly an ESCO label.
            ESCO itself lists `matlab`, `tensorflow` and `openCV` as
            alternative labels of `computer vision`, so these are the
            taxonomy's own mapping. provenance=imported, verified.

  curated   A judgement recorded in data/seed/skill_competency_map.json
            (docker to cloud technologies). Defensible, but nobody
            published it. provenance=curated, verification=unverified, so
            it can never be mistaken for a fact.

This replaces a `competencies.local_skill_id` column that silently lost
data: the relationship is many-to-one, and a one-to-one foreign key kept
only whichever local skill was written last. Of 24 matches it persisted 21.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Skill

MAP_FILE = Path(__file__).resolve().parents[3] / "data" / "seed" / "skill_competency_map.json"

REL_MAPS_TO = "MAPS_TO"
EVIDENCE_MATCHED = "esco:label-match"
EVIDENCE_CURATED = "careerlens:skill_competency_map"


@dataclass
class BridgeReport:
    matched: int = 0
    curated: int = 0
    unmapped: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.matched + self.curated

    def __str__(self) -> str:
        return (
            f"bridge: {self.total} edges ({self.matched} matched, "
            f"{self.curated} curated), {len(self.unmapped)} skills unmapped"
        )


def load_curated_map() -> dict[str, str]:
    raw = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def _label_index(db: Session) -> dict[str, Competency]:
    """ESCO label (lowercased) to competency, preferred labels winning.

    A label can be claimed by more than one concept; the preferred label is
    the stronger signal, so it is written last and overwrites an alias.
    """
    index: dict[str, Competency] = {}
    for comp in db.query(Competency).all():
        for alt in comp.alt_labels or []:
            index.setdefault(alt.strip().lower(), comp)
    for comp in db.query(Competency).all():
        index[comp.preferred_label.strip().lower()] = comp
    return index


def bridge_exists(db: Session) -> bool:
    """Whether this database already holds the skill bridge.

    Lets the boot path skip rebuilding it on a restart. Cheap by design:
    building the bridge scans every competency label, which is wasted work
    on an instance that was merely restarted.
    """
    return db.query(GraphEdge.id).filter(GraphEdge.rel_type == REL_MAPS_TO).first() is not None


def build_bridge(db: Session) -> BridgeReport:
    """Write MAPS_TO edges from local skills to ESCO competencies.

    Idempotent: this source's MAPS_TO edges are cleared and rewritten, so a
    changed map or a dataset upgrade updates in place. Curated and matched
    edges are rewritten together because a skill can move between the two
    (adding a curated entry for something ESCO later gives an alias to).
    """
    report = BridgeReport()
    index = _label_index(db)
    curated = load_curated_map()

    # A curated label that no longer resolves means the map has drifted from
    # the dataset. Failing here is deliberate: skipping it would quietly
    # shrink the bridge, and a shrunken bridge looks exactly like a
    # candidate with few skills.
    unknown = sorted({label for label in curated.values()
                      if label.strip().lower() not in index})
    if unknown:
        raise ValueError(
            f"skill_competency_map.json references {len(unknown)} ESCO label(s) "
            f"that are not in the imported dataset: {unknown}. Either the map or "
            f"the dataset version is wrong; see docs/DATA_SOURCES.md."
        )

    db.query(GraphEdge).filter(
        GraphEdge.rel_type == REL_MAPS_TO,
        GraphEdge.evidence_ref.in_([EVIDENCE_MATCHED, EVIDENCE_CURATED]),
    ).delete(synchronize_session=False)
    db.commit()

    edges: list[dict] = []
    for skill in db.query(Skill).all():
        target = None
        provenance, evidence, verification, confidence = None, None, None, None

        for candidate in [skill.name] + list(skill.aliases or []):
            hit = index.get((candidate or "").strip().lower())
            if hit is not None:
                target = hit
                provenance, evidence = "imported", EVIDENCE_MATCHED
                verification, confidence = "verified", 1.0
                report.matched += 1
                break

        if target is None and skill.name in curated:
            target = index[curated[skill.name].strip().lower()]
            provenance, evidence = "curated", EVIDENCE_CURATED
            # Not a published relation, so it does not get to be verified.
            # The confidence says how much weight ranking should give it: a
            # tool is narrower than the competency it is filed under.
            verification, confidence = "unverified", 0.6
            report.curated += 1

        if target is None:
            report.unmapped.append(skill.name)
            continue

        edges.append(
            {
                "src_kind": "skill",
                "src_id": skill.id,
                "dst_kind": "competency",
                "dst_id": target.id,
                "rel_type": REL_MAPS_TO,
                "weight": confidence,
                "provenance": provenance,
                "evidence_ref": evidence,
                "confidence": confidence,
                "verification_status": verification,
            }
        )

    db.bulk_insert_mappings(GraphEdge, edges)
    db.commit()
    return report


def main() -> None:
    from app.db.database import SessionLocal

    db = SessionLocal()
    try:
        report = build_bridge(db)
        print(report)
        if report.unmapped:
            print("  unmapped:", ", ".join(sorted(report.unmapped)))
    finally:
        db.close()


if __name__ == "__main__":
    main()
