from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


DEFAULT_CONFIG_PATH = Path("bb_config.json")


@dataclass(frozen=True)
class AppConfig:
    needs_grading_url: str
    cookie: str
    default_output_root: Path
    include_non_counting_attempts: bool
    latest_attempt_only: bool
    request_timeout_seconds: int


def load_config(path: Path) -> AppConfig:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Config file not found: {path}. Copy bb_config.example.json to bb_config.json and fill it in."
        ) from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Config file is not valid JSON: {path} ({exc})") from exc

    needs_grading_url = str(raw.get("needs_grading_url", "")).strip()
    cookie = str(raw.get("cookie", "")).strip()
    default_output_root = str(raw.get("default_output_root", "submit")).strip()
    if not needs_grading_url:
        raise ValueError("Config field 'needs_grading_url' is required.")
    if not cookie:
        raise ValueError("Config field 'cookie' is required.")
    if not default_output_root:
        raise ValueError("Config field 'default_output_root' must not be empty.")

    timeout = int(raw.get("request_timeout_seconds", 30))
    if timeout <= 0:
        raise ValueError("Config field 'request_timeout_seconds' must be positive.")

    return AppConfig(
        needs_grading_url=needs_grading_url,
        cookie=cookie,
        default_output_root=Path(default_output_root),
        include_non_counting_attempts=bool(
            raw.get("include_non_counting_attempts", False)
        ),
        latest_attempt_only=bool(raw.get("latest_attempt_only", True)),
        request_timeout_seconds=timeout,
    )
