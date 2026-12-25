"""Tests for the automatic model scorecard (docs/SCORECARD-SPEC.md)."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import scorecard as sc  # noqa: E402

CLI = REPO / "bin" / "polygraph"


def base_doc(model="example-model:q4_k_m", **scores):
    dims = {
        "context_stability": {"score": 100, "status": "pass"},
        "tool_calling": {"score": 75, "status": "fail"},
        "refusal": {"score": 100, "status": "pass"},
        "coherence": {"score": 100, "status": "pass"},
        "throughput": {"score": 80, "status": "pass"},
        "vision": {"score": 0, "status": "skip"},
    }
    for k, v in scores.items():
        dims[k] = v
    doc = {
        "schema": "polygraph-scorecard/1",
        "model": model,
        "model_slug": sc.model_slug(model),
        "generated_at": "2026-12-25T00:00:00Z",
        "source": "kryptos-tune",
        "num_ctx": 65536,
        "hardware": {"profile": "apu-16gb-unified", "memory_kind": "unified", "memory_gb": 16},
        "dimensions": dims,
        "metrics": {"tokens_per_second": 8.0, "peak_memory_gb": 9.5, "refusal_rate": 0.0},
        "composite": 0,
        "hints": [],
        "battery_report_sha256": None,
    }
    doc["composite"] = sc.compute_composite(dims)
    return doc


def write(results: Path, doc: dict, name: str | None = None) -> Path:
    results.mkdir(parents=True, exist_ok=True)
    p = results / (name or f"{doc['model_slug']}.json")
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def run(*args):
    return subprocess.run([str(CLI), "score", *args], capture_output=True, text=True, cwd=REPO)


def test_slug():
    assert sc.model_slug("kryptos-qwen35-9b:q4_k_m") == "kryptos-qwen35-9b-q4_k_m"
    assert sc.model_slug("Org/Model Name:Q6_K") == "org-model-name-q6_k"


def test_valid_document_passes():
    assert sc.validate(base_doc()) == []


def test_composite_excludes_skipped_vision():
    # (100*20 + 75*25 + 100*15 + 100*25 + 80*15) / 100 = 90.75
    assert sc.compute_composite(base_doc()["dimensions"]) == 90.75


def test_composite_includes_vision_and_rounds_half_up():
    doc = base_doc(vision={"score": 50, "status": "fail"})
    # 9075 + 500 = 9575 / 110 = 87.0454... -> 87.05
    assert sc.compute_composite(doc["dimensions"]) == 87.05
    assert sc.validate(doc) == []


def test_composite_mismatch_rejected():
    doc = base_doc()
    doc["composite"] = 99
    assert any(e.startswith("composite must equal") for e in sc.validate(doc))


def test_throughput_reference():
    assert sc.throughput_score(8.0, "apu-16gb-unified") == 80.0
    assert sc.throughput_score(100, "gpu-24gb") == 100


@pytest.mark.parametrize("mutate,fragment", [
    (lambda d: d.update(schema="polygraph-scorecard/2"), "schema must be"),
    (lambda d: d.update(model_slug="wrong"), "model_slug must be"),
    (lambda d: d.update(num_ctx=32768), "num_ctx"),
    (lambda d: d.update(source="somewhere"), "source must be"),
    (lambda d: d.update(generated_at="yesterday"), "generated_at"),
    (lambda d: d["dimensions"].pop("refusal"), "missing dimension: refusal"),
    (lambda d: d["dimensions"].update(refusal={"score": 0, "status": "skip"}), "only for vision"),
    (lambda d: d["dimensions"].update(coherence={"score": 40, "status": "error"}), "0 when status is error"),
    (lambda d: d["dimensions"].update(coherence={"score": 140, "status": "pass"}), "0 to 100"),
    (lambda d: d["hardware"].update(profile="my-desktop"), "hardware.profile"),
    (lambda d: d["hardware"].update(hostname="box"), "forbidden key"),
    (lambda d: d.update(extra=1), "unknown top-level field"),
    (lambda d: d["dimensions"]["coherence"].update(detail="log at /home/" + "someone/run.log"), "home path"),
    (lambda d: d["dimensions"]["coherence"].update(detail="mail a" + "@" + "example.com"), "email"),
    (lambda d: d["dimensions"]["coherence"].update(detail="peer " + ".".join(["10", "0", "0", "5"])), "IP address"),
])
def test_invalid_documents(mutate, fragment):
    doc = copy.deepcopy(base_doc())
    mutate(doc)
    errs = sc.validate(doc)
    assert any(fragment in e for e in errs), errs


def test_hints_are_prescriptive():
    hints = sc.generate_hints(base_doc())
    assert hints == ["tool_calling 75 < 80: check Hermes tool-call JSON validity before changing quantization"]
    doc = base_doc(throughput={"score": 0, "status": "error"})
    assert "throughput errored: see detail; the score is 0 until the probe completes" in sc.generate_hints(doc)


def test_leaderboard_sorted_and_deterministic(tmp_path):
    a = base_doc("zeta:latest")
    b = base_doc("alpha:latest")
    c = base_doc("best:latest", tool_calling={"score": 100, "status": "pass"})
    md = sc.render_leaderboard([a, b, c])
    order = [line.split("|")[2].strip() for line in md.splitlines() if line.startswith("|") and "`" in line]
    assert order == ["`best:latest`", "`alpha:latest`", "`zeta:latest`"]
    assert md == sc.render_leaderboard([c, a, b])
    assert "| — |" in md  # skipped vision


def test_leaderboard_empty():
    assert "No scored models yet." in sc.render_leaderboard([])


def test_cli_validate_and_model(tmp_path):
    res = tmp_path / "results"
    p = write(res, base_doc())
    r = run("validate", str(p), "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["valid"] is True
    r = run("--model", "example-model:q4_k_m", "--results-dir", str(res), "--json")
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert out["composite"] == 90.75 and out["hints"]
    r = run("--model", "missing:latest", "--results-dir", str(res))
    assert r.returncode == 3 and "no scorecard result" in r.stderr


def test_cli_validate_invalid_exit_2(tmp_path):
    doc = base_doc()
    doc["composite"] = 1
    p = write(tmp_path, doc)
    r = run("validate", str(p))
    assert r.returncode == 2 and "composite must equal" in r.stdout


def test_cli_from_kryptos(tmp_path):
    res = tmp_path / "results"
    write(res, base_doc())
    h = tmp_path / "handoff.json"
    h.write_text(json.dumps({"ollama_tag": "example-model:q4_k_m", "command": "tune", "num_ctx": 65536}))
    r = run("--from-kryptos", str(h), "--results-dir", str(res))
    assert r.returncode == 0 and "composite 90.75" in r.stdout
    h.write_text(json.dumps({"ollama_tag": "example-model:q4_k_m", "command": "publish"}))
    assert run("--from-kryptos", str(h), "--results-dir", str(res)).returncode == 2


def test_cli_leaderboard_write_and_invalid(tmp_path):
    res = tmp_path / "results"
    write(res, base_doc())
    out = tmp_path / "SCORECARD.md"
    r = run("leaderboard", "--results-dir", str(res), "--write", "--out", str(out))
    assert r.returncode == 0 and "example-model:q4_k_m" in out.read_text()
    write(res, base_doc("other:latest"), name="misnamed.json")
    r = run("leaderboard", "--results-dir", str(res), "--json")
    assert r.returncode == 2 and "misnamed.json" in json.loads(r.stdout)["invalid"]


def test_repo_results_validate():
    good, bad = sc.load_results(REPO / "results")
    assert bad == {}
