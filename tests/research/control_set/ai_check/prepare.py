"""The free step of the AI check in one command: episode file, cards, dry run (ADR-113 D5, D6, D7, section 4.3; PC-5).

    python -m tests.research.control_set.ai_check.prepare --control-set-dir DIR --out-dir DIR --ceiling-usd X \\
        [--arm with_repeats|no_repeats] [--cases FILE]
    python -m tests.research.control_set.ai_check.prepare --check-summary --out-dir DIR --ceiling-usd X [--arm ARM]

NO PAID CALL: this module builds no provider and no gateway, needs no key and removes ``ANTHROPIC_API_KEY`` and
``VOYAGE_API_KEY`` from its own environment before anything else.

The free step, in this order; a step that ends blocked, refused or with an error ends the command with that
step's exit code and its line, and later steps do not run:

0. blocked (exit 3, every problem listed at once, nothing created) when ``AI_REVIEW_EVAL_LIVE`` is set, a
   variable whose name starts with ``LLM_`` is set, ``SITE_DETECTOR_ALERTING_FORCE_OFF`` is set,
   ``PASS1_TENANT_CSV`` is unset or names no file, ``--control-set-dir`` lacks ``episodes_today.json`` or
   ``control_set_score.json``, ``--cases`` names no file, or ``--out-dir`` lies inside the repository;
1. the episode file: ``ai_check.episodes`` on the control-set dir, ``--out <out-dir>/episodes.json``;
2. the cards: ``ai_check.cards`` with ``--out <out-dir>/cards.json --facts-out <out-dir>/card_facts.json``;
3. the dry run with the functions of ``tests.research.ai_review_eval.run`` (``load_inputs``,
   ``estimate_by_arm``). The price is read from run 1's committed meta (``price_input``, ``price_output``),
   never typed here. The selection is both arms, or the one arm of ``--arm``; its bound is the SUM of the bounds
   of its arms, and it is refused (exit 2) when that sum is above ``--ceiling-usd``. The expectation is
   (the selection's estimated input tokens x price_input + its calls x M x price_output) / 1 000 000 with
   M = ``tokens.output / calls.recorded`` of run 1's meta: an expectation, not a bound;
4. ``<out-dir>/prepare_summary.json`` with the keys of ADR-113 section 4.3 (counts, hashes, names and USD
   figures; no episode id, no timestamp, no reading); also written when the dry run is refused;
5. stdout, counts only, ending with ``dry run: PASS`` (or the ``refused:`` line).

``--check-summary`` (free, reads only): exit 0 and the plan, cost-bound and expected lines again when
``<out-dir>/prepare_summary.json`` exists, its dry_run is PASS, its hashes equal the sha256 of
``<out-dir>/episodes.json`` and ``cards.json``, its ceiling equals ``--ceiling-usd`` and its arms equal the
selection of ``--arm``; else exit 2 with a ``refused:`` line naming what failed. One selection per out-dir.

``--ceiling-usd`` is required and follows the rule of the runner's flag: a finite number above 0 and at most
``run.CEILING_USD``, else exit 2.

Exit codes: 0 dry run PASS; 1 error; 2 refused; 3 blocked. Nothing under ``src/`` imports this module.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

from tests.research.ai_review_eval import run as runner
from tests.research.control_set import run as cs_run
from tests.research.kb_eval.gitinfo import run_state

REPO_ROOT = Path(__file__).resolve().parents[4]
RUN1_META_REL = "tests/research/results/ai_review_run1_run_meta.json"
RUN1_META = REPO_ROOT / RUN1_META_REL

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REFUSED = 2
EXIT_BLOCKED = 3

PASS, REFUSED = "PASS", "REFUSED"
REMOVED_KEYS = ("ANTHROPIC_API_KEY", "VOYAGE_API_KEY")
LIVE_ENV = runner.LIVE_ENV
LLM_PREFIX = "LLM_"
FORCE_OFF_ENV = cs_run.FORCE_OFF_ENV
TENANT_ENV = cs_run.TENANT_ENV

EPISODES_TODAY = cs_run.EPISODES_FILE
SCORE_FILE = cs_run.SCORE_FILE
EPISODES_OUT = "episodes.json"
CARDS_OUT = "cards.json"
FACTS_OUT = "card_facts.json"
SUMMARY_OUT = "prepare_summary.json"

KINDS = ("upload", "linked", "inserted")
STATUS_PREFIXES = ("blocked:", "refused:", "error:")
LABELS_LINE = "labels: every expected verdict is a proposal until Eugene confirms the case"

SUMMARY_KEYS = (
    "episodes_sha256", "cards_sha256", "commit", "tracked_changes_at_run", "control_set", "price", "ceiling_usd",
    "arms", "cases", "episodes", "plan", "bound_usd", "expected_usd", "dry_run",
)


class StepFailed(Exception):
    """A step ended the command: ``code`` is its exit code, ``lines`` its status lines."""

    def __init__(self, code: int, lines: Sequence[str]) -> None:
        super().__init__(code)
        self.code = code
        self.lines = list(lines)


# ---------------------------------------------------------------------------- steps (1) and (2)
# Module-level functions so tests can replace them; both run in this process.


def make_episodes(argv: list[str]) -> int:
    """Step (1): ``ai_check.episodes`` with this argv."""
    from tests.research.control_set.ai_check import episodes

    return episodes.main(argv)


def make_cards(argv: list[str]) -> int:
    """Step (2): ``ai_check.cards`` with this argv (the tenant file is read from PASS1_TENANT_CSV)."""
    from tests.research.control_set.ai_check import cards

    return cards.main(argv)


def _call_step(name: str, fn: Callable[[list[str]], int], argv: list[str]) -> None:
    """Run one step with its output captured; its output goes to stderr; StepFailed on a non-zero exit."""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fn(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 - the class only, never the text (ADR-095 N5)
        raise StepFailed(EXIT_ERROR, [f"error: {type(exc).__name__}; in the {name} step"]) from None
    text = out.getvalue() + err.getvalue()
    if code == EXIT_OK:
        sys.stderr.write(text)
        return
    lines = [ln for ln in text.splitlines() if ln.startswith(STATUS_PREFIXES)]
    raise StepFailed(int(code), lines or [f"error: the {name} step ended with exit {code}"])


# ---------------------------------------------------------------------------- step (0)


def blocked_problems(control_set_dir: Path, out_dir: Path, cases: Path | None) -> list[str]:
    """Every reason the free step cannot start, in one list."""
    problems: list[str] = []
    if os.environ.get(LIVE_ENV) is not None:
        problems.append(f"{LIVE_ENV} is set; the free step makes no call")
    llm = sorted(k for k in os.environ if k.startswith(LLM_PREFIX))
    if llm:
        problems.append(f"variables starting with {LLM_PREFIX} are set ({', '.join(llm)})")
    if os.environ.get(FORCE_OFF_ENV) is not None:
        problems.append(f"{FORCE_OFF_ENV} is set; the control set's upload ran without it")
    tenant = os.environ.get(TENANT_ENV, "")
    if not tenant or not Path(tenant).is_file():
        problems.append(f"{TENANT_ENV} is unset or names no file")
    for name in (EPISODES_TODAY, SCORE_FILE):
        if not (Path(control_set_dir) / name).is_file():
            problems.append(f"--control-set-dir {control_set_dir} has no {name}")
    if cases is not None and not Path(cases).is_file():
        problems.append(f"--cases {cases} names no file")
    try:
        cs_run.refuse_inside_repository(out_dir, "the AI-check files")
    except ValueError:
        problems.append(f"--out-dir {out_dir} lies inside the repository; its files hold episode times or readings")
    return problems


# ---------------------------------------------------------------------------- step (3): price and dry run


def read_run1_meta(path: Path) -> tuple[Fraction, Fraction, Fraction]:
    """``(price_input, price_output, M)`` from run 1's meta; M = tokens.output / calls.recorded."""
    try:
        meta = json.loads(Path(path).read_text(encoding="utf-8"))
        pin = Fraction(str(meta["price_input"]))
        pout = Fraction(str(meta["price_output"]))
        m = Fraction(int(meta["tokens"]["output"]), int(meta["calls"]["recorded"]))
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError):
        raise runner.Refused(
            f"run 1's meta {path} is not readable or lacks price_input, price_output, tokens.output or calls.recorded"
        ) from None
    if pin <= 0 or pout <= 0 or m <= 0:
        raise runner.Refused(f"run 1's meta {path} has a price or an output per call that is not above 0")
    return pin, pout, m


def selection_of(arm: str | None) -> list[str]:
    return [a for a in runner.ARMS if arm is None or a == arm]


def _usd(x: float) -> str:
    return f"{x:.2f}"


def _price_source(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def plan_lines(summary: Mapping[str, Any], m: Fraction) -> list[str]:
    """The plan, estimate, cost-bound and expected lines, from the summary alone (and run 1's M)."""
    by_arm = summary["plan"]["by_arm"]
    arms = list(summary["arms"])
    price = summary["price"]
    lines = [f"plan: {summary['plan']['calls']} calls; " + "; ".join(f"arm {a} {by_arm[a]['calls']}" for a in arms)]
    for a in arms:
        lines.append(
            f"estimate: arm {a} input {by_arm[a]['input_tokens']} tokens at the factor {runner._factor_text()}, "
            f"output at most {by_arm[a]['output_tokens']} tokens"
        )
    bounds = ", ".join(f"arm {a} USD {_usd(by_arm[a]['bound_usd'])}" for a in arms)
    lines.append(
        f"cost bound: {bounds}, selection USD {_usd(summary['bound_usd'])} at "
        f"{runner._num(Fraction(str(price['input'])))} / {runner._num(Fraction(str(price['output'])))} "
        f"per million tokens (price of run 1's meta); ceiling USD {runner._num(Fraction(str(summary['ceiling_usd'])))}"
    )
    lines.append(
        f"expected: about USD {_usd(summary['expected_usd'])} at run 1's measured output of {float(m):.1f} tokens "
        "per call; an expectation, not a bound"
    )
    return lines


# ---------------------------------------------------------------------------- step (4): the summary


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_summary(
    out_dir: Path,
    selection: Sequence[str],
    ceiling: Fraction,
    meta_path: Path,
) -> tuple[dict[str, Any], Fraction, Fraction]:
    """The summary of section 4.3 (dry_run still unset), the selection's bound and M."""
    pin, pout, m = read_run1_meta(meta_path)
    episodes_path, cards_path = out_dir / EPISODES_OUT, out_dir / CARDS_OUT
    ep_doc = _read_json(episodes_path)
    try:
        inputs, plan = runner.load_inputs(argparse.Namespace(episodes=episodes_path, cards=cards_path))
    except runner.Refused as exc:
        # The runner's text can name an episode id (it holds a timestamp); stdout holds counts only.
        text = str(exc)
        for e in ep_doc.get("episodes", []):
            text = text.replace(str(e.get("episode_id")), "an episode")
        raise runner.Refused(text) from None
    by_arm = runner.estimate_by_arm(plan, inputs, pin, pout)
    bound = sum((by_arm[a]["_bound"] for a in selection), Fraction(0))
    calls = sum(by_arm[a]["calls"] for a in selection)
    input_tokens = sum(by_arm[a]["input_tokens"] for a in selection)
    expected = (input_tokens * pin + calls * m * pout) / runner.MILLION

    card_doc = _read_json(cards_path)
    cards = card_doc.get("cards") if isinstance(card_doc, dict) else None
    facts_doc = _read_json(out_dir / FACTS_OUT)
    facts = facts_doc.get("episodes") if isinstance(facts_doc, dict) else None
    if not isinstance(cards, dict) or not isinstance(facts, list):
        raise runner.Refused("the card file or the facts file of the card step has no 'cards' or 'episodes'")

    entries = list(ep_doc["episodes"])
    cards_of = Counter(c for f in facts for c in f.get("case_ids", []))
    readings_of = Counter(c for f in facts if f.get("has_readings") is True for c in f.get("case_ids", []))
    by_row = Counter(f.get("row") for f in facts)
    source = ep_doc.get("source") or {}
    meta = ep_doc.get("meta") or {}
    commit, tracked = run_state()
    summary: dict[str, Any] = {
        "episodes_sha256": inputs.episodes_sha256,
        "cards_sha256": inputs.cards_sha256,
        "commit": commit,
        "tracked_changes_at_run": tracked,
        "control_set": {
            "commit": source.get("control_set_commit"),
            "set_version": source.get("set_version"),
            "cases_sha256": source.get("cases_sha256"),
        },
        "price": {"input": runner._meta_number(pin), "output": runner._meta_number(pout),
                  "source": _price_source(meta_path)},
        "ceiling_usd": runner._meta_number(ceiling),
        "arms": list(selection),
        "cases": [
            {
                "case_id": c["case_id"],
                "expected_verdict": c["expected_verdict"],
                "label_status": c["label_status"],
                "episodes": c["episodes"],
                "cards": cards_of.get(c["case_id"], 0),
                "cards_with_readings": readings_of.get(c["case_id"], 0),
            }
            for c in ep_doc["cases"]
        ],
        "episodes": {
            "distinct": len(entries),
            "pairs": meta.get("pairs", sum(len(e.get("cases", [])) for e in entries)),
            "in_several_cases": meta.get("in_several_cases", sum(1 for e in entries if len(e.get("cases", [])) > 1)),
            "conflict": meta.get("conflict", sum(1 for e in entries if e.get("expected_verdict") == "conflict")),
            "skipped_no_card": sum(1 for e in entries if str(e["episode_id"]) not in cards),
            "by_source": dict(sorted(Counter("+".join(e.get("sources", [])) for e in entries).items())),
            "by_row": {k: by_row.get(k, 0) for k in KINDS},
        },
        "plan": {
            "calls": calls,
            "by_arm": {
                a: {
                    "calls": by_arm[a]["calls"],
                    "input_tokens": by_arm[a]["input_tokens"],
                    "output_tokens": by_arm[a]["output_tokens"],
                    "bound_usd": float(by_arm[a]["_bound"]),
                }
                for a in selection
            },
        },
        "bound_usd": float(bound),
        "expected_usd": float(expected),
        "dry_run": None,
    }
    return summary, bound, m


def count_lines(summary: Mapping[str, Any]) -> list[str]:
    lines = [
        f"{c['case_id']}: expected {c['expected_verdict']} ({c['label_status']}), episodes {c['episodes']}, "
        f"cards {c['cards']}, with readings {c['cards_with_readings']}"
        for c in summary["cases"]
    ]
    e = summary["episodes"]
    lines.append(
        f"episodes: distinct {e['distinct']}, pairs {e['pairs']}, in several cases {e['in_several_cases']}, "
        f"conflict {e['conflict']}, skipped {e['skipped_no_card']}"
    )
    return lines


# ---------------------------------------------------------------------------- commands


def free_step(args: argparse.Namespace) -> int:
    # (0) the keys leave this process's environment before anything else.
    for key in REMOVED_KEYS:
        os.environ.pop(key, None)
    control_set_dir, out_dir = Path(args.control_set_dir), Path(args.out_dir)
    problems = blocked_problems(control_set_dir, out_dir, args.cases)
    if problems:
        for p in problems:
            print(f"blocked: {p}")
        return EXIT_BLOCKED
    selection = selection_of(args.arm)
    ceiling: Fraction = args.ceiling_usd
    out_dir = out_dir.expanduser().resolve()
    summary_path = out_dir / SUMMARY_OUT
    # A summary of an earlier free step must not outlive a new one that stops early.
    summary_path.unlink(missing_ok=True)
    try:
        # (1) the episode file
        argv = [
            "--episodes-today", str(control_set_dir / EPISODES_TODAY),
            "--score", str(control_set_dir / SCORE_FILE),
            "--out", str(out_dir / EPISODES_OUT),
        ]
        if args.cases is not None:
            argv += ["--cases", str(args.cases)]
        _call_step("episode", make_episodes, argv)
        # (2) the cards
        _call_step("card", make_cards, [
            "--episodes", str(out_dir / EPISODES_OUT),
            "--out", str(out_dir / CARDS_OUT),
            "--facts-out", str(out_dir / FACTS_OUT),
        ])
    except StepFailed as exc:
        for line in exc.lines:
            print(line)
        return exc.code

    # (3) the dry run
    try:
        summary, bound, m = build_summary(out_dir, selection, ceiling, RUN1_META)
    except runner.Refused as exc:
        print(f"refused: {exc}")
        return EXIT_REFUSED
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {type(exc).__name__}; in the dry run")
        return EXIT_ERROR
    refused = bound > ceiling
    summary["dry_run"] = REFUSED if refused else PASS

    # (4) the summary, written also when refused
    summary_path.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")

    # (5) stdout, counts only
    for line in count_lines(summary) + plan_lines(summary, m) + [LABELS_LINE]:
        print(line)
    if refused:
        print(
            f"refused: the cost bound of the selection USD {_usd(float(bound))} is above the ceiling "
            f"USD {runner._num(ceiling)}"
        )
        return EXIT_REFUSED
    print("dry run: PASS")
    return EXIT_OK


def check_summary(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    selection = selection_of(args.arm)
    try:
        summary = _read_json(out_dir / SUMMARY_OUT)
        if not isinstance(summary, dict):
            raise ValueError
    except (OSError, ValueError):
        print(f"refused: {out_dir / SUMMARY_OUT} is missing or not JSON; run the free step first")
        return EXIT_REFUSED
    failed: list[str] = []
    if summary.get("dry_run") != PASS:
        failed.append(f"its dry_run is {summary.get('dry_run')!r}, not PASS")
    for key, name in (("episodes_sha256", EPISODES_OUT), ("cards_sha256", CARDS_OUT)):
        try:
            actual = _sha256(out_dir / name)
        except OSError:
            actual = None
        if actual is None or summary.get(key) != actual:
            failed.append(f"its {key} differs from the sha256 of {name}")
    try:
        same_ceiling = Fraction(str(summary.get("ceiling_usd"))) == args.ceiling_usd
    except (ValueError, ZeroDivisionError):
        same_ceiling = False
    if not same_ceiling:
        failed.append(f"its ceiling_usd {summary.get('ceiling_usd')} is not --ceiling-usd {runner._num(args.ceiling_usd)}")
    if summary.get("arms") != selection:
        failed.append(f"its arms {summary.get('arms')} are not the selection {selection}")
    if failed:
        print(f"refused: the summary of the free step does not fit: {'; '.join(failed)}; run the free step again")
        return EXIT_REFUSED
    try:
        _, _, m = read_run1_meta(RUN1_META)
        lines = plan_lines(summary, m)
    except runner.Refused as exc:
        print(f"refused: {exc}")
        return EXIT_REFUSED
    except (KeyError, TypeError, ValueError):
        print("refused: the summary of the free step lacks a plan, price or bound key; run the free step again")
        return EXIT_REFUSED
    for line in lines:
        print(line)
    print("check summary: PASS")
    return EXIT_OK


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m tests.research.control_set.ai_check.prepare", description=__doc__.split("\n\n")[0]
    )
    p.add_argument("--control-set-dir", type=Path, default=None,
                   help=f"the control-set run's directory with {EPISODES_TODAY} and {SCORE_FILE}")
    p.add_argument("--out-dir", type=Path, required=True, help="the AI-check directory; outside the repository")
    p.add_argument(
        "--ceiling-usd", type=runner._ceiling, required=True,
        help=f"required; a finite number of USD above 0 and at most CEILING_USD {runner.CEILING_USD}",
    )
    p.add_argument("--arm", choices=runner.ARMS, default=None, help="one arm only; default: both arms")
    p.add_argument("--cases", type=Path, default=None, help="cases.json for the episode step (default: the committed set)")
    p.add_argument("--check-summary", action="store_true",
                   help="free, reads only: check the summary of the free step for the paid script")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.check_summary:
        return check_summary(args)
    if args.control_set_dir is None:
        parser.error("--control-set-dir is required for the free step")
    return free_step(args)


if __name__ == "__main__":
    sys.exit(main())
