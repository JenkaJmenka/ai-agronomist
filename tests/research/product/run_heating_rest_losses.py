"""Why the heating-rest rule cleared the lost REAL-1 true pipe episodes: one tenant run, report only (HR-5).

``scripts/agents/venv-python.sh -m tests.research.product.run_heating_rest_losses --out <json>
[--recheck <json>] [--before <json>]``

What the run does, and nothing else:

1. blocks with exit 3, one stderr line and nothing written when
   ``SITE_DETECTOR_ALERTING_FORCE_OFF`` is set, when ``PASS1_TENANT_CSV`` is
   unset or names no file, or when ``run_recheck_followup.tenants_differ``
   over the tenant file's sha256, REAL-1's and the recheck's is True;
2. ONE call of REAL-1's ``run`` in arm ``no_config`` through
   ``run_real_data_recheck.run_arm`` (stored document None), with
   ``run_real_data_check._read_tables`` wrapped for that call: the original
   runs, then, from the same scratch database, the params of the
   stuck_tolerant heating-pipe bindings are kept in memory and the binding's
   channel and its heating_rest block's air, setpoint and outdoor channels
   are read with ``load_channel_frame`` (the loader the detection run uses)
   over the stored file span. The wrappers are restored in a ``finally``.
   This module calibrates nothing: the upload trigger does, as in production;
3. per binding, read-only, with stuck_tolerant's own functions: the finite
   pipe series (``_finite_series``), the trailing-window start indices of
   the flatness test for the binding's ``min_hours`` (``_rolling``), the
   demand columns at those samples (``_aligned_column``) and the heating
   explanation (``_heating_explained``);
4. ``span_facts`` per loss, ``build_report`` and ``render_report``; writes the
   JSON (indent 1) and the Markdown beside it. The heating_rest block's
   ``margin`` and every level stay in memory.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

from src.api.services.site_detection_data import load_channel_frame
from src.models.site_detection import stuck_tolerant as st
from tests.research.product import heating_rest_check as hrc
from tests.research.product import heating_rest_losses as hrl
from tests.research.product import real_data_check as rdc
from tests.research.product import run_real_data_check as real1
from tests.research.product import run_real_data_recheck as rrun
from tests.research.product import run_recheck_followup as followup_run

REPO_ROOT = real1.REPO_ROOT
RESULTS = REPO_ROOT / "tests" / "research" / "results"
DEFAULT_RECHECK = RESULTS / "real_data_recheck_heating_rest.json"
DEFAULT_BEFORE = RESULTS / "real_data_check.json"
TENANT_ENV = real1.TENANT_ENV
FORCE_OFF_ENV = real1.FORCE_OFF_ENV
EXIT_BLOCKED = real1.EXIT_BLOCKED
_INCLUSIVE_END = dt.timedelta(microseconds=1)

READINGS_SOURCE = (
    "raw_readings of the run's own scratch database (the upload's stored readings of the tenant file), read with "
    "src.api.services.site_detection_data.load_channel_frame over the stored file span for the pipe channel and "
    "the heating_rest block's air, setpoint and outdoor channels; the explanation is stuck_tolerant._heating_explained "
    "over stuck_tolerant._finite_series of the pipe channel, with the window start indices of "
    "stuck_tolerant._rolling for the binding's min_hours"
)


def _blocked(message: str) -> int:
    print(f"blocked: {message}", file=sys.stderr)
    return EXIT_BLOCKED


def collect(source: Path, pipe_keys: list[str], meta: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """One REAL-1 run in arm no_config; per pipe binding the in-memory series, explanation and params.

    Returns (REAL-1's report of the run, {binding_key: {...}}). Nothing of the second leaves this module
    except through ``span_facts`` and ``demand_keys``.
    """
    kept: dict[str, Any] = {}
    original_read = real1._read_tables

    async def read_and_keep(sessions):
        tables = await original_read(sessions)
        rows = [r for r in tables["detector_rows"]
                if r["detector_id"] == hrl.STUCK_ID and r["binding_key"] in pipe_keys]
        file_start, file_end = tables["file_start"], tables["file_end"]
        for row in rows:
            params = dict(row.get("params") or {})
            block = params.get("heating_rest")
            channel = str((row.get("channels") or [row["binding_key"]])[0])
            item: dict[str, Any] = {"params_has_heating_rest": "heating_rest" in params,
                                    "heating_rest": block if isinstance(block, dict) else None,
                                    "usable": bool(params.get("usable")), "min_hours": params.get("min_hours")}
            if isinstance(block, dict) and params.get("usable") and file_start is not None:
                keys = [channel] + [str(block[k]) for k in hrl.DEMAND_SOURCES if block.get(k) is not None]
                async with sessions() as db:
                    frame = await load_channel_frame(
                        db, tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID,
                        since=file_start, until=file_end + _INCLUSIVE_END, channel_keys=list(dict.fromkeys(keys)),
                    )
                s = st._finite_series(frame, channel)
                start_idx = st._rolling(s, float(params["min_hours"]))[3]

                def column(name: str, frame=frame, block=block, s=s):
                    key = block.get(name)
                    if key is None:
                        return [float("nan")] * len(s)
                    return st._aligned_column(frame, str(key), s.index)

                item.update({
                    "index": s.index,
                    "air": column("air"),
                    "setpoint": column("setpoint"),
                    "outdoor": column("outdoor"),
                    "explained": st._heating_explained(s, frame, block, start_idx),
                })
            kept[row["binding_key"]] = item
        return tables

    real1._read_tables = read_and_keep
    try:
        report, _ = rrun.run_arm(source, meta, None)
    finally:
        real1._read_tables = original_read
    return report, kept


def _run_matches_recheck(report: dict[str, Any], recheck: dict[str, Any], pipe_keys: list[str]) -> bool:
    """The run's stuck_tolerant pipe episodes equal the recheck's no_config ones (binding, onset, end)."""
    def spans(episodes):
        return sorted((e["binding_key"], e["onset"], e["end"]) for e in episodes
                      if e["detector"] == hrl.STUCK_ID and e["binding_key"] in pipe_keys)
    return spans(report["episodes"]) == spans(recheck["arms"][hrl.ARM]["episodes"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--recheck", type=Path, default=DEFAULT_RECHECK)
    parser.add_argument("--before", type=Path, default=DEFAULT_BEFORE)
    args = parser.parse_args(argv)

    if os.environ.get(FORCE_OFF_ENV, "").strip():
        return _blocked(f"{FORCE_OFF_ENV} is set; this run checks the alerting switch as merged")
    value = os.environ.get(TENANT_ENV, "")
    source = Path(value) if value else None
    if source is None or not source.is_file():
        return _blocked(f"{TENANT_ENV} is unset or names no file")

    before = json.loads(Path(args.before).read_text(encoding="utf-8"))
    recheck = json.loads(Path(args.recheck).read_text(encoding="utf-8"))
    sha = real1.file_sha256(source)
    shas = {"tenant": sha, "before": followup_run.tenant_sha(before), "recheck": followup_run.tenant_sha(recheck)}
    if followup_run.tenants_differ(shas):
        return _blocked(f"tenant sha256 differ or are missing: {shas}")

    pipes = hrc.pipe_keys(before)
    lost = hrl.losses(before, recheck)
    with open(source, "rb") as fh:
        data_lines = max(0, sum(1 for _ in fh) - 1)
    run_meta = {"arm": hrl.ARM, "commit": real1._git("rev-parse", "HEAD"),
                "tenant": {"sha256": sha, "data_lines": data_lines}, "d1_limits": list(rdc.D1_LIMITS)}
    report, kept = collect(source, pipes, run_meta)
    if not _run_matches_recheck(report, recheck, pipes):
        return _blocked("the run's stuck_tolerant pipe episodes differ from the recheck's no_config episodes")

    entries = []
    for e in lost:
        item = kept.get(e["binding_key"])
        if item is None or "explained" not in item:
            return _blocked(f"binding {e['binding_key']} has no usable heating_rest params in this run")
        block = item["heating_rest"]
        entries.append({
            "loss": e,
            "demand_keys": hrl.demand_keys(block),
            "params_has_heating_rest": item["params_has_heating_rest"],
            "episode_now": hrl.episode_now(e, recheck),
            "facts": hrl.span_facts(item["index"], item["air"], item["setpoint"], item["outdoor"],
                                    item["explained"], float(block["margin"]), e["onset"], e["end"]),
        })
    meta = {
        "task": "HR-5",
        "adr": "ADR-058 D5",
        "arm": hrl.ARM,
        "recheck_path": followup_run.repo_relative(args.recheck),
        "recheck_commit": (recheck.get("meta") or {}).get("commit"),
        "before_path": followup_run.repo_relative(args.before),
        "before_commit": (before.get("meta") or {}).get("commit"),
        "tenant_sha256": sha,
        "pipe_keys": pipes,
        "readings_source": READINGS_SOURCE,
        "limits": list(hrl.LIMITS),
    }
    out = hrl.build_report(meta, entries)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(hrl.render_report(out), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
