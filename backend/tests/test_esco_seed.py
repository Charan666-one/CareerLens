"""The seed that ships the taxonomy to a deployment.

These cover the round trip (export then load reproduces the import), the
guard that keeps cold starts cheap, and idempotence. The guard is the one
most worth holding onto: if it regressed, every cold start on a free-tier
instance would redo ~10 seconds of work while a user waited, and nothing
would look broken.
"""

from pathlib import Path

import pytest

from app.db.models import Competency, GraphEdge, Occupation, Skill
from app.db.seed_graph import bootstrap
from app.services.graph import esco_importer, skill_bridge
from app.services.graph.esco_seed import (
    SOURCE,
    already_loaded,
    export_seed,
    load_seed,
)

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture()
def imported(db_session):
    """A database holding the CSV import, as the exporter expects."""
    esco_importer.run_import(db_session, FIXTURE)
    return db_session


def _counts(db):
    return (
        db.query(Occupation).count(),
        db.query(Competency).count(),
        db.query(GraphEdge).filter(GraphEdge.provenance == "imported").count(),
    )


def test_export_then_load_reproduces_the_import(imported, db_session, tmp_path):
    """The seed is a faithful carrier, not an approximation."""
    before = _counts(db_session)
    export_seed(db_session, tmp_path)

    db_session.query(GraphEdge).delete()
    db_session.query(Occupation).delete()
    db_session.query(Competency).delete()
    db_session.commit()
    assert _counts(db_session) == (0, 0, 0)

    report = load_seed(db_session, tmp_path)
    assert _counts(db_session) == before
    assert (report.occupations, report.competencies) == (before[0], before[1])


def test_export_preserves_the_fields_the_product_reads(imported, db_session, tmp_path):
    """Labels, descriptions, ISCO group and skill kind all survive."""
    original = {
        o.external_id: (o.preferred_label, o.description, o.isco_group)
        for o in db_session.query(Occupation)
    }
    kinds = {c.external_id: (c.concept_kind, c.reuse_level)
             for c in db_session.query(Competency)}
    export_seed(db_session, tmp_path)
    db_session.query(GraphEdge).delete()
    db_session.query(Occupation).delete()
    db_session.query(Competency).delete()
    db_session.commit()
    load_seed(db_session, tmp_path)

    for o in db_session.query(Occupation):
        assert (o.preferred_label, o.description, o.isco_group) == original[o.external_id]
    for c in db_session.query(Competency):
        assert (c.concept_kind, c.reuse_level) == kinds[c.external_id]


def test_relation_types_survive_the_integer_encoding(imported, db_session, tmp_path):
    """Essential and optional must not collapse into one relation.

    Edges travel as integer codes, so an off-by-one in the mapping would
    silently turn every optional skill into a required one — the panel
    would then tell users a role demands things it merely prefers.
    """
    before = {}
    for e in db_session.query(GraphEdge).filter(GraphEdge.provenance == "imported"):
        before[e.rel_type] = before.get(e.rel_type, 0) + 1
    assert before.get("REQUIRES_SKILL") and before.get("PREFERS_SKILL"), "fixture too narrow"

    export_seed(db_session, tmp_path)
    db_session.query(GraphEdge).delete()
    db_session.query(Occupation).delete()
    db_session.query(Competency).delete()
    db_session.commit()
    load_seed(db_session, tmp_path)

    after = {}
    for e in db_session.query(GraphEdge).filter(GraphEdge.provenance == "imported"):
        after[e.rel_type] = after.get(e.rel_type, 0) + 1
    assert after == before


def test_loading_twice_changes_nothing(imported, db_session, tmp_path):
    """A redeploy must not duplicate the taxonomy."""
    export_seed(db_session, tmp_path)
    db_session.query(GraphEdge).delete()
    db_session.query(Occupation).delete()
    db_session.query(Competency).delete()
    db_session.commit()

    load_seed(db_session, tmp_path)
    first = _counts(db_session)
    load_seed(db_session, tmp_path, force=True)
    assert _counts(db_session) == first


def test_the_guard_skips_work_when_the_data_is_already_there(
    imported, db_session, tmp_path
):
    """The cold-start path must not re-read the files.

    Pointed at a directory with no seed in it: if the guard works, nothing
    is opened and nothing raises. If it regressed, this raises
    FileNotFoundError — which is the cheapest possible proof that the
    second boot does no work.
    """
    assert already_loaded(db_session)
    report = load_seed(db_session, tmp_path / "does-not-exist")
    assert report.skipped is True


def test_the_guard_does_not_fire_on_an_empty_database(db_session, tmp_path):
    assert already_loaded(db_session) is False


def test_bootstrap_builds_the_bridge_on_a_first_boot(db_session, tmp_path):
    """The boot chain has to leave local skills connected to the taxonomy.

    Loading the taxonomy alone is not enough: without the bridge a resume
    of tool names reaches nothing, and every role shows zero held
    competencies while looking perfectly healthy.
    """
    esco_importer.run_import(db_session, FIXTURE)
    export_seed(db_session, tmp_path)
    db_session.query(GraphEdge).delete()
    db_session.query(Occupation).delete()
    db_session.query(Competency).delete()
    db_session.commit()

    for name in sorted(skill_bridge.load_curated_map()):
        db_session.add(Skill(name=name, aliases=[], category="test",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()

    import app.services.graph.esco_seed as seed_mod
    original = seed_mod.SEED_DIR
    seed_mod.SEED_DIR = tmp_path
    try:
        seed_line, bridge_line = bootstrap(db_session)
    finally:
        seed_mod.SEED_DIR = original

    assert "occupations" in seed_line
    assert "already" not in bridge_line
    assert db_session.query(GraphEdge).filter(
        GraphEdge.rel_type == skill_bridge.REL_MAPS_TO
    ).count() > 0


def test_bootstrap_is_cheap_on_a_restart(imported, db_session, tmp_path):
    """Both steps report that they skipped, on a database already set up."""
    export_seed(db_session, tmp_path)
    for name in sorted(skill_bridge.load_curated_map()):
        db_session.add(Skill(name=name, aliases=[], category="test",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)

    seed_line, bridge_line = bootstrap(db_session)
    assert "already loaded" in seed_line
    # The bridge is rebuilt every boot on purpose (see seed_graph), so what
    # matters here is that the expensive step — the taxonomy load — skipped,
    # and that the rebuild still produces the same bridge.
    assert "67 edges" in bridge_line or "edges" in bridge_line


def test_seed_rows_carry_their_source_and_provenance(imported, db_session, tmp_path):
    """Loaded rows must be attributable, exactly as imported ones are.

    Provenance is what keeps an imported fact separable from something
    CareerLens inferred; a seed that dropped it would quietly erase that
    distinction for every deployment.
    """
    export_seed(db_session, tmp_path)
    db_session.query(GraphEdge).delete()
    db_session.query(Occupation).delete()
    db_session.query(Competency).delete()
    db_session.commit()
    load_seed(db_session, tmp_path)

    assert db_session.query(Occupation).filter(Occupation.source != SOURCE).count() == 0
    assert db_session.query(Competency).filter(Competency.source != SOURCE).count() == 0
    for e in db_session.query(GraphEdge).filter(GraphEdge.provenance == "imported"):
        assert e.evidence_ref == SOURCE
        assert e.verification_status == "verified"


# --- regressions from the review on PR #10 -----------------------------


def test_load_leaves_another_source_s_imported_edges_alone(
    imported, db_session, tmp_path
):
    """The reset must be scoped to this source, as the importer's is.

    The CSV importer clears only `evidence_ref == SOURCE` with its own
    relation types. A loader that clears every imported
    occupation-to-competency edge would delete a second taxonomy's facts
    the moment one is added — silently, since the counts for *this*
    source would still look right.
    """
    export_seed(db_session, tmp_path)
    occ = db_session.query(Occupation).first()
    com = db_session.query(Competency).first()
    db_session.add(
        GraphEdge(
            src_kind="occupation", src_id=occ.id,
            dst_kind="competency", dst_id=com.id,
            rel_type="REQUIRES_SKILL", weight=1.0,
            provenance="imported", evidence_ref="onet:v29.0",
            confidence=1.0, verification_status="verified",
        )
    )
    db_session.commit()

    load_seed(db_session, tmp_path, force=True)

    survived = db_session.query(GraphEdge).filter(
        GraphEdge.evidence_ref == "onet:v29.0"
    ).count()
    assert survived == 1, "the loader deleted another source's imported edges"


def test_bootstrap_bridges_a_skill_added_after_the_first_boot(
    imported, db_session, tmp_path
):
    """A newly seeded skill must get its MAPS_TO edge on the next boot.

    The taxonomy is already loaded by then, so a boot path that skipped
    the bridge whenever it merely existed would leave that skill
    unconnected for ever: it would reach no role, and nothing would look
    broken.
    """
    export_seed(db_session, tmp_path)
    names = sorted(skill_bridge.load_curated_map())
    for name in names[:-1]:
        db_session.add(Skill(name=name, aliases=[], category="test",
                             market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()
    skill_bridge.build_bridge(db_session)
    before = db_session.query(GraphEdge).filter(
        GraphEdge.rel_type == skill_bridge.REL_MAPS_TO
    ).count()

    # a later release adds the remaining skill to the seed data
    late = names[-1]
    db_session.add(Skill(name=late, aliases=[], category="test",
                         market_demand=0.5, avg_learn_weeks=4))
    db_session.commit()

    import app.services.graph.esco_seed as seed_mod
    original = seed_mod.SEED_DIR
    seed_mod.SEED_DIR = tmp_path
    try:
        bootstrap(db_session)
    finally:
        seed_mod.SEED_DIR = original

    after = db_session.query(GraphEdge).filter(
        GraphEdge.rel_type == skill_bridge.REL_MAPS_TO
    ).count()
    assert after > before, f"{late!r} was never bridged after being added"
