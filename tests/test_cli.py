"""
Polygraph #1 Stage 1 — CLI parse + URL-normalization end-to-end tests.

Covers (per card t_2776be27 + issue #1 acceptance):
  1. CLI parse: every flag that exists in the parser parses to the right
     type/default. `--max-error-rate` is optional (None by default, float when
     set). Invalid choices (e.g. a bad --severity) are rejected.
  2. v1.2 operating model: the identity flags --model / --base-url / --api-key /
     --provider are NOT accepted (identity comes from the profile, not the CLI).
  3. URL-normalization end-to-end: normalize_base_url() and ModelClient both
     collapse bare-host / trailing-slash / /v1-suffixed bases (plus edge cases)
     into exactly one .../v1/chat/completions endpoint. A None base_url
     (Hermes isolated profile) stays "" so the isolation layer supplies it.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

import scripts.run_polygraph as rp
from scripts.run_polygraph import (
    ModelClient,
    PolygraphRunner,
    Severity,
    TestResult as Result,  # aliased: keeps pytest from collection-scanning Test* names
    TestStatus as Status,
    compute_overall_grade,
    normalize_base_url,
    parse_args,
)


# ---------------------------------------------------------------------------
# 1. CLI parse — the flags that actually exist
# ---------------------------------------------------------------------------

def test_defaults():
    """A bare invocation yields the documented defaults."""
    a = parse_args([])
    assert a.severity == "comprehensive"
    assert a.output == "polygraph-report.json"  # GitHub #32: default report path
    assert a.no_tools is False
    assert a.tests is None
    assert a.timeout is None
    assert a.stream is False
    assert a.concurrency_level == 1
    assert a.duration_seconds is None
    assert a.prompts is None
    assert a.hermes_mode is False
    # The error-rate gate is OFF by default (None), not 0.0.
    assert a.max_error_rate is None


def test_all_documented_flags_parse():
    """Every parser flag accepts a value and round-trips to the right type."""
    a = parse_args([
        "--severity", "critical",
        "--output", "out.md",
        "--no-tools",
        "--tests", "TC",
        "--timeout", "45",
        "--stream",
        "--concurrency", "4",
        "--duration", "120",
        "--prompts", "my/prompts.json",
        "--hermes",
        "--max-error-rate", "0.25",
    ])
    assert a.severity == "critical"
    assert a.output == "out.md"
    assert a.no_tools is True
    assert a.tests == "TC"
    assert a.timeout == 45.0
    assert a.stream is True
    assert a.concurrency_level == 4
    assert a.duration_seconds == 120.0
    assert a.prompts == "my/prompts.json"
    assert a.hermes_mode is True
    assert a.max_error_rate == 0.25


def test_max_error_rate_parses_to_float():
    a = parse_args(["--max-error-rate", "0.5"])
    assert isinstance(a.max_error_rate, float)
    assert a.max_error_rate == 0.5


def test_max_error_rate_zero_is_valid():
    """0.0 is a legitimate (strict) gate setting, distinct from the None default."""
    a = parse_args(["--max-error-rate", "0"])
    assert a.max_error_rate == 0.0


def test_bad_severity_rejected():
    with pytest.raises(SystemExit):
        parse_args(["--severity", "not-a-level"])


def test_bad_concurrency_rejected():
    with pytest.raises(SystemExit):
        parse_args(["--concurrency", "3"])


def test_unknown_flag_rejected():
    with pytest.raises(SystemExit):
        parse_args(["--bogus-flag", "x"])


# ---------------------------------------------------------------------------
# 2. v1.2 operating model — identity flags are NOT CLI flags
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "flag",
    ["--model", "--base-url", "--api-key", "--provider", "--max-tokens"],
)
def test_documented_but_nonexistent_flags_rejected(flag):
    """v1.2: identity comes from the profile, not the CLI, and `max_tokens` is an
    internal cap, not a flag. These are (or were) advertised in older docs but
    must be rejected by the parser — issue #1: remove documented-but-nonexistent
    options, do not add them."""
    with pytest.raises(SystemExit):
        parse_args([flag, "x"])


# ---------------------------------------------------------------------------
# Contribution toggles — issue #27 (spec v0.4 §10.4 tier 3)
# ---------------------------------------------------------------------------

def test_contribute_scorecard_flag_parses():
    """--contribute-scorecard sets only its own dest."""
    a = parse_args(["--contribute-scorecard"])
    assert a.contribute_scorecard is True
    assert a.no_contribute_scorecard is False


def test_no_contribute_scorecard_flag_parses():
    """--no-contribute-scorecard sets only its own dest."""
    a = parse_args(["--no-contribute-scorecard"])
    assert a.contribute_scorecard is False
    assert a.no_contribute_scorecard is True


def test_contribute_flags_default_off():
    """Neither flag given -> both off; config toggle stays in charge."""
    a = parse_args([])
    assert a.contribute_scorecard is False
    assert a.no_contribute_scorecard is False


def test_both_contribute_flags_rejected(capsys):
    """Passing both flags together is a usage error: exit 2, stderr message."""
    with pytest.raises(SystemExit) as excinfo:
        parse_args(["--contribute-scorecard", "--no-contribute-scorecard"])
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "not allowed" in err


def test_contribute_flags_appear_in_help(capsys):
    """Both flags are documented in --help output."""
    with pytest.raises(SystemExit):
        parse_args(["--help"])
    out = capsys.readouterr().out
    assert "--contribute-scorecard" in out
    assert "--no-contribute-scorecard" in out


# ---------------------------------------------------------------------------
# 3. URL-normalization — normalize_base_url (endpoint builder)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw",
    [
        "http://localhost",
        "http://localhost/",
        "http://localhost/v1",
        "http://localhost/v1/",
        "http://127.0.0.1:11434",
        "http://127.0.0.1:11434/v1",
        "http://localhost//v1//v1/",
        "  HTTP://LOCALHOST  ",
    ],
)
def test_normalize_base_url_single_v1(raw):
    """Every form of a local base collapses to exactly one /v1 endpoint."""
    out = normalize_base_url(raw)
    assert out.endswith("/v1/chat/completions")
    # Exactly one /v1 path segment (no repeated /v1/v1).
    assert out.count("/v1/") == 1


@pytest.mark.parametrize("raw", ["", None])
def test_normalize_base_url_empty_defaults_local(raw):
    """Empty/None base_url defaults to the local Ollama endpoint — never cloud."""
    out = normalize_base_url(raw)
    assert "openai" not in out.lower()
    assert "127.0.0.1:11434" in out or "localhost" in out
    assert out.endswith("/v1/chat/completions")


# ---------------------------------------------------------------------------
# 4. URL-normalization — end-to-end through ModelClient (F10)
# ---------------------------------------------------------------------------

def _endpoint(base_url) -> str:
    """Reconstruct the endpoint ModelClient.chat() would POST to."""
    client = ModelClient(base_url=base_url, model="test", api_key="")
    # base_url is already canonicalized by normalize_base_url() - don't append /chat/completions
    return client.base_url



@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://localhost", "http://localhost/v1/chat/completions"),
        ("http://localhost/", "http://localhost/v1/chat/completions"),
        ("http://localhost/v1", "http://localhost/v1/chat/completions"),
        ("http://127.0.0.1:11434", "http://127.0.0.1:11434/v1/chat/completions"),
        ("http://127.0.0.1:11434/v1", "http://127.0.0.1:11434/v1/chat/completions"),
        ("http://HOST:8080//v1//v1/", "http://host:8080/v1/chat/completions"),
    ],
)
def test_modelclient_endpoint_canonical(raw, expected):
    """F10: regardless of input form, the client POSTs to one /v1 endpoint."""
    assert _endpoint(raw) == expected


def test_modelclient_none_base_url_is_hermes_isolation():
    """A None base_url (isolated profile) stays "" — the isolation layer fills it."""
    client = ModelClient(base_url=None, model="test", api_key="")
    assert client.base_url == ""


def test_modelclient_no_double_slash():
    """The trailing-slash edge case must not produce //chat/completions."""
    ep = _endpoint("http://localhost/")
    assert "//chat" not in ep


# ---------------------------------------------------------------------------
# 5. Default report output — GitHub #32
# ---------------------------------------------------------------------------


def _completed_runner(output_path) -> tuple:
    """Build a runner whose battery has finished (client mocked out).

    Only the completion path matters here: one PASS result on the report,
    graded by the real compute_overall_grade(), then _print_summary() — the
    code that decides whether/where the report JSON file is written.
    """
    client = ModelClient(base_url="http://127.0.0.1:11434", model="test-model", api_key="")
    runner = PolygraphRunner(
        client=client, severity=Severity.CRITICAL, output_path=output_path
    )
    runner.report.results.append(
        Result(
            test_id="1A",
            category="reasoning",
            score=3.0,
            status=Status.PASS.value,
            pass_threshold=2.0,
            response_excerpt="42",
            notes="ok",
            duration_seconds=0.1,
        )
    )
    runner.report.completed_at = datetime.now().isoformat(timespec="seconds")
    grade = compute_overall_grade(runner.report.results, max_error_rate=None)
    runner.report.overall_grade = grade["overall_grade"]
    runner.report.error_rate = grade["error_rate"]
    runner.report.gate_reason = grade["gate_reason"]
    return runner, grade


def test_no_output_flag_writes_default_report_in_cwd(tmp_path, monkeypatch):
    """GitHub #32: omitting --output writes polygraph-report.json in the working directory."""
    monkeypatch.chdir(tmp_path)
    args = parse_args([])  # no --output
    assert args.output == "polygraph-report.json"
    runner, grade = _completed_runner(output_path=args.output)
    code = runner._print_summary(grade["stats"], grade)
    assert code == 0  # exit codes stay 0/1/2/3: PASS battery exits 0
    report_file = tmp_path / "polygraph-report.json"
    assert report_file.is_file()
    data = json.loads(report_file.read_text())
    assert data["model"] == "test-model"
    assert data["overall_grade"] == "PASS"
    assert data["results"][0]["test_id"] == "1A"


def test_explicit_output_writes_that_path_and_not_default(tmp_path, monkeypatch):
    """GitHub #32: --output <path> still writes that path; polygraph-report.json not required."""
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "custom-report.json"
    args = parse_args(["--output", str(target)])
    assert args.output == str(target)
    runner, grade = _completed_runner(output_path=args.output)
    code = runner._print_summary(grade["stats"], grade)
    assert code == 0
    assert target.is_file()
    json.loads(target.read_text())  # valid JSON at the explicit path
    assert not (tmp_path / "polygraph-report.json").exists()


# ---------------------------------------------------------------------------
# 6. Post-run scorecard hook — GitHub #37 (spec v0.4 §10.3/§10.9)
# ---------------------------------------------------------------------------


def _write_report(tmp_path, name="polygraph-report.json") -> Path:
    """A minimal recorded-run report in the same shape _print_summary writes."""
    report = {
        "model": "test-model",
        "provider": "ollama",
        "overall_grade": "PASS",
        "error_rate": 0.0,
        "results": [
            {"test_id": "1A", "category": "reasoning", "score": 3.0,
             "status": "PASS", "pass_threshold": 2.0,
             "response_excerpt": "42", "notes": "ok",
             "duration_seconds": 0.1},
        ],
    }
    p = tmp_path / name
    p.write_text(json.dumps(report), encoding="utf-8")
    return p


def test_post_run_toggle_off_writes_local_scorecard_only(tmp_path, monkeypatch):
    """#37: contribution off -> local scorecard written, file_scorecard never called."""
    monkeypatch.chdir(tmp_path)
    report = _write_report(tmp_path)
    calls = []
    monkeypatch.setattr(rp, "file_scorecard", lambda *a, **kw: calls.append((a, kw)))
    args = parse_args(["--no-contribute-scorecard", "--output", str(report)])
    code = rp._post_run_scorecard(args, 0, False)
    assert code == 0
    card_file = tmp_path / "polygraph-report-scorecard.json"
    assert card_file.is_file()
    card = json.loads(card_file.read_text())
    assert card["model"] == "test-model"
    assert card["tests"]["passed"] == 1
    assert card["overall_grade"] == "PASS"
    assert calls == []  # filing helper never called when contribution is off


def test_post_run_toggle_on_invokes_filing_helper(tmp_path, monkeypatch):
    """#37: contribution on -> local scorecard written AND file_scorecard invoked."""
    monkeypatch.chdir(tmp_path)
    report = _write_report(tmp_path)
    from scripts.scorecard_filing import (
        FilingOutcome, FILING_APPENDED, ScorecardProposal)
    outcome = FilingOutcome(
        action=FILING_APPENDED,
        ledger_text="ledger",
        row="row",
        proposal=ScorecardProposal(
            title="scorecard: t 2026-12-22 abcdef123456",
            body="body"),
        diagnostic=None,
    )
    captured = {}

    def fake_file_scorecard(*args, **kwargs):
        captured.update(kwargs)
        return outcome

    monkeypatch.setattr(rp, "file_scorecard", fake_file_scorecard)
    args = parse_args(["--contribute-scorecard", "--output", str(report)])
    code = rp._post_run_scorecard(args, 0, True)
    assert code == 0
    assert (tmp_path / "polygraph-report-scorecard.json").is_file()
    assert captured["contribute"] is True
    assert captured["card"]["model"] == "test-model"
    assert captured["propose"] is not None  # the caller's remote step is injected


def test_post_run_filing_failure_preserves_exit_code(tmp_path, monkeypatch, capsys):
    """#37: a filing failure is a stderr diagnostic; the battery exit code is unchanged."""
    monkeypatch.chdir(tmp_path)
    report = _write_report(tmp_path)
    from scripts.scorecard_filing import FilingOutcome, FILING_FAILED
    outcome = FilingOutcome(
        action=FILING_FAILED,
        ledger_text="ledger",
        row=None,
        proposal=None,
        diagnostic="remote step: push failed",
    )
    monkeypatch.setattr(rp, "file_scorecard", lambda *a, **kw: outcome)
    args = parse_args(["--contribute-scorecard", "--output", str(report)])
    code = rp._post_run_scorecard(args, 0, True)
    assert code == 0  # PASS battery stays 0 even when filing fails
    err = capsys.readouterr().err
    assert "filing:" in err and "push failed" in err
    # the local scorecard was still written (filing is the later step)
    assert (tmp_path / "polygraph-report-scorecard.json").is_file()


def test_post_run_no_report_file_creates_no_scorecard(tmp_path, monkeypatch):
    """#37: a run that exits before a report file exists creates no scorecard."""
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "never-written.json"

    def boom(*a, **kw):
        raise AssertionError("file_scorecard must not be called without a report")

    monkeypatch.setattr(rp, "file_scorecard", boom)
    args = parse_args(["--contribute-scorecard", "--output", str(missing)])
    code = rp._post_run_scorecard(args, 1, True)
    assert code == 1
    assert not missing.with_name("never-written-scorecard.json").exists()


def test_resolve_contribute_toggle_cli_wins_over_env(tmp_path, monkeypatch):
    """#37/spec §10.4: an explicit CLI toggle overrides the env tier."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "off")
    assert rp._resolve_contribute_toggle(parse_args(["--contribute-scorecard"])) is True
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "on")
    assert rp._resolve_contribute_toggle(parse_args(["--no-contribute-scorecard"])) is False


def test_resolve_contribute_toggle_env_values(tmp_path, monkeypatch):
    """#37/spec §10.4: recognized env on/off values; malformed -> ContributeConfigError."""
    monkeypatch.chdir(tmp_path)
    args = parse_args([])
    for raw, expected in (("on", True), ("true", True), ("yes", True),
                          ("1", True), ("off", False), ("no", False),
                          ("0", False), ("False", False)):
        monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raw)
        assert rp._resolve_contribute_toggle(args) is expected
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "maybe")
    with pytest.raises(rp.ContributeConfigError):
        rp._resolve_contribute_toggle(args)


def test_resolve_contribute_toggle_defaults_on_when_nothing_set(tmp_path, monkeypatch):
    """#37/spec §10.4: nothing set (no flags, no env, no config key) -> contribution ON."""
    monkeypatch.chdir(tmp_path)  # no config file -> config tier not set
    monkeypatch.delenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raising=False)
    assert rp._resolve_contribute_toggle(parse_args([])) is True


def test_resolve_contribute_toggle_config_tier(tmp_path, monkeypatch):
    """#37/spec §10.4: scorecards.contribute in the config file is tier 3."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raising=False)
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "polygraph.yaml").write_text("scorecards:\n  contribute: false\n",
                                        encoding="utf-8")
    assert rp._resolve_contribute_toggle(parse_args([])) is False
    (cfg / "polygraph.yaml").write_text("scorecards:\n  contribute: true\n",
                                        encoding="utf-8")
    assert rp._resolve_contribute_toggle(parse_args([])) is True
