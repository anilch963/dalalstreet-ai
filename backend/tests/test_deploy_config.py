"""Phase 7 deployment hooks: worker cron selection, job CLI, App Insights toggle."""

from typing import Any

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.observability import configure_azure_monitor
from app.scripts import ingest
from app.workers import settings as w


def test_all_crons_by_default() -> None:
    names = {j.coroutine.__name__ for j in w.build_cron_jobs(None)}
    assert names == {f.__name__ for f in w.WorkerSettings.functions}


def test_cron_selection_keeps_only_named_jobs() -> None:
    jobs = w.build_cron_jobs(["monitor_alerts_job"])
    assert [j.coroutine.__name__ for j in jobs] == ["monitor_alerts_job"]
    assert w.build_cron_jobs([]) == []


def test_unknown_cron_name_fails_fast() -> None:
    with pytest.raises(ValueError, match="monitor_alert"):
        w.build_cron_jobs(["monitor_alert"])


def test_worker_cron_jobs_env_is_json_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKER_CRON_JOBS", '["monitor_alerts_job"]')
    assert Settings().worker_cron_jobs == ["monitor_alerts_job"]


@pytest.mark.parametrize(
    ("job", "func", "kwargs"),
    [
        ("prices", "ingest_prices_job", {"force": False}),
        ("fii-dii", "ingest_fii_dii_job", {"force": False}),
        ("digests", "generate_digests_job", {"force": False}),
        ("fundamentals", "ingest_fundamentals_job", {}),
        ("news", "ingest_news_job", {}),
    ],
)
async def test_job_cli_dispatch(
    monkeypatch: pytest.MonkeyPatch, job: str, func: str, kwargs: dict[str, Any]
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def fake(_ctx: dict[str, Any], **kw: Any) -> dict[str, str]:
        calls.append((func, kw))
        return {"status": "ok"}

    monkeypatch.setattr(w, func, fake)
    assert await ingest.run_job({}, job, force=False) == {"status": "ok"}
    assert calls == [(func, kwargs)]


def test_azure_monitor_off_without_connection_string() -> None:
    assert configure_azure_monitor(Settings(applicationinsights_connection_string=None)) is False
    empty = Settings(applicationinsights_connection_string=SecretStr(""))
    assert configure_azure_monitor(empty) is False


def test_azure_monitor_missing_extra_is_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real_import = builtins.__import__

    def no_azure(name: str, *a: Any, **k: Any) -> Any:
        if name.startswith("azure.monitor"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_azure)
    s = Settings(applicationinsights_connection_string=SecretStr("InstrumentationKey=x"))
    assert configure_azure_monitor(s) is False
