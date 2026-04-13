from __future__ import annotations

import argparse
import csv
from pathlib import Path

import requests

from . import __version__
from .client import (
    BlackboardAuthError,
    BlackboardClient,
    sanitize_path_component,
    summarize_grading_items,
)
from .config import DEFAULT_CONFIG_PATH, load_config
from .models import Attempt, GradingItem


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="blackboard-downloader",
        description="Interactive Blackboard Needs Grading downloader."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to the config JSON file.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    add_filter_overrides(parser)
    add_attempt_mode_overrides(parser)

    subparsers = parser.add_subparsers(dest="command")
    list_parser = subparsers.add_parser("list-items", help="List grading items and exit.")
    add_filter_overrides(list_parser)

    download_parser = subparsers.add_parser(
        "download", help="Download selected grading items without prompts."
    )
    add_filter_overrides(download_parser)
    add_attempt_mode_overrides(download_parser)
    download_parser.add_argument(
        "--item",
        action="append",
        dest="items",
        default=[],
        help="Item selector. Accepts Blackboard item IDs, exact names, or numeric indices from list-items.",
    )
    download_parser.add_argument(
        "--all-items",
        action="store_true",
        help="Download every grading item shown in the current course.",
    )
    download_parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Base output directory. When multiple items are selected, each item gets a subdirectory.",
    )
    download_parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing files.",
    )
    download_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the download plan without writing files.",
    )
    return parser


def add_filter_overrides(parser: argparse.ArgumentParser) -> None:
    include_group = parser.add_mutually_exclusive_group()
    include_group.add_argument(
        "--include-non-counting",
        action="store_true",
        help="Include attempts hidden behind 'show non-counting attempts'.",
    )
    include_group.add_argument(
        "--exclude-non-counting",
        action="store_true",
        help="Exclude non-counting attempts even if config enables them.",
    )


def add_attempt_mode_overrides(parser: argparse.ArgumentParser) -> None:
    attempt_group = parser.add_mutually_exclusive_group()
    attempt_group.add_argument(
        "--latest-only",
        action="store_true",
        help="Only download latest attempts when multiple attempts exist.",
    )
    attempt_group.add_argument(
        "--all-attempts",
        action="store_true",
        help="Download every pending attempt, including older attempts.",
    )


def resolve_include_non_counting(args, config_value: bool) -> bool:
    if args.include_non_counting:
        return True
    if args.exclude_non_counting:
        return False
    return config_value


def resolve_latest_only(args, config_value: bool) -> bool:
    if args.latest_only:
        return True
    if args.all_attempts:
        return False
    return config_value


def print_items(items: list[GradingItem]) -> None:
    print("Available grading items:")
    for index, item in enumerate(items, start=1):
        print(
            f"[{index}] {item.item_name} | item_id={item.item_id} | "
            f"pending={item.attempt_count} | latest_only={item.latest_attempt_count}"
        )


def parse_index_selection(raw: str, max_index: int) -> list[int]:
    cleaned = raw.strip().lower()
    if not cleaned or cleaned == "all":
        return list(range(1, max_index + 1))

    selected: set[int] = set()
    for part in cleaned.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_text, end_text = part.split("-", 1)
            start = int(start_text)
            end = int(end_text)
            if start > end:
                start, end = end, start
            for value in range(start, end + 1):
                if not 1 <= value <= max_index:
                    raise ValueError(f"Index out of range: {value}")
                selected.add(value)
            continue

        value = int(part)
        if not 1 <= value <= max_index:
            raise ValueError(f"Index out of range: {value}")
        selected.add(value)

    return sorted(selected)


def prompt_item_selection(items: list[GradingItem]) -> list[GradingItem]:
    while True:
        raw = input("Select items by number/range (e.g. 1,3-4 or all) [all]: ").strip()
        try:
            indices = parse_index_selection(raw or "all", len(items))
        except ValueError as exc:
            print(f"Invalid selection: {exc}")
            continue
        return [items[index - 1] for index in indices]


def prompt_output_dir(default_dir: Path, label: str) -> Path:
    raw = input(f"Output directory for {label} [{default_dir}]: ").strip()
    return Path(raw) if raw else default_dir


def resolve_download_targets(
    selected_items: list[GradingItem],
    *,
    root_output_dir: Path,
    interactive: bool,
) -> dict[str, Path]:
    targets: dict[str, Path] = {}
    for item in selected_items:
        if not interactive and len(selected_items) == 1:
            default_dir = root_output_dir
        else:
            default_dir = root_output_dir / sanitize_path_component(item.item_name)
        targets[item.item_id] = (
            prompt_output_dir(default_dir, item.item_name)
            if interactive
            else default_dir
        )
    return targets


def build_attempt_directory_name(attempt: Attempt) -> str:
    parts: list[str] = []
    if attempt.attempt_number is not None:
        parts.append(f"attempt_{attempt.attempt_number:02d}")
    parts.append(attempt.attempt_id)
    return sanitize_path_component("__".join(parts))


def reserve_download_path(
    target_dir: Path,
    source_filename: str,
    reserved_names: set[str],
) -> Path:
    sanitized_name = sanitize_path_component(Path(source_filename).name)
    suffix = "".join(Path(sanitized_name).suffixes)
    stem = sanitized_name[: -len(suffix)] if suffix else sanitized_name
    candidate_name = sanitized_name
    index = 2

    while candidate_name.casefold() in reserved_names:
        candidate_name = f"{stem}__{index}{suffix}"
        index += 1

    reserved_names.add(candidate_name.casefold())
    return target_dir / candidate_name


def filter_attempts(
    attempts: list[Attempt],
    selected_items: list[GradingItem],
    *,
    latest_only: bool,
) -> dict[str, list[Attempt]]:
    allowed_ids = {item.item_id for item in selected_items}
    grouped: dict[str, list[Attempt]] = {item.item_id: [] for item in selected_items}
    for attempt in attempts:
        if attempt.item_id not in allowed_ids:
            continue
        if latest_only and not attempt.is_latest_attempt:
            continue
        grouped[attempt.item_id].append(attempt)
    return grouped


def iter_manifest_rows(
    client: BlackboardClient,
    attempts: list[Attempt],
    *,
    output_dir: Path,
    overwrite: bool,
    dry_run: bool,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    rows: list[dict[str, str]] = []
    summary = {"attempts": 0, "files": 0, "downloaded": 0, "skipped": 0, "empty": 0}

    for index, attempt in enumerate(attempts, start=1):
        summary["attempts"] += 1
        print(
            f"[{index}/{len(attempts)}] {attempt.student_label} "
            f"({attempt.attempt_id})"
        )

        try:
            files = client.collect_submission_files(attempt)
        except (requests.RequestException, RuntimeError) as exc:
            print(f"  failed to open attempt page: {exc}")
            rows.append(
                {
                    "item_id": attempt.item_id,
                    "item_name": attempt.item_name,
                    "student_label": attempt.student_label,
                    "student_name": attempt.student_name,
                    "attempt_id": attempt.attempt_id,
                    "attempt_number": str(attempt.attempt_number or ""),
                    "attempt_total": str(attempt.attempt_total or ""),
                    "is_latest_attempt": str(attempt.is_latest_attempt),
                    "submit_date": attempt.submit_date,
                    "due_date": attempt.due_date,
                    "filename": "",
                    "status": f"attempt_error: {exc}",
                    "local_path": "",
                }
            )
            continue

        if not files:
            summary["empty"] += 1
            print("  no downloadable files found")
            rows.append(
                {
                    "item_id": attempt.item_id,
                    "item_name": attempt.item_name,
                    "student_label": attempt.student_label,
                    "student_name": attempt.student_name,
                    "attempt_id": attempt.attempt_id,
                    "attempt_number": str(attempt.attempt_number or ""),
                    "attempt_total": str(attempt.attempt_total or ""),
                    "is_latest_attempt": str(attempt.is_latest_attempt),
                    "submit_date": attempt.submit_date,
                    "due_date": attempt.due_date,
                    "filename": "",
                    "status": "no_files",
                    "local_path": "",
                }
            )
            continue

        student_dir = output_dir / sanitize_path_component(attempt.student_name)
        attempt_dir = student_dir / build_attempt_directory_name(attempt)
        reserved_names: set[str] = set()

        for file_info in files:
            summary["files"] += 1
            target_path = reserve_download_path(
                attempt_dir,
                file_info.filename,
                reserved_names,
            )
            filename = target_path.name

            if dry_run:
                status = "planned"
            else:
                try:
                    status = client.download_file(
                        file_info,
                        target_path,
                        overwrite=overwrite,
                    )
                except (requests.RequestException, OSError) as exc:
                    status = f"download_error: {exc}"

            if status == "downloaded":
                summary["downloaded"] += 1
            elif status == "skipped_existing":
                summary["skipped"] += 1

            print(f"  {status}: {target_path}")
            rows.append(
                {
                    "item_id": attempt.item_id,
                    "item_name": attempt.item_name,
                    "student_label": attempt.student_label,
                    "student_name": attempt.student_name,
                    "attempt_id": attempt.attempt_id,
                    "attempt_number": str(attempt.attempt_number or ""),
                    "attempt_total": str(attempt.attempt_total or ""),
                    "is_latest_attempt": str(attempt.is_latest_attempt),
                    "submit_date": attempt.submit_date,
                    "due_date": attempt.due_date,
                    "filename": filename,
                    "status": status,
                    "local_path": str(target_path),
                }
            )

    return rows, summary


def write_manifest(output_dir: Path, rows: list[dict[str, str]]) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "download_manifest.csv"
    fieldnames = [
        "item_id",
        "item_name",
        "student_label",
        "student_name",
        "attempt_id",
        "attempt_number",
        "attempt_total",
        "is_latest_attempt",
        "submit_date",
        "due_date",
        "filename",
        "status",
        "local_path",
    ]
    with manifest_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return manifest_path


def download_selected_items(
    client: BlackboardClient,
    selected_items: list[GradingItem],
    attempts: list[Attempt],
    *,
    latest_only: bool,
    overwrite: bool,
    dry_run: bool,
    output_targets: dict[str, Path],
) -> int:
    grouped_attempts = filter_attempts(
        attempts, selected_items, latest_only=latest_only
    )

    for item in selected_items:
        item_attempts = grouped_attempts[item.item_id]
        target_dir = output_targets[item.item_id]
        print()
        print(
            f"Downloading {item.item_name} -> {target_dir} "
            f"({len(item_attempts)} attempts)"
        )
        rows, summary = iter_manifest_rows(
            client,
            item_attempts,
            output_dir=target_dir,
            overwrite=overwrite,
            dry_run=dry_run,
        )
        manifest_path = write_manifest(target_dir, rows)
        print(
            "Summary: "
            f"attempts={summary['attempts']}, "
            f"files={summary['files']}, "
            f"downloaded={summary['downloaded']}, "
            f"skipped_existing={summary['skipped']}, "
            f"no_files={summary['empty']}"
        )
        print(f"Manifest: {manifest_path}")

    return 0


def resolve_noninteractive_items(
    selectors: list[str],
    items: list[GradingItem],
) -> list[GradingItem]:
    by_id = {item.item_id: item for item in items}
    by_name: dict[str, list[GradingItem]] = {}
    for item in items:
        by_name.setdefault(item.item_name.casefold(), []).append(item)
    selected: list[GradingItem] = []
    seen_ids: set[str] = set()

    for selector in selectors:
        selector = selector.strip()
        if not selector:
            continue
        if selector.isdigit():
            index = int(selector)
            if not 1 <= index <= len(items):
                raise ValueError(f"Item index out of range: {selector}")
            item = items[index - 1]
        elif selector in by_id:
            item = by_id[selector]
        elif selector.casefold() in by_name:
            matches = by_name[selector.casefold()]
            if len(matches) > 1:
                raise ValueError(
                    f"Ambiguous item selector by name: {selector}. "
                    "Use an item_id or numeric index instead."
                )
            item = matches[0]
        else:
            raise ValueError(f"Unknown item selector: {selector}")

        if item.item_id not in seen_ids:
            selected.append(item)
            seen_ids.add(item.item_id)

    return selected


def run_interactive(
    client: BlackboardClient,
    attempts: list[Attempt],
    items: list[GradingItem],
    *,
    include_non_counting: bool,
    latest_only: bool,
) -> int:
    if not items:
        print("No grading items found.")
        return 0

    print_items(items)
    print()
    print(
        f"include_non_counting_attempts={include_non_counting}, "
        f"latest_only={latest_only}"
    )
    selected_items = prompt_item_selection(items)
    output_targets = resolve_download_targets(
        selected_items,
        root_output_dir=client.config.default_output_root,
        interactive=True,
    )
    overwrite_raw = input("Overwrite existing files? [y/N]: ").strip().lower()
    dry_run_raw = input("Dry run only? [y/N]: ").strip().lower()

    return download_selected_items(
        client,
        selected_items,
        attempts,
        latest_only=latest_only,
        overwrite=overwrite_raw in {"y", "yes"},
        dry_run=dry_run_raw in {"y", "yes"},
        output_targets=output_targets,
    )


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    try:
        config = load_config(args.config)
    except (OSError, ValueError) as exc:
        print(f"Failed to load config: {exc}")
        return 1

    include_non_counting = resolve_include_non_counting(
        args, config.include_non_counting_attempts
    )
    latest_only = resolve_latest_only(args, config.latest_attempt_only)

    try:
        client = BlackboardClient(config)
        attempts = client.collect_attempts(
            include_non_counting_attempts=include_non_counting
        )
        items = summarize_grading_items(attempts)
    except (BlackboardAuthError, requests.RequestException, ValueError) as exc:
        print(f"Failed to initialize Blackboard client: {exc}")
        return 1

    if args.command == "list-items":
        print_items(items)
        return 0

    if args.command == "download":
        if not items:
            print("No grading items found.")
            return 0

        if args.all_items:
            selected_items = items
        else:
            try:
                selected_items = resolve_noninteractive_items(args.items, items)
            except ValueError as exc:
                print(exc)
                return 1

        if not selected_items:
            print("No items selected. Use --item or --all-items.")
            return 1

        root_output_dir = args.output_dir or config.default_output_root
        output_targets = resolve_download_targets(
            selected_items,
            root_output_dir=root_output_dir,
            interactive=False,
        )
        return download_selected_items(
            client,
            selected_items,
            attempts,
            latest_only=latest_only,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
            output_targets=output_targets,
        )

    return run_interactive(
        client,
        attempts,
        items,
        include_non_counting=include_non_counting,
        latest_only=latest_only,
    )
