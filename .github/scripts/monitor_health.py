"""Uptime check for the Monitor workflow (EN-13). Usage: monitor_health.py <site URL> <target name>

Calls <site>/api/health up to three times (a sleeping free Render instance takes about a minute
to wake, so one slow or failed answer is not an outage). The site is healthy when an attempt gets
HTTP 200 with "database": "reachable".

Writes the result to $GITHUB_OUTPUT (healthy, http_status, detail, request_id, version, commit)
for the alert step, and a short table to the job summary. Always exits 0: the workflow decides
what an outage means (open or update an alert issue, then fail the run so GitHub emails us).
Each attempt sends X-Request-ID monitor-<run>-<attempt>, which the app writes on its log lines,
so the Render log for a failed check can be found by searching for that ID.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

RUN = os.environ.get("GITHUB_RUN_ID", "local")


@dataclass
class Result:
    healthy: bool
    http_status: int
    detail: str
    request_id: str
    version: str = ""
    commit: str = ""


def check_once(url: str, request_id: str, timeout: float) -> Result:
    """One request. Never raises: any failure, however unexpected, is an unhealthy result."""
    try:
        return _check_once(url, request_id, timeout)
    except Exception as error:  # noqa: BLE001 (a crash here must still become an alert)
        return Result(False, 0, f"check failed: {type(error).__name__}: {error}"[:200], request_id)


def _check_once(url: str, request_id: str, timeout: float) -> Result:
    req = urllib.request.Request(url, headers={"X-Request-ID": request_id, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:  # noqa: S310 (our own URL)
            status, text = response.status, response.read().decode(errors="replace")
    except urllib.error.HTTPError as error:
        status, text = error.code, error.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        return Result(False, 0, f"no answer: {getattr(error, 'reason', error)}", request_id)
    try:
        body = json.loads(text)
    except ValueError:
        return Result(False, status, f"HTTP {status}, not JSON: {text[:120]!r}", request_id)
    if not isinstance(body, dict):
        return Result(False, status, f"HTTP {status}, unexpected JSON: {text[:120]!r}", request_id)
    healthy = status == 200 and body.get("database") == "reachable"
    detail = f"HTTP {status}, status {body.get('status')}, database {body.get('database')}"
    return Result(healthy, status, detail, request_id, str(body.get("version", "")), str(body.get("commit", "")))


def check(url: str, attempts: int = 3, timeout: float = 90, pause: float = 30,
          sleep: Callable[[float], None] = time.sleep) -> tuple[Result, list[Result]]:
    tries: list[Result] = []
    for attempt in range(1, attempts + 1):
        result = check_once(url, f"monitor-{RUN}-{attempt}", timeout)
        tries.append(result)
        if result.healthy:
            break
        if attempt < attempts:
            sleep(pause)
    return tries[-1], tries


def report(target: str, url: str, result: Result, tries: list[Result]) -> None:
    result.detail = " ".join(result.detail.split())  # one line, so it can't break $GITHUB_OUTPUT
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as out:
            out.write(f"healthy={'true' if result.healthy else 'false'}\n")
            out.write(f"http_status={result.http_status}\n")
            out.write(f"detail={result.detail}\n")
            out.write(f"request_id={result.request_id}\n")
            out.write(f"version={result.version}\n")
            out.write(f"commit={result.commit}\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            out.write(f"### {target}: {'healthy' if result.healthy else 'DOWN'}\n\n`{url}`\n\n")
            out.write("| Attempt | Request ID | Result |\n|---|---|---|\n")
            for number, attempt in enumerate(tries, 1):
                out.write(f"| {number} | `{attempt.request_id}` | {attempt.detail} |\n")
            if result.version:
                out.write(f"\nRunning version `{result.version}`, commit `{result.commit}`.\n")
    print(f"{target} {'healthy' if result.healthy else 'DOWN'}: {result.detail} (request {result.request_id})")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    url = argv[1].rstrip("/") + "/api/health"
    try:
        result, tries = check(url)
    except Exception as error:  # noqa: BLE001 (still report, so the alert step opens an issue)
        result = Result(False, 0, f"monitor crashed: {type(error).__name__}"[:200], f"monitor-{RUN}-0")
        tries = [result]
    report(argv[2], url, result, tries)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
