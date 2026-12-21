"""
Seed the `skills`, `skill_edges`, and `jobs` tables from the JSON files in
backend/data/seed/.

Safe to re-run: skills/edges use upserts (INSERT ... ON CONFLICT DO UPDATE),
keyed on Skill.name and SkillEdge.(parent_skill_id, child_skill_id).
Jobs have no unique DB constraint, so they're matched on (title, company)
via query-then-update-or-insert instead.

Run migrations first so the tables exist:
    alembic upgrade head

Then seed:
    python -m app.db.seed            # no-op if already populated
    python -m app.db.seed --force    # re-run the upserts regardless
"""
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.db.models import Job, Skill, SkillEdge

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
SKILLS_FILE = SEED_DIR / "skills.json"
EDGES_FILE = SEED_DIR / "edges.json"
JOBS_FILE = SEED_DIR / "jobs.json"


def load_json(path: Path):
    with open(path) as f:
        return json.load(f)


def seed_skills(db: Session) -> dict:
    """Upsert skills by unique name. Returns {name: id} for edge seeding."""
    skills_data = load_json(SKILLS_FILE)

    for row in skills_data:
        stmt = pg_insert(Skill).values(
            name=row["name"],
            aliases=row.get("aliases", []),
            category=row.get("category"),
            market_demand=row.get("market_demand", 0.0),
            avg_learn_weeks=row.get("avg_learn_weeks", 4),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[Skill.name],
            set_={
                "aliases": stmt.excluded.aliases,
                "category": stmt.excluded.category,
                "market_demand": stmt.excluded.market_demand,
                "avg_learn_weeks": stmt.excluded.avg_learn_weeks,
            },
        )
        db.execute(stmt)
    db.commit()

    name_to_id = dict(db.query(Skill.name, Skill.id).all())
    print(f"Seeded {len(skills_data)} skills.")
    return name_to_id


def seed_edges(db: Session, name_to_id: dict) -> None:
    edges_data = load_json(EDGES_FILE)

    inserted = 0
    skipped = []
    for row in edges_data:
        parent_name = row["parent"]
        child_name = row["child"]
        parent_id = name_to_id.get(parent_name)
        child_id = name_to_id.get(child_name)

        if parent_id is None or child_id is None:
            missing = parent_name if parent_id is None else child_name
            skipped.append((parent_name, child_name, missing))
            continue

        stmt = pg_insert(SkillEdge).values(
            parent_skill_id=parent_id,
            child_skill_id=child_id,
            relation_type=row.get("relation"),
            weight=row.get("weight", 1.0),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[SkillEdge.parent_skill_id, SkillEdge.child_skill_id],
            set_={
                "relation_type": stmt.excluded.relation_type,
                "weight": stmt.excluded.weight,
            },
        )
        db.execute(stmt)
        inserted += 1

    db.commit()
    print(f"Seeded {inserted} skill edges.")

    if skipped:
        print(
            f"\nWARNING: skipped {len(skipped)} edge(s) referencing a skill "
            "not present in skills.json:"
        )
        for parent_name, child_name, missing in skipped:
            print(f"  - {parent_name} -> {child_name}  (missing skill: '{missing}')")
        print(
            "Add the missing skill(s) to data/seed/skills.json and re-run "
            "this script to pick up those edges."
        )


def seed_jobs(db: Session, name_to_id: dict) -> None:
    """
    Insert-or-update jobs matched on (title, company). Warns (does not
    fail) if a job's required_skills references a skill name not present
    in skills.json, same pattern as seed_edges.
    """
    jobs_data = load_json(JOBS_FILE)

    unknown_skills = set()
    upserted = 0

    for row in jobs_data:
        for skill_name in row.get("required_skills", []):
            if skill_name not in name_to_id:
                unknown_skills.add(skill_name)

        existing = (
            db.query(Job)
            .filter(Job.title == row["title"], Job.company == row.get("company"))
            .first()
        )

        fields = dict(
            description=row.get("description"),
            required_skills=row.get("required_skills", []),
            experience_years=row.get("experience_years", 0),
            salary_min=row.get("salary_min"),
            salary_max=row.get("salary_max"),
            location=row.get("location"),
            job_type=row.get("job_type"),
        )

        if existing:
            for key, value in fields.items():
                setattr(existing, key, value)
        else:
            db.add(Job(title=row["title"], company=row.get("company"), **fields))

        upserted += 1

    db.commit()
    print(f"Seeded {upserted} jobs.")

    if unknown_skills:
        print(
            f"\nWARNING: {len(unknown_skills)} skill name(s) in jobs.json "
            "don't match any seeded skill (job will still be created, "
            "just won't match on that skill during recommendation scoring):"
        )
        for name in sorted(unknown_skills):
            print(f"  - {name}")


def already_seeded(db: Session) -> bool:
    """
    True when every table already holds at least what the JSON defines.

    Seeding is idempotent, but it is not cheap: each row is its own
    statement, so a full pass is roughly 200 round trips. That is paid on
    every boot, and on a host that sleeps when idle a boot is something a
    waiting user triggers. Three COUNTs are enough to skip it.

    Deliberately `<`, not `!=`: extra rows mean someone added data beyond
    the seed files, which is not a reason to re-run. Fewer rows mean the
    knowledge base is incomplete, and an incomplete one is exactly the
    failure this seeding exists to prevent - so that case re-seeds.
    """
    return (
        db.query(Skill).count() >= len(load_json(SKILLS_FILE))
        and db.query(SkillEdge).count() >= len(load_json(EDGES_FILE))
        and db.query(Job).count() >= len(load_json(JOBS_FILE))
    )


def main(force: bool = False):
    db = SessionLocal()
    try:
        if not force and already_seeded(db):
            print("Knowledge base already populated - skipping seed.")
            return
        name_to_id = seed_skills(db)
        seed_edges(db, name_to_id)
        seed_jobs(db, name_to_id)
    finally:
        db.close()


if __name__ == "__main__":
    # --force re-runs the upserts even when the counts look complete, for
    # when the JSON changed but the row count did not.
    import sys

    main(force="--force" in sys.argv[1:])
