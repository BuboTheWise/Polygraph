"""Contribution toggle + post-run scorecard hook on the clean battery runner.

Issue #28 (spec v0.4 §10.4): the clean runner exposes the same mutually
exclusive --contribute-scorecard / --no-contribute-scorecard toggles as
scripts/run_polygraph.py — passing both together is rejected by argparse on
stderr with exit code 2 before any battery work starts.

Issue #38 (spec v0.4 §10.3/§10.9): after a recorded run the runner writes
``<report-stem>-scorecard.json`` next to the report with no extra operator
command. Contribution off -> local scorecard only (no ledger edit, commit,
push, or PR). Contribution on -> the §10.9 filing boundary (file_scorecard)
is invoked. A scorecard or filing failure is a stderr diagnostic only — the
battery exit code is unchanged — and a run that exits before a report file
exists creates no scorecard.

Toggle resolution (spec §10.4): CLI flag, then
POLYGRAPH_CONTRIBUTE_SCORECARD, then ``scorecards.contribute`` in the
resolved config — default ON when nothing is set. A non-boolean value
surfaces as a usage error (stderr, exit 2) before the battery starts.

Unit tests only; nothing here touches a live model, config file, or remote.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import run_polygraph_clean  # noqa: E402


def test_contribute_scorecard_flag_parses():
    """--contribute-scorecard sets only its own dest."""
    a = run_polygraph_clean.parse_args(["--contribute-scorecard"])
    assert a.contribute_scorecard is True
    assert a.no_contribute_scorecard is False


def test_no_contribute_scorecard_flag_parses():
    """--no-contribute-scorecard sets only its own dest."""
    a = run_polygraph_clean.parse_args(["--no-contribute-scorecard"])
    assert a.contribute_scorecard is False
    assert a.no_contribute_scorecard is True


def test_contribute_flags_default_off():
    """Neither flag given -> both off; the resolved toggle (env/config) stays in charge."""
    a = run_polygraph_clean.parse_args([])
    assert a.contribute_scorecard is False
    assert a.no_contribute_scorecard is False


def test_both_contribute_flags_rejected(capsys):
    """Passing both flags together is a usage error: exit 2, stderr message."""
    with pytest.raises(SystemExit) as excinfo:
        run_polygraph_clean.parse_args(
            ["--contribute-scorecard", "--no-contribute-scorecard"]
        )
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "not allowed" in err


def test_contribute_flags_appear_in_help(capsys):
    """Both flags are documented in --help output."""
    with pytest.raises(SystemExit):
        run_polygraph_clean.parse_args(["--help"])
    out = capsys.readouterr().out
    assert "--contribute-scorecard" in out
    assert "--no-contribute-scorecard" in out


def test_config_tier_usage_error_exits_2_before_battery(tmp_path, monkeypatch, capsys):
    """A non-boolean scorecards.contribute in the config file is a usage error:
    routed through resolve_contribute(), exit 2 on stderr before any battery
    work starts (spec v0.4 §10.4, issue #38)."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raising=False)
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "polygraph.yaml").write_text(
        "scorecards:\n  contribute: maybe\n", encoding="utf-8")
    calls = []

    def fake_resolve(section_cfg):
        calls.append(section_cfg)
        raise run_polygraph_clean.ContributeConfigError("sentinel-stop")

    monkeypatch.setattr(run_polygraph_clean, "resolve_contribute", fake_resolve)
    rc = run_polygraph_clean.main([])
    assert rc == 2
    assert calls == [{"scorecards": {"contribute": "maybe"}}]
    assert "sentinel-stop" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Post-run scorecard hook — GitHub #38 (spec v0.4 §10.3/§10.9)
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
    """#38: contribution off -> local scorecard written, file_scorecard never called."""
    monkeypatch.chdir(tmp_path)
    report = _write_report(tmp_path)
    calls = []
    monkeypatch.setattr(run_polygraph_clean, "file_scorecard",
                        lambda *a, **kw: calls.append((a, kw)))
    args = run_polygraph_clean.parse_args(
        ["--no-contribute-scorecard", "--output", str(report)])
    code = run_polygraph_clean._post_run_scorecard(args, 0, False)
    assert code == 0
    card_file = tmp_path / "polygraph-report-scorecard.json"
    assert card_file.is_file()
    card = json.loads(card_file.read_text())
    assert card["model"] == "test-model"
    assert card["tests"]["passed"] == 1
    assert card["overall_grade"] == "PASS"
    assert calls == []  # filing helper never called when contribution is off


def test_post_run_toggle_on_invokes_filing_helper(tmp_path, monkeypatch):
    """#38: contribution on -> local scorecard written AND file_scorecard invoked."""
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

    monkeypatch.setattr(run_polygraph_clean, "file_scorecard", fake_file_scorecard)
    args = run_polygraph_clean.parse_args(
        ["--contribute-scorecard", "--output", str(report)])
    code = run_polygraph_clean._post_run_scorecard(args, 0, True)
    assert code == 0
    assert (tmp_path / "polygraph-report-scorecard.json").is_file()
    assert captured["contribute"] is True
    assert captured["card"]["model"] == "test-model"
    assert captured["propose"] is not None  # the caller's remote step is injected


def test_post_run_filing_failure_preserves_exit_code(tmp_path, monkeypatch, capsys):
    """#38: a filing failure is a stderr diagnostic; the battery exit code is unchanged."""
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
    monkeypatch.setattr(run_polygraph_clean, "file_scorecard",
                        lambda *a, **kw: outcome)
    args = run_polygraph_clean.parse_args(
        ["--contribute-scorecard", "--output", str(report)])
    code = run_polygraph_clean._post_run_scorecard(args, 0, True)
    assert code == 0  # PASS battery stays 0 even when filing fails
    err = capsys.readouterr().err
    assert "filing:" in err and "push failed" in err
    # the local scorecard was still written (filing is the later step)
    assert (tmp_path / "polygraph-report-scorecard.json").is_file()


def test_post_run_no_report_file_creates_no_scorecard(tmp_path, monkeypatch):
    """#38: a run that exits before a report file exists creates no scorecard."""
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "never-written.json"

    def boom(*a, **kw):
        raise AssertionError("file_scorecard must not be called without a report")

    monkeypatch.setattr(run_polygraph_clean, "file_scorecard", boom)
    args = run_polygraph_clean.parse_args(
        ["--contribute-scorecard", "--output", str(missing)])
    code = run_polygraph_clean._post_run_scorecard(args, 1, True)
    assert code == 1
    assert not missing.with_name("never-written-scorecard.json").exists()


def test_resolve_contribute_toggle_cli_wins_over_env(tmp_path, monkeypatch):
    """#38/spec §10.4: an explicit CLI toggle overrides the env tier."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "off")
    assert run_polygraph_clean._resolve_contribute_toggle(
        run_polygraph_clean.parse_args(["--contribute-scorecard"])) is True
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "on")
    assert run_polygraph_clean._resolve_contribute_toggle(
        run_polygraph_clean.parse_args(["--no-contribute-scorecard"])) is False


def test_resolve_contribute_toggle_env_values(tmp_path, monkeypatch):
    """#38/spec §10.4: recognized env on/off values; malformed -> ContributeConfigError."""
    monkeypatch.chdir(tmp_path)
    args = run_polygraph_clean.parse_args([])
    for raw, expected in (("on", True), ("true", True), ("yes", True),
                          ("1", True), ("off", False), ("no", False),
                          ("0", False), ("False", False)):
        monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raw)
        assert run_polygraph_clean._resolve_contribute_toggle(args) is expected
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "maybe")
    with pytest.raises(run_polygraph_clean.ContributeConfigError):
        run_polygraph_clean._resolve_contribute_toggle(args)


def test_resolve_contribute_toggle_defaults_on_when_nothing_set(tmp_path, monkeypatch):
    """#38/spec §10.4: nothing set (no flags, no env, no config key) -> contribution ON."""
    monkeypatch.chdir(tmp_path)  # no config file -> config tier not set
    monkeypatch.delenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raising=False)
    assert run_polygraph_clean._resolve_contribute_toggle(
        run_polygraph_clean.parse_args([])) is True


def test_resolve_contribute_toggle_config_tier(tmp_path, monkeypatch):
    """#38/spec §10.4: scorecards.contribute in the config file is tier 3."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raising=False)
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "polygraph.yaml").write_text("scorecards:\n  contribute: false\n",
                                        encoding="utf-8")
    assert run_polygraph_clean._resolve_contribute_toggle(
        run_polygraph_clean.parse_args([])) is False
    (cfg / "polygraph.yaml").write_text("scorecards:\n  contribute: true\n",
                                        encoding="utf-8")
    assert run_polygraph_clean._resolve_contribute_toggle(
        run_polygraph_clean.parse_args([])) is True
