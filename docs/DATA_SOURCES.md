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

ESCO is published by the European Commission under its reuse policy,
implemented by the **Commission Decision of 12 December 2011 on the reuse
of Commission documents**. The Commission's legal notice states that,
unless marked otherwise, EU-owned content is licensed
**CC BY 4.0**:

> reuse is allowed, provided appropriate credit is given and changes are
> indicated.

So redistribution is permitted, commercial use included, and this
repository being public is not a problem. Two obligations follow, and both
are met in `NOTICE` at the repository root:

1. **Credit** — "© European Union, 1995-2026", with a link to the source.
2. **State changes** — the seed in `backend/data/seed/esco/` is a *derived*
   form (selected columns, two relation types, relations re-encoded as
   integer index pairs, duplicate rows deduplicated). No label,
   description or relation is edited or invented.

`NOTICE` spells out each change. That file is a licence condition, not
documentation: deleting it would put the project out of compliance.

### Shipping the data to a deployment

The published CSVs are ~40 MB and sit behind a form, so neither travels
well: a hosted instance cannot click through a download, and committing
the archive would add forty megabytes to a repository otherwise under a
megabyte.

`app/services/graph/esco_seed.py` exports the *imported rows* instead, as
three gzipped JSON files totalling **2.9 MB**:

| File | Size | Rows |
|---|---|---|
| `occupations.json.gz` | 0.59 MB | 3,039 |
| `competencies.json.gz` | 1.87 MB | 13,939 |
| `edges.json.gz` | 0.45 MB | 126,051 |

The edge file is small because an edge is `[occupation_index,
competency_index, relation_code]` — two integers and a code, not two
36-character UUIDs or two concept URIs.

Regenerate it from a database holding the CSV import:

```bash
python -m app.services.graph.esco_seed export
```

### What happens on a deployment's boot

`app/db/seed_graph.py` runs in the container's boot chain, after
`app.db.seed` creates the local skills the bridge needs:

```
alembic upgrade head && python -m app.db.seed && python -m app.db.seed_graph && uvicorn ...
```

Measured against a local Postgres:

| | Time | Peak RSS |
|---|---|---|
| First boot, empty database | **~9 s** | 169 MB |
| Every boot after that | **~1.6 s** | 57 MB |

The taxonomy load checks for its own data before opening a file, which is
where that difference comes from. That guard matters more than it looks:
on a free tier the instance sleeps, so **every wake is a user waiting**,
and redoing a ten-second load on each cold start would be charged to them.

The skill bridge is the deliberate exception — it is rebuilt on **every**
boot, at about 0.5 s. Its inputs are the seeded skills and the curated
map, both of which ship in the image and change between releases, so a
guard that skipped the rebuild whenever a bridge merely existed would
leave a newly added skill unconnected for ever and a changed mapping
stale. Nothing would look broken; the skill would simply reach no role.
Half a second against a ~40 s cold start is the right trade.

169 MB peak also sits inside a 512 MB free-tier instance, and the loaded
database is ~101 MB against a 1 GB free-tier limit.

## Local seed knowledge base

`backend/data/seed/{skills,edges,jobs}.json` — 71 skills, 67 prerequisite
edges, 30 jobs, hand-curated for V1.

This stays. It is the tool-level overlay ESCO does not provide, and it is
what the V1 pipeline and the `jobs` table reference. `MAPS_TO` edges link
each local skill to its ESCO counterpart, so the graph holds one node per
real-world skill rather than two unconnected ones.

`backend/data/seed/skill_competency_map.json` — the curated half of that
bridge, 43 entries. Editorial judgements, not published facts; see above.

---

## Job postings (Phase 5)

Opportunities are real listings pulled from two public feeds. Nothing in
the `opportunities` table is written by CareerLens, and nothing is shown
without a link back to the posting it came from.

| Feed | Role | Page size | Supplies expiry |
|---|---|---|---|
| **Jobicy** (`jobicy.com/api/jobs`) | primary | 100, cursor-paged | yes |
| **Remotive** (`remotive.com/api/remote-jobs`) | supplement | whole feed, ~10 live | no |

### Their terms, and how the code meets them

Both grant access on conditions. These are not boilerplate — they shape
the implementation, so they are recorded here rather than left in a
comment.

**Jobicy**: *"ensure Jobicy is clearly credited with a direct link to the
source, and all application buttons redirect to the original job URL
provided in this feed."*

**Remotive**: link back and credit; do not resubmit their postings to
other job aggregators; **fetch at most about four times a day**, and
excessive requests are blocked.

What follows from that:

- `source_url` is `NOT NULL`. A posting that arrives without one is
  dropped at ingestion rather than stored, because it could not lawfully
  be displayed.
- Every card links its title *and* its credit line to that URL. There is
  no in-app apply path that bypasses the source.
- Ingestion is a scheduled background job, never reachable from a
  request. `MIN_FETCH_INTERVAL` (6 hours) refuses a re-fetch inside the
  window even if something calls it in a loop — a feature that hit a
  third-party feed per page load would lose access for everyone.

### One clause, raised and decided

Remotive's terms say that displaying their jobs **in order to collect
signups or email addresses** breaches them. CareerLens shows
opportunities behind a login.

This is not a job board using postings as bait — opportunities are one
feature of a career-analysis tool, and the login exists for the resume
pipeline, which cannot work without an account. The clause reads as
aimed at sites that gate listings to harvest addresses, which is not
what the login is for.

**Decision: both feeds are kept.** The owner was asked directly and
chose to keep Remotive, having been told that dropping it would cost
about ten postings out of three hundred and remove the question
entirely. Recorded here because it is a judgement about terms rather
than a technical fact, and whoever reads this next should know it was
made deliberately rather than overlooked.

If Remotive ever objects, removing them is one line: drop `"remotive"`
from `FETCHERS` in `app/services/opportunities/sources.py` and run
`expire_stale`. Nothing else depends on that feed.

### Freshness

`verified_at` records when a posting was last seen in its feed, and the
UI shows it: *"Confirmed listed 29/12/2026"*. A posting is only known to
be real as of that date, and claiming otherwise would be the one promise
this feature cannot keep. `expire_stale` removes anything unseen for 30
days.

### What is matched, and how

A posting's text is run through the same skill normalizer the resume
stage uses, then across the `MAPS_TO` bridge into the taxonomy. A
candidate, a role and a job advert therefore share one vocabulary, and
"this posting wants `PostgreSQL`, which you have" is a statement about
the graph rather than a word that appeared in two documents.

Ranking is specificity-weighted graph overlap plus TF-IDF text
similarity. There are no embeddings: the plan's semantic arm needs a
hosted embedding API this deployment does not have, and TF-IDF is the
baseline the research evaluation compares against anyway. The weighting
between the two arms is a stated choice, not a tuned result — there is
no labelled relevance data here to tune against.

---

## Keeping opportunities fresh (Phase 7)

The bar for this is narrow and worth stating plainly: **an expired
posting disappears without anyone touching the database.** Before this,
`expire_stale` existed, passed its own test, and was never called from
anywhere — which is the same as not having it.

### What runs, and when

`app/services/opportunities/maintenance.py::run` does four things in one
pass, in this order:

1. **fetch / re-verify** each feed. A posting still listed gets a fresh
   `verified_at`.
2. **deduplicate** — collapse the same job reaching two feeds, keeping
   the most recently verified copy. Keyed on title, organisation *and
   location*, and only applied to groups spanning more than one feed:
   an employer advertising one role in two cities, or hiring two people
   for it, is not a duplicate, and collapsing it would delete an open
   job from search. Within one feed, `external_id` already rules out a
   true repeat.
3. **expire by deadline** — drop anything past its own `expires_at`.
4. **expire unseen** — drop anything no feed has listed for 30 days.

The order is not arbitrary. Re-verification must come *before* expiry: a
posting whose timestamp has aged is not dead if the feed still carries
it, and expiring first would delete live jobs on every pass. There is a
test for exactly that.

A feed being down does not stop expiry. A stale table is the failure
this job exists to prevent, so an outage must not also freeze the
cleanup.

### Where it is scheduled

In-process, on a daemon thread: once about 30 seconds after boot, then
hourly. Boot alone is not enough — the instance is kept awake most of
the day by the keep-warm workflow, so it may not restart for days, and a
dead listing would sit there until something happened to reboot it.

The plan called for scheduled GitHub Actions. A thread was chosen
instead because it needs no secret, no second service and no
configuration from the owner. **If you would rather drive it from a
scheduled Action**, the entry point is a module main:

```bash
python -m app.services.opportunities.maintenance          # respects fetch intervals
python -m app.services.opportunities.maintenance --force  # ignores them; see below
```

Set `INGEST_ON_BOOT=false` to turn the in-process loop off first, so the
two do not both fetch.

### Adding a new source

1. Write a fetcher in `sources.py` returning `RawPosting` objects.
   `source_url` and `external_id` are required — a posting without a
   link cannot lawfully be displayed, and is dropped rather than stored.
2. Add it to `FETCHERS` and give it a line in `ATTRIBUTION`. Every card
   shows that credit; both current feeds require it.
3. **Read the feed's terms and record them in this file**, as the two
   existing ones are. Rate limits belong in `MIN_FETCH_INTERVAL` or a
   per-source equivalent, enforced in code rather than written down —
   Remotive blocks excessive requests, and a retry loop would cost
   access for everyone.
4. Run `python -m app.services.opportunities.ingest <source> --force`
   once and check that postings resolve into competencies. If
   `competency_ids` comes back empty across the board, the normalizer is
   not matching that feed's vocabulary and the postings will be stored
   but never matched.

### `--force` and why it exists

`--force` skips the interval check, not the feeds' terms. Use it when
adding a source or debugging, never on a schedule. The interval exists
because Remotive asks for at most about four calls a day and blocks
excessive requests; `feed_fetches` records every attempt, successful or
not, so a failing feed cannot be retried in a loop.

### Submissions

A user can offer a posting at `POST /api/opportunities/submit`. It is
stored `pending` and is **excluded from every search** until a moderator
approves it — an unreviewed submission is indistinguishable from an
invented one, which is the thing this product must never show. The
filter lives in `_live()` alongside the expiry check, so a new caller
cannot forget it.

`is_admin` is granted in the database and by no endpoint. A
self-service route to approving content is a self-service route to
publishing it.

---

## Alumni journeys (Phase 8)

The one part of this graph that is **not** derived from a published
dataset. Everything else says two roles *resemble* each other, inferred
from ESCO. A career transition says somebody actually went from one to
the other — a different claim, from a different source, and one the
taxonomy cannot produce.

### Why it is a separate table

`career_transitions` is not a row in `graph_edges`. Its provenance is a
person rather than a dataset, it can be withdrawn, disputed and
rejected, and conflating it with imported structure would be exactly the
failure the spec names: an inferred relationship passing for a verified
fact.

Every contribution carries `provenance="contributed"` and a
`verification_status` that starts `unverified` and is **not** changed by
approval. Approving says "plausible, allowed to show"; verifying says
"this was checked". A test fails if approval ever sets the second.

### Consent

A profile exists because somebody asked for one. `POST /api/alumni/profile`
is the only route that creates one and refuses without
`consent_to_share`, so there is no path to a profile for a
non-consenting person.

Withdrawal (`DELETE /api/alumni/profile`) takes effect everywhere in one
call, because every read goes through `shareable_profiles` or
`usable_transitions` in `app/services/alumni/service.py`. Those two
queries are the whole enforcement: a new surface that forgets the
consent check would have to bypass them deliberately.

The rows are kept on withdrawal rather than deleted — the moderation
history matters, and deleting would also delete the record of the
consent itself.

### Disputes

One report takes a contribution out of discovery until a moderator
rules. Not a threshold: being wrong in public about somebody's career
costs more than ignoring one true data point for a day. One person may
report a transition once, so a single objector cannot bury a true
contribution; approving clears outstanding reports, because the
moderator has now looked at what those reports asked them to look at.

### What it changes in discovery

A documented move into a role is reported on that role's suggestion as
`corroborating_transitions`, persisted with the run and served in the
API response. It is **not** folded into a score — the reader can see
where it came from and weigh it. The explanation states it in words,
and says plainly that it is contributed rather than verified.

The first version computed the count and then dropped it: it was set on
the in-memory suggestion while the response was built from stored rows
that had no such column. A rescued far-band role therefore appeared
with nothing to explain it — the exact unexplained output this design
claims to rule out. Caught in review; a test now fails if the count
stops reaching the response or the explanation stops mentioning it.

It does change one decision. The far-band anchor rule drops a suggestion
whose rarest shared competency is too common to mean anything, which is
a heuristic standing in for "is this move real?". A documented move
answers that question directly and overrides the heuristic.

It does **not** inject roles. A contribution only affects a role already
in contention on competency overlap; a transition into a role the
candidate shares nothing with changes nothing. There is a test for this,
written after exactly that case was briefly mistaken for a bug.

### Current state

**Zero profiles and zero transitions**, in development and in
production. The phase's own note says to build this "only with real
users", and there are none — so the machinery is complete and the
network is empty. Discovery output on the live graph is therefore
unchanged by it, and the page says so in words rather than rendering a
blank panel that looks like a failed request.

What has been proved is the mechanism: a transition inserted through the
real consent-and-moderation path reaches discovery, and withdrawing
consent removes it again. Verified end to end on the full
3,039-occupation graph with a real ESCO pair (data scientist →
artificial intelligence engineer), then removed.

### Privacy

The alumni endpoints serve a chosen display name, a headline, the two
role titles and the contributor's own note. Never the user id, the email
or any candidate data — a career history is sensitive in a way a job
posting is not, and a test asserts the account behind a profile does not
appear in the response.

`is_admin` is granted in the database and by no endpoint.
