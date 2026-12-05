"""029 可扩展用户表与第三方身份表（``users`` 演进 + ``user_identities``）。

变更：
- ``users.email`` / ``users.password_hash`` 改为可空（支持纯 OAuth 用户与无邮箱三方账号）；
- 邮箱唯一约束升级为大小写不敏感 partial unique（``WHERE email IS NOT NULL AND deleted_at IS NULL``），支持软删除后重注册；
- ``users`` 新增 ``email_verified_at`` / ``phone``（含 partial unique）/ ``password_updated_at`` / ``profile_meta``；
- 存量活跃用户回填 ``is_verified = true``；
- 新增 ``user_identities`` 表（1:N 关联 ``users``，``UNIQUE (provider, provider_user_id)``）。

Revision ID: a2b8c4d6e0f1
Revises: 9c4e2a1b7f03
Create Date: 2026-12-05 19:00:00+08:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a2b8c4d6e0f1"
down_revision: Union[str, None] = "9c4e2a1b7f03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(op.f("uq_users_email"), "users", type_="unique")
    op.alter_column("users", "email", existing_type=sa.String(length=255), nullable=True)
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)

    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(length=32), nullable=True))
    op.add_column("users", sa.Column("password_updated_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("profile_meta", postgresql.JSONB(), nullable=True))

    op.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX uq_users_email_active
            ON users (lower(email))
            WHERE email IS NOT NULL AND deleted_at IS NULL
            """
        )
    )
    op.create_index(
        "uq_users_phone_active",
        "users",
        ["phone"],
        unique=True,
        postgresql_where=sa.text("phone IS NOT NULL AND deleted_at IS NULL"),
    )

    # 存量活跃账号置为已验证，避免升级后阻断现有账号/演示账号
    op.execute(
        sa.text(
            """
            UPDATE users
            SET is_verified = TRUE,
                email_verified_at = COALESCE(email_verified_at, created_at, now())
            WHERE deleted_at IS NULL AND is_verified = FALSE
            """
        )
    )

    op.create_table(
        "user_identities",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_user_id", sa.String(length=255), nullable=False),
        sa.Column("provider_username", sa.String(length=255), nullable=True),
        sa.Column("provider_email", sa.String(length=255), nullable=True),
        sa.Column(
            "provider_email_verified",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("avatar_url", sa.String(length=500), nullable=True),
        sa.Column("raw_profile", postgresql.JSONB(), nullable=True),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider", "provider_user_id", name="uq_user_identities_provider_uid"),
    )
    op.create_index("idx_user_identities_user_id", "user_identities", ["user_id"])


def downgrade() -> None:
    op.drop_index("idx_user_identities_user_id", table_name="user_identities")
    op.drop_table("user_identities")

    op.drop_index("uq_users_phone_active", table_name="users")
    op.execute(sa.text("DROP INDEX IF EXISTS uq_users_email_active"))

    op.drop_column("users", "profile_meta")
    op.drop_column("users", "password_updated_at")
    op.drop_column("users", "phone")
    op.drop_column("users", "email_verified_at")

    op.execute(
        sa.text(
            "UPDATE users SET email = CONCAT('deleted-', id::text, '@placeholder.local') "
            "WHERE email IS NULL"
        )
    )
    op.execute(sa.text("UPDATE users SET password_hash = '' WHERE password_hash IS NULL"))
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
    op.alter_column("users", "email", existing_type=sa.String(length=255), nullable=False)
    op.create_unique_constraint(op.f("uq_users_email"), "users", ["email"])
