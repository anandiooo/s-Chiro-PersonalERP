"""Automation package (Phase 6): scheduler, jobs, notifiers.

Wires the scheduled jobs from configuration. Disabled by default: automation is
opt-in because it can send messages unprompted, and because exactly one process
should own the schedule.
"""

from __future__ import annotations

from datetime import timedelta

from infrastructure.automation.jobs import JobRunner
from infrastructure.automation.notifier import (
    ChatNotifier,
    LogNotifier,
    Notifier,
    RecordingNotifier,
)
from infrastructure.automation.scheduler import ScheduledJob, Scheduler

__all__ = [
    "ChatNotifier",
    "JobRunner",
    "LogNotifier",
    "Notifier",
    "RecordingNotifier",
    "ScheduledJob",
    "Scheduler",
    "build_scheduler",
    "default_notifier",
]


def default_notifier() -> Notifier:
    """The notifier to use when no chat channel is configured."""
    return LogNotifier()


def build_scheduler(runner: JobRunner, *, tick_seconds: float = 30.0) -> Scheduler:
    """Register the standard jobs on a scheduler.

    Intervals are deliberately coarse (a personal system does not need
    minute-level precision), and each job's own detection logic decides whether
    there is anything worth sending.
    """
    scheduler = Scheduler(tick_seconds=tick_seconds)
    scheduler.register(
        "daily_priorities", runner.daily_priorities, interval=timedelta(hours=24)
    )
    scheduler.register(
        "deadline_reminders", runner.deadline_reminders, interval=timedelta(hours=12)
    )
    scheduler.register(
        "spending_anomalies", runner.spending_anomalies, interval=timedelta(days=1)
    )
    scheduler.register(
        "weekly_review", runner.weekly_review, interval=timedelta(days=7)
    )
    return scheduler
