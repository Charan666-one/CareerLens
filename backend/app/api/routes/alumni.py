"""Alumni profiles and the journeys they contribute.

Thin, like every other route module here: consent, moderation and
dispute rules live in `app/services/alumni/service.py`, and this file
only validates, calls one function and returns. The one thing it does
enforce directly is that a profile cannot be created without explicit
consent, because that check belongs at the point of entry.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.db.models import (
    AlumniProfile,
    CareerTransition,
    Occupation,
    TransitionReport,
    User,
)
from app.schemas.graph import (
    AlumniConsent,
    AlumniDiscoverOut,
    AlumniProfileOut,
    JourneyOut,
    ReportIn,
    TransitionIn,
    TransitionOut,
)
from app.services.alumni import service as alumni

router = APIRouter()


def _profile_or_404(db: Session, user: User) -> AlumniProfile:
    profile = (
        db.query(AlumniProfile).filter(AlumniProfile.user_id == user.id).first()
    )
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "no_profile",
                "message": "You have not created an alumni profile.",
            },
        )
    return profile


@router.post("/alumni/profile", response_model=AlumniProfileOut, status_code=201)
def create_profile(
    body: AlumniConsent,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Create your own alumni profile. Requires explicit consent.

    There is no other route that creates a profile, and this one refuses
    without `consent_to_share`, so a profile for a non-consenting person
    cannot exist. It starts `pending` and is shown to nobody until a
    moderator approves it.
    """
    if not body.consent_to_share:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "consent_required",
                "message": "A profile is only created with your explicit consent.",
            },
        )
    if db.query(AlumniProfile).filter(AlumniProfile.user_id == user.id).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "already_exists", "message": "You already have one."},
        )

    profile = AlumniProfile(
        id=uuid4(), user_id=user.id,
        display_name=body.display_name.strip(),
        headline=body.headline, university=body.university,
        graduation_year=body.graduation_year,
        consent_given_at=datetime.now(timezone.utc),
        moderation_status="pending", verification_status="unverified",
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


@router.get("/alumni/profile", response_model=AlumniProfileOut)
def my_profile(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    return _profile_or_404(db, user)


@router.delete("/alumni/profile", status_code=204)
def withdraw(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    """Withdraw consent. Takes effect everywhere immediately.

    The rows stay so the moderation record and the record of the consent
    itself survive, but every read goes through the service's consent
    filter, so nothing of yours is shown again.
    """
    alumni.withdraw_consent(db, _profile_or_404(db, user))
    return None


@router.post("/alumni/transitions", response_model=TransitionOut, status_code=201)
def contribute_transition(
    body: TransitionIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Contribute a move you made. Moderated before it reaches anyone."""
    profile = _profile_or_404(db, user)
    if profile.consent_withdrawn_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "consent_withdrawn",
                "message": "Restore your profile before contributing.",
            },
        )
    if body.from_occupation_id == body.to_occupation_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "not_a_transition",
                "message": "A move needs two different roles.",
            },
        )

    known = {
        o.id
        for o in db.query(Occupation.id).filter(
            Occupation.id.in_([body.from_occupation_id, body.to_occupation_id])
        )
    }
    if len(known) < 2:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "unknown_role",
                "message": "Both roles must exist in the taxonomy.",
            },
        )

    row = CareerTransition(
        id=uuid4(), profile_id=profile.id,
        from_occupation_id=body.from_occupation_id,
        to_occupation_id=body.to_occupation_id,
        years_between=body.years_between, note=body.note,
        provenance="contributed", verification_status="unverified",
        moderation_status="pending",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/alumni/discover", response_model=AlumniDiscoverOut)
def discover_alumni(
    occupation_id: UUID | None = Query(None),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Documented journeys, optionally into one role.

    Returns `network_size` alongside the list so a client can tell an
    empty network from a failed request. With no contributors the honest
    answer is an empty list and a sentence saying so, not a silent blank
    panel implying the data was checked and found wanting.
    """
    total = alumni.usable_transitions(db).count()
    if occupation_id is not None:
        journeys = alumni.journeys_into(db, occupation_id, limit=limit)
    else:
        journeys = [
            j
            for row in alumni.usable_transitions(db)
            .order_by(CareerTransition.created_at.desc())
            .limit(limit)
            for j in alumni.journeys_into(db, row.to_occupation_id, limit=1)
        ]

    message = None
    if not journeys:
        message = (
            "No career journeys have been contributed yet. This network "
            "grows only from real people sharing their own history."
        )
    return AlumniDiscoverOut(
        journeys=[JourneyOut(**j.as_dict() | {"transition_id": j.transition_id})
                  for j in journeys],
        network_size=total,
        message=message,
    )


@router.post("/alumni/transitions/{transition_id}/report", status_code=202)
def report_transition(
    transition_id: UUID,
    body: ReportIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Dispute a contributed transition.

    One report takes it out of discovery until a moderator rules, and
    one person may report a transition once — otherwise a single
    objector could bury a true contribution.
    """
    row = (
        db.query(CareerTransition)
        .filter(CareerTransition.id == transition_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such transition."},
        )
    already = (
        db.query(TransitionReport)
        .filter(
            TransitionReport.transition_id == transition_id,
            TransitionReport.reporter_user_id == user.id,
        )
        .first()
    )
    if already is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "already_reported", "message": "You already did."},
        )

    db.add(TransitionReport(id=uuid4(), transition_id=transition_id,
                            reporter_user_id=user.id, reason=body.reason))
    db.commit()
    alumni.report(db, row)
    return {"reported": True, "report_count": row.report_count}


@router.post("/alumni/transitions/{transition_id}/moderate",
             response_model=TransitionOut)
def moderate_transition(
    transition_id: UUID,
    approve: bool = Query(...),
    note: str | None = Query(None),
    verified: bool = Query(False),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Approve, reject or verify a contribution. Moderators only.

    Approving clears outstanding reports, because the moderator has now
    looked at exactly what those reports were asking them to look at.
    Verification is separate and deliberate: approving says "this is
    plausible and allowed to show", verifying says "this was checked",
    and the two must never collapse into one.
    """
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "Moderation requires an admin."},
        )
    row = (
        db.query(CareerTransition)
        .filter(CareerTransition.id == transition_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such transition."},
        )

    row.moderation_status = "approved" if approve else "rejected"
    row.moderation_note = note
    if approve:
        row.report_count = 0
    if verified:
        row.verification_status = "verified"
    db.commit()
    db.refresh(row)
    return row


@router.post("/alumni/profiles/{profile_id}/moderate",
             response_model=AlumniProfileOut)
def moderate_profile(
    profile_id: UUID,
    approve: bool = Query(...),
    note: str | None = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Approve or reject a profile. Moderators only."""
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "Moderation requires an admin."},
        )
    profile = (
        db.query(AlumniProfile).filter(AlumniProfile.id == profile_id).first()
    )
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "No such profile."},
        )
    profile.moderation_status = "approved" if approve else "rejected"
    profile.moderation_note = note
    db.commit()
    db.refresh(profile)
    return profile
