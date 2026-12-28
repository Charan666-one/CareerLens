# Data sources

Every external dataset in CareerLens, where it comes from, and what you
must do before redistributing it.

---

## ESCO — European Skills, Competences, Qualifications and Occupations

The occupational taxonomy behind the V2 career knowledge graph.

| | |
|---|---|
| Publisher | European Commission |
| Version in use | **v1.2.1**, English, CSV |
| Site | `https://esco.ec.europa.eu/en/use-esco/download` |
| Archive host | `ec.europa.eu` (note: *not* the `esco.` subdomain) |
| Archive size | ~10 MB zipped, 19 CSV files |
| Imported by | `backend/app/services/graph/esco_importer.py` |
| Committed to the repo? | **No** — see below |

### Why ESCO rather than O*NET

Both are free and both describe occupations and skills. ESCO was chosen for
two fields that the V2 scoring needs and would otherwise have to be
invented:

- **`relationType`** — every occupation-to-skill link is labelled
  `essential` or `optional` (67,600 and 58,451 of them). That is exactly
  the essential-versus-preferred distinction the product promises, and
  O*NET does not carry it natively.
- **`reuseLevel`** — every concept is graded `transversal`, `cross-sector`,
  `sector-specific` or `occupation-specific`. This is a published
  transferability signal, and transferable competencies are what make an
  unexpected career suggestion credible rather than random.

`skillType` also separates `skill/competence` from `knowledge`, which maps
onto the Skill versus Competency split in the V2 data model.

### What the import produces

Measured on the full v1.2.1 English CSV set:

```
occupations=3,039  competencies=13,939  edges=126,051
linked_local_skills=24  skipped_relations=0
```

Roughly 9 seconds against a local Postgres. Re-running changes nothing.

### Getting the data

The download sits behind a form on the ESCO site. Select **ESCO dataset –
v1.2.1**, content *classification*, language *en*, file type *csv*, and
extract the archive somewhere outside the repository. Then:

```bash
cd backend
python -m app.services.graph.esco_importer /path/to/extracted/csv/
```

The importer is idempotent: entities are matched on their ESCO
`conceptUri`, and this source's occupation-to-competency edges are
rewritten rather than appended, so a dataset upgrade updates in place.

### Two things that will bite you

**The published CSVs contain duplicate `conceptUri` values** — 4 occupations
and 21 skills in v1.2.1. Postgres rejects an `ON CONFLICT` statement whose
own `VALUES` carry the same key twice, so the first import failed outright.
The importer now collapses duplicates before writing, and the test fixture
deliberately repeats a row so the fix cannot regress.

**ESCO describes what people do, not what they use.** It has
`cloud technologies` and `deploy cloud resource`; it has no `Docker` and no
`Kubernetes`. Of the 71 hand-curated local skills, 24 link to an ESCO
concept by exact label and 47 do not — and the 47 are almost all tool names
(docker, react, pytorch, aws, terraform). This is a property of the
dataset, not a defect in the importer.

The consequence matters for later phases: a resume names tools, so
something has to bridge "Docker" to `cloud technologies` before
tool-level input can reach the occupational graph. That is either a small
curated mapping or the embedding work in Phase 5. Until then the local
seed and the imported graph are two layers that only partly meet.

### Licence — read before you redistribute

The download page states the dataset is available **free of charge** in all
28 ESCO languages. The reuse terms themselves are in the European
Commission's legal notice:

> https://commission.europa.eu/legal-notice_en

**This has not been read as part of this work** — the page is outside the
network allowlist of the environment the import was built in. Read it
before you publish, present or redistribute anything derived from ESCO, and
record here what it requires. Commission reuse terms normally attach an
attribution condition, and attribution wording is usually specific.

Nothing derived from ESCO is committed to this repository. What *is*
committed is `backend/tests/fixtures/esco/` — 3 occupations, 17 skills and
18 relations, ~28 KB, carved from the real CSVs so the importer can be
tested without the full download. If the licence review concludes that even
that slice may not be redistributed, replace it with synthetic rows that
keep the same column layout; the tests do not depend on the real labels.

---

## Local seed knowledge base

`backend/data/seed/{skills,edges,jobs}.json` — 71 skills, 67 prerequisite
edges, 30 jobs, hand-curated for V1.

This stays. It is the tool-level overlay ESCO does not provide, it is what
the V1 pipeline and the `jobs` table reference, and `competencies.local_skill_id`
links an imported concept to its curated counterpart so the graph holds one
node per real-world skill rather than two unconnected ones.
