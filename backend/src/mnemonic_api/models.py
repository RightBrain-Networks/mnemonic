from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import (
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    literal,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, aggregate_order_by
from sqlalchemy.orm import DeclarativeBase, Mapped, column_property, deferred, mapped_column
from sqlalchemy.schema import conv

from mnemonic_api import code_review_db_tables as reviews
from mnemonic_api import decision_change_db as decision_changes
from mnemonic_api import external_resource_db as external_resources
from mnemonic_api import impact_db as impact
from mnemonic_api import knowledge_db as knowledge
from mnemonic_api import manual_review_db as manual_reviews
from mnemonic_api import phase12_db_tables as phase12
from mnemonic_api import product_decision_db as product_decisions
from mnemonic_api import project_changes_db as project_changes
from mnemonic_api import provenance_db as provenance
from mnemonic_api import transcript_db_tables as transcripts
from mnemonic_api import work_inheritance_db as work_inheritance
from mnemonic_api.artifact_passage_db import (
    TEXT_HASH_EXPRESSION,
    passage_elements,
    passage_index_elements,
)
from mnemonic_api.background_job_db import job_elements
from mnemonic_api.candidate_reuse_db import candidate_reuse_elements
from mnemonic_api.duplicate_embedding_db import refresh_elements
from mnemonic_api.impact_finding_db import finding_elements
from mnemonic_api.knowledge_deletion_db import deleted_edge_elements
from mnemonic_api.priority_rubric import PRIORITY_RUBRIC_CHECK, PRIORITY_RUBRIC_DEFAULT_SQL
from mnemonic_api.transcript_health_db import diagnostic_columns, worker_health_elements
from mnemonic_api.transcript_metadata_db import metadata_columns
from mnemonic_api.transcript_normalization_db import normalization_elements, segment_elements
from mnemonic_api.transcript_recovery_db import recovery_elements
from mnemonic_api.transcript_source_db import source_elements

# The work lifecycle vocabulary. WorkItem's status_valid check constraint is the
# database guard for the same five values.
WorkStatus = Literal["pending", "deferred", "done", "wont-do", "promoted"]


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


DECISION_CHANGE_TABLE = Table(
    "decision_changes", Base.metadata, *decision_changes.change_elements(automatic_successors=True),
)
DECISION_CHANGE_WORK_TABLE = Table(
    "decision_change_work", Base.metadata, *decision_changes.work_elements(),
)

WORK_INHERITANCE_TABLE = Table(
    "work_change_inheritance_exclusions", Base.metadata, *work_inheritance.elements(),
)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("length(btrim(name)) > 0", name="name_nonblank"),
        CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="slug_format"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(4000), default="", server_default="")
    repository_url: Mapped[str | None] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExternalResource(Base):
    __table__ = Table(
        "external_resources",
        Base.metadata,
        *external_resources.resource_elements(),
        external_resources.description_column(),
    )

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    name: Mapped[str]
    description: Mapped[str]
    capacity: Mapped[int]
    minimum_minutes: Mapped[int]
    default_minutes: Mapped[int]
    maximum_minutes: Mapped[int]


class ExternalResourceLease(Base):
    __table__ = Table(
        "external_resource_leases", Base.metadata, *external_resources.lease_elements(),
    )

    id: Mapped[UUID]
    resource_id: Mapped[UUID]
    holder_client: Mapped[str]
    holder_session_id: Mapped[str]
    quantity: Mapped[int]
    claim_request_id: Mapped[UUID]
    claim_quantity: Mapped[int]
    claim_lease_minutes: Mapped[int | None]
    lease_token: Mapped[str | None]
    acquired_at: Mapped[datetime]
    renewed_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    ended_reason: Mapped[str | None]


class ProjectChangeHead(Base):
    __table__ = Table("project_change_heads", Base.metadata, *project_changes.head_elements())

    project_id: Mapped[UUID]
    last_sequence: Mapped[int]
    capture_started_at: Mapped[datetime]


class ProjectChange(Base):
    __table__ = Table(
        "project_changes", Base.metadata, *project_changes.change_elements(external=True),
    )

    project_id: Mapped[UUID]
    sequence: Mapped[int]
    resource_type: Mapped[str]
    resource_id: Mapped[UUID]
    operation: Mapped[str]
    occurred_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    title: Mapped[str]
    revision: Mapped[str | None]
    changed_fields: Mapped[list[str]]
    before_state: Mapped[dict[str, Any]]
    after_state: Mapped[dict[str, Any]]
    domain_id: Mapped[UUID | None]
    domain_prefix: Mapped[str | None]
    tags: Mapped[list[str] | None]
    work_status: Mapped[str | None]
    origin: Mapped[str]


class ProjectPromptObservation(Base):
    __tablename__ = "project_prompt_observations"

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), primary_key=True)
    prompt_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp())


class ProjectBackupSettings(Base):
    """Human-configured nightly backups; absent rows mean scheduling is disabled."""

    __tablename__ = "backup_settings"
    __table_args__ = (
        CheckConstraint("retention_days BETWEEN 0 AND 36500", name="retention_days_valid"),
        CheckConstraint("time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'", name="time_valid"),
        CheckConstraint("length(timezone) BETWEEN 1 AND 100", name="timezone_valid"),
    )

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    time: Mapped[str] = mapped_column(String(5), server_default="02:00")
    timezone: Mapped[str] = mapped_column(String(100), server_default="UTC")
    retention_days: Mapped[int] = mapped_column(Integer, server_default="7")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProjectSettings(Base):
    """Independent project configuration with a compare-and-set revision."""

    __tablename__ = "project_settings"
    __table_args__ = (
        CheckConstraint(PRIORITY_RUBRIC_CHECK, name="priority_rubric_valid"),
        CheckConstraint("revision > 0", name="revision_positive"),
        CheckConstraint(
            "lease_minimum_minutes > 0 AND lease_minimum_minutes <= lease_default_minutes "
            "AND lease_default_minutes <= lease_maximum_minutes", name="lease_minutes_order",
        ),
        CheckConstraint("code_review_required_min_priority BETWEEN 0 AND 100 AND "
                        "code_review_required_min_priority % 5 = 0 AND "
                        "code_review_optional_min_priority BETWEEN 0 AND 100 AND "
                        "code_review_optional_min_priority % 5 = 0", name="review_thresholds"),
        CheckConstraint("recall_pointer_sha256 ~ '^[a-f0-9]{64}$'", name="recall_pointer_hash"),
        CheckConstraint("job_completion_report_prompt_sha256 ~ '^[a-f0-9]{64}$'",
                        name="report_prompt_hash"),
        CheckConstraint("decision_review_priority BETWEEN 0 AND 100",
                        name="decision_review_priority_range"),
    )

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), primary_key=True
    )
    priority_rubric: Mapped[str] = mapped_column(
        Text, server_default=text(PRIORITY_RUBRIC_DEFAULT_SQL), deferred=True,
    )
    lease_default_minutes: Mapped[int] = mapped_column(Integer, default=15, server_default="15")
    lease_minimum_minutes: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    lease_maximum_minutes: Mapped[int] = mapped_column(Integer, default=120, server_default="120")
    prompt_context_revision: Mapped[int] = mapped_column(BigInteger, default=1, server_default="1")
    recall_pointer_sha256: Mapped[str] = mapped_column(String(64))
    job_completion_report_prompt_sha256: Mapped[str] = mapped_column(String(64))

    @property
    def recall_pointer_template(self) -> str:
        from mnemonic_api.services.prompts import settings_prompt

        return settings_prompt(self, "recall-pointer")

    @property
    def job_completion_report_prompt(self) -> str:
        from mnemonic_api.services.prompts import settings_prompt

        return settings_prompt(self, "job-completion-report")

    revision: Mapped[int] = mapped_column(BigInteger, default=1, server_default="1")
    code_review_required_min_priority: Mapped[int] = mapped_column(
        SmallInteger, default=100, server_default="100")
    code_review_optional_min_priority: Mapped[int] = mapped_column(
        SmallInteger, default=100, server_default="100")
    allow_remediation_code_reviews: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false")
    code_review_policy_touched: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false")
    automatic_decision_reviews: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false")
    decision_review_priority: Mapped[int] = mapped_column(
        SmallInteger, default=40, server_default="40")


class ClientOperation(Base):
    """Private durable receipt for one project-scoped client mutation."""

    __tablename__ = "client_operations"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "client_operation_id",
            name="uq_client_operations_scope",
        ),
        Index(
            "ix_client_operations_completion_checkpoint_receipt",
            "project_id",
            text("(response_body #>> '{checkpoint,id}'::text[])"),
            postgresql_where=text("operation_kind = 'complete_work' AND state = 'completed'"),
        ),
        Index(
            "ix_client_operations_completion_receipt_correspondence",
            text("(response_body #>> '{checkpoint,id}'::text[])"),
            text("(response_body #>> '{work_item,id}'::text[])"),
            unique=True,
            postgresql_where=text("operation_kind = 'complete_work' AND state = 'completed'"),
        ),
        CheckConstraint(
            "operation_kind IN ('create_work', 'add_checkpoint', 'append_event', "
            "'add_relationship', 'update_work', 'defer_work', 'complete_work', "
            "'delete_work', 'move_work', 'remove_relationship', 'release_claim', "
            "'request_human_input', 'resolve_human_input', 'merge_work', "
            "'dismiss_job_completion_report', 'create_job_completion_report_follow_up', "
            "'respond_to_work_follow_up', 'complete_code_review', 'create_knowledge_domain', "
            "'rename_knowledge_domain', 'put_decision', 'append_decision_scope', "
            "'assess_decision_impact', 'reconcile_decision_scope', 'update_decision_change', "
            "'assess_decision_impact_batch', 'delete_knowledge_domain', 'delete_decision', "
            "'create_tag', 'update_tag', 'delete_tag', 'reorder_tags', "
            "'create_external_resource', 'update_external_resource', 'renew_external_lease', "
            "'release_external_lease', 'revoke_external_lease')",
            name="operation_kind_valid",
        ),
        CheckConstraint(
            "request_fingerprint_version = 1",
            name="request_fingerprint_version_valid",
        ),
        CheckConstraint(
            "octet_length(request_fingerprint_salt) = 32",
            name="request_fingerprint_salt_length",
        ),
        CheckConstraint(
            "octet_length(request_fingerprint) = 32",
            name="request_fingerprint_length",
        ),
        CheckConstraint(
            "response_contract_version = 1",
            name="response_contract_version_valid",
        ),
        CheckConstraint("state IN ('pending', 'completed')", name="state_valid"),
        CheckConstraint(
            "(state = 'pending' AND response_status IS NULL AND response_body IS NULL "
            "AND mutation_applied IS NULL AND completed_at IS NULL) OR "
            "(state = 'completed' AND response_status BETWEEN 200 AND 299 "
            "AND response_body IS NOT NULL AND jsonb_typeof(response_body) = 'object' "
            "AND octet_length(response_body::text) <= 1048576 "
            "AND mutation_applied IS NOT NULL AND completed_at IS NOT NULL)",
            name="state_fields_valid",
        ),
        CheckConstraint(
            "completed_at IS NULL OR completed_at >= created_at",
            name="timestamp_order",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    project_id: Mapped[UUID] = mapped_column()
    client_operation_id: Mapped[UUID] = mapped_column()
    operation_kind: Mapped[str] = mapped_column(String(40))
    request_fingerprint_version: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1"
    )
    request_fingerprint_salt: Mapped[bytes] = mapped_column(LargeBinary)
    request_fingerprint: Mapped[bytes] = mapped_column(LargeBinary)
    response_contract_version: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1"
    )
    state: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    response_status: Mapped[int | None] = mapped_column(SmallInteger)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    mutation_applied: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectTag(Base):
    """Human-managed project label vocabulary; system labels are immutable."""

    __tablename__ = "project_tags"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_project_tags_name"),
        CheckConstraint("name ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="name_valid"),
        CheckConstraint("color ~ '^#[0-9a-fA-F]{6}$'", name="color_valid"),
        CheckConstraint("menu_order >= 0", name="menu_order_nonnegative"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(50))
    description: Mapped[str] = mapped_column(String(240), default="", server_default="")
    color: Mapped[str] = mapped_column(String(7))
    menu_order: Mapped[int] = mapped_column(Integer)
    system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class WorkItem(Base):
    """The durable, intentionally small identity and lifecycle for work."""

    __tablename__ = "work_items"
    __table_args__ = (
        CheckConstraint("length(btrim(title)) > 0", name="title_nonblank"),
        CheckConstraint("length(btrim(summary)) > 0", name="summary_nonblank"),
        CheckConstraint(
            "status IN ('pending', 'deferred', 'done', 'wont-do', 'promoted')",
            name="status_valid",
        ),
        CheckConstraint("priority BETWEEN 0 AND 100", name="priority_range"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("(remediation_depth = 0 AND remediation_id IS NULL) OR "
                        "(remediation_depth IN (1,2) AND remediation_id IS NOT NULL)",
                        name="remediation_provenance"),
        ForeignKeyConstraint(
            ["project_id", "id", "remediation_id", "remediation_depth"],
            ["code_review_remediations.project_id",
             "code_review_remediations.remediation_work_item_id",
             "code_review_remediations.id", "code_review_remediations.depth"],
            name="fk_work_items_remediation", ondelete="RESTRICT", deferrable=True,
            initially="DEFERRED", use_alter=True,
        ),
        ForeignKeyConstraint(
            ["id", "completion_review_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_items_review_checkpoint", ondelete="RESTRICT", deferrable=True,
            initially="DEFERRED", use_alter=True,
        ),
        CheckConstraint("mnemonic_external_references_is_valid(external_references)",
                        name="external_references_valid"),
        Index("ix_work_items_external_references", "external_references",
              postgresql_using="gin", postgresql_ops={"external_references": "jsonb_path_ops"},
              postgresql_where=text("deleted_at IS NULL")),
        CheckConstraint(
            "completion_generation >= -9223372036854775806",
            name="completion_generation_range",
        ),
        UniqueConstraint("project_id", "id", name="uq_work_items_project_id_id"),
        ForeignKeyConstraint(
            ["id", "initial_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_items_initial_checkpoint",
            use_alter=True,
            deferrable=True,
            initially="DEFERRED",
        ),
        Index(
            "ix_work_items_project_status_updated",
            "project_id",
            "status",
            text("updated_at DESC"),
            text("id DESC"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_work_items_ready_order",
            "project_id",
            text("priority DESC"),
            text("created_at ASC"),
            text("id ASC"),
            postgresql_where=text("deleted_at IS NULL AND status = 'pending'"),
        ),
        Index(
            "ix_work_items_duplicate_title_key_v1",
            "project_id",
            text("mnemonic_duplicate_title_key_v1(title)"),
            "id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_work_items_search_vector", "search_vector", postgresql_using="gin"),
        Index("ix_work_items_tags", "tags", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(String(50)))
    title: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(Text)
    external_references: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"),
    )
    status: Mapped[WorkStatus] = mapped_column(
        String(20), default="pending", server_default="pending"
    )
    priority: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    initial_checkpoint_id: Mapped[UUID] = mapped_column()
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    last_reportable_closeout_version: Mapped[int | None] = mapped_column(Integer)
    completion_generation: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    remediation_depth: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    remediation_id: Mapped[UUID | None] = mapped_column()
    decision_review_revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("decision_revisions.id", ondelete="RESTRICT"), unique=True,
    )
    decision_change_inheritance_exclusion: Mapped[dict[str, Any] | None] = column_property(
        select(func.jsonb_build_object(
            "origin_work_item_id", WORK_INHERITANCE_TABLE.c.origin_work_item_id,
            "origin_context_checkpoint_id", WORK_INHERITANCE_TABLE.c.origin_context_checkpoint_id,
            "reason", WORK_INHERITANCE_TABLE.c.reason,
            "created_at", WORK_INHERITANCE_TABLE.c.created_at,
        )).where(WORK_INHERITANCE_TABLE.c.work_item_id == id)
        .correlate_except(WORK_INHERITANCE_TABLE).scalar_subquery()
    )
    decision_review_change_id: Mapped[UUID | None] = column_property(
        select(DECISION_CHANGE_TABLE.c.id)
        .where(DECISION_CHANGE_TABLE.c.review_work_item_id == id)
        .correlate_except(DECISION_CHANGE_TABLE).scalar_subquery()
    )
    decision_review_project_id: Mapped[UUID | None] = column_property(
        select(DECISION_CHANGE_TABLE.c.project_id)
        .where(DECISION_CHANGE_TABLE.c.review_work_item_id == id)
        .correlate_except(DECISION_CHANGE_TABLE).scalar_subquery()
    )
    decision_change_ids: Mapped[list[UUID]] = column_property(
        select(func.coalesce(
            func.array_agg(aggregate_order_by(
                DECISION_CHANGE_WORK_TABLE.c.change_id, DECISION_CHANGE_WORK_TABLE.c.change_id,
            )),
            literal([], type_=ARRAY(DECISION_CHANGE_WORK_TABLE.c.change_id.type)),
        )).where(DECISION_CHANGE_WORK_TABLE.c.work_item_id == id)
        .correlate_except(DECISION_CHANGE_WORK_TABLE).scalar_subquery()
    )
    decision_change_projects: Mapped[dict[str, str]] = column_property(
        select(func.coalesce(
            func.jsonb_object_agg(
                DECISION_CHANGE_WORK_TABLE.c.change_id, DECISION_CHANGE_TABLE.c.project_id,
            ), literal({}, type_=JSONB),
        )).select_from(DECISION_CHANGE_WORK_TABLE.join(
            DECISION_CHANGE_TABLE,
            DECISION_CHANGE_TABLE.c.id == DECISION_CHANGE_WORK_TABLE.c.change_id,
        )).where(DECISION_CHANGE_WORK_TABLE.c.work_item_id == id)
        .correlate_except(DECISION_CHANGE_WORK_TABLE, DECISION_CHANGE_TABLE).scalar_subquery()
    )
    completion_review_checkpoint_id: Mapped[UUID | None] = mapped_column()
    completion_review_policy_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    manual_review_request: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || "
            "setweight(to_tsvector('english'::regconfig, coalesce(summary, '')), 'B')",
            persisted=True,
        ),
    )

    @property
    def system_tags(self) -> list[str]:
        values = []
        if self.remediation_depth:
            values.append("remediation")
        if (self.decision_review_revision_id is not None
                or self.decision_review_change_id is not None):
            values.append("dir")
        return values


class WorkItemMove(Base):
    """One immutable identity-preserving relocation between projects."""

    __tablename__ = "work_item_moves"
    __table_args__ = (
        CheckConstraint("source_project_id <> target_project_id", name="projects_distinct"),
        CheckConstraint(
            "source_work_version >= 1 AND resulting_work_version = source_work_version + 1",
            name="versions_valid",
        ),
        CheckConstraint(
            "preserved_status IN ('pending', 'deferred', 'done', 'wont-do', 'promoted')",
            name="status_valid",
        ),
        CheckConstraint(
            "(actor_kind = 'client' AND actor_client IS NOT NULL "
            "AND mnemonic_has_non_whitespace(actor_client) "
            "AND actor_session_id IS NOT NULL "
            "AND mnemonic_has_non_whitespace(actor_session_id) "
            "AND (actor_model IS NULL OR mnemonic_has_non_whitespace(actor_model))) OR "
            "(actor_kind = 'unattributed' AND actor_client IS NULL "
            "AND actor_session_id IS NULL AND actor_model IS NULL)",
            name="actor_valid",
        ),
        UniqueConstraint(
            "work_item_id",
            "resulting_work_version",
            name="uq_work_item_moves_work_version",
        ),
        ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name="fk_work_item_moves_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_project_id"],
            ["projects.id"],
            name="fk_work_item_moves_source_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["target_project_id"],
            ["projects.id"],
            name="fk_work_item_moves_target_project",
            ondelete="RESTRICT",
        ),
        Index("ix_work_item_moves_work_created", "work_item_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    work_item_id: Mapped[UUID] = mapped_column()
    source_project_id: Mapped[UUID] = mapped_column()
    target_project_id: Mapped[UUID] = mapped_column()
    source_work_version: Mapped[int] = mapped_column(Integer)
    resulting_work_version: Mapped[int] = mapped_column(Integer)
    preserved_status: Mapped[WorkStatus] = mapped_column(String(20))
    actor_kind: Mapped[str] = mapped_column(String(20))
    actor_client: Mapped[str | None] = mapped_column(String(80))
    actor_session_id: Mapped[str | None] = mapped_column(String(200))
    actor_model: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class Checkpoint(Base):
    """Immutable, session-attributed context appended to durable work."""

    __tablename__ = "checkpoints"
    __table_args__ = (
        CheckConstraint("kind IN ('context', 'progress', 'completion')", name="kind_valid"),
        CheckConstraint("length(btrim(prompt)) BETWEEN 1 AND 100000", name="prompt_length"),
        CheckConstraint("length(prompt) <= 100000", name="prompt_max_length"),
        CheckConstraint("length(btrim(source_client)) > 0", name="source_client_nonblank"),
        CheckConstraint("length(btrim(source_session_id)) > 0", name="session_id_nonblank"),
        CheckConstraint("cardinality(tags) <= 20", name="tags_count"),
        CheckConstraint("jsonb_typeof(source_metadata) = 'object'", name="metadata_object"),
        CheckConstraint(
            "verified_against IS NULL OR verified_against ~ '^[0-9a-f]{7,64}$'",
            name="commit_format",
        ),
        CheckConstraint(
            "mnemonic_affected_paths_valid_v1(affected_paths)",
            name="affected_paths_valid_v1",
        ),
        CheckConstraint(
            "pg_catalog.cardinality(affected_paths) "
            "OPERATOR(pg_catalog.=) 0 OR verified_against IS NOT NULL",
            name="affected_paths_require_commit",
        ),
        CheckConstraint(
            "(migration_origin IS NULL AND legacy_record_id IS NULL) OR "
            "(migration_origin IN ('legacy-handoff-snapshot', 'legacy-comment') "
            "AND legacy_record_id IS NOT NULL)",
            name="migration_fields_valid",
        ),
        CheckConstraint(
            "(kind = 'completion' AND completion_generation IS NOT NULL) OR "
            "(kind <> 'completion' AND completion_generation IS NULL)",
            name="completion_generation_kind",
        ),
        UniqueConstraint("work_item_id", "id", name="uq_checkpoints_work_item_id_id"),
        UniqueConstraint(
            "migration_origin", "legacy_record_id", name="uq_checkpoints_migration_origin_legacy"
        ),
        Index("ix_checkpoints_work_item_created", "work_item_id", "created_at", "id"),
        Index("ix_checkpoints_search_vector", "search_vector", postgresql_using="gin"),
        Index("ix_checkpoints_tags", "tags", postgresql_using="gin"),
        Index(
            "ix_checkpoints_normalized_tags_gin",
            text("mnemonic_normalized_tags(tags)"),
            postgresql_using="gin",
        ),
        Index(
            "uq_checkpoints_completion_generation",
            "work_item_id",
            "completion_generation",
            unique=True,
            postgresql_where=text("kind = 'completion'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    work_item_id: Mapped[UUID] = mapped_column(ForeignKey("work_items.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(String(20), default="context", server_default="context")
    prompt: Mapped[str] = mapped_column(Text)
    source_client: Mapped[str] = mapped_column(String(80))
    source_session_id: Mapped[str] = mapped_column(String(200))
    source_model: Mapped[str | None] = mapped_column(String(120))
    source_session_url: Mapped[str | None] = mapped_column(String(2000))
    repository_branch: Mapped[str | None] = mapped_column(String(200))
    verified_against: Mapped[str | None] = mapped_column(String(64))
    affected_paths: Mapped[list[str]] = mapped_column(
        ARRAY(String(512)), default=list, server_default=text("'{}'::varchar[]")
    )
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)), default=list, server_default=text("'{}'::varchar[]")
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    migration_origin: Mapped[str | None] = mapped_column(String(40))
    legacy_record_id: Mapped[UUID | None] = mapped_column()
    completion_generation: Mapped[int | None] = mapped_column(BigInteger)
    requires_code_review_policy: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english'::regconfig, coalesce(prompt, '')), 'C')",
            persisted=True,
        ),
    )


class VerificationResult(Base):
    """One immutable caller-reported observation in a completion episode."""

    __tablename__ = "verification_results"
    __table_args__ = (
        CheckConstraint(
            "verification_type::text = ANY "
            "(ARRAY['command'::text, 'observation'::text])",
            name="verification_type_valid",
        ),
        CheckConstraint(
            "outcome::text = ANY "
            "(ARRAY['passed'::text, 'failed'::text, 'inconclusive'::text, "
            "'skipped'::text])",
            name="outcome_valid",
        ),
        CheckConstraint(
            "(verification_type = 'command' AND outcome = 'passed' "
            "AND command IS NOT NULL AND exit_code = 0) OR "
            "(verification_type = 'command' AND outcome = 'failed' "
            "AND command IS NOT NULL AND exit_code IS NOT NULL AND exit_code <> 0) OR "
            "(verification_type = 'command' AND outcome = 'inconclusive' "
            "AND command IS NOT NULL AND exit_code IS NULL) OR "
            "(verification_type = 'observation' AND command IS NULL AND exit_code IS NULL)",
            name="result_matrix_valid",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(name) AND length(name) <= 200 "
            "AND octet_length(name) <= 800",
            name="name_valid",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(summary) AND length(summary) <= 4000 "
            "AND octet_length(summary) <= 16000",
            name="summary_valid",
        ),
        CheckConstraint(
            "command IS NULL OR (mnemonic_has_non_whitespace(command) "
            "AND length(command) <= 4096 AND octet_length(command) <= 16384)",
            name="command_valid",
        ),
        CheckConstraint(
            "observed_at_commit IS NULL OR observed_at_commit ~ '^[0-9a-f]{7,64}$'",
            name="observed_at_commit_valid",
        ),
        CheckConstraint(
            "observed_at IS NULL OR (isfinite(observed_at) AND observed_at >= "
            "TIMESTAMPTZ '0001-01-01 00:00:00+00' AND observed_at < "
            "TIMESTAMPTZ '10000-01-01 00:00:00+00')",
            name="observed_at_range",
        ),
        CheckConstraint("position BETWEEN 0 AND 19", name="position_range"),
        ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name="fk_verification_results_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "completion_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_verification_results_completion_checkpoint",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "work_item_id",
            "completion_checkpoint_id",
            "position",
            name="uq_verification_results_episode_position",
        ),
        UniqueConstraint("work_item_id", "id", name="uq_verification_results_work_item_id_id"),
        Index(
            "ix_verification_results_completion_checkpoint_id_id",
            "completion_checkpoint_id",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[UUID] = mapped_column()
    work_item_id: Mapped[UUID] = mapped_column()
    completion_checkpoint_id: Mapped[UUID] = mapped_column()
    position: Mapped[int] = mapped_column(SmallInteger)
    verification_type: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    outcome: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(Text)
    command: Mapped[str | None] = mapped_column(Text)
    exit_code: Mapped[int | None] = mapped_column(Integer)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_at_commit: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ArtifactReference(Base):
    """One immutable caller-reported locator in a completion episode."""

    __tablename__ = "artifact_references"
    __table_args__ = (
        CheckConstraint(
            "artifact_type::text = ANY "
            "(ARRAY['commit'::text, 'pull_request'::text, 'branch'::text, "
            "'test_run'::text, 'repository_path'::text, 'external_issue'::text, "
            "'build_artifact'::text])",
            name="artifact_type_valid",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(label) AND length(label) <= 200 "
            "AND octet_length(label) <= 800",
            name="label_valid",
        ),
        CheckConstraint(
            "mnemonic_completion_artifact_reference_v1_is_valid(artifact_type, reference)",
            name="reference_valid",
        ),
        CheckConstraint("position BETWEEN 0 AND 19", name="position_range"),
        ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name="fk_artifact_references_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "completion_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_artifact_references_completion_checkpoint",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "work_item_id",
            "completion_checkpoint_id",
            "position",
            name="uq_artifact_references_episode_position",
        ),
        UniqueConstraint("work_item_id", "id", name="uq_artifact_references_work_item_id_id"),
        UniqueConstraint(
            "work_item_id",
            "completion_checkpoint_id",
            "artifact_type",
            "reference",
            name="uq_artifact_references_episode_reference",
        ),
        Index(
            "ix_artifact_references_completion_checkpoint_id_id",
            "completion_checkpoint_id",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[UUID] = mapped_column()
    work_item_id: Mapped[UUID] = mapped_column()
    completion_checkpoint_id: Mapped[UUID] = mapped_column()
    position: Mapped[int] = mapped_column(SmallInteger)
    artifact_type: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(200))
    reference: Mapped[str] = mapped_column(Text(collation="C"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WorkItemEmbedding(Base):
    """Disposable local-model output; work/checkpoint rows remain canonical."""

    __tablename__ = "work_item_embeddings"
    __table_args__ = (
        CheckConstraint("cardinality(vector) > 0", name="vector_nonempty"),
        CheckConstraint("purpose IN ('work_search', 'duplicate_suggestions')",
                        name="purpose_valid"),
    )

    work_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), primary_key=True
    )
    purpose: Mapped[str] = mapped_column(String(30), primary_key=True, default="work_search",
                                       server_default="work_search")
    model: Mapped[str] = mapped_column(String(300))
    digest: Mapped[str] = mapped_column(String(64))
    vector: Mapped[list[float]] = mapped_column(ARRAY(REAL))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WorkLease(Base):
    """A retained active-or-expired capability lease for one work item."""

    __tablename__ = "work_leases"
    __table_args__ = (
        CheckConstraint("(purpose = 'implementation' AND code_review_id IS NULL AND mode IS NULL) "
                        "OR (purpose = 'code_review' AND code_review_id IS NOT NULL "
                        "AND mode IS NOT NULL AND mode IN ('cold','warm'))", name="purpose_valid"),
        ForeignKeyConstraint(
            ["work_item_id", "code_review_id"], ["code_reviews.work_item_id", "code_reviews.id"],
            name="fk_work_leases_review", ondelete="RESTRICT", deferrable=True,
            initially="DEFERRED", use_alter=True,
        ),
        CheckConstraint("length(btrim(holder_client)) > 0", name="holder_client_nonblank"),
        CheckConstraint("length(btrim(holder_session_id)) > 0", name="holder_session_id_nonblank"),
        CheckConstraint("length(btrim(claim_request_id)) > 0", name="claim_request_id_nonblank"),
        CheckConstraint("claim_lease_minutes > 0", name="claim_lease_minutes_positive"),
        CheckConstraint("length(btrim(lease_token)) > 0", name="lease_token_nonblank"),
        CheckConstraint(
            "acquired_at <= renewed_at AND renewed_at < expires_at",
            name="timestamp_order",
        ),
        UniqueConstraint("lease_generation_id", name="uq_work_leases_lease_generation_id"),
        Index(
            "uq_work_leases_pending_release_id",
            "pending_release_id",
            unique=True,
            postgresql_where=text("pending_release_id IS NOT NULL"),
        ),
        Index("ix_work_leases_expires_at", "expires_at"),
    )

    work_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="RESTRICT"), primary_key=True
    )
    holder_client: Mapped[str] = mapped_column(String(80))
    holder_session_id: Mapped[str] = mapped_column(String(200))
    claim_request_id: Mapped[str] = mapped_column(String(200))
    claim_lease_minutes: Mapped[int | None] = mapped_column(Integer)
    lease_token: Mapped[str] = mapped_column(String(200))
    lease_generation_id: Mapped[UUID] = mapped_column(
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    pending_release_id: Mapped[UUID | None] = mapped_column()
    purpose: Mapped[str] = mapped_column(String(20), default="implementation",
                                       server_default="implementation")
    code_review_id: Mapped[UUID | None] = mapped_column()
    mode: Mapped[str | None] = mapped_column(String(8))
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    renewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    def __repr__(self) -> str:
        return (
            "WorkLease("
            f"work_item_id={self.work_item_id!r}, "
            f"holder_client={self.holder_client!r}, "
            f"holder_session_id={self.holder_session_id!r}, "
            f"claim_request_id={self.claim_request_id!r}, "
            f"expires_at={self.expires_at!r})"
        )


class WorkForceClaim(Base):
    """Retain force-claim identities so delayed retries cannot evict a later holder."""

    __tablename__ = "work_force_claims"

    work_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="RESTRICT"), primary_key=True,
    )
    claim_request_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    lease_generation_id: Mapped[UUID] = mapped_column()


class WorkRelationship(Base):
    """An immutable structural fact between two globally identified work items."""

    __tablename__ = "work_relationships"
    __table_args__ = (
        CheckConstraint(
            "NOT requires_child_closeout OR relationship_type = 'parent-child'",
            name="child_closeout_type",
        ),
        CheckConstraint(
            "relationship_type IN "
            "('blocks', 'parent-child', 'discovered-from', 'duplicate-of', 'related')",
            name="type_valid",
        ),
        CheckConstraint("source_work_item_id <> target_work_item_id", name="endpoints_differ"),
        CheckConstraint(
            "(context_checkpoint_work_item_id IS NULL AND context_checkpoint_id IS NULL) OR "
            "(context_checkpoint_work_item_id IS NOT NULL AND context_checkpoint_id IS NOT NULL)",
            name="context_pair",
        ),
        CheckConstraint(
            "context_checkpoint_work_item_id IS NULL OR "
            "context_checkpoint_work_item_id IN (source_work_item_id, target_work_item_id)",
            name="context_endpoint",
        ),
        CheckConstraint(
            "relationship_type <> 'discovered-from' OR "
            "(context_checkpoint_id IS NOT NULL AND "
            "context_checkpoint_work_item_id = target_work_item_id)",
            name="discovery_context",
        ),
        CheckConstraint(
            "relationship_type <> 'related' OR source_work_item_id < target_work_item_id",
            name="related_normalized",
        ),
        CheckConstraint("length(btrim(created_by_client)) > 0", name="created_by_client_nonblank"),
        CheckConstraint(
            "length(btrim(created_by_session_id)) > 0",
            name="created_by_session_id_nonblank",
        ),
        ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_work_relationships_project",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_work_item_id"],
            ["work_items.id"],
            name="fk_work_relationships_source_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["target_work_item_id"],
            ["work_items.id"],
            name="fk_work_relationships_target_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["context_checkpoint_work_item_id", "context_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_relationships_context_checkpoint",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "relationship_type",
            "source_work_item_id",
            "target_work_item_id",
            name="uq_work_relationships_identity",
        ),
        UniqueConstraint(
            "project_id",
            "id",
            "relationship_type",
            "source_work_item_id",
            "target_work_item_id",
            name="uq_work_relationships_merge_identity",
        ),
        UniqueConstraint(
            "project_id",
            "created_for_duplicate_merge_id",
            name="uq_work_relationships_merge_witness",
        ),
        ForeignKeyConstraint(
            ["project_id", "created_for_duplicate_merge_id"],
            ["work_duplicate_merges.project_id", "work_duplicate_merges.id"],
            name="fk_work_relationships_duplicate_merge",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
        ),
        Index(
            "uq_work_relationships_one_parent",
            "target_work_item_id",
            unique=True,
            postgresql_where=text("relationship_type = 'parent-child'"),
        ),
        Index(
            "ix_work_relationships_source",
            "source_work_item_id",
            "relationship_type",
            "project_id",
        ),
        Index(
            "ix_work_relationships_target",
            "target_work_item_id",
            "relationship_type",
            "project_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column()
    relationship_type: Mapped[str] = mapped_column(String(32))
    requires_child_closeout: Mapped[bool] = mapped_column(
        default=False, server_default=text("false"),
    )
    source_work_item_id: Mapped[UUID] = mapped_column()
    target_work_item_id: Mapped[UUID] = mapped_column()
    context_checkpoint_work_item_id: Mapped[UUID | None] = mapped_column()
    context_checkpoint_id: Mapped[UUID | None] = mapped_column()
    created_by_client: Mapped[str] = mapped_column(String(80))
    created_by_session_id: Mapped[str] = mapped_column(String(200))
    created_by_model: Mapped[str | None] = mapped_column(String(120))
    created_for_duplicate_merge_id: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class WorkDuplicateMerge(Base):
    """An immutable selection of one duplicate alias and its direct destination."""

    __tablename__ = "work_duplicate_merges"
    __table_args__ = (
        CheckConstraint(
            "duplicate_relationship_type = 'duplicate-of'",
            name="relationship_type_valid",
        ),
        CheckConstraint(
            "source_work_item_id <> destination_work_item_id",
            name="endpoints_differ",
        ),
        CheckConstraint(
            "reviewed_source_work_version > 0 "
            "AND reviewed_destination_work_version > 0 "
            "AND reviewed_source_work_event_count > 0 "
            "AND reviewed_destination_work_event_count > 0",
            name="review_revision_positive",
        ),
        CheckConstraint(
            "resulting_source_work_version = reviewed_source_work_version + 1 "
            "AND resulting_destination_work_version = "
            "reviewed_destination_work_version + 1",
            name="result_versions_valid",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(rationale)",
            name="rationale_nonblank",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(merged_by_client)",
            name="merged_by_client_nonblank",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(merged_by_session_id)",
            name="merged_by_session_id_nonblank",
        ),
        CheckConstraint(
            "merged_by_model IS NULL OR mnemonic_has_non_whitespace(merged_by_model)",
            name="merged_by_model_nonblank",
        ),
        ForeignKeyConstraint(
            ["project_id", "source_work_item_id"],
            ["work_items.project_id", "work_items.id"],
            name="fk_work_duplicate_merges_source_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["project_id", "destination_work_item_id"],
            ["work_items.project_id", "work_items.id"],
            name="fk_work_duplicate_merges_destination_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_work_item_id", "reviewed_source_context_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_duplicate_merges_source_context_checkpoint",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["destination_work_item_id", "reviewed_destination_context_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_duplicate_merges_destination_context_checkpoint",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            [
                "project_id",
                "duplicate_relationship_id",
                "duplicate_relationship_type",
                "source_work_item_id",
                "destination_work_item_id",
            ],
            [
                "work_relationships.project_id",
                "work_relationships.id",
                "work_relationships.relationship_type",
                "work_relationships.source_work_item_id",
                "work_relationships.target_work_item_id",
            ],
            name="fk_work_duplicate_merges_relationship",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        UniqueConstraint("merge_sequence", name="uq_work_duplicate_merges_merge_sequence"),
        UniqueConstraint(
            "project_id",
            "source_work_item_id",
            name="uq_work_duplicate_merges_source",
        ),
        UniqueConstraint(
            "duplicate_relationship_id",
            name="uq_work_duplicate_merges_relationship",
        ),
        UniqueConstraint(
            "project_id",
            "id",
            name="uq_work_duplicate_merges_project_id_id",
        ),
        Index(
            "ix_work_duplicate_merges_destination",
            "project_id",
            "destination_work_item_id",
            "merge_sequence",
            "id",
        ),
        Index(
            "ix_work_duplicate_merges_audit",
            "project_id",
            "merge_sequence",
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    merge_sequence: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    source_work_item_id: Mapped[UUID] = mapped_column()
    destination_work_item_id: Mapped[UUID] = mapped_column()
    duplicate_relationship_id: Mapped[UUID] = mapped_column()
    duplicate_relationship_type: Mapped[str] = mapped_column(String(32))
    reviewed_source_work_version: Mapped[int] = mapped_column(Integer)
    reviewed_source_context_checkpoint_id: Mapped[UUID] = mapped_column()
    reviewed_source_work_event_count: Mapped[int] = mapped_column(BigInteger)
    reviewed_destination_work_version: Mapped[int] = mapped_column(Integer)
    reviewed_destination_context_checkpoint_id: Mapped[UUID] = mapped_column()
    reviewed_destination_work_event_count: Mapped[int] = mapped_column(BigInteger)
    resulting_source_work_version: Mapped[int] = mapped_column(Integer)
    resulting_destination_work_version: Mapped[int] = mapped_column(Integer)
    rationale: Mapped[str] = mapped_column(String(4000))
    merged_by_client: Mapped[str] = mapped_column(String(80))
    merged_by_session_id: Mapped[str] = mapped_column(String(200))
    merged_by_model: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WorkGate(Base):
    """A versioned human question with one optional immutable resolution."""

    __tablename__ = "work_gates"
    __table_args__ = (
        CheckConstraint("attention_sequence > 0", name="attention_sequence_positive"),
        CheckConstraint("jsonb_typeof(question_revisions) = 'array'",
                        name="question_revisions_array"),
        CheckConstraint("gate_type = 'human'", name="gate_type_valid"),
        CheckConstraint(
            "mnemonic_has_non_whitespace(question) AND length(question) <= 4000",
            name="question_valid",
        ),
        CheckConstraint(
            "mnemonic_has_non_whitespace(requested_by_client) "
            "AND mnemonic_has_non_whitespace(requested_by_session_id) "
            "AND (requested_by_model IS NULL "
            "OR mnemonic_has_non_whitespace(requested_by_model))",
            name="requester_valid",
        ),
        CheckConstraint(
            "requested_work_version > 0 AND requested_relationship_event_count >= 0",
            name="requested_revision_valid",
        ),
        CheckConstraint(
            "(resolved_at IS NULL AND resolution IS NULL "
            "AND resolved_by_client IS NULL AND resolved_by_session_id IS NULL "
            "AND resolved_by_model IS NULL AND resolved_work_version IS NULL "
            "AND resolved_context_checkpoint_id IS NULL "
            "AND resolved_relationship_event_count IS NULL) OR "
            "(resolved_at IS NOT NULL AND resolution IS NOT NULL "
            "AND resolved_by_client IS NOT NULL "
            "AND resolved_by_session_id IS NOT NULL "
            "AND resolved_work_version IS NOT NULL "
            "AND resolved_context_checkpoint_id IS NOT NULL "
            "AND resolved_relationship_event_count IS NOT NULL)",
            name="resolution_state_valid",
        ),
        CheckConstraint(
            "resolution IS NULL OR "
            "(mnemonic_has_non_whitespace(resolution) AND length(resolution) <= 4000)",
            name="resolution_valid",
        ),
        CheckConstraint(
            "resolved_by_client IS NULL OR mnemonic_has_non_whitespace(resolved_by_client)",
            name="resolver_client_valid",
        ),
        CheckConstraint(
            "resolved_by_session_id IS NULL OR mnemonic_has_non_whitespace(resolved_by_session_id)",
            name="resolver_session_valid",
        ),
        CheckConstraint(
            "resolved_by_model IS NULL OR mnemonic_has_non_whitespace(resolved_by_model)",
            name="resolver_model_valid",
        ),
        CheckConstraint(
            "resolved_work_version IS NULL OR resolved_work_version > 0",
            name="resolved_work_version_positive",
        ),
        CheckConstraint(
            "resolved_relationship_event_count IS NULL OR resolved_relationship_event_count >= 0",
            name="resolved_relationship_event_count_nonnegative",
        ),
        CheckConstraint(
            "resolved_at IS NULL OR resolved_at >= created_at",
            name="timestamp_order",
        ),
        ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name="fk_work_gates_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "requested_context_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_gates_requested_context_checkpoint",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "resolved_context_checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_gates_resolved_context_checkpoint",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("attention_sequence", name="uq_work_gates_attention_sequence"),
        UniqueConstraint(
            "work_item_id",
            "id",
            name="uq_work_gates_work_item_id_id",
        ),
        Index(
            "ix_work_gates_project_unresolved",
            "project_id",
            "attention_sequence",
            postgresql_where=text("resolved_at IS NULL"),
        ),
        Index(
            "ix_work_gates_work_unresolved",
            "work_item_id",
            "attention_sequence",
            postgresql_where=text("resolved_at IS NULL"),
        ),
        Index(
            "ix_work_gates_work_timeline",
            "work_item_id",
            text("attention_sequence DESC"),
        ),
        Index(
            "ix_work_gates_work_resolved_recent",
            "work_item_id",
            text("resolved_at DESC"),
            text("id DESC"),
            postgresql_where=text("resolved_at IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    attention_sequence: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    project_id: Mapped[UUID] = mapped_column()
    work_item_id: Mapped[UUID] = mapped_column()
    gate_type: Mapped[str] = mapped_column(
        String(16),
        default="human",
        server_default="human",
    )
    question: Mapped[str] = mapped_column(Text)
    question_revisions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    requested_by_client: Mapped[str] = mapped_column(String(80))
    requested_by_session_id: Mapped[str] = mapped_column(String(200))
    requested_by_model: Mapped[str | None] = mapped_column(String(120))
    requested_work_version: Mapped[int] = mapped_column(Integer)
    requested_context_checkpoint_id: Mapped[UUID] = mapped_column()
    requested_relationship_event_count: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.clock_timestamp(),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_by_client: Mapped[str | None] = mapped_column(String(80))
    resolved_by_session_id: Mapped[str | None] = mapped_column(String(200))
    resolved_by_model: Mapped[str | None] = mapped_column(String(120))
    resolved_work_version: Mapped[int | None] = mapped_column(Integer)
    resolved_context_checkpoint_id: Mapped[UUID | None] = mapped_column()
    resolved_relationship_event_count: Mapped[int | None] = mapped_column(BigInteger)


class WorkEvent(Base):
    """An immutable, actor-attributed fact in one work item's history."""

    __tablename__ = "work_events"
    __table_args__ = (
        *reviews.event_extension_elements(),
        UniqueConstraint("project_id", "work_item_id", "id", name="uq_work_events_project_work_id"),
        UniqueConstraint("project_id", "work_item_id", "id", "job_completion_report_id",
                         name="uq_work_events_report_owner"),
        ForeignKeyConstraint(
            ["project_id", "work_item_id", "job_completion_report_id", "id"],
            ["job_completion_reports.project_id", "job_completion_reports.work_item_id",
             "job_completion_reports.id", "job_completion_reports.closeout_event_id"],
            name="fk_work_events_job_report", ondelete="RESTRICT", deferrable=True,
            initially="DEFERRED", use_alter=True,
        ),
        CheckConstraint(
            "event_type IN ('work_created', 'work_updated', 'work_status_changed', "
            "'work_reopened', 'work_claimed', 'work_released', 'checkpoint_added', "
            "'progress', 'dependency_added', 'dependency_removed', "
            "'relationship_added', 'relationship_removed', 'work_completed', "
            "'work_deleted', 'work_merged', 'work_moved', 'human_attention_requested', "
            "'human_attention_resolved', 'work_follow_up_requested', 'work_follow_up_answered', "
            "'work_follow_up_superseded', 'code_review_requested', 'code_review_completed', "
            "'code_review_superseded')",
            name="event_type_valid",
        ),
        CheckConstraint(
            "actor_kind IN ('client', 'unattributed')",
            name="actor_kind_valid",
        ),
        CheckConstraint(
            "(actor_kind = 'client' AND actor_client IS NOT NULL "
            "AND mnemonic_has_non_whitespace(actor_client) "
            "AND actor_session_id IS NOT NULL "
            "AND mnemonic_has_non_whitespace(actor_session_id) "
            "AND (actor_model IS NULL OR mnemonic_has_non_whitespace(actor_model))) OR "
            "(actor_kind = 'unattributed' AND actor_client IS NULL "
            "AND actor_session_id IS NULL AND actor_model IS NULL)",
            name="actor_fields_valid",
        ),
        CheckConstraint(
            "(origin = 'live' AND ("
            "event_type NOT IN ('work_created', 'checkpoint_added', 'work_completed', "
            "'work_claimed', 'dependency_added', 'relationship_added', 'progress', "
            "'work_merged', 'human_attention_requested', 'human_attention_resolved') "
            "OR actor_kind = 'client')) OR "
            "(origin = 'backfill' AND (event_type <> 'work_deleted' "
            "OR actor_kind = 'unattributed'))",
            name="actor_matrix_valid",
        ),
        CheckConstraint(
            "(event_type IN ('progress', 'work_merged', 'human_attention_requested', "
            "'human_attention_resolved') AND body IS NOT NULL "
            "AND (event_type = 'progress' OR length(body) <= 4000) "
            "AND mnemonic_has_non_whitespace(body)) OR "
            "(event_type NOT IN ('progress', 'work_merged', 'human_attention_requested', "
            "'human_attention_resolved') AND body IS NULL)",
            name="body_valid",
        ),
        CheckConstraint(
            "(event_type IN ('work_created', 'checkpoint_added', 'work_completed') "
            "AND checkpoint_id IS NOT NULL) OR "
            "(event_type NOT IN ('work_created', 'checkpoint_added', 'work_completed') "
            "AND checkpoint_id IS NULL)",
            name="checkpoint_reference_valid",
        ),
        CheckConstraint(
            "(event_type IN ('work_claimed', 'work_released') "
            "AND lease_generation_id IS NOT NULL) OR "
            "(event_type NOT IN ('work_claimed', 'work_released') "
            "AND lease_generation_id IS NULL)",
            name="lease_generation_reference_valid",
        ),
        CheckConstraint(
            "(event_type = 'work_released' AND lease_release_id IS NOT NULL) OR "
            "(event_type <> 'work_released' AND lease_release_id IS NULL)",
            name="lease_release_reference_valid",
        ),
        CheckConstraint(
            "(event_type IN ('dependency_added', 'dependency_removed', "
            "'relationship_added', 'relationship_removed') "
            "AND relationship_id IS NOT NULL "
            "AND relationship_source_work_item_id IS NOT NULL "
            "AND relationship_target_work_item_id IS NOT NULL "
            "AND ((relationship_context_checkpoint_work_item_id IS NULL "
            "AND relationship_context_checkpoint_id IS NULL) OR "
            "(relationship_context_checkpoint_work_item_id IS NOT NULL "
            "AND relationship_context_checkpoint_id IS NOT NULL)) "
            "AND (relationship_context_checkpoint_work_item_id IS NULL OR "
            "relationship_context_checkpoint_work_item_id IN "
            "(relationship_source_work_item_id, relationship_target_work_item_id)) "
            "AND work_item_id IN "
            "(relationship_source_work_item_id, relationship_target_work_item_id)) OR "
            "(event_type NOT IN ('dependency_added', 'dependency_removed', "
            "'relationship_added', 'relationship_removed') "
            "AND relationship_id IS NULL "
            "AND relationship_source_work_item_id IS NULL "
            "AND relationship_target_work_item_id IS NULL "
            "AND relationship_context_checkpoint_work_item_id IS NULL "
            "AND relationship_context_checkpoint_id IS NULL)",
            name="relationship_references_valid",
        ),
        CheckConstraint(
            "(event_type IN ('human_attention_requested', 'human_attention_resolved') "
            "AND gate_id IS NOT NULL) OR "
            "(event_type NOT IN ('human_attention_requested', "
            "'human_attention_resolved') AND gate_id IS NULL)",
            name="gate_reference_valid",
        ),
        CheckConstraint(
            "event_type IN ('human_attention_requested', 'human_attention_resolved') "
            "OR NOT (metadata ? 'gate_id' OR metadata ? 'gate_type')",
            name="gate_metadata_reserved",
        ),
        CheckConstraint(
            "(created_for_duplicate_merge_id IS NULL "
            "OR event_type = 'relationship_added') AND "
            "((event_type = 'work_merged' AND work_duplicate_merge_id IS NOT NULL) OR "
            "(event_type <> 'work_merged' AND work_duplicate_merge_id IS NULL))",
            name="duplicate_merge_references_valid",
        ),
        CheckConstraint(
            "(event_type = 'work_moved' AND work_move_id IS NOT NULL) OR "
            "(event_type <> 'work_moved' AND work_move_id IS NULL)",
            name="work_move_reference_valid",
        ),
        CheckConstraint("metadata_version = 1", name="metadata_version_valid"),
        CheckConstraint(
            "jsonb_typeof(metadata) = 'object' AND octet_length(metadata::text) <= "
            "CASE WHEN event_type IN ('work_created', 'work_updated', "
            "'work_status_changed', 'work_reopened') THEN 131072 ELSE 16384 END",
            name="metadata_envelope_valid",
        ),
        CheckConstraint(
            "(event_type IN ('human_attention_requested', 'human_attention_resolved') "
            "AND metadata_version = 1 "
            "AND metadata = jsonb_build_object('gate_id', gate_id::text, "
            "'gate_type', 'human')) OR "
            "(event_type = 'work_merged' AND "
            "mnemonic_work_merged_metadata_v1_is_valid(work_item_id, "
            "work_duplicate_merge_id, metadata_version, metadata)) OR "
            "(event_type = 'work_moved' AND "
            "mnemonic_work_moved_metadata_v1_is_valid(work_item_id, project_id, "
            "work_move_id, metadata_version, metadata)) OR "
            "(event_type NOT IN ('human_attention_requested', 'human_attention_resolved', "
            "'work_merged', 'work_moved') AND mnemonic_work_event_metadata_v3_is_valid("
            "event_type, origin, work_item_id, checkpoint_id, lease_generation_id, "
            "lease_release_id, relationship_id, relationship_source_work_item_id, "
            "relationship_target_work_item_id, "
            "relationship_context_checkpoint_work_item_id, "
            "relationship_context_checkpoint_id, metadata_version, metadata, "
            "code_review_id, work_follow_up_id, work_follow_up_answer_id, code_review_result_id))",
            name="metadata_v1_valid",
        ),
        CheckConstraint(
            "event_type <> 'progress' OR mnemonic_phase6_progress_metadata_is_valid(metadata)",
            name="client_operation_id_reserved",
        ),
        CheckConstraint(
            "origin IN ('live', 'backfill')",
            name="origin_valid",
        ),
        CheckConstraint(
            "origin = 'live' OR event_type IN ('work_created', 'checkpoint_added', "
            "'work_completed', 'work_claimed', 'dependency_added', "
            "'relationship_added', 'work_deleted')",
            name="backfill_event_type_valid",
        ),
        CheckConstraint(
            "(event_type = 'work_reopened' AND reopen_generation IS NOT NULL "
            "AND reopen_generation <> 0) OR "
            "(event_type <> 'work_reopened' AND reopen_generation IS NULL)",
            name="reopen_generation_kind",
        ),
        ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name="fk_work_events_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "checkpoint_id"],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_events_checkpoint",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["relationship_source_work_item_id"],
            ["work_items.id"],
            name="fk_work_events_relationship_source_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["relationship_target_work_item_id"],
            ["work_items.id"],
            name="fk_work_events_relationship_target_work_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            [
                "relationship_context_checkpoint_work_item_id",
                "relationship_context_checkpoint_id",
            ],
            ["checkpoints.work_item_id", "checkpoints.id"],
            name="fk_work_events_relationship_context_checkpoint",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["work_item_id", "gate_id"],
            ["work_gates.work_item_id", "work_gates.id"],
            name="fk_work_events_gate",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["project_id", "created_for_duplicate_merge_id"],
            ["work_duplicate_merges.project_id", "work_duplicate_merges.id"],
            name="fk_work_events_created_for_duplicate_merge",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        ForeignKeyConstraint(
            ["project_id", "work_duplicate_merge_id"],
            ["work_duplicate_merges.project_id", "work_duplicate_merges.id"],
            name="fk_work_events_duplicate_merge",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        ForeignKeyConstraint(
            ["work_move_id"],
            ["work_item_moves.id"],
            name="fk_work_events_work_move",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_work_events_checkpoint_fact",
            "work_item_id",
            "checkpoint_id",
            unique=True,
            postgresql_where=text("checkpoint_id IS NOT NULL"),
        ),
        Index(
            "uq_work_events_work_created",
            "work_item_id",
            unique=True,
            postgresql_where=text("event_type = 'work_created'"),
        ),
        Index(
            "uq_work_events_work_deleted",
            "work_item_id",
            unique=True,
            postgresql_where=text("event_type = 'work_deleted'"),
        ),
        Index(
            "uq_work_events_work_claimed_fact",
            "work_item_id",
            "lease_generation_id",
            unique=True,
            postgresql_where=text("event_type = 'work_claimed'"),
        ),
        Index(
            "uq_work_events_work_released_fact",
            "work_item_id",
            "lease_generation_id",
            unique=True,
            postgresql_where=text("event_type = 'work_released'"),
        ),
        Index(
            "uq_work_events_lease_release_id",
            "lease_release_id",
            unique=True,
            postgresql_where=text("event_type = 'work_released'"),
        ),
        Index(
            "uq_work_events_relationship_added_fact",
            "work_item_id",
            "relationship_id",
            unique=True,
            postgresql_where=text("event_type IN ('dependency_added', 'relationship_added')"),
        ),
        Index(
            "uq_work_events_relationship_removed_fact",
            "work_item_id",
            "relationship_id",
            unique=True,
            postgresql_where=text("event_type IN ('dependency_removed', 'relationship_removed')"),
        ),
        Index(
            "uq_work_events_gate_fact",
            "work_item_id",
            "gate_id",
            "event_type",
            unique=True,
            postgresql_where=text("gate_id IS NOT NULL"),
        ),
        Index(
            "uq_work_events_relationship_merge_witness",
            "project_id",
            "created_for_duplicate_merge_id",
            "work_item_id",
            unique=True,
            postgresql_where=text("created_for_duplicate_merge_id IS NOT NULL"),
        ),
        Index(
            "uq_work_events_merge_endpoint",
            "project_id",
            "work_duplicate_merge_id",
            "work_item_id",
            unique=True,
            postgresql_where=text("work_duplicate_merge_id IS NOT NULL"),
        ),
        Index(
            "uq_work_events_merge_role",
            "project_id",
            "work_duplicate_merge_id",
            text("(metadata ->> 'role')"),
            unique=True,
            postgresql_where=text("work_duplicate_merge_id IS NOT NULL"),
        ),
        Index(
            "uq_work_events_move_project",
            "work_move_id",
            "project_id",
            unique=True,
            postgresql_where=text("work_move_id IS NOT NULL"),
        ),
        Index(
            "ix_work_events_timeline",
            "project_id",
            "work_item_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index(
            "ix_work_events_timeline_type",
            "project_id",
            "work_item_id",
            "event_type",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index(
            "ix_work_events_work_timeline",
            "work_item_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
        Index(
            "uq_work_events_reopen_generation",
            "work_item_id",
            "reopen_generation",
            unique=True,
            postgresql_where=text("event_type = 'work_reopened'"),
        ),
        Index(
            "ix_work_events_completion_evidence_history",
            "project_id",
            "work_item_id",
            text("id DESC"),
            postgresql_where=text("event_type = 'work_completed'"),
        ),
        Index(
            "ix_work_events_live_completion_version_order",
            "work_item_id",
            text("id DESC"),
            postgresql_where=text("event_type = 'work_completed' AND origin = 'live'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    project_id: Mapped[UUID] = mapped_column()
    work_item_id: Mapped[UUID] = mapped_column()
    event_type: Mapped[str] = mapped_column(String(32))
    actor_kind: Mapped[str] = mapped_column(String(20))
    actor_client: Mapped[str | None] = mapped_column(String(80))
    actor_session_id: Mapped[str | None] = mapped_column(String(200))
    actor_model: Mapped[str | None] = mapped_column(String(120))
    body: Mapped[str | None] = mapped_column(Text)
    checkpoint_id: Mapped[UUID | None] = mapped_column()
    lease_generation_id: Mapped[UUID | None] = mapped_column()
    lease_release_id: Mapped[UUID | None] = mapped_column()
    relationship_id: Mapped[UUID | None] = mapped_column()
    relationship_source_work_item_id: Mapped[UUID | None] = mapped_column()
    relationship_target_work_item_id: Mapped[UUID | None] = mapped_column()
    relationship_context_checkpoint_work_item_id: Mapped[UUID | None] = mapped_column()
    relationship_context_checkpoint_id: Mapped[UUID | None] = mapped_column()
    gate_id: Mapped[UUID | None] = mapped_column()
    created_for_duplicate_merge_id: Mapped[UUID | None] = mapped_column()
    work_duplicate_merge_id: Mapped[UUID | None] = mapped_column()
    work_move_id: Mapped[UUID | None] = mapped_column()
    job_completion_report_id: Mapped[UUID | None] = mapped_column()
    code_review_id: Mapped[UUID | None] = mapped_column()
    work_follow_up_id: Mapped[UUID | None] = mapped_column()
    work_follow_up_answer_id: Mapped[UUID | None] = mapped_column()
    code_review_result_id: Mapped[UUID | None] = mapped_column()
    reopen_generation: Mapped[int | None] = mapped_column(BigInteger)
    metadata_version: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    origin: Mapped[str] = mapped_column(String(16), default="live", server_default="live")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class ProjectActivityHead(Base):
    __table__ = Table("project_activity_heads", Base.metadata, *phase12.activity_head_elements())

    project_id: Mapped[UUID]
    stream_id: Mapped[UUID]
    last_sequence: Mapped[int]
    historical_through_sequence: Mapped[int]


class ProjectActivity(Base):
    __table__ = Table(
        "project_activity",
        Base.metadata,
        *phase12.activity_elements(movable_work=True, external=True),
    )

    project_id: Mapped[UUID]
    sequence: Mapped[int]
    kind: Mapped[str]
    external_resource_id: Mapped[UUID | None]
    external_lease_id: Mapped[UUID | None]
    work_event_id: Mapped[int | None]
    work_item_id: Mapped[UUID | None]
    job_completion_report_id: Mapped[UUID | None]
    human_dismissal_id: Mapped[UUID | None]
    follow_up_id: Mapped[UUID | None]
    settings_revision: Mapped[int | None]
    lease_generation_id: Mapped[UUID | None]
    recorded_at: Mapped[datetime]
    origin: Mapped[str]


class JobCompletionReport(Base):
    __table__ = Table(
        "job_completion_reports",
        Base.metadata,
        *phase12.report_elements(movable_work=True, prompt_library=True),
        Column("decision_provenance", JSONB(none_as_null=True)),
    )

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    closeout_event_id: Mapped[int]
    closeout_work_version: Mapped[int]
    closeout_status: Mapped[str]
    completion_checkpoint_id: Mapped[UUID | None]
    work_title_at_closeout: Mapped[str]
    summary: Mapped[str]
    fyi_items: Mapped[list[str]]
    decision_provenance: Mapped[dict | None]
    prompt_revision: Mapped[int]
    prompt_sha256: Mapped[str]
    prompt_template_sha256: Mapped[str]
    prompt_text: Mapped[str]
    created_at: Mapped[datetime]
    actor_client: Mapped[str]
    actor_session_id: Mapped[str]
    actor_model: Mapped[str | None]


class JobCompletionReportReview(Base):
    __table__ = Table("job_completion_report_reviews", Base.metadata, *phase12.review_elements())

    report_id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    created_sequence: Mapped[int]
    dismissal_id: Mapped[UUID | None]
    dismissed_at: Mapped[datetime | None]
    dismissal_actor_client: Mapped[str | None]
    dismissal_actor_session_id: Mapped[str | None]
    dismissal_actor_model: Mapped[str | None]
    follow_up_count: Mapped[int]


class ProjectJobCompletionReportCount(Base):
    __table__ = Table("project_job_completion_report_counts", Base.metadata,
                      *phase12.report_count_elements())

    project_id: Mapped[UUID]
    undismissed_count: Mapped[int]


class WorkReportProvenanceHead(Base):
    __table__ = Table(
        "work_report_provenance_heads",
        Base.metadata,
        *phase12.work_report_provenance_head_elements(),
    )

    work_item_id: Mapped[UUID]
    last_sequence: Mapped[int]


class JobCompletionReportFollowUp(Base):
    __table__ = Table(
        "job_completion_report_follow_ups",
        Base.metadata,
        *phase12.follow_up_elements(movable_work=True, sequenced_provenance=True),
    )

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    report_id: Mapped[UUID]
    source_work_item_id: Mapped[UUID]
    follow_up_work_item_id: Mapped[UUID]
    created_sequence: Mapped[int]
    source_work_sequence: Mapped[int]
    follow_up_work_sequence: Mapped[int]
    created_at: Mapped[datetime]
    actor_client: Mapped[str]
    actor_session_id: Mapped[str]
    actor_model: Mapped[str | None]


class WorkCompletionReviewPolicy(Base):
    __table__ = Table("work_completion_review_policies", Base.metadata, *reviews.policy_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    completion_checkpoint_id: Mapped[UUID]
    completion_event_id: Mapped[int]
    settings_revision: Mapped[int]
    required_min_priority: Mapped[int]
    optional_min_priority: Mapped[int]
    allow_remediation_code_reviews: Mapped[bool]
    priority_at_closeout: Mapped[int]
    remediation_depth: Mapped[int]
    decision: Mapped[str]
    created_at: Mapped[datetime]


class WorkAgentFollowUp(Base):
    human_decisions: Mapped[list[dict[str, Any]]]

    __table__ = Table("work_agent_follow_ups", Base.metadata, *reviews.follow_up_elements(),
        Column("human_decisions", JSONB, nullable=False, server_default=text("'[]'::jsonb")))

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    trigger_event_id: Mapped[int]
    completion_checkpoint_id: Mapped[UUID | None]
    kind: Mapped[str]
    schema_version: Mapped[int]
    version: Mapped[int]
    audience: Mapped[str]
    question: Mapped[str]
    allowed_answers: Mapped[list[str]]
    required_answer_fields: Mapped[list[str]]
    origin_client: Mapped[str]
    origin_session_id: Mapped[str]
    origin_model: Mapped[str | None]
    kind_data: Mapped[dict[str, Any]]
    state: Mapped[str]
    answer_id: Mapped[UUID | None]
    superseded_by_event_id: Mapped[int | None]
    created_event_id: Mapped[int | None]
    created_sequence: Mapped[int | None]
    created_at: Mapped[datetime]


class WorkAgentFollowUpAnswer(Base):
    __table__ = Table("work_agent_follow_up_answers", Base.metadata, *reviews.answer_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    follow_up_id: Mapped[UUID]
    recommend_review: Mapped[bool]
    rationale: Mapped[str]
    actor_client: Mapped[str]
    actor_session_id: Mapped[str]
    actor_model: Mapped[str | None]
    code_review_id: Mapped[UUID | None]
    created_event_id: Mapped[int | None]
    created_at: Mapped[datetime]


class CodeReview(Base):
    human_decisions: Mapped[list[dict[str, Any]]]

    __table__ = Table("code_reviews", Base.metadata, *manual_reviews.review_elements(),
        Column("human_decisions", JSONB, nullable=False, server_default=text("'[]'::jsonb")))

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    completion_checkpoint_id: Mapped[UUID]
    completion_event_id: Mapped[int]
    manual_request: Mapped[dict[str, Any] | None]
    scope_preparation: Mapped[dict[str, Any] | None]
    policy_decision_id: Mapped[UUID | None]
    answer_id: Mapped[UUID | None]
    request_reason: Mapped[str]
    schema_version: Mapped[int]
    version: Mapped[int]
    state: Mapped[str]
    requesting_client: Mapped[str]
    requesting_session_id: Mapped[str]
    requesting_model: Mapped[str | None]
    scope_sha256: Mapped[str | None]
    created_event_id: Mapped[int | None]
    created_sequence: Mapped[int | None]
    result_id: Mapped[UUID | None]
    superseded_by_event_id: Mapped[int | None]
    created_at: Mapped[datetime]


class CodeReviewScope(Base):
    __table__ = Table("code_review_scopes", Base.metadata, *reviews.scope_elements())

    review_id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    repositories: Mapped[list[dict[str, Any]]]


class CodeReviewHandoff(Base):
    __table__ = Table("code_review_handoffs", Base.metadata, *reviews.handoff_elements())

    review_id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    change_summary: Mapped[str]
    decisions: Mapped[list[str]]
    focus_areas: Mapped[list[str]]
    traps: Mapped[list[str]]
    validation_summary: Mapped[str]


class CodeReviewResult(Base):
    __table__ = Table("code_review_results", Base.metadata, *reviews.result_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    review_id: Mapped[UUID]
    mode: Mapped[str]
    scope_sha256: Mapped[str]
    summary: Mapped[str]
    coverage: Mapped[list[dict[str, Any]]]
    limitations: Mapped[list[str]]
    findings_count: Mapped[int]
    actor_client: Mapped[str]
    actor_session_id: Mapped[str]
    actor_model: Mapped[str | None]
    lease_generation_id: Mapped[UUID]
    claim_event_id: Mapped[int]
    created_event_id: Mapped[int | None]
    created_at: Mapped[datetime]


class CodeReviewFinding(Base):
    __table__ = Table("code_review_findings", Base.metadata, *reviews.finding_elements())

    result_id: Mapped[UUID]
    position: Mapped[int]
    finding_key: Mapped[str]
    data: Mapped[dict[str, Any]]


class CodeReviewRemediation(Base):
    __table__ = Table("code_review_remediations", Base.metadata, *reviews.remediation_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    review_id: Mapped[UUID]
    result_id: Mapped[UUID]
    source_work_item_id: Mapped[UUID]
    completion_checkpoint_id: Mapped[UUID]
    remediation_work_item_id: Mapped[UUID]
    relationship_id: Mapped[UUID]
    parent_remediation_id: Mapped[UUID | None]
    root_work_item_id: Mapped[UUID]
    depth: Mapped[int]
    created_at: Mapped[datetime]


class Artifact(Base):
    """Project identity and current content pointer; deleted identities remain durable."""

    __tablename__ = "artifacts"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="artifacts_pkey"),
        UniqueConstraint("project_id", "id", name="uq_artifacts_project_identity"),
        CheckConstraint("revision >= 0", name=conv("artifacts_revision_check")),
        CheckConstraint("size_bytes >= 0 AND size_bytes <= 1073741824",
                        name=conv("artifacts_size_bytes_check")),
        CheckConstraint("revision = 0 OR sha256 ~ '^[0-9a-f]{64}$'",
                        name=conv("artifacts_check")),
        CheckConstraint("filename <> '' AND filename NOT IN ('.', '..') "
                        "AND position('/' in filename) = 0 AND position(chr(92) in filename) = 0",
                        name=conv("artifacts_filename_check")),
        CheckConstraint("relative_path = project_id::text || '/' || id::text || '/' || filename",
                        name=conv("artifacts_check1")),
        Index("ix_artifacts_project_modified", "project_id", "modified_at", "id"),
        Index("ix_artifacts_tags", "tags", postgresql_using="gin"),
        CheckConstraint("tags IS NULL OR cardinality(tags) BETWEEN 1 AND 20",
                        name="tags_count"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey(
        "projects.id", ondelete="RESTRICT", name="artifacts_project_id_fkey"
    ))
    filename: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(String(4000), default="")
    sensitive: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(String(50)))
    relative_path: Mapped[str] = mapped_column(String(400))
    revision: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    mime_type: Mapped[str | None] = mapped_column(String(120))
    created_by_agent_session_id: Mapped[str | None] = mapped_column(String(200))
    created_by_client: Mapped[str | None] = mapped_column(String(80))
    originating_work_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="RESTRICT",
                   name="artifacts_originating_work_item_id_fkey")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    modified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtifactLink(Base):
    """One canonical pair exposes a durable, symmetric relation within a project."""

    __tablename__ = "artifact_links"
    __table_args__ = (
        PrimaryKeyConstraint("artifact_id", "related_artifact_id", name="artifact_links_pkey"),
        ForeignKeyConstraint(
            ["project_id", "artifact_id"], ["artifacts.project_id", "artifacts.id"],
            name="artifact_links_artifact_fkey", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["project_id", "related_artifact_id"], ["artifacts.project_id", "artifacts.id"],
            name="artifact_links_related_artifact_fkey", ondelete="RESTRICT",
        ),
        CheckConstraint("artifact_id < related_artifact_id",
                        name=conv("artifact_links_order_check")),
        Index("ix_artifact_links_related_artifact_id", "related_artifact_id"),
    )

    artifact_id: Mapped[UUID] = mapped_column(primary_key=True)
    related_artifact_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class ArtifactWorkLink(Base):
    __tablename__ = "artifact_work_links"
    __table_args__ = (
        PrimaryKeyConstraint("artifact_id", "work_item_id", name="artifact_work_links_pkey"),
    )

    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="RESTRICT",
                   name="artifact_work_links_artifact_id_fkey"),
        primary_key=True,
    )
    work_item_id: Mapped[UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="RESTRICT",
                   name="artifact_work_links_work_item_id_fkey"),
        primary_key=True, index=True,
    )


class ArtifactRevision(Base):
    """Immutable metadata only; no historic file contents are stored."""

    __tablename__ = "artifact_revisions"
    __table_args__ = (
        PrimaryKeyConstraint("artifact_id", "revision", name="artifact_revisions_pkey"),
        CheckConstraint("revision > 0", name=conv("artifact_revisions_revision_check")),
        CheckConstraint("tags IS NULL OR cardinality(tags) BETWEEN 1 AND 20",
                        name="tags_count"),
        CheckConstraint("size_bytes >= 0 AND size_bytes <= 1073741824",
                        name=conv("artifact_revisions_size_bytes_check")),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=conv("artifact_revisions_sha256_check")),
        CheckConstraint("jsonb_typeof(related_work_item_ids) = 'array' "
                        "AND jsonb_array_length(related_work_item_ids) <= 51",
                        name=conv("artifact_revisions_related_work_item_ids_check")),
        CheckConstraint("jsonb_typeof(related_artifact_ids) = 'array' "
                        "AND jsonb_array_length(related_artifact_ids) <= 50",
                        name=conv("artifact_revisions_related_artifact_ids_check")),
    )

    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="RESTRICT", name="artifact_revisions_artifact_id_fkey"),
        primary_key=True,
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(String(4000))
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(String(50)))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    mime_type: Mapped[str | None] = mapped_column(String(120))
    agent_session_id: Mapped[str | None] = mapped_column(String(200))
    actor_client: Mapped[str | None] = mapped_column(String(80))
    related_work_item_ids: Mapped[list[str]] = mapped_column(JSONB)
    related_artifact_ids: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    sensitive: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class ArtifactExtraction(Base):
    """Durable extraction jobs and revision metadata; text exists only for current bytes."""

    __tablename__ = "artifact_extractions"
    __table_args__ = (
        PrimaryKeyConstraint("artifact_id", "revision", name="artifact_extractions_pkey"),
        ForeignKeyConstraint(
            ["artifact_id", "revision"],
            ["artifact_revisions.artifact_id", "artifact_revisions.revision"],
            name="artifact_extractions_revision_fkey", ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'ready', 'failed', 'superseded', 'deleted')",
            name=conv("artifact_extractions_status_check"),
        ),
        CheckConstraint("attempts >= 0", name=conv("artifact_extractions_attempts_check")),
        CheckConstraint(
            "jsonb_typeof(extracted_metadata) = 'object' "
            "AND octet_length(extracted_metadata::text) <= 16384",
            name=conv("artifact_extractions_metadata_check"),
        ),
        CheckConstraint(
            "normalized_text IS NULL OR "
            "(status = 'ready' AND char_length(normalized_text) <= 8000000)",
            name=conv("artifact_extractions_text_check"),
        ),
        CheckConstraint(
            "(status = 'processing' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL) "
            "OR (status <> 'processing' AND lease_token IS NULL AND lease_expires_at IS NULL)",
            name=conv("artifact_extractions_lease_check"),
        ),
        Index("ix_artifact_extractions_due", "status", "next_attempt_at"),
    )

    artifact_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    normalized_text: Mapped[str | None] = mapped_column(Text, deferred=True)
    text_sha256: Mapped[str | None] = mapped_column(
        String(64), Computed(TEXT_HASH_EXPRESSION, persisted=True),
    )
    extracted_metadata: Mapped[dict[str, list[str]]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    truncated: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    lease_token: Mapped[UUID | None]
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtifactAudit(Base):
    __tablename__ = "artifact_audit"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="artifact_audit_pkey"),
        ForeignKeyConstraint(
            ["artifact_id", "revision"],
            ["artifact_revisions.artifact_id", "artifact_revisions.revision"],
            name="artifact_audit_artifact_id_revision_fkey", ondelete="RESTRICT",
        ),
        CheckConstraint(
            "action IN ('uploaded', 'replaced', 'deleted', 'downloaded', 'metadata_updated', "
            "'linked', 'approval_required', 'approval_granted', 'approval_rejected', "
            "'sensitive_downloaded', 'sensitive_text_read', 'sensitive_searched')",
            name=conv("artifact_audit_action_check"),
        ),
        CheckConstraint("jsonb_typeof(details) = 'object' AND octet_length(details::text) <= 8192",
                        name=conv("artifact_audit_details_check")),
        Index("ix_artifact_audit_artifact_created", "artifact_id", "created_at", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    artifact_id: Mapped[UUID] = mapped_column(ForeignKey(
        "artifacts.id", ondelete="RESTRICT", name="artifact_audit_artifact_id_fkey"
    ))
    revision: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(32))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    filename: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(String(4000))
    agent_session_id: Mapped[str | None] = mapped_column(String(200))
    actor_client: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class ArtifactOperation(Base):
    """Durable filesystem intent and permanent receipt, containing no artifact bytes."""

    __tablename__ = "artifact_operations"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="artifact_operations_pkey"),
        UniqueConstraint("project_id", "client_operation_id", name="uq_artifact_operations_scope"),
        ForeignKeyConstraint(
            ["project_id", "artifact_id"], ["artifacts.project_id", "artifacts.id"],
            name="artifact_operations_project_id_artifact_id_fkey", ondelete="RESTRICT",
        ),
        CheckConstraint("kind IN ('upload', 'replace', 'delete', 'update')",
                        name=conv("artifact_operations_kind_check")),
        CheckConstraint("state IN ('pending', 'completed')",
                        name=conv("artifact_operations_state_check")),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'",
                        name=conv("artifact_operations_fingerprint_check")),
        CheckConstraint("jsonb_typeof(intent) = 'object'",
                        name=conv("artifact_operations_intent_check")),
        CheckConstraint("(state = 'pending' AND response_body IS NULL AND completed_at IS NULL) "
                        "OR (state = 'completed' AND jsonb_typeof(response_body) = 'object' "
                        "AND response_body IS NOT NULL AND completed_at IS NOT NULL)",
                        name=conv("artifact_operations_check")),
        Index(
            "ix_artifact_operations_pending", "artifact_id", unique=True,
            postgresql_where=text("state = 'pending'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey(
        "projects.id", ondelete="RESTRICT", name="artifact_operations_project_id_fkey"
    ))
    client_operation_id: Mapped[UUID] = mapped_column()
    artifact_id: Mapped[UUID] = mapped_column()
    kind: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(10), default="pending")
    fingerprint: Mapped[str] = mapped_column(String(64))
    intent: Mapped[dict[str, Any]] = mapped_column(JSONB)
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtifactAccessApproval(Base):
    """A hashed challenge for one explicitly approved content request, with durable consumption."""

    __tablename__ = "artifact_access_approvals"
    __table_args__ = (
        PrimaryKeyConstraint("token_hash", name="artifact_access_approvals_pkey"),
        CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'",
                        name=conv("artifact_access_approvals_token_hash_check")),
        CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'",
                        name=conv("artifact_access_approvals_request_hash_check")),
        CheckConstraint("revision > 0", name=conv("artifact_access_approvals_revision_check")),
        CheckConstraint("action IN ('download', 'text', 'search')",
                        name=conv("artifact_access_approvals_action_check")),
        CheckConstraint("expires_at > created_at",
                        name=conv("artifact_access_approvals_expiry_check")),
        CheckConstraint("consumed_at IS NULL OR consumed_at >= created_at",
                        name=conv("artifact_access_approvals_consumption_check")),
    )

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_id: Mapped[UUID] = mapped_column(ForeignKey(
        "artifacts.id", ondelete="RESTRICT", name="artifact_access_approvals_artifact_id_fkey",
    ))
    revision: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(32))
    request_hash: Mapped[str] = mapped_column(String(64))
    agent_session_id: Mapped[str | None] = mapped_column(String(200))
    actor_client: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArtifactDownloadCapability(Base):
    """Hashed one-use download grants; credentials never enter retained metadata."""

    __tablename__ = "artifact_download_capabilities"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.id", ondelete="RESTRICT"))
    revision: Mapped[int] = mapped_column(Integer)
    agent_session_id: Mapped[str] = mapped_column(String(200))
    actor_client: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Transcript(Base):
    """A source file assertion and its durable normalized indexing snapshot."""

    __table__ = Table("transcripts", Base.metadata, *transcripts.transcript_elements(),
                      *diagnostic_columns(), *source_elements(), *metadata_columns())

    id: Mapped[UUID]
    work_item_id: Mapped[UUID | None]
    lease_generation_id: Mapped[UUID | None]
    import_project_id: Mapped[UUID | None]
    client: Mapped[str]
    session_id: Mapped[str | None]
    source_path: Mapped[str]
    kind: Mapped[str]
    status: Mapped[str]
    generation: Mapped[int]
    attempts: Mapped[int]
    indexing_started_at: Mapped[datetime | None]
    indexing_completed_at: Mapped[datetime | None]
    last_updated_at: Mapped[datetime | None]
    source_modified_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
    size_bytes: Mapped[int | None]
    mime_type: Mapped[str | None]
    format: Mapped[str | None]
    sha256: Mapped[str | None]
    text_sha256: Mapped[str | None]
    normalized_text: Mapped[str | None] = deferred(__table__.c.normalized_text)
    extracted_metadata: Mapped[dict[str, list[str]]]
    truncated: Mapped[bool]
    created_at: Mapped[datetime]
    next_attempt_at: Mapped[datetime]
    lease_token: Mapped[UUID | None]
    lease_expires_at: Mapped[datetime | None]
    snapshot_id: Mapped[UUID]
    copy_status: Mapped[str]
    storage_key: Mapped[str | None]
    copy_sha256: Mapped[str | None]
    copy_size_bytes: Mapped[int | None]
    copied_at: Mapped[datetime | None]
    copy_error_code: Mapped[str | None]
    source_identity: Mapped[dict | None]
    copy_source_path: Mapped[str | None]
    copy_error_details: Mapped[dict | None]
    copy_attempts: Mapped[int]
    copy_next_attempt_at: Mapped[datetime]
    copy_lease_token: Mapped[UUID | None]
    copy_lease_expires_at: Mapped[datetime | None]
    reindex_status: Mapped[str | None]
    reindex_error_code: Mapped[str | None]
    recovery_operation_id: Mapped[UUID | None]
    normalization_status: Mapped[str]
    normalization_error_code: Mapped[str | None]
    normalized_revision: Mapped[str | None]
    normalized_sha256: Mapped[str | None]
    normalization_schema_version: Mapped[int | None]
    normalized_size_bytes: Mapped[int | None]
    normalizer_version: Mapped[int | None]
    segment_count: Mapped[int]
    normalization_incomplete: Mapped[bool]


class TranscriptRecovery(Base):
    __table__ = Table("transcript_recoveries", Base.metadata, *recovery_elements())

    operation_id: Mapped[UUID]
    transcript_id: Mapped[UUID]
    project_id: Mapped[UUID]
    original_source_path: Mapped[str]
    replacement_path: Mapped[str]
    expected_generation: Mapped[int]
    expected_snapshot_id: Mapped[UUID]
    expected_sha256: Mapped[str]
    expected_size_bytes: Mapped[int]
    reason: Mapped[str]
    evidence: Mapped[str]
    resulting_generation: Mapped[int]
    resulting_snapshot_id: Mapped[UUID]
    created_at: Mapped[datetime]


class TranscriptSettings(Base):
    __table__ = Table("transcript_settings", Base.metadata, *transcripts.settings_elements())

    project_id: Mapped[UUID]
    enabled: Mapped[bool]
    max_file_size_bytes: Mapped[int]
    directories: Mapped[list[str]]
    revision: Mapped[int]


class TranscriptRebuild(Base):
    __table__ = Table("transcript_rebuilds", Base.metadata, *transcripts.rebuild_elements())

    project_id: Mapped[UUID]
    client_operation_id: Mapped[UUID]
    queued: Mapped[int]
    created_at: Mapped[datetime]


class TranscriptImport(Base):
    __table__ = Table("transcript_imports", Base.metadata, *transcripts.import_elements())

    project_id: Mapped[UUID]
    client_operation_id: Mapped[UUID]
    directory: Mapped[str]
    imported: Mapped[int]
    existing: Mapped[int]
    skipped: Mapped[int]
    created_at: Mapped[datetime]


class DuplicateEmbeddingRefresh(Base):
    __table__ = Table("duplicate_embedding_refreshes", Base.metadata, *refresh_elements())


class BackgroundJob(Base):
    __table__ = Table("background_jobs", Base.metadata,
                      *job_elements(artifact_embeddings=True, duplicate_embeddings=True))

    id: Mapped[UUID]
    kind: Mapped[str]
    dedupe_key: Mapped[str]
    payload: Mapped[dict[str, Any]]
    status: Mapped[str]
    attempts: Mapped[int]
    max_attempts: Mapped[int]
    due_at: Mapped[datetime]
    publish_after: Mapped[datetime]
    lease_token: Mapped[UUID | None]
    lease_expires_at: Mapped[datetime | None]
    result: Mapped[dict[str, Any] | None]
    error_code: Mapped[str | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    completed_at: Mapped[datetime | None]



class TranscriptNormalization(Base):
    __table__ = Table("transcript_normalizations", Base.metadata, *normalization_elements())


class TranscriptSegment(Base):
    __table__ = Table("transcript_segments", Base.metadata, *segment_elements())


class ArtifactPassageIndex(Base):
    __table__ = Table("artifact_passage_indexes", Base.metadata, *passage_index_elements())


class ArtifactPassage(Base):
    __table__ = Table("artifact_passages", Base.metadata, *passage_elements())


class TranscriptWorkerHealth(Base):
    __table__ = Table("transcript_worker_health", Base.metadata, *worker_health_elements())

    worker_id: Mapped[UUID]
    checked_at: Mapped[datetime]
    report: Mapped[dict]


class KnowledgeDomain(Base):
    __table__ = Table(
        "knowledge_domains", Base.metadata,
        *knowledge.domain_elements(review_policy=True, management=True),
    )

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    name: Mapped[str]
    prefix: Mapped[str]
    version: Mapped[int]
    next_ordinal: Mapped[int]
    automatic_decision_reviews: Mapped[Literal["on", "off"]]
    decision_review_priority: Mapped[int]
    deleted_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class DecisionDocument(Base):
    __table__ = Table(
        "decision_documents", Base.metadata, *knowledge.document_elements(management=True),
    )

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    domain_id: Mapped[UUID]
    ordinal: Mapped[int]
    current_revision: Mapped[int]
    deleted_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class DecisionRevision(Base):
    __table__ = Table(
        "decision_revisions", Base.metadata, *knowledge.revision_elements(product_requests=True)
    )

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    document_id: Mapped[UUID]
    revision: Mapped[int]
    title: Mapped[str]
    content: Mapped[str] = deferred(__table__.c.content)
    media_type: Mapped[str]
    state: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[str]
    author_kind: Mapped[str]
    agent_session_id: Mapped[str | None]
    model_id: Mapped[str | None]
    creation_transaction_id: Mapped[int]
    created_at: Mapped[datetime]


class DecisionRelationship(Base):
    __table__ = Table("decision_relationships", Base.metadata, *knowledge.relationship_elements())

    revision_id: Mapped[UUID]
    target_document_id: Mapped[UUID]
    kind: Mapped[str]
    project_id: Mapped[UUID]


class DecisionDependency(Base):
    __table__ = Table("decision_dependencies", Base.metadata, *impact.edge_elements())

    project_id: Mapped[UUID]
    revision_id: Mapped[UUID]
    target_revision_id: Mapped[UUID]
    rationale: Mapped[str]


class DecisionSupersessionDetail(Base):
    __table__ = Table("decision_supersession_details", Base.metadata,
                      *impact.edge_elements(supersession=True))

    project_id: Mapped[UUID]
    revision_id: Mapped[UUID]
    target_revision_id: Mapped[UUID]
    extent: Mapped[str]
    reason: Mapped[str]


class DecisionImpactAssessment(Base):
    __table__ = Table("decision_impact_assessments", Base.metadata, *impact.assessment_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    origin_revision_id: Mapped[UUID]
    replacement_revision_id: Mapped[UUID]
    trigger: Mapped[str]
    extent: Mapped[str | None]
    reason: Mapped[str | None]
    diff: Mapped[dict]
    candidates: Mapped[list]
    coverage: Mapped[dict]
    created_at: Mapped[datetime]


class DecisionImpactDisposition(Base):
    __table__ = Table("decision_impact_dispositions", Base.metadata,
                      *impact.disposition_elements(), *finding_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    assessment_id: Mapped[UUID]
    version: Mapped[int]
    candidate_reference: Mapped[str]
    disposition: Mapped[str]
    reason: Mapped[str]
    remediation_work_item_id: Mapped[UUID | None]
    actor: Mapped[dict]
    created_at: Mapped[datetime]
    finding_id: Mapped[str | None]
    remediation_target: Mapped[str | None]


class DecisionCandidateReuse(Base):
    __table__ = Table("decision_candidate_reuses", Base.metadata, *candidate_reuse_elements())

    project_id: Mapped[UUID]
    assessment_id: Mapped[UUID]
    candidate_reference: Mapped[str]
    source_disposition_id: Mapped[UUID]


class DecisionChange(Base):
    __table__ = DECISION_CHANGE_TABLE

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    origin_revision_id: Mapped[UUID | None]
    review_work_item_id: Mapped[UUID | None]
    parent_change_id: Mapped[UUID | None]
    scope_version: Mapped[int]
    acknowledged_scope_version: Mapped[int]
    admission_actor_client: Mapped[str | None]
    admission_actor_session_id: Mapped[str | None]
    admission_actor_model: Mapped[str | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class DecisionRevisionChange(Base):
    __table__ = Table("decision_revision_changes", Base.metadata,
                      *decision_changes.revision_elements())

    revision_id: Mapped[UUID]
    change_id: Mapped[UUID | None]
    kind: Mapped[str]
    reason: Mapped[str | None]
    governing_revision_id: Mapped[UUID | None]
    source_work_item_id: Mapped[UUID | None]
    requires_admission: Mapped[bool]
    created_at: Mapped[datetime]


class DecisionSupersessionReuse(Base):
    __table__ = Table("decision_supersession_reuses", Base.metadata,
                      *decision_changes.supersession_reuse_elements())

    project_id: Mapped[UUID]
    revision_id: Mapped[UUID]
    target_revision_id: Mapped[UUID]
    governing_revision_id: Mapped[UUID]
    reason: Mapped[str]


class DecisionChangeAssessment(Base):
    __table__ = Table("decision_change_assessments", Base.metadata,
                      *decision_changes.assessment_elements(),
                      *decision_changes.scope_attachment_elements())

    change_id: Mapped[UUID]
    assessment_id: Mapped[UUID]
    attachment_scope_version: Mapped[int | None]
    created_at: Mapped[datetime]


class WorkChangeInheritanceExclusion(Base):
    __table__ = WORK_INHERITANCE_TABLE

    work_item_id: Mapped[UUID]
    origin_work_item_id: Mapped[UUID]
    origin_context_checkpoint_id: Mapped[UUID]
    reason: Mapped[str]
    creation_receipt_id: Mapped[int]
    created_at: Mapped[datetime]


class DecisionChangeWork(Base):
    __table__ = DECISION_CHANGE_WORK_TABLE

    work_item_id: Mapped[UUID]
    change_id: Mapped[UUID]
    created_at: Mapped[datetime]


class DecisionWorkLink(Base):
    __table__ = Table("decision_work_item_links", Base.metadata,
                      *knowledge.resource_link_elements("work_item"))

    revision_id: Mapped[UUID]
    work_item_id: Mapped[UUID]
    project_id: Mapped[UUID]


class DecisionArtifactLink(Base):
    __table__ = Table("decision_artifact_links", Base.metadata,
                      *knowledge.resource_link_elements("artifact"))

    revision_id: Mapped[UUID]
    artifact_id: Mapped[UUID]
    project_id: Mapped[UUID]


class DecisionScope(Base):
    __table__ = Table("decision_scopes", Base.metadata, *knowledge.scope_elements(enriched=True))

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    document_id: Mapped[UUID]
    revision: Mapped[int]
    commit_hash: Mapped[str]
    repository: Mapped[str | None]
    completion_report_id: Mapped[UUID | None]
    work_item_id: Mapped[UUID | None]
    agent_session_id: Mapped[str | None]
    created_at: Mapped[datetime]


class DecisionCommitMapping(Base):
    __table__ = Table("decision_commit_mappings", Base.metadata, *provenance.mapping_elements())

    id: Mapped[UUID]
    project_id: Mapped[UUID]
    scope_id: Mapped[UUID]
    repository: Mapped[str]
    original_commit_hash: Mapped[str]
    merged_commit_hash: Mapped[str]
    created_at: Mapped[datetime]


class ProjectProductDecisionDomain(Base):
    __table__ = Table(
        "project_product_decision_domains", Base.metadata,
        *product_decisions.domain_binding_elements(),
    )

    project_id: Mapped[UUID]
    domain_id: Mapped[UUID]
    created_automatically: Mapped[bool]


class ProductDecisionRequest(Base):
    __table__ = Table(
        "product_decision_requests", Base.metadata, *product_decisions.request_binding_elements(),
    )

    gate_id: Mapped[UUID]
    project_id: Mapped[UUID]
    document_id: Mapped[UUID]
    backfilled_revision_count: Mapped[int]


class KnowledgeDeletedEdge(Base):
    __table__ = Table("knowledge_deleted_edges", Base.metadata, *deleted_edge_elements())

    receipt_id: Mapped[int]
    table_name: Mapped[str]
    edge_key: Mapped[str]
    project_id: Mapped[UUID]
    row_data: Mapped[dict]
    deleted_at: Mapped[datetime]
