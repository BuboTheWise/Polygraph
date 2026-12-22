"""Contribution CLI flags on the clean battery runner — issue #28 (spec v0.4 §10.4 tier 3).

scripts/run_polygraph_clean.py must expose the same mutually exclusive
--contribute-scorecard / --no-contribute-scorecard toggles as
scripts/run_polygraph.py: passing both together is rejected by argparse on
stderr with exit code 2 before any battery work starts, and a single explicit
toggle is routed through resolve_contribute() so non-boolean config values
surface as usage errors. With neither flag given, the config toggle stays in
charge (default off). No other runner behavior changes on this card.

Unit tests only; nothing here touches a live model, config file, or remote.
"""

from __future__ import annotations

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
    """Neither flag given -> both off; the config toggle stays in charge."""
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


@pytest.mark.parametrize(
    ("flag", "expected"),
    [
        ("--contribute-scorecard", {"scorecards": {"contribute": True}}),
        ("--no-contribute-scorecard", {"scorecards": {"contribute": False}}),
    ],
)
def test_flag_routed_through_resolver(monkeypatch, capsys, flag, expected):
    """A single explicit toggle is passed to resolve_contribute(); a resolver
    usage error exits 2 on stderr before any battery work starts."""
    calls = []

    def fake_resolve(cfg):
        calls.append(cfg)
        raise run_polygraph_clean.ContributeConfigError("sentinel-stop")

    monkeypatch.setattr(run_polygraph_clean, "resolve_contribute", fake_resolve)
    rc = run_polygraph_clean.main([flag])
    assert rc == 2
    assert calls == [expected]
    assert "sentinel-stop" in capsys.readouterr().err