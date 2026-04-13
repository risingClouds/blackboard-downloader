from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Attempt:
    attempt_id: str
    group_attempt_id: str
    item_id: str
    item_name: str
    student_label: str
    student_name: str
    submit_date: str
    due_date: str
    detail_title: str
    attempt_number: int | None
    attempt_total: int | None
    is_latest_attempt: bool


@dataclass(frozen=True)
class SubmissionFile:
    filename: str
    download_url: str


@dataclass(frozen=True)
class GradingItem:
    item_id: str
    item_name: str
    attempt_count: int
    latest_attempt_count: int
