"""EN-13: the uptime check behind the Monitor workflow (.github/scripts/monitor_health.py)."""

from __future__ import annotations

import http.client
import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "monitor_health.py"
spec = importlib.util.spec_from_file_location("monitor_health", SCRIPT)
assert spec and spec.loader
monitor = importlib.util.module_from_spec(spec)
sys.modules["monitor_health"] = monitor  # dataclasses look their module up here
spec.loader.exec_module(monitor)


class FakeSite:
    """Answers /api/health with the next queued (status, body) pair; repeats the last one."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.request_ids: list[str] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                fake.request_ids.append(self.headers.get("X-Request-ID", ""))
                status, body = fake.answers.pop(0) if len(fake.answers) > 1 else fake.answers[0]
                data = body if isinstance(body, str) else json.dumps(body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data.encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/api/health"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


OK = (200, {"status": "ok", "version": "1.0.0", "commit": "abc1234", "database": "reachable"})
DEGRADED = (503, {"status": "degraded", "version": "1.0.0", "commit": "abc1234", "database": "unreachable"})


@pytest.fixture
def site_factory():
    sites = []

    def make(*answers):
        site = FakeSite(answers)
        sites.append(site)
        return site

    yield make
    for site in sites:
        site.close()


def no_sleep(seconds):
    pass


def test_a_healthy_site_passes_on_the_first_try(site_factory):
    site = site_factory(OK)

    result, tries = monitor.check(site.url, sleep=no_sleep)

    assert result.healthy and len(tries) == 1
    assert (result.version, result.commit) == ("1.0.0", "abc1234")
    assert site.request_ids[0].startswith("monitor-")


def test_one_slow_start_is_not_an_outage(site_factory):
    site = site_factory((502, "<html>waking up</html>"), OK)

    result, tries = monitor.check(site.url, sleep=no_sleep)

    assert result.healthy
    assert [t.healthy for t in tries] == [False, True]
    assert "not JSON" in tries[0].detail


def test_three_failures_are_an_outage(site_factory):
    site = site_factory(DEGRADED)
    pauses = []

    result, tries = monitor.check(site.url, sleep=pauses.append)

    assert not result.healthy
    assert len(tries) == 3 and pauses == [30, 30]
    assert result.detail == "HTTP 503, status degraded, database unreachable"
    assert len(set(site.request_ids)) == 3  # each attempt can be found in the logs on its own


def test_no_answer_at_all_is_an_outage():
    result, _ = monitor.check("http://127.0.0.1:9/api/health", attempts=1, timeout=2, sleep=no_sleep)

    assert not result.healthy
    assert result.http_status == 0
    assert result.detail.startswith("no answer")


def test_the_result_is_written_for_the_alert_step_and_the_summary(site_factory, tmp_path, monkeypatch):
    site = site_factory(DEGRADED)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    result, tries = monitor.check(site.url, attempts=2, sleep=no_sleep)

    monitor.report("production", site.url, result, tries)

    outputs = dict(line.split("=", 1) for line in (tmp_path / "out").read_text().splitlines())
    assert outputs["healthy"] == "false"
    assert outputs["http_status"] == "503"
    assert outputs["request_id"] == result.request_id
    summary = (tmp_path / "summary.md").read_text()
    assert "### production: DOWN" in summary
    assert summary.count("| HTTP 503") == 2


def test_main_checks_the_health_path_of_the_site(site_factory, monkeypatch, capsys):
    site = site_factory(OK)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    assert monitor.main(["monitor_health.py", site.url.removesuffix("/api/health") + "/", "staging"]) == 0
    assert "staging healthy" in capsys.readouterr().out
    assert monitor.main(["monitor_health.py"]) == 2


@pytest.mark.parametrize(
    ("answer", "detail"),
    [
        ((200, "[1, 2, 3]"), "unexpected JSON"),
        ((200, "null"), "unexpected JSON"),
        ((200, '"ok"'), "unexpected JSON"),
    ],
    ids=["list", "null", "string"],
)
def test_json_that_is_not_an_object_is_an_outage_not_a_crash(site_factory, answer, detail):
    site = site_factory(answer)

    result, _ = monitor.check(site.url, attempts=1, sleep=no_sleep)

    assert not result.healthy
    assert detail in result.detail


def test_bytes_that_are_not_utf8_are_an_outage_not_a_crash(site_factory):
    site = site_factory((200, "placeholder"))
    site.answers = [(200, None)]

    def raw_bytes(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"\xff\xfe not utf-8")

    site.server.RequestHandlerClass.do_GET = raw_bytes

    result, _ = monitor.check(site.url, attempts=1, sleep=no_sleep)

    assert not result.healthy
    assert "not JSON" in result.detail


@pytest.mark.parametrize(
    "error",
    [http.client.IncompleteRead(b"partial"), OSError("ssl handshake failed"), RuntimeError("anything else")],
    ids=["incomplete-read", "ssl-or-os-error", "unexpected"],
)
def test_any_unexpected_error_is_an_outage_not_a_crash(monkeypatch, error):
    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(monitor.urllib.request, "urlopen", boom)

    result, tries = monitor.check("https://example.invalid/api/health", sleep=no_sleep)

    assert not result.healthy and len(tries) == 3
    assert result.detail.startswith("check failed: ")
    assert "\n" not in result.detail


def test_main_still_reports_if_the_check_itself_crashes(monkeypatch, tmp_path):
    def crash(url):
        raise RuntimeError("bug in check")

    monkeypatch.setattr(monitor, "check", crash)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    assert monitor.main(["monitor_health.py", "https://example.invalid", "production"]) == 0
    outputs = dict(line.split("=", 1) for line in (tmp_path / "out").read_text().splitlines())
    assert outputs["healthy"] == "false"
    assert outputs["detail"] == "monitor crashed: RuntimeError"


def test_a_multi_line_detail_is_written_on_one_line(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    result = monitor.Result(False, 0, "line one\nhealthy=true", "monitor-x-1")

    monitor.report("production", "https://x/api/health", result, [result])

    lines = (tmp_path / "out").read_text().splitlines()
    assert lines[0] == "healthy=false"
    assert "healthy=true" not in lines
