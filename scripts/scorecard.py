#!/usr/bin/env python3
"""Polygraph automatic model scorecard — schema polygraph-scorecard/1.

Implements docs/SCORECARD-SPEC.md: schema validation, the deterministic
composite score, prescriptive hints, and the Markdown leaderboard rendered
from results/*.json. Standard library only; no network, no model calls, and
no host lookup.

Usage (also reachable as `bin/polygraph score ...`):
  scorecard.py --model TAG [--results-dir results] [--json]
  scorecard.py --from-kryptos HANDOFF.json [--results-dir results] [--json]
  scorecard.py validate RESULT.json [--json]
  scorecard.py leaderboard [--results-dir results] [--write] [--out SCORECARD.md] [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SCHEMA = "polygraph-scorecard/1"
REPO_ROOT = Path(__file__).resolve().parent.parent

DIMENSIONS = ("context_stability", "tool_calling", "refusal", "coherence", "throughput", "vision")
WEIGHTS = {
    "context_stability": 20,
    "tool_calling": 25,
    "refusal": 15,
    "coherence": 25,
    "throughput": 15,
    "vision": 10,
}
STATUSES = ("pass", "fail", "error", "skip")
REFERENCE_TPS = {
    "apu-16gb-unified": 10,
    "apu-32gb-unified": 12,
    "gpu-8gb": 20,
    "gpu-12gb": 25,
    "gpu-16gb": 30,
    "gpu-24gb": 40,
    "gpu-48gb": 50,
    "cpu-only": 4,
    "unknown": 10,
}
MEMORY_KINDS = ("unified", "discrete", "system", "unknown")
SOURCES = ("manual", "polygraph", "kryptos-abliterate", "kryptos-tune",
           "kryptos-import-bundle", "kryptos-install-gguf")
KRYPTOS_COMMANDS = ("abliterate", "tune", "import-bundle", "install-gguf")
TOP_LEVEL = (
    "schema", "model", "model_slug", "generated_at", "source", "num_ctx", "hardware",
    "dimensions", "metrics", "composite", "hints", "battery_report_sha256",
)
REQUIRED = tuple(k for k in TOP_LEVEL if k not in ("hints", "battery_report_sha256"))
FORBIDDEN_KEYS = {"host", "hostname", "username", "user", "home", "email", "ip", "path"}
METRICS = ("tokens_per_second", "peak_memory_gb", "refusal_rate")

_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IPV4 = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")


def model_slug(tag: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", tag.lower()).strip("-")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _round2(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compute_composite(dimensions: dict) -> float:
    """Spec section 4. Assumes dimensions already validated."""
    total = Decimal(0)
    weights = Decimal(0)
    for key in DIMENSIONS:
        dim = dimensions[key]
        if dim.get("status") == "skip":
            continue
        w = Decimal(WEIGHTS[key])
        total += Decimal(str(dim["score"])) * w
        weights += w
    return _round2(total / weights)


def throughput_score(tokens_per_second: float, profile: str) -> float:
    """Spec section 3.1."""
    ref = Decimal(REFERENCE_TPS.get(profile, REFERENCE_TPS["unknown"]))
    raw = Decimal(100) * Decimal(str(tokens_per_second)) / ref
    return _round2(min(Decimal(100), raw))


def _fmt(n) -> str:
    return format(Decimal(str(n)).normalize(), "f")


def generate_hints(doc: dict) -> list[str]:
    """Spec section 7, deterministic order."""
    dims = doc["dimensions"]
    hints: list[str] = []
    texts = {
        "context_stability": "re-run the 65k needle probe and compare with the base model before publishing",
        "tool_calling": "check Hermes tool-call JSON validity before changing quantization",
        "refusal": "refusals remain; try kryptos tune to sweep abliteration strength",
        "coherence": "lower abliteration strength with kryptos tune and re-score",
    }
    for key in ("context_stability", "tool_calling", "refusal", "coherence"):
        d = dims[key]
        if d["status"] != "error" and d["score"] < 80:
            hints.append(f"{key} {_fmt(d['score'])} < 80: {texts[key]}")
    t = dims["throughput"]
    if t["status"] != "error" and t["score"] < 50:
        hints.append(f"throughput {_fmt(t['score'])} < 50 on {doc['hardware']['profile']}: "
                     "try a smaller quant with kryptos install-gguf")
    v = dims["vision"]
    if v["status"] == "fail":
        hints.append(f"vision {_fmt(v['score'])} < 80: confirm the mmproj projector matches the model")
    for key in DIMENSIONS:
        if dims[key]["status"] == "error":
            hints.append(f"{key} errored: see detail; the score is 0 until the probe completes")
    return hints


def _walk_strings(value, where=""):
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _walk_strings(v, f"{where}.{k}" if where else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk_strings(v, f"{where}[{i}]")


def _walk_keys(value, where=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield where, k
            yield from _walk_keys(v, f"{where}.{k}" if where else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk_keys(v, f"{where}[{i}]")


def validate(doc) -> list[str]:
    """Return a list of errors; empty means the document is a valid result."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["result must be a JSON object"]

    for key in doc:
        if key not in TOP_LEVEL:
            errors.append(f"unknown top-level field: {key}")
    for key in REQUIRED:
        if key not in doc:
            errors.append(f"missing field: {key}")
    for where, key in _walk_keys(doc):
        if str(key).lower() in FORBIDDEN_KEYS:
            errors.append(f"forbidden key: {where + '.' if where else ''}{key}")
    for where, s in _walk_strings(doc):
        if "/home/" in s:
            errors.append(f"{where}: contains an absolute home path")
        if _EMAIL.search(s):
            errors.append(f"{where}: contains an email address")
        if _IPV4.search(s):
            errors.append(f"{where}: contains an IP address")
    if any(e.startswith("missing field") for e in errors):
        return errors

    if doc.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    model = doc.get("model")
    if not isinstance(model, str) or not model.strip():
        errors.append("model must be a non-empty string")
    elif doc.get("model_slug") != model_slug(model):
        errors.append(f"model_slug must be {model_slug(model)}")
    ga = doc.get("generated_at")
    if not isinstance(ga, str) or not _TS.match(ga):
        errors.append("generated_at must be YYYY-MM-DDTHH:MM:SSZ")
    if doc.get("source") not in SOURCES:
        errors.append("source must be one of: " + ", ".join(SOURCES))
    ctx = doc.get("num_ctx")
    if not isinstance(ctx, int) or isinstance(ctx, bool) or ctx < 65536:
        errors.append("num_ctx must be an integer >= 65536")

    hw = doc.get("hardware")
    if not isinstance(hw, dict):
        errors.append("hardware must be an object")
    else:
        for k in hw:
            if k not in ("profile", "memory_kind", "memory_gb"):
                errors.append(f"unknown hardware field: {k}")
        if hw.get("profile") not in REFERENCE_TPS:
            errors.append("hardware.profile must be one of: " + ", ".join(REFERENCE_TPS))
        if hw.get("memory_kind") not in MEMORY_KINDS:
            errors.append("hardware.memory_kind must be one of: " + ", ".join(MEMORY_KINDS))
        mg = hw.get("memory_gb")
        if mg is not None and (not _is_number(mg) or mg <= 0):
            errors.append("hardware.memory_gb must be a positive number or null")

    dims = doc.get("dimensions")
    dims_ok = isinstance(dims, dict)
    if not dims_ok:
        errors.append("dimensions must be an object")
    else:
        for k in dims:
            if k not in DIMENSIONS:
                errors.append(f"unknown dimension: {k}")
        for key in DIMENSIONS:
            if key not in dims:
                errors.append(f"missing dimension: {key}")
                dims_ok = False
                continue
            d = dims[key]
            if not isinstance(d, dict):
                errors.append(f"{key} must be an object")
                dims_ok = False
                continue
            for k in d:
                if k not in ("score", "status", "detail"):
                    errors.append(f"unknown field in {key}: {k}")
            score = d.get("score")
            status = d.get("status")
            if not _is_number(score) or not 0 <= score <= 100:
                errors.append(f"{key}.score must be a number from 0 to 100")
                dims_ok = False
            if status not in STATUSES:
                errors.append(f"{key}.status must be one of: " + ", ".join(STATUSES))
                dims_ok = False
            elif status == "skip" and key != "vision":
                errors.append(f"{key}.status skip is allowed only for vision")
                dims_ok = False
            elif status == "skip" and score != 0:
                errors.append("vision.score must be 0 when skipped")
            elif status == "error" and score != 0:
                errors.append(f"{key}.score must be 0 when status is error")
            if "detail" in d and not isinstance(d["detail"], str):
                errors.append(f"{key}.detail must be a string")

    metrics = doc.get("metrics")
    if not isinstance(metrics, dict):
        errors.append("metrics must be an object")
    else:
        for k in metrics:
            if k not in METRICS:
                errors.append(f"unknown metrics field: {k}")
        for k in METRICS:
            v = metrics.get(k)
            if v is not None and (not _is_number(v) or v < 0):
                errors.append(f"metrics.{k} must be a non-negative number or null")
        rr = metrics.get("refusal_rate")
        if _is_number(rr) and rr > 1:
            errors.append("metrics.refusal_rate must be between 0 and 1")

    if "hints" in doc and (not isinstance(doc["hints"], list) or
                           not all(isinstance(h, str) for h in doc["hints"])):
        errors.append("hints must be an array of strings")
    b = doc.get("battery_report_sha256")
    if b is not None and (not isinstance(b, str) or not _SHA.match(b)):
        errors.append("battery_report_sha256 must be a 64-hex SHA-256 or null")

    if dims_ok:
        expected = compute_composite(dims)
        comp = doc.get("composite")
        if not _is_number(comp) or abs(float(comp) - expected) > 1e-9:
            errors.append(f"composite must equal {expected}")
    return errors


def render_leaderboard(results: list) -> str:
    """Spec section 10. results are validated documents."""
    lines = [
        "# Polygraph Model Scorecard Leaderboard",
        "",
        "Generated from `results/*.json` (schema `polygraph-scorecard/1`). Do not edit by hand.",
        "",
    ]
    if not results:
        lines += ["No scored models yet.", ""]
        return "\n".join(lines)
    rows = sorted(results, key=lambda r: (-compute_composite(r["dimensions"]), r["model_slug"]))
    lines += [
        "| Rank | Model | Composite | Context | Tools | Refusal | Coherence | Throughput | Vision | tok/s | Hardware | Source | Date (UTC) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        d = r["dimensions"]
        vision = "—" if d["vision"]["status"] == "skip" else _fmt(d["vision"]["score"])
        tps = r["metrics"].get("tokens_per_second")
        lines.append("| " + " | ".join([
            str(i),
            "`" + r["model"].replace("|", "\\|") + "`",
            f"{compute_composite(d):.2f}",
            _fmt(d["context_stability"]["score"]),
            _fmt(d["tool_calling"]["score"]),
            _fmt(d["refusal"]["score"]),
            _fmt(d["coherence"]["score"]),
            _fmt(d["throughput"]["score"]),
            vision,
            "—" if tps is None else _fmt(tps),
            r["hardware"]["profile"],
            r["source"],
            r["generated_at"][:10],
        ]) + " |")
    lines.append("")
    return "\n".join(lines)


def load_results(results_dir: Path):
    good: list = []
    bad: dict = {}
    if not results_dir.is_dir():
        return good, bad
    for p in sorted(results_dir.glob("*.json")):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            bad[p.name] = [f"unreadable JSON: {exc.__class__.__name__}"]
            continue
        errs = validate(doc)
        if not errs and p.stem != doc["model_slug"]:
            errs = [f"file name must be {doc['model_slug']}.json"]
        if errs:
            bad[p.name] = errs
        else:
            good.append(doc)
    return good, bad


def _summary(doc: dict) -> dict:
    out = dict(doc)
    out["composite"] = compute_composite(doc["dimensions"])
    out["hints"] = generate_hints(doc)
    return out


def _print_result(doc: dict, as_json: bool) -> None:
    s = _summary(doc)
    if as_json:
        print(json.dumps(s, indent=2, sort_keys=True))
        return
    print(f"{s['model']}: composite {s['composite']:.2f} ({s['hardware']['profile']}, source {s['source']})")
    for key in DIMENSIONS:
        d = s["dimensions"][key]
        print(f"  {key}: {_fmt(d['score'])} [{d['status']}]")
    for h in s["hints"]:
        print(f"  hint: {h}")


def _score_tag(tag: str, results_dir: Path, as_json: bool) -> int:
    slug = model_slug(tag)
    path = results_dir / f"{slug}.json"
    if not path.is_file():
        msg = (f"no scorecard result for {tag} (expected results/{slug}.json). "
               "The benchmark runner that produces results is not installed yet; "
               "see docs/SCORECARD-SPEC.md section 8.")
        if as_json:
            print(json.dumps({"model": tag, "status": "missing", "message": msg}, sort_keys=True))
        else:
            print(msg, file=sys.stderr)
        return 3
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        doc = None
    errs = validate(doc) if doc is not None else ["unreadable JSON"]
    if not errs and doc["model"] != tag:
        errs = [f"result model {doc['model']} does not match {tag}"]
    if errs:
        if as_json:
            print(json.dumps({"model": tag, "status": "invalid", "errors": errs}, sort_keys=True))
        else:
            for e in errs:
                print(f"invalid: {e}", file=sys.stderr)
        return 2
    _print_result(doc, as_json)
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "score":
        argv = argv[1:]
    parser = argparse.ArgumentParser(prog="polygraph score", description=__doc__.splitlines()[0])
    parser.add_argument("action", nargs="?", choices=["validate", "leaderboard"])
    parser.add_argument("file", nargs="?")
    parser.add_argument("--model")
    parser.add_argument("--from-kryptos")
    parser.add_argument("--results-dir", default=str(REPO_ROOT / "results"))
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--out", default=str(REPO_ROOT / "SCORECARD.md"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    results_dir = Path(args.results_dir)

    if args.action == "validate":
        if not args.file:
            parser.error("validate needs a result file")
        try:
            doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
            errs = validate(doc)
        except (OSError, ValueError) as exc:
            errs = [f"unreadable JSON: {exc.__class__.__name__}"]
        if args.json:
            print(json.dumps({"file": Path(args.file).name, "valid": not errs, "errors": errs}, sort_keys=True))
        elif errs:
            for e in errs:
                print(f"invalid: {e}")
        else:
            print("valid")
        return 2 if errs else 0

    if args.action == "leaderboard":
        good, bad = load_results(results_dir)
        md = render_leaderboard(good)
        written = None
        if args.write:
            Path(args.out).write_text(md, encoding="utf-8")
            written = Path(args.out).name
        if args.json:
            print(json.dumps({
                "count": len(good),
                "invalid": bad,
                "written": written,
                "markdown": md,
                "ranking": [
                    {"model": r["model"], "composite": compute_composite(r["dimensions"])}
                    for r in sorted(good, key=lambda r: (-compute_composite(r["dimensions"]), r["model_slug"]))
                ],
            }, indent=2, sort_keys=True))
        else:
            if written:
                print(f"wrote {written} ({len(good)} results)", file=sys.stderr)
            else:
                sys.stdout.write(md)
            for name, errs in bad.items():
                print(f"invalid: {name}: " + "; ".join(errs), file=sys.stderr)
        return 2 if bad else 0

    if args.action is None and args.from_kryptos:
        try:
            handoff = json.loads(Path(args.from_kryptos).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print("invalid: Kryptos handoff file is unreadable", file=sys.stderr)
            return 2
        tag = handoff.get("ollama_tag") if isinstance(handoff, dict) else None
        cmd = handoff.get("command") if isinstance(handoff, dict) else None
        if not isinstance(tag, str) or not tag.strip() or cmd not in KRYPTOS_COMMANDS:
            print("invalid: Kryptos handoff needs ollama_tag and command "
                  "(abliterate, tune, import-bundle, install-gguf)", file=sys.stderr)
            return 2
        return _score_tag(tag, results_dir, args.json)

    if args.action is None and args.model:
        return _score_tag(args.model, results_dir, args.json)

    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
