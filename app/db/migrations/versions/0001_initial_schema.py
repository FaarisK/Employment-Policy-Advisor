"""Initial policy database, review workflow, and preserved version history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Freeze this schema in the migration instead of importing mutable application models.
POLICY_STATUS = (
    "status IN ('draft', 'pending_review', 'pending_approval', 'approved', "
    "'rejected', 'archived')"
)


def timestamps(updated: bool = True) -> list[sa.Column]:
    columns = [sa.Column("created_at", sa.DateTime(timezone=True),
                         nullable=False, server_default=sa.func.now())]
    if updated:
        columns.append(sa.Column("updated_at", sa.DateTime(timezone=True),
                                 nullable=False, server_default=sa.func.now()))
    return columns


def upgrade() -> None:
    # Countries precede users because user.country is a controlled foreign key.
    op.create_table(
        "countries",
        sa.Column("code", sa.String(2), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("length(code) = 2 AND code = upper(code)", name="country_code"),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("role", sa.String(40), nullable=False),
        sa.Column("country", sa.String(2), sa.ForeignKey("countries.code"), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *timestamps(),
        sa.CheckConstraint(
            "role IN ('employee', 'people_operations', 'people_business_partner', "
            "'people_function_leader')", name="role"),
    )
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("description", sa.Text()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("country", sa.String(2), sa.ForeignKey("countries.code"), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("current_version", sa.Integer()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        *timestamps(),
        sa.CheckConstraint(POLICY_STATUS, name="status"),
    )
    op.create_table(
        "policy_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("policy_id", sa.Integer(), sa.ForeignKey("policies.id"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("effective_at", sa.DateTime(timezone=True)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("change_reason", sa.Text()),
        *timestamps(updated=False),
        sa.UniqueConstraint("policy_id", "version_number", name="uq_policy_versions_number"),
        sa.CheckConstraint("version_number > 0", name="positive_version"),
        sa.CheckConstraint(POLICY_STATUS, name="status"),
        sa.CheckConstraint("NOT is_current OR status = 'approved'", name="current_approved"),
        sa.CheckConstraint(
            "status != 'approved' OR (approved_at IS NOT NULL AND approved_by IS NOT NULL)",
            name="approval_provenance"),
    )
    op.create_foreign_key(
        "fk_policies_current_version", "policies", "policy_versions",
        ["id", "current_version"], ["policy_id", "version_number"],
        deferrable=True, initially="DEFERRED",
    )
    op.create_table(
        "policy_sources",
        sa.Column("source_id", sa.Integer(), primary_key=True),
        sa.Column("policy_id", sa.Integer(), sa.ForeignKey("policies.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("excerpt", sa.Text()),
        sa.Column("section", sa.String(200)),
        sa.Column("source_type", sa.String(20), nullable=False),
        sa.Column("storage_ref", sa.String(1000)),
        sa.Column("source_uri", sa.String(2000)),
        sa.Column("metadata", postgresql.JSONB()),
        *timestamps(updated=False),
        sa.ForeignKeyConstraint(
            ["policy_id", "version"],
            ["policy_versions.policy_id", "policy_versions.version_number"],
            name="fk_policy_sources_version"),
        sa.CheckConstraint("source_type IN ('document', 'url', 'internal')", name="source_type"),
    )
    op.create_table(
        "documents",
        sa.Column("document_id", sa.Integer(), primary_key=True),
        sa.Column("file_name", sa.String(300), nullable=False),
        sa.Column("file_type", sa.String(100), nullable=False),
        sa.Column("storage_ref", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("metadata", postgresql.JSONB()),
        sa.Column("extracted_fields", postgresql.JSONB()),
        *timestamps(),
        sa.CheckConstraint(
            "status IN ('uploaded', 'processing', 'extraction_review', 'approved', 'rejected')",
            name="status"),
    )
    op.create_table(
        "policy_updates",
        sa.Column("update_id", sa.Integer(), primary_key=True),
        sa.Column("policy_id", sa.Integer(), sa.ForeignKey("policies.id"), nullable=False),
        sa.Column("submitted_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("changes", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("review_comment", sa.Text()),
        sa.Column("submitted_at", sa.DateTime(timezone=True),
                  nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("base_version", sa.Integer()),
        sa.Column("published_version", sa.Integer()),
        sa.CheckConstraint(
            "status IN ('pending_approval', 'approved', 'rejected')", name="status"),
    )
    op.create_table(
        "escalations",
        sa.Column("escalation_id", sa.Integer(), primary_key=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("context", postgresql.JSONB()),
        sa.Column("previous_answer", sa.Text()),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("submitted_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_to", sa.Integer(), sa.ForeignKey("users.id")),
        *timestamps(),
        sa.CheckConstraint(
            "status IN ('open', 'clarification_requested', 'resolved', 'referred')",
            name="status"),
    )
    op.create_table(
        "audit_records",
        sa.Column("audit_id", sa.Integer(), primary_key=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("target_type", sa.String(100), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("result", sa.String(100), nullable=False),
        *timestamps(updated=False),
    )
    for table, columns in {
        "policies": ("country", "category_id", "status"),
        "policy_versions": ("policy_id", "is_current"),
        "policy_sources": ("policy_id", "version"),
        "policy_updates": ("policy_id",),
        "escalations": ("submitted_by",),
    }.items():
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column])
    op.create_index("uq_policy_versions_current", "policy_versions", ["policy_id"],
                    unique=True, postgresql_where=sa.text("is_current"))
    op.create_index("ix_audit_records_target", "audit_records", ["target_type", "target_id"])
    # Unique constraints already supply indexes for user email and country code.


def downgrade() -> None:
    for table in ("audit_records", "escalations", "policy_updates",
                  "documents", "policy_sources"):
        op.drop_table(table)
    op.drop_constraint("fk_policies_current_version", "policies", type_="foreignkey")
    for table in ("policy_versions", "policies", "categories", "users", "countries"):
        op.drop_table(table)
