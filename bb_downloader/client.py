from __future__ import annotations

import html
import re
from collections import defaultdict
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlencode, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .config import AppConfig
from .models import Attempt, GradingItem, SubmissionFile

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/123.0.0.0 Safari/537.36"
)

INVALID_PATH_CHARS = re.compile(r'[<>:"/\\|?*]+')
ATTEMPT_LABEL_PATTERNS = (
    re.compile(
        r"^(?P<name>.*?)\s*\(尝试\s*(?P<num>\d+)\s*，\s*共\s*(?P<total>\d+)\s*个\)$"
    ),
    re.compile(
        r"^(?P<name>.*?)\s*\(Attempt\s*(?P<num>\d+)\s*of\s*(?P<total>\d+)\s*\)$",
        re.IGNORECASE,
    ),
)
ATTEMPT_PROGRESS_PATTERNS = (
    re.compile(r"尝试\s*(?P<num>\d+)\s*，\s*共\s*(?P<total>\d+)\s*个"),
    re.compile(r"Attempt\s*(?P<num>\d+)\s*of\s*(?P<total>\d+)", re.IGNORECASE),
)


class BlackboardAuthError(RuntimeError):
    """Raised when the Blackboard session appears to be invalid."""


def strip_fragment(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    return parsed._replace(fragment="").geturl()


def with_query_updates(raw_url: str, **updates: str | None) -> str:
    parsed = urlparse(strip_fragment(raw_url))
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    for key, value in updates.items():
        if value is None:
            query.pop(key, None)
        else:
            query[key] = value
    return parsed._replace(query=urlencode(query)).geturl()


def sanitize_path_component(value: str) -> str:
    cleaned = INVALID_PATH_CHARS.sub("_", value).strip().rstrip(".")
    return cleaned or "unnamed"


def parse_item_name(cell) -> str:
    value_span = cell.find("span", class_="table-data-cell-value")
    if value_span is None:
        return cell.get_text(" ", strip=True)

    for child in value_span.contents:
        if isinstance(child, str):
            text = child.strip()
            if text:
                return text
    return value_span.get_text(" ", strip=True)


def parse_value_cell(cell) -> str:
    value_span = cell.find("span", class_="table-data-cell-value")
    if value_span is None:
        return cell.get_text(" ", strip=True)
    return value_span.get_text(" ", strip=True)


def parse_student_label(student_label: str) -> tuple[str, int | None, int | None]:
    stripped = student_label.strip()
    for pattern in ATTEMPT_LABEL_PATTERNS:
        match = pattern.match(stripped)
        if match is None:
            continue

        name = match.group("name").strip()
        attempt_number = match.group("num")
        attempt_total = match.group("total")
        return (
            name,
            int(attempt_number) if attempt_number else None,
            int(attempt_total) if attempt_total else None,
        )

    return stripped, None, None


def parse_attempt_progress_text(text: str) -> tuple[int | None, int | None]:
    for pattern in ATTEMPT_PROGRESS_PATTERNS:
        match = pattern.search(text)
        if match is None:
            continue
        return int(match.group("num")), int(match.group("total"))
    return None, None


def summarize_grading_items(attempts: list[Attempt]) -> list[GradingItem]:
    grouped: dict[tuple[str, str], list[Attempt]] = defaultdict(list)
    for attempt in attempts:
        grouped[(attempt.item_id, attempt.item_name)].append(attempt)

    items = [
        GradingItem(
            item_id=item_id,
            item_name=item_name,
            attempt_count=len(item_attempts),
            latest_attempt_count=sum(
                1 for attempt in item_attempts if attempt.is_latest_attempt
            ),
        )
        for (item_id, item_name), item_attempts in grouped.items()
    ]
    items.sort(key=lambda item: item.item_name.casefold())
    return items


def extract_item_id(row, fallback_item_id: str = "") -> str:
    context = row.select_one(".contextMenuContainer")
    if context is None:
        return fallback_item_id

    raw = context.get("bb:contextparameters", "")
    item_id = parse_qs(raw).get("itemId", [""])[0]
    return item_id or fallback_item_id


class BlackboardClient:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.base_needs_grading_url = strip_fragment(config.needs_grading_url)
        self.parsed_url = urlparse(self.base_needs_grading_url)
        self.base_url = f"{self.parsed_url.scheme}://{self.parsed_url.netloc}"
        self.course_id = parse_qs(self.parsed_url.query).get("course_id", [""])[0]
        if not self.course_id:
            raise ValueError("Could not find course_id in needs_grading_url.")

        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({"User-Agent": USER_AGENT})

        parsed_cookie = SimpleCookie()
        parsed_cookie.load(config.cookie)
        for key, morsel in parsed_cookie.items():
            self.session.cookies.set(key, morsel.value)

    def build_needs_grading_url(
        self,
        *,
        item_id: str | None = None,
        include_non_counting_attempts: bool | None = None,
    ) -> str:
        include_non_counting = (
            self.config.include_non_counting_attempts
            if include_non_counting_attempts is None
            else include_non_counting_attempts
        )
        return with_query_updates(
            self.base_needs_grading_url,
            itemFilter=item_id,
            editPaging="false",
            showAll="true",
            startIndex="0",
            showNonCountingAttempts="true" if include_non_counting else None,
        )

    def get_soup(self, target_url: str) -> BeautifulSoup:
        response = self.session.get(
            target_url, timeout=self.config.request_timeout_seconds
        )
        response.raise_for_status()

        login_markers = ("登录", "sign in", "login")
        title_match = re.search(r"<title>(.*?)</title>", response.text, re.I | re.S)
        title_text = title_match.group(1).strip() if title_match else ""
        if any(marker.lower() in title_text.lower() for marker in login_markers):
            raise BlackboardAuthError(
                "The Blackboard session appears to be invalid. Refresh the cookie in bb_config.json."
            )
        return BeautifulSoup(response.text, "html.parser")

    def collect_attempts(
        self,
        *,
        item_id: str | None = None,
        include_non_counting_attempts: bool | None = None,
    ) -> list[Attempt]:
        attempts: list[Attempt] = []
        seen_urls: set[str] = set()
        fallback_item_id = item_id or ""
        next_url = self.build_needs_grading_url(
            item_id=item_id,
            include_non_counting_attempts=include_non_counting_attempts,
        )

        while next_url and next_url not in seen_urls:
            seen_urls.add(next_url)
            soup = self.get_soup(next_url)

            for row in soup.select('tr[id^="listContainer_row"]'):
                attempt_link = row.select_one("a.gradeAttempt[attemptid]")
                if attempt_link is None:
                    continue

                cells = row.find_all(["td", "th"], recursive=False)
                if len(cells) < 5:
                    continue

                student_label = attempt_link.get_text(" ", strip=True)
                student_name, attempt_number, attempt_total = parse_student_label(
                    student_label
                )
                attempts.append(
                    Attempt(
                        attempt_id=attempt_link.get("attemptid", "").strip(),
                        group_attempt_id=attempt_link.get("groupattemptid", "").strip(),
                        item_id=extract_item_id(row, fallback_item_id),
                        item_name=parse_item_name(cells[1]),
                        student_label=student_label,
                        student_name=student_name,
                        submit_date=parse_value_cell(cells[3]),
                        due_date=parse_value_cell(cells[4]),
                        detail_title=(
                            attempt_link.get("title")
                            or attempt_link.get("aria-label")
                            or student_label
                        ),
                        attempt_number=attempt_number,
                        attempt_total=attempt_total,
                        is_latest_attempt=(
                            attempt_number is None
                            or attempt_total is None
                            or attempt_number == attempt_total
                        ),
                    )
                )

            next_link = soup.select_one("a#listContainer_nextpage_bot[href]")
            if next_link is None:
                next_link = soup.select_one("a#listContainer_nextpage_top[href]")
            next_url = (
                urljoin(self.base_url, html.unescape(next_link["href"]))
                if next_link is not None
                else ""
            )

        return attempts

    def list_grading_items(
        self, *, include_non_counting_attempts: bool | None = None
    ) -> list[GradingItem]:
        attempts = self.collect_attempts(
            include_non_counting_attempts=include_non_counting_attempts
        )
        return summarize_grading_items(attempts)

    def build_attempt_url(self, attempt: Attempt) -> str:
        params = {
            "course_id": self.course_id,
            "source": "cp_gradebook_needs_grading",
            "cancelGradeUrl": (
                f"/webapps/gradebook/do/instructor/viewNeedsGrading?course_id={self.course_id}"
            ),
            "mode": "invokeFromNeedsGrading",
            "viewInfo": "需要评分",
            "attemptId": attempt.attempt_id,
            "groupAttemptId": attempt.group_attempt_id,
        }
        return (
            f"{self.base_url}/webapps/gradebook/do/instructor/performGrading?"
            f"{urlencode(params)}"
        )

    def collect_submission_files(self, attempt: Attempt) -> list[SubmissionFile]:
        soup = self.get_soup(self.build_attempt_url(attempt))
        current_attempt_number = None
        current_attempt_total = None
        for text in soup.stripped_strings:
            current_attempt_number, current_attempt_total = parse_attempt_progress_text(
                text
            )
            if current_attempt_number is not None:
                break

        if (
            attempt.attempt_number is not None
            and current_attempt_number is not None
            and current_attempt_number != attempt.attempt_number
        ):
            raise RuntimeError(
                f"Attempt mismatch for {attempt.student_label}: "
                f"page shows attempt {current_attempt_number} of {current_attempt_total}."
            )

        files: list[SubmissionFile] = []
        for item in soup.select("#currentAttempt_submissionList li"):
            download_button = item.select_one("a.dwnldBtn[href]")
            if download_button is None:
                continue

            attachment = item.select_one("a.attachment")
            filename = (
                attachment.get_text(" ", strip=True)
                if attachment is not None
                else "submission.bin"
            )
            files.append(
                SubmissionFile(
                    filename=filename,
                    download_url=urljoin(
                        self.base_url, html.unescape(download_button["href"])
                    ),
                )
            )

        return files

    def download_file(
        self,
        file_info: SubmissionFile,
        target_path: Path,
        *,
        overwrite: bool,
    ) -> str:
        if target_path.exists() and not overwrite:
            return "skipped_existing"

        target_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = target_path.with_name(target_path.name + ".part")
        with self.session.get(
            file_info.download_url,
            stream=True,
            timeout=max(self.config.request_timeout_seconds, 60),
        ) as response:
            response.raise_for_status()
            with temp_path.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 128):
                    if chunk:
                        handle.write(chunk)

        temp_path.replace(target_path)
        return "downloaded"
