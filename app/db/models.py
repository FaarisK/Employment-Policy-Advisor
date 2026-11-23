"""Relational identities, immutable published history, and review records."""

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, Integer, String, Text, UniqueConstraint, false, func, text, true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

ROLES = ("employee", "people_operations", "people_business_partner",
         "people_function_leader")
POLICY_STATES = ("draft", "pending_review", "pending_approval", "approved",
                 "rejected", "archived")
DOCUMENT_STATES = ("uploaded", "processing", "extraction_review", "approved", "rejected")
UPDATE_STATES = ("pending_approval", "approved", "rejected")
ESCALATION_STATES = ("open", "clarification_requested", "resolved", "referred")
JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def choices(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class Created:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now())


class Timestamps(Created):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now())


class Country(Base):
    __tablename__ = "countries"
    __table_args__ = (CheckConstraint(
        "length(code) = 2 AND code = upper(code)", name="country_code"),)

    code: Mapped[str] = mapped_column(String(2), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class User(Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(choices("role", ROLES), name="role"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    display_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), unique=True)

    password_hash: Mapped[Optional[str]] = mapped_column(String(255))

    role: Mapped[str] = mapped_column(String(40))
    country: Mapped[str] = mapped_column(ForeignKey("countries.code"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class Policy(Timestamps, Base):
    __tablename__ = "policies"
    __table_args__ = (
        CheckConstraint(choices("status", POLICY_STATES), name="status"),
        ForeignKeyConstraint(
            ["id", "current_version"],
            ["policy_versions.policy_id", "policy_versions.version_number"],
            name="fk_policies_current_version", use_alter=True,
            deferrable=True, initially="DEFERRED"),
        Index("ix_policies_country", "country"),
        Index("ix_policies_category_id", "category_id"),
        Index("ix_policies_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement="ignore_fk")
    title: Mapped[str] = mapped_column(String(300))
    country: Mapped[str] = mapped_column(ForeignKey("countries.code"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    status: Mapped[str] = mapped_column(String(30), default="draft")
    current_version: Mapped[Optional[int]] = mapped_column(Integer)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    category: Mapped[Category] = relationship()
    versions: Mapped[list["PolicyVersion"]] = relationship(
        back_populates="policy", foreign_keys="PolicyVersion.policy_id")


class PolicyVersion(Created, Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "version_number", name="uq_policy_versions_number"),
        CheckConstraint("version_number > 0", name="positive_version"),
        CheckConstraint(choices("status", POLICY_STATES), name="status"),
        CheckConstraint("NOT is_current OR status = 'approved'", name="current_approved"),
        CheckConstraint(
            "status != 'approved' OR (approved_at IS NOT NULL AND approved_by IS NOT NULL)",
            name="approval_provenance"),
        Index("ix_policy_versions_policy_id", "policy_id"),
        Index("ix_policy_versions_is_current", "is_current"),
        Index("uq_policy_versions_current", "policy_id", unique=True,
              postgresql_where=text("is_current"), sqlite_where=text("is_current = 1")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policies.id"))
    version_number: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="draft")
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    effective_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    change_reason: Mapped[Optional[str]] = mapped_column(Text)
    policy: Mapped[Policy] = relationship(back_populates="versions", foreign_keys=[policy_id])
    sources: Mapped[list["PolicySource"]] = relationship(back_populates="policy_version")


class PolicySource(Created, Base):
    __tablename__ = "policy_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["policy_id", "version"],
            ["policy_versions.policy_id", "policy_versions.version_number"],
            name="fk_policy_sources_version"),
        CheckConstraint(choices("source_type", ("document", "url", "internal")),
                        name="source_type"),
        Index("ix_policy_sources_policy_id", "policy_id"),
        Index("ix_policy_sources_version", "version"),
    )

    source_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policies.id"))
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    excerpt: Mapped[Optional[str]] = mapped_column(Text)
    section: Mapped[Optional[str]] = mapped_column(String(200))
    source_type: Mapped[str] = mapped_column(String(20))
    storage_ref: Mapped[Optional[str]] = mapped_column(String(1000))
    source_uri: Mapped[Optional[str]] = mapped_column(String(2000))
    # DeclarativeBase reserves "metadata"; the actual database column keeps that name.
    source_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column("metadata", JSON_TYPE)
    policy_version: Mapped[PolicyVersion] = relationship(back_populates="sources")


class Document(Timestamps, Base):
    __tablename__ = "documents"
    __table_args__ = (CheckConstraint(choices("status", DOCUMENT_STATES), name="status"),)

    document_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_name: Mapped[str] = mapped_column(String(300))
    file_type: Mapped[str] = mapped_column(String(100))
    storage_ref: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(30), default="uploaded")
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    document_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column("metadata", JSON_TYPE)
    extracted_fields: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON_TYPE)


class PolicyUpdate(Base):
    __tablename__ = "policy_updates"
    __table_args__ = (
        CheckConstraint(choices("status", UPDATE_STATES), name="status"),
        Index("ix_policy_updates_policy_id", "policy_id"),
    )

    update_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    policy_id: Mapped[int] = mapped_column(ForeignKey("policies.id"))
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    changes: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    status: Mapped[str] = mapped_column(String(30), default="pending_approval")
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    review_comment: Mapped[Optional[str]] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now())
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Detect stale proposals rather than silently publishing over another approval.
    base_version: Mapped[Optional[int]] = mapped_column(Integer)
    published_version: Mapped[Optional[int]] = mapped_column(Integer)


class Escalation(Timestamps, Base):
    __tablename__ = "escalations"
    __table_args__ = (
        CheckConstraint(choices("status", ESCALATION_STATES), name="status"),
        Index("ix_escalations_submitted_by", "submitted_by"),
    )

    escalation_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    context: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON_TYPE)
    previous_answer: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="open")
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assigned_to: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))


class AuditRecord(Created, Base):
    __tablename__ = "audit_records"
    __table_args__ = (Index("ix_audit_records_target", "target_type", "target_id"),)

    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[str] = mapped_column(String(100))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    target_type: Mapped[str] = mapped_column(String(100))
    target_id: Mapped[int] = mapped_column(Integer)
    result: Mapped[str] = mapped_column(String(100))
