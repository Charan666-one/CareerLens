"""
Import the ESCO occupational taxonomy into the career knowledge graph.

ESCO (European Commission) is used rather than O*NET because it ships two
things the V2 scoring needs and would otherwise have to invent:

  relationType   every occupation-to-skill link is labelled `essential` or
                 `optional`, which is exactly the essential-versus-preferred
                 split the product promises.
  reuseLevel     every concept is graded from `transversal` (carries to any
                 occupation) down to `occupation-specific` (carries nowhere).
                 That is a published transferability signal, and transferable
                 competencies are what make an unexpected career suggestion
                 credible rather than random.

The dataset is not committed: it is ~10 MB zipped and carries its own
licence terms. See docs/DATA_SOURCES.md for how to fetch it and what the
attribution requires.

Running this twice is a no-op. Entities are matched on their ESCO
conceptUri and edges on (source, target, relation), so a re-import after a
dataset upgrade updates in place instead of duplicating the graph.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation, Skill

SOURCE = "esco:v1.2.1"

# ESCO ships some very long description fields.
csv.field_size_limit(10**9)

OCCUPATIONS_FILE = "occupations_en.csv"
SKILLS_FILE = "skills_en.csv"
RELATIONS_FILE = "occupationSkillRelations_en.csv"

# An occupation-to-concept link. ESCO's own wording is kept on the left so
# the mapping stays checkable against the source file.
RELATION_TYPES = {
    "essential": "REQUIRES_SKILL",
    "optional": "PREFERS_SKILL",
}

# Imported edges are documented relationships from a published taxonomy, not
# guesses. They are the only edges in the system allowed to be "verified" at
# import time; anything a model proposes later must enter as "inferred".
IMPORT_PROVENANCE = "imported"
IMPORT_VERIFICATION = "verified"

BATCH = 5_000


@dataclass
class ImportReport:
    occupations: int = 0
    competencies: int = 0
    edges: int = 0
    skipped_relations: int = 0
    linked_local_skills: int = 0

    def __str__(self) -> str:
        return (
            f"occupations={self.occupations:,} competencies={self.competencies:,} "
            f"edges={self.edges:,} linked_local_skills={self.linked_local_skills} "
            f"skipped_relations={self.skipped_relations:,}"
        )


def _rows(directory: Path, filename: str) -> Iterator[dict]:
    path = directory / filename
    if not path.exists():
        raise FileNotFoundError(
            f"{filename} not found in {directory}. Download the ESCO CSV "
            f"dataset and extract it there — see docs/DATA_SOURCES.md."
        )
    with open(path, encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


def _split_labels(value: str | None) -> list[str]:
    """ESCO packs alternative labels into one newline-separated field."""
    if not value:
        return []
    return [part.strip() for part in value.splitlines() if part.strip()]


def _upsert(db: Session, model, rows: list[dict], conflict_col: str) -> int:
    """Insert rows, updating any whose conflict column already exists.

    Done in batches because a full import is ~17k entity rows and ~126k
    edges, and one statement per row would make a re-import slower than the
    download it follows.
    """
    # The published CSVs repeat a handful of conceptUris (4 occupations and
    # 21 skills in v1.2.1). Postgres refuses an ON CONFLICT statement whose
    # own VALUES carry the same key twice, so collapse them first, keeping
    # the last occurrence. Deduping here rather than in each caller means a
    # new importer cannot reintroduce the bug.
    deduped: dict = {}
    for row in rows:
        deduped[row[conflict_col]] = row
    rows = list(deduped.values())

    written = 0
    updatable = [c.name for c in model.__table__.columns
                 if c.name not in {"id", conflict_col, "imported_at", "created_at"}]
    for start in range(0, len(rows), BATCH):
        chunk = rows[start:start + BATCH]
        if not chunk:
            continue
        stmt = pg_insert(model).values(chunk)
        stmt = stmt.on_conflict_do_update(
            index_elements=[conflict_col],
            set_={c: stmt.excluded[c] for c in updatable if c in chunk[0]},
        )
        db.execute(stmt)
        written += len(chunk)
    db.commit()
    return written


def import_occupations(db: Session, directory: Path) -> int:
    rows = [
        {
            "external_id": r["conceptUri"],
            "source": SOURCE,
            "preferred_label": r["preferredLabel"],
            "alt_labels": _split_labels(r.get("altLabels")),
            "description": r.get("description") or None,
            "definition": r.get("definition") or None,
            "isco_group": r.get("iscoGroup") or None,
            "status": r.get("status") or None,
        }
        for r in _rows(directory, OCCUPATIONS_FILE)
        if r.get("conceptUri") and r.get("preferredLabel")
    ]
    return _upsert(db, Occupation, rows, "external_id")


def import_competencies(db: Session, directory: Path) -> int:
    rows = [
        {
            "external_id": r["conceptUri"],
            "source": SOURCE,
            "preferred_label": r["preferredLabel"],
            "alt_labels": _split_labels(r.get("altLabels")),
            "description": r.get("description") or None,
            "concept_kind": r.get("skillType") or None,
            "reuse_level": r.get("reuseLevel") or None,
            "status": r.get("status") or None,
        }
        for r in _rows(directory, SKILLS_FILE)
        if r.get("conceptUri") and r.get("preferredLabel")
    ]
    return _upsert(db, Competency, rows, "external_id")


def import_occupation_skill_edges(db: Session, directory: Path) -> tuple[int, int]:
    """Create REQUIRES_SKILL / PREFERS_SKILL edges.

    Relations naming a concept that is not in the dataset are counted and
    skipped rather than written as dangling edges — the graph-integrity
    tests treat a dangling edge as a failure, so the importer must not
    create one.
    """
    occupations = dict(db.query(Occupation.external_id, Occupation.id).all())
    competencies = dict(db.query(Competency.external_id, Competency.id).all())

    seen: set[tuple] = set()
    edges: list[dict] = []
    skipped = 0

    for r in _rows(directory, RELATIONS_FILE):
        rel = RELATION_TYPES.get((r.get("relationType") or "").strip())
        src = occupations.get(r.get("occupationUri"))
        dst = competencies.get(r.get("skillUri"))
        if not rel or not src or not dst:
            skipped += 1
            continue
        key = (src, dst, rel)
        if key in seen:
            continue
        seen.add(key)
        edges.append(
            {
                "src_kind": "occupation",
                "src_id": src,
                "dst_kind": "competency",
                "dst_id": dst,
                "rel_type": rel,
                "weight": 1.0 if rel == "REQUIRES_SKILL" else 0.5,
                "provenance": IMPORT_PROVENANCE,
                "evidence_ref": SOURCE,
                "confidence": 1.0,
                "verification_status": IMPORT_VERIFICATION,
            }
        )

    # Edges carry no natural unique key, so a re-import clears this source's
    # occupation-to-competency edges and rewrites them. Scoped by rel_type so
    # curated or inferred edges added later are never touched.
    db.query(GraphEdge).filter(
        GraphEdge.evidence_ref == SOURCE,
        GraphEdge.rel_type.in_(list(RELATION_TYPES.values())),
    ).delete(synchronize_session=False)
    db.commit()

    for start in range(0, len(edges), BATCH):
        db.bulk_insert_mappings(GraphEdge, edges[start:start + BATCH])
    db.commit()
    return len(edges), skipped


def link_local_skills(db: Session) -> int:
    """Point the hand-curated V1 skills at their imported equivalents.

    The existing 71 seed skills stay the local overlay — jobs and the V1
    pipeline still reference them. Matching them by label to an ESCO concept
    means the graph has one node per real-world skill instead of two
    unconnected ones.

    Matching is exact on the lowercased preferred label or any alternative
    label. Anything fuzzier belongs in a reviewed normalisation step, not in
    an importer that runs unattended.
    """
    by_label: dict[str, object] = {}
    for comp in db.query(Competency).all():
        by_label.setdefault(comp.preferred_label.strip().lower(), comp)
        for alt in comp.alt_labels or []:
            by_label.setdefault(alt.strip().lower(), comp)

    linked = 0
    for skill in db.query(Skill).all():
        candidates = [skill.name] + list(skill.aliases or [])
        for candidate in candidates:
            match = by_label.get((candidate or "").strip().lower())
            if match is not None:
                match.local_skill_id = skill.id
                linked += 1
                break
    db.commit()
    return linked


def run_import(db: Session, directory: Path) -> ImportReport:
    report = ImportReport()
    report.occupations = import_occupations(db, directory)
    report.competencies = import_competencies(db, directory)
    report.edges, report.skipped_relations = import_occupation_skill_edges(db, directory)
    report.linked_local_skills = link_local_skills(db)
    return report


def main() -> None:
    import argparse

    from app.db.database import SessionLocal

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="Directory holding the extracted ESCO CSV files",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        print(run_import(db, args.directory))
    finally:
        db.close()


if __name__ == "__main__":
    main()
