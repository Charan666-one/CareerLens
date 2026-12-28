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
occupations=3,039  competencies=13,939  edges=126,051  skipped_relations=0
```

Roughly 9 seconds against a local Postgres. Re-running changes nothing.

Then build the bridge to the local curated skills (see below):

```bash
python -m app.services.graph.skill_bridge
# bridge: 67 edges (24 matched, 43 curated), 4 skills unmapped
```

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
`Kubernetes`. Of the 71 hand-curated local skills, 24 match an ESCO concept
by exact label and 47 do not — and the 47 are almost all tool names
(docker, react, pytorch, aws, terraform). This is a property of the
dataset, not a defect in the importer.

> **Correction.** This file, the Phase 1 commit message and the PR that
> merged it all reported `linked_local_skills=24`. That was the number of
> *matches*, not of links actually stored: only **21** persisted. The
> relationship is many-to-one — ESCO lists `matlab`, `tensorflow` and
> `openCV` as alternative labels of the single competency
> `computer vision` — and `competencies.local_skill_id` was a one-to-one
> foreign key, so each write overwrote the last and three links vanished.
> The column is gone; see the bridge below.

### The skill bridge

`app/services/graph/skill_bridge.py` connects the local tool-level skills to
ESCO competencies, writing `MAPS_TO` edges rather than a column. **67 of the
71 local skills now reach the graph**, from two sources kept deliberately
apart:

| Source | How | Provenance | Verification |
|---|---|---|---|
| 24 matched | The skill's name or alias *is* an ESCO label | `imported` | `verified` |
| 43 curated | `data/seed/skill_competency_map.json` | `curated` | `unverified` |

ESCO's own alternative labels are the taxonomy's mapping, so those are
verified. `docker → cloud technologies` is an editorial judgement nobody
published, so it is not — and it carries confidence 0.6, because a tool is
narrower than the competency it is filed under.

A curated label that no longer resolves fails the build loudly. Skipping it
would quietly shrink the bridge, and a shrunken bridge looks exactly like a
candidate with few skills.

**Four skills stay unmapped on purpose**: `verilog`, `vhdl`,
`systemverilog` (ESCO v1.2.1 has no hardware-description-language concept)
and `kafka` (no message-broker concept). A wrong mapping is worse than a
missing one.

### What a resume can and cannot evidence

Worth knowing before building any readiness score. ESCO essentials are
mostly `skill/competence` — verb phrases naming activities ("build
recommender systems", "apply for research funding"). Of the 67 bridged
skills, **65 point at `knowledge` concepts and only 2 at activities**.

So for `data scientist`, which has 18 knowledge and 45 activity essentials,
a resume-derived profile has a realistic ceiling near 18/63, not 63/63.
Reporting one coverage figure tells a user they are "1.6% ready" when the
honest claim concerns only the knowledge areas a resume can show. That is
why `RoleIntelligence` reports `coverage` and `coverage_knowledge`
separately.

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

This stays. It is the tool-level overlay ESCO does not provide, and it is
what the V1 pipeline and the `jobs` table reference. `MAPS_TO` edges link
each local skill to its ESCO counterpart, so the graph holds one node per
real-world skill rather than two unconnected ones.

`backend/data/seed/skill_competency_map.json` — the curated half of that
bridge, 43 entries. Editorial judgements, not published facts; see above.
