from sqlalchemy import Boolean, UniqueConstraint, Column, String, Float, Integer, Text, ARRAY, ForeignKey, DateTime, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid
from app.db.database import Base

class Skill(Base):
    __tablename__ = "skills"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, unique=True, nullable=False)
    aliases = Column(ARRAY(String), default=[])
    category = Column(String)
    market_demand = Column(Float, default=0.0)
    avg_learn_weeks = Column(Integer, default=4)

class SkillEdge(Base):
    __tablename__ = "skill_edges"
    parent_skill_id = Column(UUID(as_uuid=True), ForeignKey("skills.id"), primary_key=True)
    child_skill_id = Column(UUID(as_uuid=True), ForeignKey("skills.id"), primary_key=True)
    relation_type = Column(String)
    weight = Column(Float, default=1.0)

class Job(Base):
    __tablename__ = "jobs"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String, nullable=False)
    company = Column(String)
    description = Column(Text)
    required_skills = Column(JSON, default=[])
    experience_years = Column(Integer, default=0)
    salary_min = Column(Integer)
    salary_max = Column(Integer)
    location = Column(String)
    job_type = Column(String)
    tfidf_vector = Column(JSON)

class User(Base):
    __tablename__ = "users"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, nullable=False)
    name = Column(String)
    hashed_password = Column(String, nullable=False)
    target_role = Column(String)
    experience_years = Column(Integer, default=0)
    #: Moderators approve user-submitted postings. Off for everyone by
    #: default and not settable through any endpoint — it is granted in
    #: the database deliberately, because a self-service route to
    #: approving content is a self-service route to publishing it.
    is_admin = Column(Boolean, nullable=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    profiles = relationship("CandidateProfile", back_populates="user")

class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    raw_resume_text = Column(Text)
    extracted_skills = Column(JSON, default=[])
    skill_timeline = Column(JSON, default={})
    parsed_at = Column(DateTime(timezone=True), server_default=func.now())
    user = relationship("User", back_populates="profiles")

class Recommendation(Base):
    __tablename__ = "recommendations"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    job_id = Column(UUID(as_uuid=True), ForeignKey("jobs.id"))
    score_semantic = Column(Float)
    score_graph = Column(Float)
    score_demand = Column(Float)
    final_score = Column(Float)
    explanation = Column(JSON)
    generated_at = Column(DateTime(timezone=True), server_default=func.now())

class Roadmap(Base):
    __tablename__ = "roadmaps"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    target_role = Column(String)
    missing_skills = Column(JSON)
    estimated_weeks = Column(Integer)
    jobs_unlocked = Column(Integer)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class AnalysisState(Base):
    """
    One row per user holding the full 7-stage pipeline state. Each stage
    owns exactly one JSON column + one `_updated_at` timestamp column, and
    a stage's route only ever touches its own column(s) - running a later
    stage never overwrites an earlier one.
    """
    __tablename__ = "analysis_states"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False)

    profile = Column(JSON)
    profile_updated_at = Column(DateTime(timezone=True))
    # Raw resume text captured at the profile stage - later stages
    # (suitability, skill_gap) reuse it for TF-IDF textual similarity
    # scoring instead of re-deriving it from the profile JSON summary.
    resume_text = Column(Text)

    strengths = Column(JSON)
    strengths_updated_at = Column(DateTime(timezone=True))

    suitability = Column(JSON)
    suitability_updated_at = Column(DateTime(timezone=True))

    skill_gap = Column(JSON)
    skill_gap_updated_at = Column(DateTime(timezone=True))

    roadmap = Column(JSON)
    roadmap_updated_at = Column(DateTime(timezone=True))

    resume_score = Column(JSON)
    resume_score_updated_at = Column(DateTime(timezone=True))

    recommendations = Column(JSON)
    recommendations_updated_at = Column(DateTime(timezone=True))

    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------
# V2 career knowledge graph
#
# Typed entity tables plus ONE edge table. A single polymorphic node table
# with a JSONB blob would cost foreign keys, typed constraints and usable
# indexes on the entities that matter most; keeping the graph in one place
# is what lets the storage engine be swapped later without touching the
# services that reason over it.
#
# These live alongside the V1 pipeline tables rather than replacing them.
# AnalysisState stays the home of pipeline output; the graph is queried
# in both directions, which a per-user JSON column cannot do.
# ---------------------------------------------------------------------


class Occupation(Base):
    """A career role, imported from an occupational taxonomy."""

    __tablename__ = "occupations"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Stable identifier in the source taxonomy (an ESCO conceptUri), which
    # makes re-import idempotent and keeps provenance checkable.
    external_id = Column(String, unique=True, nullable=False, index=True)
    source = Column(String, nullable=False)
    preferred_label = Column(String, nullable=False, index=True)
    alt_labels = Column(ARRAY(String), default=[])
    description = Column(Text)
    definition = Column(Text)
    # ISCO group: the taxonomy's own hierarchy, used to tell "same family"
    # from "genuinely distant" when scoring novelty.
    isco_group = Column(String, index=True)
    status = Column(String)
    imported_at = Column(DateTime(timezone=True), server_default=func.now())


class Competency(Base):
    """A skill or knowledge concept from the taxonomy.

    ESCO's `skillType` separates `skill/competence` from `knowledge`, which
    is the Skill versus Competency split the V2 spec asks for, so both land
    here with the distinction preserved rather than in two near-identical
    tables.

    `reuse_level` is the transferability signal, and it is the reason this
    column is not optional: ESCO grades every concept from `transversal`
    (carries anywhere) through `occupation-specific` (carries nowhere).
    Discovery scoring reads it directly instead of inventing a heuristic.
    """

    __tablename__ = "competencies"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id = Column(String, unique=True, nullable=False, index=True)
    source = Column(String, nullable=False)
    preferred_label = Column(String, nullable=False, index=True)
    alt_labels = Column(ARRAY(String), default=[])
    description = Column(Text)
    concept_kind = Column(String, index=True)   # skill/competence | knowledge
    reuse_level = Column(String, index=True)    # transversal … occupation-specific
    status = Column(String)
    imported_at = Column(DateTime(timezone=True), server_default=func.now())

    # The link to the hand-curated V1 `skills` rows is NOT a column here.
    # It was, and the column silently lost data: the relationship is
    # many-to-one (ESCO lists `matlab`, `tensorflow` and `openCV` as
    # alternative labels of the single competency `computer vision`), so a
    # one-to-one foreign key kept only whichever local skill was written
    # last. It now lives in graph_edges as MAPS_TO, which also gives each
    # mapping its own provenance — an exact ESCO label match and a curated
    # editorial judgement are not the same kind of claim.


class GraphEdge(Base):
    """Every relationship in the career graph.

    Endpoints are (kind, id) pairs rather than foreign keys, because one
    edge table has to join entities of different types. Integrity is held
    by the importer and asserted by the graph-integrity tests instead of
    by the database — a deliberate trade for having one place to traverse.

    `provenance` and `verification_status` are what stop an inferred
    relationship from reading as a fact. Nothing may write an edge without
    saying where it came from.
    """

    __tablename__ = "graph_edges"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    src_kind = Column(String, nullable=False, index=True)
    src_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    dst_kind = Column(String, nullable=False, index=True)
    dst_id = Column(UUID(as_uuid=True), nullable=False, index=True)

    rel_type = Column(String, nullable=False, index=True)
    weight = Column(Float, default=1.0)

    # imported | curated | llm_inferred | alumni_reported | user_declared
    provenance = Column(String, nullable=False)
    evidence_ref = Column(String)
    confidence = Column(Float, default=1.0)
    # verified | unverified | inferred
    verification_status = Column(String, nullable=False, default="unverified")

    valid_from = Column(DateTime(timezone=True))
    valid_until = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class CandidateNode(Base):
    """A candidate's position in the career graph.

    One row per user, holding the graph-side projection of their profile.
    `AnalysisState.profile` stays the pipeline's own record; this is the
    part the graph can be traversed from, which a per-user JSON column
    cannot be — a JSON blob answers "what are this user's skills" but never
    "which users have this skill", and discovery needs the second.

    The competencies themselves are not duplicated here. They hang off this
    node as HAS_COMPETENCY edges in graph_edges, so a candidate is reached
    by exactly the same traversal as any other node.
    """

    __tablename__ = "candidate_nodes"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False, index=True)

    # Denormalised from the profile stage so the map can label and filter
    # candidate nodes without reading AnalysisState on every traversal.
    primary_domain = Column(String, index=True)
    experience_level = Column(String)
    # How many extracted skills reached the occupational graph, and how many
    # did not. Kept because a candidate whose skills are all unmapped looks
    # identical to one with no skills, and the two need different answers.
    mapped_skill_count = Column(Integer, default=0)
    unmapped_skill_count = Column(Integer, default=0)

    built_at = Column(DateTime(timezone=True), server_default=func.now())


class RecommendationFeature(Base):
    """One suggestion from one discovery run, with the scores behind it.

    Persisted rather than recomputed for two reasons. A user asking "why
    this?" must get the numbers the ranking actually used, not a fresh
    calculation that may differ once the taxonomy moves. And the research
    evaluation in the plan compares ranking strategies over time, which is
    impossible without the features as they stood when the suggestion was
    made — they cannot be backfilled.
    """

    __tablename__ = "recommendation_features"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    #: Groups the suggestions produced together, so a run can be read back
    #: whole and two runs compared.
    run_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    occupation_id = Column(UUID(as_uuid=True), ForeignKey("occupations.id"), nullable=False)

    #: closely_related | adjacent | unexpected
    band = Column(String, nullable=False, index=True)
    rank = Column(Integer, nullable=False)

    #: Specificity-weighted sum over the shared competencies.
    alignment = Column(Float, nullable=False)
    #: 1 - overlap with the candidate's closest-matching roles.
    novelty = Column(Float, nullable=False)
    #: Share of the role's knowledge areas already held.
    feasibility = Column(Float, nullable=False)
    #: The rarest shared competency, and how many occupations want it.
    #: This is what keeps a cross-field suggestion meaningful, so it is
    #: stored as its own column rather than buried in a blob.
    anchor_degree = Column(Integer, nullable=False)
    anchor_label = Column(String)
    shared_count = Column(Integer, nullable=False)
    knowledge_held = Column(Integer, default=0)
    knowledge_total = Column(Integer, default=0)
    #: The competencies the suggestion rests on, for the explanation.
    shared_competency_ids = Column(ARRAY(UUID(as_uuid=True)), default=[])
    #: Documented moves into this role at the time of the run. Stored
    #: because it can be the reason a far-band suggestion appears at
    #: all, and a rescued role that cannot say why it is there is
    #: exactly the unexplained output this design rules out.
    corroborating_transitions = Column(Integer, nullable=False,
                                       server_default="0")

    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Opportunity(Base):
    """A real, externally sourced job posting.

    Kept separate from `Job` rather than folded into it. `Job` holds the
    30 hand-written rows the V1 pipeline scores against, and collapsing
    the two would mix invented postings with real ones in a single table
    — precisely the distinction this feature exists to maintain. The V1
    pipeline keeps its table; everything new reads this one.

    `source` and `source_url` are not metadata. Both feeds that supply
    this table require attribution and a link back to the original
    posting as a condition of use, and the product rule is that an
    opportunity must be traceable to where it came from. A row without
    them is unusable, so both are NOT NULL.
    """

    __tablename__ = "opportunities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    #: Feed identifier, e.g. "jobicy" or "remotive".
    source = Column(String, nullable=False, index=True)
    #: The feed's own id. Unique with `source`, so a re-fetch updates in
    #: place instead of duplicating.
    external_id = Column(String, nullable=False)
    #: Where a reader goes to see and apply for this posting. Required by
    #: both feeds' terms; every application action must lead here.
    source_url = Column(String, nullable=False)

    title = Column(String, nullable=False)
    organisation = Column(String)
    description = Column(Text)
    excerpt = Column(Text)
    location = Column(String)
    remote = Column(Boolean, default=True)
    job_type = Column(String)
    seniority = Column(String)
    industries = Column(ARRAY(String), default=[])
    tags = Column(ARRAY(String), default=[])
    salary_text = Column(String)

    #: When the feed says it was published, and when it stops being
    #: valid. Phase 7 reads these; carried now because they cannot be
    #: recovered once a posting leaves the feed.
    posted_at = Column(DateTime(timezone=True))
    expires_at = Column(DateTime(timezone=True))
    #: When this row was last confirmed present in its feed. Shown to the
    #: user, because "real" without "as of when" is a weaker claim than
    #: it looks.
    verified_at = Column(DateTime(timezone=True), server_default=func.now())
    first_seen_at = Column(DateTime(timezone=True), server_default=func.now())

    #: approved | pending | rejected. Feed postings arrive approved —
    #: they come from a source whose terms we accepted. Anything a user
    #: submits waits for a moderator, and nothing pending is ever
    #: searchable: an unreviewed submission is exactly the "fabricated
    #: opportunity" this product must not show.
    moderation_status = Column(String, nullable=False, server_default="approved",
                               index=True)
    submitted_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    moderation_note = Column(Text)

    #: Local skills found in the posting text, resolved through the same
    #: normalizer the resume stage uses, so an opportunity and a
    #: candidate are described in one vocabulary.
    extracted_skill_ids = Column(ARRAY(UUID(as_uuid=True)), default=[])
    #: Those skills carried across the MAPS_TO bridge into the taxonomy.
    competency_ids = Column(ARRAY(UUID(as_uuid=True)), default=[])

    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_opportunity_source_ext"),
    )


class FeedFetch(Base):
    """When each job feed was last called, and how it went.

    Separate from the postings themselves on purpose. The rate guard
    originally inferred "when did we last call this feed?" from the
    newest stored posting, which works only while fetches succeed: a
    feed that fails or returns nothing stores no row, so there was
    nothing to compare against and every retry went straight back out.
    That is exactly the case the guard exists for — a feed that is down
    is the one you must not hammer.

    Recording the attempt, not the outcome, is the point. It also gives
    an operator somewhere to look when postings stop refreshing.
    """

    __tablename__ = "feed_fetches"

    source = Column(String, primary_key=True)
    #: Set before the feed is called, so a crash still counts as an
    #: attempt.
    last_attempt_at = Column(DateTime(timezone=True), nullable=False)
    last_success_at = Column(DateTime(timezone=True))
    last_count = Column(Integer, default=0)
    last_error = Column(Text)


class AlumniProfile(Base):
    """A person who has agreed to share their career history.

    Consent is the whole basis of this table, not a field on it. A row
    exists because somebody said yes, `consent_given_at` records when,
    and withdrawing removes the profile and its contributions from every
    surface at once — see `withdraw_consent`. There is no path that
    creates a profile for somebody who did not ask for one, and none
    that keeps showing a withdrawn one.

    What is shown publicly is deliberately thin: a display name the
    person chose and a one-line headline. The owning user's identity,
    email and candidate data are never served by the alumni endpoints,
    because a career history is sensitive in a way a job posting is not.
    """

    __tablename__ = "alumni_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False,
                     unique=True)

    #: Chosen by the person, not derived from their account name. They
    #: may want to be "A. Patel, 2019" rather than their full name.
    display_name = Column(String, nullable=False)
    headline = Column(String)
    graduation_year = Column(Integer)
    university = Column(String)

    #: When they agreed. Never null: a row without it should not exist,
    #: and the constraint says so rather than trusting every caller.
    consent_given_at = Column(DateTime(timezone=True), nullable=False,
                              server_default=func.now())
    consent_withdrawn_at = Column(DateTime(timezone=True))

    #: unverified | verified. Nothing here is self-verified: the column
    #: exists so a contributed claim can never be presented as a checked
    #: fact, which is the whole point of keeping provenance.
    verification_status = Column(String, nullable=False,
                                 server_default="unverified", index=True)
    verification_method = Column(String)
    verified_at = Column(DateTime(timezone=True))

    #: pending | approved | rejected, as for submitted opportunities.
    moderation_status = Column(String, nullable=False,
                               server_default="pending", index=True)
    moderation_note = Column(Text)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    transitions = relationship("CareerTransition", back_populates="profile",
                               cascade="all, delete-orphan")

    @property
    def is_shareable(self) -> bool:
        """Whether this profile may be shown to anyone else at all."""
        return (
            self.consent_withdrawn_at is None
            and self.moderation_status == "approved"
        )


class CareerTransition(Base):
    """One move a real person made, from one occupation to another.

    This is observed evidence, and the distinction from the rest of the
    graph matters. Every other edge says two roles *resemble* each
    other; this says somebody actually went from one to the other. The
    taxonomy cannot know that, and no amount of competency overlap
    implies it.

    So it is stored separately rather than as another `graph_edges` row:
    its provenance is a person, it can be withdrawn, reported and
    rejected, and it must never be read as though ESCO had asserted it.
    """

    __tablename__ = "career_transitions"
    __table_args__ = (
        UniqueConstraint("profile_id", "from_occupation_id", "to_occupation_id",
                         name="uq_transition_profile_pair"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    profile_id = Column(UUID(as_uuid=True), ForeignKey("alumni_profiles.id"),
                        nullable=False, index=True)

    from_occupation_id = Column(UUID(as_uuid=True),
                                ForeignKey("occupations.id"), nullable=False,
                                index=True)
    to_occupation_id = Column(UUID(as_uuid=True), ForeignKey("occupations.id"),
                              nullable=False, index=True)

    #: Roughly how long the move took. Optional: people remember "about
    #: two years" more reliably than dates, and a wrong date is worse
    #: than none.
    years_between = Column(Integer)
    #: In their own words. Shown verbatim, which is why it is moderated.
    note = Column(Text)

    #: contributed — a person said so. Never "imported": nothing in this
    #: table came from a published dataset.
    provenance = Column(String, nullable=False, server_default="contributed")
    verification_status = Column(String, nullable=False,
                                 server_default="unverified", index=True)
    moderation_status = Column(String, nullable=False,
                               server_default="pending", index=True)
    moderation_note = Column(Text)

    #: How many people have flagged this as false. A contribution others
    #: dispute must stop influencing anything until a moderator looks.
    report_count = Column(Integer, nullable=False, server_default="0")

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    profile = relationship("AlumniProfile", back_populates="transitions")


class TransitionReport(Base):
    """Someone disputing a contributed transition.

    One report per person per transition, so a single objector cannot
    bury a true contribution by reporting it repeatedly.
    """

    __tablename__ = "transition_reports"
    __table_args__ = (
        UniqueConstraint("transition_id", "reporter_user_id",
                         name="uq_report_once_per_person"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transition_id = Column(UUID(as_uuid=True),
                           ForeignKey("career_transitions.id"),
                           nullable=False, index=True)
    reporter_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"),
                              nullable=False)
    reason = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
