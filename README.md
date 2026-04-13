# Blackboard Downloader

[中文说明](README.zh-CN.md)

A small Python CLI for downloading Blackboard submissions from the **Needs Grading** page. It is designed for TA or instructor workflows at **ShanghaiTech University**, where Blackboard exposes pending submissions through the grading interface and attachments often need to be pulled into local folders quickly.

## Features

- Lists grading items visible on the Blackboard **Needs Grading** page.
- Supports interactive selection or scripted batch downloads.
- Downloads only the latest attempt by default, with an option to include all attempts.
- Optionally includes non-counting attempts.
- Writes a `download_manifest.csv` file for each selected grading item.
- Organizes output by student and attempt.

## Project Layout

```text
.
├── bb_downloader/          # package source
├── tests/                  # standard-library unit tests
├── bb_config.example.json  # config template
├── download_submissions.py # compatibility launcher
├── pyproject.toml          # package metadata / CLI entry point
└── README.md               # default English documentation
```

## Requirements

- Python 3.10+
- A valid Blackboard session cookie
- Access to the course's **Needs Grading** page

## Installation

Install dependencies directly:

```bash
pip install -r requirements.txt
```

## Configuration

Then edit `bb_config.json`:

```json
{
  "needs_grading_url": "https://elearning.example.edu.cn:8443/webapps/gradebook/do/instructor/viewNeedsGrading?...&course_id=_COURSE_ID_&sortDir=ASCENDING",
  "cookie": "JSESSIONID=...; session_id=...; s_session_id=...; web_client_cache_guid=...",
  "default_output_root": "submit",
  "include_non_counting_attempts": true,
  "latest_attempt_only": true,
  "request_timeout_seconds": 30
}
```

### Config Fields

- `needs_grading_url`: Full Blackboard **Needs Grading** page URL for the course.
- `cookie`: Cookie header copied from a logged-in Blackboard browser session.
- `default_output_root`: Base directory for downloads.
- `include_non_counting_attempts`: Whether to include non-counting attempts by default.
- `latest_attempt_only`: Whether to download only the latest attempt by default.
- `request_timeout_seconds`: HTTP timeout in seconds.

`bb_config.json` is ignored by Git because it contains sensitive session data.

## Usage

```bash
python download_submissions.py --help
```

### List Grading Items

```bash
python download_submissions.py list-items
```

### Interactive Download

```bash
python download_submissions.py
```

### Download Specific Items

By index:

```bash
python download_submissions.py download --item 1 --item 3
```

By Blackboard item ID:

```bash
python download_submissions.py download --item _12345_1
```

By exact item name:

```bash
python download_submissions.py download --item "Quiz 1"
```

### Download All Visible Items

```bash
python download_submissions.py download --all-items
```
