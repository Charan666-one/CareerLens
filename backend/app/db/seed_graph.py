"""Bring the career knowledge graph up on a fresh deployment.

Runs in the container's boot chain, after `app.db.seed` has created the
local skills the bridge needs. Three steps, each idempotent and each
guarded so that the common case — a cold start on an instance whose
database is already populated — costs one cheap query rather than real
work. On a free tier every cold start is a user waiting, so that guard is
the difference between a boot that adds nothing and one that adds seconds.

Kept out of `app.db.seed` deliberately: that module seeds the V1 pipeline's
hand-curated rows, this one loads a 3 MB derived taxonomy, and a failure in
either should be readable on its own.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.services.graph import skill_bridge
from app.services.graph.esco_seed import load_seed


def bootstrap(db: Session) -> tuple[str, str]:
    """Load the taxonomy and bridge the local skills onto it.

    Returns both reports as strings so the caller can log them verbatim.
    """
    seed_report = load_seed(db)

    # The bridge is rebuilt on every boot, deliberately, even though the
    # taxonomy load is guarded. Its inputs are the seeded skills and the
    # curated map, both of which ship in the image and change between
    # releases: a guard that skipped the rebuild whenever a bridge merely
    # existed would leave a newly added skill unconnected for ever, and a
    # changed mapping stale, with nothing looking broken — the skill would
    # simply reach no role.
    #
    # Measured at ~0.5s against the full taxonomy. That is real, but it is
    # roughly one percent of the ~40s cold start a sleeping free-tier
    # instance already costs, and it buys away a whole class of silent
    # staleness.
    bridge_report = skill_bridge.build_bridge(db)
    return str(seed_report), str(bridge_report)


if __name__ == "__main__":  # pragma: no cover
    from app.db.database import SessionLocal

    session = SessionLocal()
    try:
        for line in bootstrap(session):
            print(f"  {line}")
    finally:
        session.close()
