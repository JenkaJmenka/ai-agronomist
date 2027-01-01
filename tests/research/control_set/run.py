"""One arm of the control set: today's score of the code as it is, on the tenant file (ADR-102 D3, D4, D5, §4.4).

``scripts/agents/venv-python.sh -m tests.research.control_set.run --out-dir <dir outside the repository> [--cases <path>]
[--stored-config season_map_only [--rest-level-table {default,empty}]]``

What an arm does, and nothing else:

1. load and validate the cases and the type names (``schema``);
2. the REAL upload: one plain upload of the tenant file (``episodes.run_upload``);
3. the GENERATED upload: the tenant frame with the fixed generated faults
   injected (``generated.build_generated``, seed ``cases['generated_seed']``),
   uploaded once (``episodes.run_upload_frame``);
4. score the real cases on the real upload's episodes and the generated cases on
   the generated upload's episodes, each with its own file span; a case whose
   expected or silent channel is not in the file is ``error`` / ``channel_missing``,
   a generated case whose fault was not injected (or weakened) is ``error`` /
   ``not_injected``;
5. merge both into one result of section 4.4 plus ``meta`` (hashes, commit, the
   counts-only meta of each upload, the injection report, timings, limits L1/L2),
   and check it with ``score.assert_counts_only``.

Options for reading the humidity rest-level rule (ADR-102 section 11, D11 to D13):
``--stored-config season_map_only`` stores the code default season map as the
scratch scope's ``operational_config`` row before each upload;
``--rest-level-table empty`` sets ``stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES``
to ``()`` for the arm (``default`` leaves it); a table option needs a stored
config, and a checkout without the table is ``blocked: not the build``. With
either option, each upload's meta carries the counts-only ``rest_rule`` view and
the printed text one ``rest rule`` line per upload. Without them the arm is today's.

``run_arm(..., calibration=True)`` (ADR-101 section 11.7.3; used by ``statistical_arms``,
not by this command line) adds each upload's counts-only calibration view and the
weeks of its cases to that upload's meta.

The score is a measure, not a gate: ``main`` exits 0 whatever it reads. The
printed text and ``control_set_score.json`` hold case ids, counts and names only;
the normalised episodes (with timestamps) go to ``episodes_today.json`` in the
out-dir, which must lie outside the repository.

Import rule (CS-6): importing this module imports nothing under ``src`` and none
of ``episodes``, ``generated`` or ``tests.research.injection`` (they import
``src.config``). Those are imported inside the functions, as are the stored
document and ``src.models.site_detection.stuck_tolerant`` for the options above.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from tests.research.control_set import schema, score

REPO_ROOT = Path(__file__).resolve().parents[3]
TENANT_ENV = "PASS1_TENANT_CSV"
# Same name as ``src.config.SITE_DETECTOR_ALERTING_FORCE_OFF_ENV``; spelled out so
# that importing this module does not import ``src.config``.
FORCE_OFF_ENV = "SITE_DETECTOR_ALERTING_FORCE_OFF"
EXIT_BLOCKED = 3
BLOCKED_TENANT = f"blocked: {TENANT_ENV} is unset or names no file"
SCORE_FILE = "control_set_score.json"
EPISODES_FILE = "episodes_today.json"

REAL = "real"
GENERATED = "generated"
REASON_CHANNEL_MISSING = "channel_missing"
REASON_NOT_INJECTED = "not_injected"
STORED_CONFIGS = ("season_map_only",)
REST_LEVEL_TABLES = ("default", "empty")
REST_TABLE_ATTR = "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES"
NEEDS_STORED_CONFIG = "a rest-level table needs a stored config: without a season map the rule is inert in both arms"
# Upload meta keys that hold timestamps of the file: kept out of the score.
_UPLOAD_META_DROPPED = frozenset({"file_start", "file_end"})
_TICK = timedelta(microseconds=1)

LIMITS: dict[str, str] = {
    "L1": "LSTM stand-in: a constant score; since ADR-014 B9 the LSTM cannot raise an alert.",
    "L2": (
        "Empty site, one upload, SQLite, the sync path. Production holds earlier uploads, timer runs and "
        "binding states that already moved, so production counts can differ from the scratch run."
    ),
}


class Blocked(Exception):
    """The arm cannot run on this input (for example the tenant file is not the expected one)."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.strip()


def _repository_roots() -> list[Path]:
    """This checkout and, for a git worktree, the main checkout it belongs to."""
    root = REPO_ROOT.resolve()
    roots = [root]
    git = root / ".git"
    if git.is_file():
        text = git.read_text(encoding="utf-8").strip()
        if text.startswith("gitdir:"):
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (root / gitdir).resolve()
            # <main>/.git/worktrees/<name>
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                roots.append(gitdir.parent.parent.parent.resolve())
    return roots


def refuse_inside_repository(path: str | Path, what: str) -> Path:
    """The resolved path; ``ValueError`` when it lies inside the repository (or its main checkout)."""
    resolved = Path(path).expanduser().resolve()
    for root in _repository_roots():
        if resolved == root or resolved.is_relative_to(root):
            raise ValueError(f"refusing to write {what} inside the repository ({root}): {resolved}")
    return resolved


def _data_lines(path: Path) -> int:
    with open(path, "rb") as fh:
        return max(0, sum(1 for _ in fh) - 1)


def _upload_meta(meta: Mapping[str, Any]) -> dict[str, Any]:
    """The counts and names of an upload's meta (CS-2), without the file's timestamps."""
    return {k: v for k, v in meta.items() if k not in _UPLOAD_META_DROPPED}


def _stored_document(name: str) -> dict[str, Any]:
    """The document stored for ``name`` (the one the fault check stores, ADR-090 section 9.3 (b))."""
    from src.models.operational_config_store import default_operational_config
    from tests.research.product import real_data_recheck

    return real_data_recheck.config_arms(default_operational_config())[name]


def rest_rule_lines(result: Mapping[str, Any]) -> list[str]:
    """One line per upload whose meta carries ``rest_rule``: counts and names only."""
    lines: list[str] = []
    for name, up in (result.get("meta", {}).get("uploads") or {}).items():
        rule = up.get("rest_rule") if isinstance(up, Mapping) else None
        if not isinstance(rule, Mapping):
            continue
        present = "present" if rule.get("season_levels_present") else "absent"
        line = f"rest rule ({name}): bindings {rule.get('humidity_bindings')}, levels {present}"
        seasons = rule.get("seasons") or {}
        if seasons:
            line += ", " + ", ".join(f"{s} {v.get('levels_count')}" for s, v in seasons.items())
        lines.append(line)
    return lines


def case_weeks(cases: Sequence[Mapping[str, Any]], file_start: Any) -> dict[str, list[int]]:
    """Per case id, the whole weeks its expected window (tolerances included) touches.

    Counted from the Monday 00:00 UTC of ``file_start`` (``episodes.week_origin``),
    as the calibration view counts its weeks; a week is ``[start, start + 7 days)``.
    Empty lists without a file start.
    """
    from tests.research.control_set import episodes

    origin = episodes.week_origin(file_start)
    out: dict[str, list[int]] = {}
    for case in cases:
        if origin is None:
            out[case["id"]] = []
            continue
        lo, hi = score._window(case)
        first = episodes.week_index(origin, lo)
        last = episodes.week_index(origin, hi - _TICK) if hi > lo else first
        out[case["id"]] = list(range(first, last + 1))
    return out


def _case_errors(
    cases: Sequence[Mapping[str, Any]], channel_keys: set[str], injection: Mapping[str, Mapping[str, Any]]
) -> dict[str, str]:
    errors: dict[str, str] = {}
    for case in cases:
        exp = case["expected"]
        wanted = set(exp.get("channels") or []) | set(exp.get("silent_channels") or [])
        if wanted - channel_keys:
            errors[case["id"]] = REASON_CHANNEL_MISSING
        elif case.get("kind") == GENERATED and injection.get(case["id"], {}).get("not_injected", True):
            errors[case["id"]] = REASON_NOT_INJECTED
    return errors


def _merge(order: Sequence[str], parts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One section 4.4 body (total, confirmed, by_type, cases, unmapped_sources) from the per-upload scores."""
    entries = {c["id"]: c for p in parts for c in p["cases"]}
    by_type: dict[str, dict[str, int]] = {}
    for p in parts:
        for t in p["by_type"]:
            slot = by_type.setdefault(t["name"], {"passed": 0, "cases": 0})
            slot["passed"] += t["passed"]
            slot["cases"] += t["cases"]

    def tally(key: str) -> dict[str, int]:
        return {"passed": sum(p[key]["passed"] for p in parts), "cases": sum(p[key]["cases"] for p in parts)}

    return {
        "total": tally("total"),
        "confirmed": tally("confirmed"),
        "by_type": [{"name": name, **by_type[name]} for name in sorted(by_type)],
        "cases": [entries[cid] for cid in order],
        "unmapped_sources": sorted({s for p in parts for s in p["unmapped_sources"]}),
    }


# ---------------------------------------------------------------------------
# the arm
# ---------------------------------------------------------------------------


def run_arm(
    tenant_csv: str | Path,
    *,
    cases_path: str | Path | None = None,
    types_path: str | Path | None = None,
    extra_env: Mapping[str, str] | None = None,
    episodes_out: str | Path | None = None,
    expected_sha256: str | None = None,
    stored_config: str | None = None,
    rest_level_table: str | None = None,
    calibration: bool = False,
) -> dict[str, Any]:
    """Today's score of one arm on ``tenant_csv``: the section 4.4 result with ``meta``.

    ``stored_config`` (None or ``'season_map_only'``) and ``rest_level_table`` (None,
    ``'default'`` or ``'empty'``) read the humidity rest-level rule (ADR-102 D11 to D13).
    ``calibration`` (ADR-101 section 11.7.3): both uploads read the counts-only
    calibration view, kept as ``meta['uploads'][kind]['calibration']``, and each
    upload's meta also names, per case of its kind, the integer weeks the case's
    expected window touches (``case_weeks``, counted as the view's weeks are).
    """
    if stored_config is not None and stored_config not in STORED_CONFIGS:
        raise ValueError(f"stored_config must be one of {STORED_CONFIGS} or None, not {stored_config!r}")
    if rest_level_table is not None and rest_level_table not in REST_LEVEL_TABLES:
        raise ValueError(f"rest_level_table must be one of {REST_LEVEL_TABLES} or None, not {rest_level_table!r}")
    if rest_level_table is not None and stored_config is None:
        raise ValueError(NEEDS_STORED_CONFIG)
    t_total = time.monotonic()
    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    tenant = Path(tenant_csv)
    cases_path = Path(cases_path) if cases_path is not None else schema.CASES_PATH
    types_path = Path(types_path) if types_path is not None else cases_path.with_name("types.json")
    out_path = refuse_inside_repository(episodes_out, "the episode file") if episodes_out is not None else None

    # (a) cases and types, validated
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    # (b) the tenant file must be the expected one
    tenant_sha = schema.file_sha256(tenant)
    if expected_sha256 is not None and tenant_sha != expected_sha256:
        raise Blocked(f"tenant file sha256 {tenant_sha} differs from the expected {expected_sha256}")

    # The rule's own table (ADR-102 D12), imported here: importing run imports nothing under src.
    stuck_module = None
    if rest_level_table is not None:
        from src.models.site_detection import stuck_tolerant as stuck_module

        if not hasattr(stuck_module, REST_TABLE_ATTR):
            raise Blocked(f"not the build: stuck_tolerant has no {REST_TABLE_ATTR}")
    document = _stored_document(stored_config) if stored_config is not None else None
    rest_rule = rest_level_table is not None or stored_config is not None
    upload_options: dict[str, Any] = {}
    if document is not None:
        upload_options = {"stored_config": document, "rest_rule": rest_rule}
    if calibration:
        upload_options["calibration"] = True

    # Imported here, not at the top: they import src.config (CS-6 sets switches first).
    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    frame = corpus.read_raw_csv(tenant)
    channel_keys = set(corpus.channel_columns(frame))

    saved_table = getattr(stuck_module, REST_TABLE_ATTR) if stuck_module is not None else None
    if rest_level_table == "empty":
        setattr(stuck_module, REST_TABLE_ATTR, ())
    try:
        # (c) the real upload
        t0 = time.monotonic()
        real = episodes.run_upload(tenant, extra_env=extra_env, **upload_options)
        real_seconds = round(time.monotonic() - t0, 1)

        # (d) the generated upload
        t0 = time.monotonic()
        injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
        del frame
        gen = episodes.run_upload_frame(injected, extra_env=extra_env, **upload_options)
        del injected
        gen_seconds = round(time.monotonic() - t0, 1)
    finally:
        if rest_level_table == "empty":
            setattr(stuck_module, REST_TABLE_ATTR, saved_table)

    # (e) each kind on its own upload, with its own file span
    errors = _case_errors(cases, channel_keys, injection)
    real_cases = [c for c in cases if c["kind"] == REAL]
    gen_cases = [c for c in cases if c["kind"] == GENERATED]
    parts = [
        score.score_cases(real_cases, real["episodes"], types, file_start=real["meta"]["file_start"],
                          file_end=real["meta"]["file_end"], errors=errors),
        score.score_cases(gen_cases, gen["episodes"], types, file_start=gen["meta"]["file_start"],
                          file_end=gen["meta"]["file_end"], errors=errors),
    ]

    # (f) one result of section 4.4 plus meta
    cases_sha = schema.file_sha256(cases_path)
    result: dict[str, Any] = {
        "set_version": doc["set_version"],
        "cases_sha256": cases_sha,
        **_merge([c["id"] for c in cases], parts),
    }
    uploads: dict[str, Any] = {
        REAL: {**_upload_meta(real["meta"]), "seconds": real_seconds},
        GENERATED: {**_upload_meta(gen["meta"]), "seconds": gen_seconds, "injection": dict(injection)},
    }
    if calibration:
        for kind, upload, kind_cases in ((REAL, real, real_cases), (GENERATED, gen, gen_cases)):
            uploads[kind]["calibration"] = list(upload["meta"].get("calibration") or [])
            uploads[kind]["case_weeks"] = case_weeks(kind_cases, upload["meta"]["file_start"])
    result["meta"] = {
        "set_version": doc["set_version"],
        "cases_sha256": cases_sha,
        "types_sha256": schema.file_sha256(types_path),
        "commit": _git("rev-parse", "HEAD"),
        "tracked_changes_at_run": bool(_git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "tenant": {"sha256": tenant_sha, "data_lines": _data_lines(tenant)},
        "uploads": uploads,
        "extra_env": dict(extra_env) if extra_env is not None else None,
        "stored_config": stored_config,
        "rest_level_table": rest_level_table,
        "seconds_total": round(time.monotonic() - t_total, 1),
        "limits": dict(LIMITS),
    }

    # (g) counts only
    score.assert_counts_only(result)

    # (h) the episodes, with timestamps, outside the repository only
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps({REAL: real["episodes"], GENERATED: gen["episodes"]}, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return result


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.research.control_set.run",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", required=True, type=Path, help="directory outside the repository")
    parser.add_argument("--cases", type=Path, default=None, help="cases.json (default: the committed set)")
    parser.add_argument("--stored-config", choices=STORED_CONFIGS, default=None,
                        help="store this document as the scratch site's operational_config before each upload")
    parser.add_argument("--rest-level-table", choices=REST_LEVEL_TABLES, default=None,
                        help="the humidity rest-level table for this arm (needs --stored-config)")
    args = parser.parse_args(argv)

    if args.rest_level_table is not None and args.stored_config is None:
        print(f"blocked: {NEEDS_STORED_CONFIG}")
        return EXIT_BLOCKED

    value = os.environ.get(TENANT_ENV, "").strip()
    if not value or not Path(value).is_file():
        print(BLOCKED_TENANT)
        return EXIT_BLOCKED
    try:
        out_dir = refuse_inside_repository(args.out_dir, "the score")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return EXIT_BLOCKED
    if os.environ.get(FORCE_OFF_ENV, "").strip():
        print(f"blocked: {FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    score_path = out_dir / SCORE_FILE
    episodes_path = out_dir / EPISODES_FILE
    try:
        result = run_arm(value, cases_path=args.cases, episodes_out=episodes_path,
                         stored_config=args.stored_config, rest_level_table=args.rest_level_table)
    except Blocked as exc:
        print(f"blocked: {exc}")
        return EXIT_BLOCKED
    score_path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in score.render_text(result) + rest_rule_lines(result):
        print(line)
    print(f"wrote {score_path}")
    print(f"wrote {episodes_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
