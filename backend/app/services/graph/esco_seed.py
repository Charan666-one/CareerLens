"""Ship the imported ESCO graph as a compact seed, and load it back.

Why this exists
---------------
`esco_importer` reads the published CSVs, which are ~40 MB and sit behind
a form on the ESCO site. Neither the files nor the form belong in a
deployment: a hosted instance has no way to click through a download, and
committing the raw archive would add forty megabytes to a repository that
is otherwise under a megabyte.

So the *derived* rows travel instead, as three gzipped JSON files totalling
under 3 MB. The compression comes mostly from how edges are stored: an edge
is a triple of two integer indices into the entity arrays and a relation
code, not a pair of UUIDs or URIs. That turns 126k edges into ~450 KB.

Licence
-------
ESCO is published by the European Commission and, under the Commission's
reuse policy (Decision of 12 December 2011), is licensed CC BY 4.0: reuse
is permitted provided credit is given and changes are indicated. Both are
recorded in NOTICE and docs/DATA_SOURCES.md — the derived form here *is* a
change, and saying so is a licence condition, not politeness.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Competency, GraphEdge, Occupation

SEED_DIR = Path(__file__).resolve().parents[3] / "data" / "seed" / "esco"

OCCUPATIONS_FILE = "occupations.json.gz"
COMPETENCIES_FILE = "competencies.json.gz"
EDGES_FILE = "edges.json.gz"
MANIFEST_FILE = "manifest.json"

#: Edges are stored with a code rather than the relation name, which is
#: most of why the edge file is small.
REL_CODES = {0: "REQUIRES_SKILL", 1: "PREFERS_SKILL"}
REL_TO_CODE = {v: k for k, v in REL_CODES.items()}

SOURCE = "esco:v1.2.1"

#: Rows per INSERT. Render's free tier has 512 MB, and a single statement
#: carrying 126k rows is a needless spike when the work batches cleanly.
BATCH = 5_000


@dataclass
class SeedReport:
    occupations: int = 0
    competencies: int = 0
    edges: int = 0
    skipped: bool = False

    def __str__(self) -> str:
        if self.skipped:
            return "esco seed: already loaded, nothing to do"
        return (
            f"esco seed: {self.occupations} occupations, "
            f"{self.competencies} competencies, {self.edges} edges"
        )


def _read(directory: Path, name: str):
    path = directory / name
    if not path.exists():
        raise FileNotFoundError(
            f"{name} not found in {directory}. Generate the seed with "
            f"`python -m app.services.graph.esco_seed export` from a database "
            f"that has the ESCO import."
        )
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def _write(directory: Path, name: str, payload) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    blob = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    with gzip.open(path, "wb", compresslevel=9) as handle:
        handle.write(blob)
    return path.stat().st_size


def already_loaded(db: Session) -> bool:
    """Whether this database already holds the taxonomy.

    Checked before any file is opened. A hosted instance runs the loader on
    every boot, and on a free tier every boot is a user waiting on a cold
    start, so the normal path has to be one cheap query rather than three
    gzip reads.
    """
    return db.query(Occupation.id).filter(Occupation.source == SOURCE).first() is not None


def export_seed(db: Session, directory: Path = SEED_DIR) -> dict[str, int]:
    """Write the seed files from a database holding the CSV import."""
    occupations = [
        [o.external_id, o.preferred_label, o.alt_labels or [], o.description, o.isco_group]
        for o in db.query(Occupation).filter(Occupation.source == SOURCE)
        .order_by(Occupation.external_id)
    ]
    competencies = [
        [c.external_id, c.preferred_label, c.alt_labels or [], c.description,
         c.concept_kind, c.reuse_level]
        for c in db.query(Competency).filter(Competency.source == SOURCE)
        .order_by(Competency.external_id)
    ]

    occ_pos = {row[0]: i for i, row in enumerate(occupations)}
    com_pos = {row[0]: i for i, row in enumerate(competencies)}
    occ_uri = {o.id: o.external_id for o in db.query(Occupation.id, Occupation.external_id)}
    com_uri = {c.id: c.external_id for c in db.query(Competency.id, Competency.external_id)}

    edges = []
    for edge in db.query(GraphEdge).filter(
        GraphEdge.src_kind == "occupation",
        GraphEdge.dst_kind == "competency",
        GraphEdge.provenance == "imported",
    ):
        src, dst = occ_uri.get(edge.src_id), com_uri.get(edge.dst_id)
        code = REL_TO_CODE.get(edge.rel_type)
        if src is None or dst is None or code is None:
            continue
        edges.append([occ_pos[src], com_pos[dst], code])

    sizes = {
        OCCUPATIONS_FILE: _write(directory, OCCUPATIONS_FILE, occupations),
        COMPETENCIES_FILE: _write(directory, COMPETENCIES_FILE, competencies),
        EDGES_FILE: _write(directory, EDGES_FILE, edges),
    }
    manifest = {
        "source": SOURCE,
        "licence": "CC BY 4.0 (European Commission reuse policy)",
        "attribution": "© European Union, 1995-2026",
        "derived": (
            "Reshaped from the published ESCO CSV distribution: selected columns, "
            "edges stored as integer index pairs. Content is unmodified."
        ),
        "counts": {
            "occupations": len(occupations),
            "competencies": len(competencies),
            "edges": len(edges),
        },
    }
    (directory / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2) + "\n")
    return sizes


def load_seed(db: Session, directory: Path = SEED_DIR, force: bool = False) -> SeedReport:
    """Load the taxonomy into an empty database.

    Idempotent through the same conflict handling the CSV importer uses, so
    re-running cannot duplicate a concept. `force` skips only the fast-path
    check, not the conflict handling.
    """
    report = SeedReport()
    if not force and already_loaded(db):
        report.skipped = True
        return report

    occupations = _read(directory, OCCUPATIONS_FILE)
    competencies = _read(directory, COMPETENCIES_FILE)
    edges = _read(directory, EDGES_FILE)

    for start in range(0, len(occupations), BATCH):
        rows = [
            {"external_id": e, "source": SOURCE, "preferred_label": label,
             "alt_labels": alts, "description": desc, "isco_group": isco}
            for e, label, alts, desc, isco in occupations[start:start + BATCH]
        ]
        stmt = insert(Occupation).values(rows)
        db.execute(stmt.on_conflict_do_update(
            index_elements=[Occupation.external_id],
            set_={"preferred_label": stmt.excluded.preferred_label,
                  "alt_labels": stmt.excluded.alt_labels,
                  "description": stmt.excluded.description,
                  "isco_group": stmt.excluded.isco_group},
        ))
    report.occupations = len(occupations)

    for start in range(0, len(competencies), BATCH):
        rows = [
            {"external_id": e, "source": SOURCE, "preferred_label": label,
             "alt_labels": alts, "description": desc,
             "concept_kind": kind, "reuse_level": reuse}
            for e, label, alts, desc, kind, reuse in competencies[start:start + BATCH]
        ]
        stmt = insert(Competency).values(rows)
        db.execute(stmt.on_conflict_do_update(
            index_elements=[Competency.external_id],
            set_={"preferred_label": stmt.excluded.preferred_label,
                  "alt_labels": stmt.excluded.alt_labels,
                  "description": stmt.excluded.description,
                  "concept_kind": stmt.excluded.concept_kind,
                  "reuse_level": stmt.excluded.reuse_level},
        ))
    report.competencies = len(competencies)
    db.flush()

    occ_ids = dict(db.query(Occupation.external_id, Occupation.id)
                   .filter(Occupation.source == SOURCE))
    com_ids = dict(db.query(Competency.external_id, Competency.id)
                   .filter(Competency.source == SOURCE))

    # This source's own edges are rewritten rather than appended, so a
    # reload updates in place instead of accumulating. Scoped by
    # evidence_ref and relation type exactly as esco_importer scopes its
    # own reset: filtering on provenance alone would delete a second
    # taxonomy's imported facts, and silently, since this source's counts
    # would still come out right.
    db.query(GraphEdge).filter(
        GraphEdge.evidence_ref == SOURCE,
        GraphEdge.rel_type.in_(list(REL_CODES.values())),
    ).delete(synchronize_session=False)

    payload = []
    for occ_i, com_i, code in edges:
        src = occ_ids.get(occupations[occ_i][0])
        dst = com_ids.get(competencies[com_i][0])
        if src is None or dst is None:
            continue
        payload.append({
            "src_kind": "occupation", "src_id": src,
            "dst_kind": "competency", "dst_id": dst,
            "rel_type": REL_CODES[code],
            "weight": 1.0 if code == 0 else 0.5,
            "provenance": "imported",
            "evidence_ref": SOURCE,
            "confidence": 1.0,
            "verification_status": "verified",
        })
    for start in range(0, len(payload), BATCH):
        db.bulk_insert_mappings(GraphEdge, payload[start:start + BATCH])
    report.edges = len(payload)

    db.commit()
    return report


if __name__ == "__main__":  # pragma: no cover
    import sys

    from app.db.database import SessionLocal

    session = SessionLocal()
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "export":
            for name, size in export_seed(session).items():
                print(f"  {name:24} {size/1e6:.2f} MB")
        else:
            print(load_seed(session))
    finally:
        session.close()
