"""
Phase 1 deliverable: the career knowledge graph must be importable,
re-importable and structurally sound.

These run against a committed fixture — 3 occupations, 17 skills and 18
relations carved out of the real ESCO v1.2.1 CSVs — rather than the full
dataset, which is ~10 MB and carries its own licence terms (see
docs/DATA_SOURCES.md). The fixture keeps the real column layout, and
deliberately repeats one occupation and one skill row, because the
published dataset does exactly that and it broke the first import.

The integrity properties here are the ones that cannot be fixed after the
fact: an edge with no provenance, or one pointing at a node that does not
exist, is a defect that quietly degrades every ranking built on top.
"""
from pathlib import Path

import pytest

from app.db.models import Competency, GraphEdge, Occupation, Skill
from app.services.graph import esco_importer
from app.services.graph.repository import NetworkXGraphRepository

FIXTURE = Path(__file__).parent / "fixtures" / "esco"


@pytest.fixture()
def imported(db_session):
    esco_importer.run_import(db_session, FIXTURE)
    return db_session


# ----------------------------------------------------------------- import


def test_import_loads_the_fixture(imported):
    assert imported.query(Occupation).count() == 3
    assert imported.query(Competency).count() == 17
    assert imported.query(GraphEdge).count() == 18


def test_duplicate_rows_in_the_source_collapse(imported):
    """The published CSVs repeat conceptUris; the fixture reproduces that.

    Postgres rejects an ON CONFLICT statement whose own VALUES carry a key
    twice, so this failed outright before the importer deduped."""
    uris = [o.external_id for o in imported.query(Occupation).all()]
    assert len(uris) == len(set(uris))


def test_reimport_is_idempotent(imported):
    before = (
        imported.query(Occupation).count(),
        imported.query(Competency).count(),
        imported.query(GraphEdge).count(),
    )
    esco_importer.run_import(imported, FIXTURE)
    after = (
        imported.query(Occupation).count(),
        imported.query(Competency).count(),
        imported.query(GraphEdge).count(),
    )
    assert before == after


def test_essential_and_optional_become_different_relations(imported):
    rel_types = {e.rel_type for e in imported.query(GraphEdge).all()}
    assert rel_types <= {"REQUIRES_SKILL", "PREFERS_SKILL"}
    # The essential/optional split is the whole reason ESCO was chosen over
    # O*NET; losing it would silently flatten "must have" into "nice to have".
    assert "REQUIRES_SKILL" in rel_types


def test_transferability_signal_survives_import(imported):
    """reuse_level is what makes a transferable-competency score possible."""
    levels = {c.reuse_level for c in imported.query(Competency).all()}
    assert levels - {None}, "no reuse_level imported"
    assert levels <= {
        None,
        "transversal",
        "cross-sector",
        "sector-specific",
        "occupation-specific",
    }


# -------------------------------------------------------------- integrity


def test_no_edge_points_at_a_missing_node(imported):
    """A dangling edge is the defect this suite exists to catch.

    It is invisible in the UI, survives every unit test of the ranking
    code, and quietly removes a path the explanation layer promised."""
    occ_ids = {o.id for o in imported.query(Occupation).all()}
    comp_ids = {c.id for c in imported.query(Competency).all()}
    known = {"occupation": occ_ids, "competency": comp_ids}

    dangling = [
        (e.src_kind, e.src_id, e.rel_type, e.dst_kind, e.dst_id)
        for e in imported.query(GraphEdge).all()
        if e.src_id not in known.get(e.src_kind, set())
        or e.dst_id not in known.get(e.dst_kind, set())
    ]
    assert dangling == []


def test_every_edge_carries_provenance_and_verification(imported):
    """Spec rule 7: an inferred relationship must never read as a fact."""
    for e in imported.query(GraphEdge).all():
        assert e.provenance, f"edge {e.id} has no provenance"
        assert e.verification_status, f"edge {e.id} has no verification_status"
        assert e.confidence is not None


def test_imported_edges_are_marked_imported_not_inferred(imported):
    provenances = {e.provenance for e in imported.query(GraphEdge).all()}
    assert provenances == {"imported"}
    # Only a published taxonomy earns "verified" at import time. Anything a
    # model proposes later has to enter as inferred.
    assert {e.verification_status for e in imported.query(GraphEdge).all()} == {
        "verified"
    }


def test_imported_edges_cite_their_source(imported):
    assert all(e.evidence_ref == esco_importer.SOURCE
               for e in imported.query(GraphEdge).all())


# ------------------------------------------------------------- local link


def test_curated_skills_link_to_imported_concepts_without_duplicating(
    imported, skills
):
    """The hand-curated seed stays an overlay, not a second set of nodes.

    Only a subset links, and that is expected rather than a failure: ESCO
    describes what people do ("cloud technologies"), while the local seed
    names tools ("docker"). The assertion is that linking is one-to-one,
    not that it is total."""
    linked = (
        imported.query(Competency)
        .filter(Competency.local_skill_id.isnot(None))
        .all()
    )
    skill_ids = [c.local_skill_id for c in linked]
    assert len(skill_ids) == len(set(skill_ids)), "a local skill linked twice"
    for c in linked:
        assert imported.query(Skill).get(c.local_skill_id) is not None


# -------------------------------------------------------------- repository


def test_repository_loads_the_graph(imported):
    repo = NetworkXGraphRepository.from_db(imported)
    assert repo.node_count() == 20      # 3 occupations + 17 competencies
    assert repo.edge_count() == 18


def test_shared_competencies_surface_occupations_with_their_evidence(imported):
    """The primitive discovery is built on.

    It must return *which* competencies matched, not just how many: those
    are what an explanation cites."""
    repo = NetworkXGraphRepository.from_db(imported)
    comps = [("competency", c.id) for c in imported.query(Competency).limit(6)]

    ranked = repo.occupations_sharing_competencies(comps)

    assert ranked, "no occupation reachable from its own competencies"
    for node, shared in ranked:
        assert node[0] == "occupation"
        assert shared, "an occupation matched with no supporting competency"
        assert all(c[0] == "competency" for c in shared)
    counts = [len(shared) for _, shared in ranked]
    assert counts == sorted(counts, reverse=True), "not ranked by overlap"


def test_paths_are_traversable_and_carry_edge_metadata(imported):
    """Path finding runs over a simple projection of the multigraph.

    NetworkX refuses k-shortest-paths on a multigraph, so this would have
    raised NetworkXNotImplemented before the projection existed."""
    repo = NetworkXGraphRepository.from_db(imported)
    occ = imported.query(Occupation).first()
    edge = (
        imported.query(GraphEdge)
        .filter(GraphEdge.src_id == occ.id)
        .first()
    )
    paths = repo.shortest_paths(
        ("competency", edge.dst_id), ("occupation", occ.id), max_length=3, limit=1
    )

    assert paths, "no path between an occupation and a competency it requires"
    path = paths[0]
    assert path.length >= 1
    for e in path.edges:
        assert e.rel_type
        assert e.provenance == "imported"
        assert e.verification_status == "verified"


def test_reverse_traversal_does_not_invert_the_relationship(imported):
    """Walking competency-to-occupation must not claim the skill requires the role.

    The graph is undirected so discovery can start from what a candidate
    can do, which means most traversals arrive at an edge from its
    destination end. Reporting the edge in traversal order inverted the
    claim: `competency --REQUIRES_SKILL--> occupation`. An explanation
    built on that reads backwards.
    """
    repo = NetworkXGraphRepository.from_db(imported)
    edge = imported.query(GraphEdge).first()
    occupation, competency = ("occupation", edge.src_id), ("competency", edge.dst_id)

    forward = [e for e in repo.neighbours(occupation) if e.dst == competency]
    reverse = [e for e in repo.neighbours(competency) if e.src == occupation]

    assert forward, "edge not found traversing from the occupation"
    assert reverse, "edge reported with inverted endpoints from the competency side"
    assert reverse[0].src[0] == "occupation"
    assert reverse[0].dst[0] == "competency"


def test_disconnected_pair_returns_no_paths_instead_of_raising(imported):
    """ESCO holds concepts no occupation in the dataset links to.

    nx.shortest_simple_paths is lazy, so NetworkXNoPath surfaced on the
    first item pulled from the generator rather than at the call — outside
    the original try. A routine disconnected pair escaped as an exception.
    """
    orphan = Competency(
        external_id="urn:test:unconnected-concept",
        source="test",
        preferred_label="concept no occupation requires",
    )
    imported.add(orphan)
    imported.commit()

    repo = NetworkXGraphRepository.from_db(imported)
    connected = imported.query(GraphEdge).first()

    assert repo.shortest_paths(
        ("competency", connected.dst_id), ("competency", orphan.id)
    ) == []
