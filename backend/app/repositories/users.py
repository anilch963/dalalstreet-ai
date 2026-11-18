"""Users, watchlists and alert rules (Postgres). Tests use an in-memory store."""

import uuid
from datetime import datetime
from typing import Protocol

from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AlertRule, User, Watchlist, WatchlistItem
from app.schemas.alert import AlertRecord, AlertRuleSpec

DEFAULT_WATCHLIST = "My watchlist"


class DuplicateEmailError(Exception):
    pass


class UserRecord(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None = None
    hashed_password: str
    is_active: bool = True


class UserStore(Protocol):
    async def create_user(
        self, email: str, hashed_password: str, full_name: str | None
    ) -> UserRecord: ...

    async def get_user_by_email(self, email: str) -> UserRecord | None: ...

    async def get_user(self, user_id: uuid.UUID) -> UserRecord | None: ...

    async def watchlist(self, user_id: uuid.UUID) -> list[str]: ...

    async def add_to_watchlist(self, user_id: uuid.UUID, symbol: str) -> None: ...

    async def remove_from_watchlist(self, user_id: uuid.UUID, symbol: str) -> bool: ...

    async def all_watchlist_symbols(self) -> list[str]: ...

    async def create_alert(self, user_id: uuid.UUID, rule: AlertRuleSpec) -> AlertRecord: ...

    async def list_alerts(self, user_id: uuid.UUID) -> list[AlertRecord]: ...

    async def delete_alert(self, user_id: uuid.UUID, alert_id: int) -> bool: ...

    async def active_alerts(self) -> list[AlertRecord]: ...

    async def mark_triggered(self, alert_id: int, at: datetime) -> None: ...


def _user(u: User) -> UserRecord:
    return UserRecord(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        hashed_password=u.hashed_password,
        is_active=u.is_active,
    )


def _alert(a: AlertRule) -> AlertRecord:
    return AlertRecord(
        id=a.id,
        user_id=str(a.user_id),
        rule=AlertRuleSpec.model_validate(a.params),
        is_active=a.is_active,
        created_at=a.created_at,
        last_triggered_at=a.last_triggered_at,
    )


class SqlUserStore:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.sm = sessionmaker

    async def create_user(
        self, email: str, hashed_password: str, full_name: str | None
    ) -> UserRecord:
        async with self.sm() as s:
            u = User(email=email.lower(), hashed_password=hashed_password, full_name=full_name)
            s.add(u)
            try:
                await s.commit()
            except IntegrityError as exc:
                raise DuplicateEmailError(email) from exc
            return _user(u)

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        async with self.sm() as s:
            u = await s.scalar(select(User).where(User.email == email.lower()))
            return _user(u) if u else None

    async def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        async with self.sm() as s:
            u = await s.get(User, user_id)
            return _user(u) if u else None

    async def _default_watchlist(self, s: AsyncSession, user_id: uuid.UUID) -> Watchlist:
        wl = await s.scalar(
            select(Watchlist).where(
                Watchlist.user_id == user_id, Watchlist.name == DEFAULT_WATCHLIST
            )
        )
        if wl is None:
            wl = Watchlist(user_id=user_id, name=DEFAULT_WATCHLIST)
            s.add(wl)
            await s.flush()
        return wl

    async def watchlist(self, user_id: uuid.UUID) -> list[str]:
        async with self.sm() as s:
            rows = await s.scalars(
                select(WatchlistItem.symbol)
                .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
                .where(Watchlist.user_id == user_id)
                .order_by(WatchlistItem.added_at)
            )
            return list(dict.fromkeys(rows.all()))

    async def add_to_watchlist(self, user_id: uuid.UUID, symbol: str) -> None:
        async with self.sm() as s:
            wl = await self._default_watchlist(s, user_id)
            exists = await s.scalar(
                select(WatchlistItem.id).where(
                    WatchlistItem.watchlist_id == wl.id, WatchlistItem.symbol == symbol
                )
            )
            if not exists:
                s.add(WatchlistItem(watchlist_id=wl.id, symbol=symbol))
            await s.commit()

    async def remove_from_watchlist(self, user_id: uuid.UUID, symbol: str) -> bool:
        async with self.sm() as s:
            ids = select(Watchlist.id).where(Watchlist.user_id == user_id)
            res = await s.execute(
                delete(WatchlistItem).where(
                    WatchlistItem.watchlist_id.in_(ids), WatchlistItem.symbol == symbol
                )
            )
            await s.commit()
            return bool(res.rowcount)  # type: ignore[attr-defined]

    async def all_watchlist_symbols(self) -> list[str]:
        async with self.sm() as s:
            return sorted(set((await s.scalars(select(WatchlistItem.symbol))).all()))

    async def create_alert(self, user_id: uuid.UUID, rule: AlertRuleSpec) -> AlertRecord:
        async with self.sm() as s:
            a = AlertRule(
                user_id=user_id,
                symbol=rule.symbol,
                rule_type=rule.condition.type,
                params=rule.model_dump(mode="json"),
                description=rule.description,
            )
            s.add(a)
            await s.commit()
            await s.refresh(a)
            return _alert(a)

    async def list_alerts(self, user_id: uuid.UUID) -> list[AlertRecord]:
        async with self.sm() as s:
            rows = await s.scalars(
                select(AlertRule).where(AlertRule.user_id == user_id).order_by(AlertRule.id.desc())
            )
            return [_alert(a) for a in rows.all()]

    async def delete_alert(self, user_id: uuid.UUID, alert_id: int) -> bool:
        async with self.sm() as s:
            res = await s.execute(
                delete(AlertRule).where(AlertRule.id == alert_id, AlertRule.user_id == user_id)
            )
            await s.commit()
            return bool(res.rowcount)  # type: ignore[attr-defined]

    async def active_alerts(self) -> list[AlertRecord]:
        async with self.sm() as s:
            rows = await s.scalars(select(AlertRule).where(AlertRule.is_active.is_(True)))
            return [_alert(a) for a in rows.all()]

    async def mark_triggered(self, alert_id: int, at: datetime) -> None:
        async with self.sm() as s:
            await s.execute(
                update(AlertRule).where(AlertRule.id == alert_id).values(last_triggered_at=at)
            )
            await s.commit()
