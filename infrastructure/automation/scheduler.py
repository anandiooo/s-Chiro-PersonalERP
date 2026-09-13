"""Scheduled automation (Phase 6).

The simplest reliable scheduler that works: an in-process ``asyncio`` loop that
wakes on a fixed interval and runs due jobs. No Redis, no Celery, no broker
(spec 23: "do not add Redis just for the sake of architecture"; RULE 11).

Trade-offs, stated plainly:

- jobs run inside the API process, so a restart during a job's window means that
  run is skipped, not queued. For a personal system that is the right trade;
- one process must run the scheduler, otherwise a job fires twice. ``main.py``
  starts it only when ``CHIRO_SCHEDULER_ENABLED`` is set, and the deployment docs
  say to enable it on exactly one instance;
- the scheduler calls jobs with a fresh session and never holds one open.

Event detection (what to report) is deterministic code in the domain services;
the LLM, if configured, only phrases the result (spec 24).

Spec reference: sections 23, 24, 27.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from core.logging import get_logger

logger = get_logger("chiro.scheduler")

JobFunc = Callable[[], Awaitable[Any]]


@dataclass
class ScheduledJob:
    """A named job plus when it should next run."""

    name: str
    func: JobFunc
    interval: timedelta
    next_run: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_run: datetime | None = None
    last_error: str | None = None
    runs: int = 0

    def due(self, now: datetime) -> bool:
        return now >= self.next_run


class Scheduler:
    """A tiny interval scheduler.

    Deliberately not cron: intervals plus an explicit "is it due" check keep the
    behaviour easy to reason about and easy to test (``run_due`` is called
    directly in tests instead of waiting on a timer).
    """

    def __init__(self, *, tick_seconds: float = 30.0) -> None:
        self._jobs: dict[str, ScheduledJob] = {}
        self._tick = tick_seconds
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    # ---- Registration ----
    def register(self, name: str, func: JobFunc, *, interval: timedelta) -> None:
        """Register (or replace) a job."""
        if interval <= timedelta(0):
            raise ValueError("interval must be positive")
        self._jobs[name] = ScheduledJob(name=name, func=func, interval=interval)

    def jobs(self) -> list[str]:
        return sorted(self._jobs)

    # ---- Execution ----
    async def run_job(self, name: str, *, now: datetime | None = None) -> Any:
        """Run one job immediately, recording its outcome.

        A failing job never kills the scheduler; the error is recorded on the job
        and logged (spec 16).
        """
        job = self._jobs[name]
        now = now or datetime.now(UTC)
        result: Any = None
        try:
            result = await job.func()
        except Exception as exc:  # noqa: BLE001 - isolate job failures
            job.last_error = str(exc)
            logger.exception("scheduler.job_failed", extra={"job": name})
        else:
            job.last_error = None
            job.runs += 1
            logger.info("scheduler.job_ran", extra={"job": name})
        job.last_run = now
        job.next_run = now + job.interval
        return result

    async def run_due(self, *, now: datetime | None = None) -> list[str]:
        """Run every job that is due; returns the names that ran."""
        now = now or datetime.now(UTC)
        ran: list[str] = []
        for name, job in self._jobs.items():
            if not job.due(now):
                continue
            await self.run_job(name, now=now)
            ran.append(name)
        return ran

    # ---- Lifecycle ----
    async def _loop(self) -> None:
        logger.info("scheduler.started", extra={"jobs": self.jobs()})
        while not self._stopping.is_set():
            try:
                await self.run_due()
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logger.exception("scheduler.tick_failed")
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self._tick)
            except TimeoutError:
                continue
        logger.info("scheduler.stopped")

    def start(self) -> None:
        """Start the background loop (idempotent)."""
        if self._task is not None and not self._task.done():
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        """Ask the loop to stop and wait for it to finish."""
        self._stopping.set()
        if self._task is not None:
            task, self._task = self._task, None
            try:
                await asyncio.wait_for(task, timeout=self._tick + 5)
            except (TimeoutError, asyncio.CancelledError):
                task.cancel()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()
