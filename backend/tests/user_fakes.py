"""In-memory UserStore for API/agent/monitor tests."""

import itertools
import uuid
from datetime import UTC, datetime

from app.repositories.users import DuplicateEmailError, UserRecord
from app.schemas.alert import AlertRecord, AlertRuleSpec


class InMemoryUserStore:
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, UserRecord] = {}
        self.watch: dict[uuid.UUID, list[str]] = {}
        self.alerts: dict[int, AlertRecord] = {}
        self._ids = itertools.count(1)

    async def create_user(
        self, email: str, hashed_password: str, full_name: str | None
    ) -> UserRecord:
        if any(u.email == email.lower() for u in self.users.values()):
            raise DuplicateEmailError(email)
        u = UserRecord(
            id=uuid.uuid4(),
            email=email.lower(),
            full_name=full_name,
            hashed_password=hashed_password,
        )
        self.users[u.id] = u
        return u

    async def get_user_by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.users.values() if u.email == email.lower()), None)

    async def get_user(self, user_id: uuid.UUID) -> UserRecord | None:
        return self.users.get(user_id)

    async def watchlist(self, user_id: uuid.UUID) -> list[str]:
        return list(self.watch.get(user_id, []))

    async def add_to_watchlist(self, user_id: uuid.UUID, symbol: str) -> None:
        wl = self.watch.setdefault(user_id, [])
        if symbol not in wl:
            wl.append(symbol)

    async def remove_from_watchlist(self, user_id: uuid.UUID, symbol: str) -> bool:
        wl = self.watch.get(user_id, [])
        if symbol in wl:
            wl.remove(symbol)
            return True
        return False

    async def all_watchlist_symbols(self) -> list[str]:
        return sorted({s for wl in self.watch.values() for s in wl})

    async def create_alert(self, user_id: uuid.UUID, rule: AlertRuleSpec) -> AlertRecord:
        rec = AlertRecord(
            id=next(self._ids), user_id=str(user_id), rule=rule, created_at=datetime.now(UTC)
        )
        self.alerts[rec.id] = rec
        return rec

    async def list_alerts(self, user_id: uuid.UUID) -> list[AlertRecord]:
        return [a for a in reversed(self.alerts.values()) if a.user_id == str(user_id)]

    async def delete_alert(self, user_id: uuid.UUID, alert_id: int) -> bool:
        a = self.alerts.get(alert_id)
        if a and a.user_id == str(user_id):
            del self.alerts[alert_id]
            return True
        return False

    async def active_alerts(self) -> list[AlertRecord]:
        return [a for a in self.alerts.values() if a.is_active]

    async def mark_triggered(self, alert_id: int, at: datetime) -> None:
        a = self.alerts[alert_id]
        self.alerts[alert_id] = a.model_copy(update={"last_triggered_at": at})
