from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="user")


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginBucket(Base):
    __tablename__ = "login_buckets"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class WorldSave(Base):
    __tablename__ = "world_saves"
    __table_args__ = (
        CheckConstraint("server_saved_at >= 0", name="ck_world_saved_at"),
        CheckConstraint("last_seen_at >= 0", name="ck_world_last_seen_at"),
        UniqueConstraint("user_id", name="uq_world_saves_user_id"),
        UniqueConstraint("gamezavod_id", name="uq_world_saves_gamezavod_id"),
        UniqueConstraint("public_id", name="uq_world_saves_public_id"),
    )

    player_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    gamezavod_id: Mapped[str | None] = mapped_column(String(128))
    public_id: Mapped[UUID | None]
    island_score: Mapped[int | None]
    island_card: Mapped[dict[str, int] | None] = mapped_column(JSONB)
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    data: Mapped[dict[str, object]] = mapped_column(JSONB)
    server_saved_at: Mapped[int] = mapped_column(BigInteger)
    last_seen_at: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("floor(extract(epoch FROM clock_timestamp()) * 1000)"),
    )
    protected_cells: Mapped[list[list[int]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )


class Match3ProfileRow(Base):
    __tablename__ = "match3_profiles"

    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("world_saves.player_id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict[str, object]] = mapped_column(JSONB)


class Match3RunRow(Base):
    __tablename__ = "match3_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'finished')", name="ck_match3_run_status"
        ),
        Index(
            "uq_match3_active_player",
            "player_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("world_saves.player_id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict[str, object]] = mapped_column(JSONB)


class Match3ReceiptRow(Base):
    __tablename__ = "match3_receipts"

    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("world_saves.player_id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict[str, object]] = mapped_column(JSONB)
