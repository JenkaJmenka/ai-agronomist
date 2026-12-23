"""The five switch arms of the control set's leave-one-out (ADR-102 D6).

Each arm is a switch today's code already has. It is applied ONLY inside the
fresh child process of the harness, before any upload module is imported; no
file under ``src/`` changes and no production flag is touched.

| Arm | Switch | Where it is read |
|---|---|---|
| ``site_detectors`` | env ``SITE_DETECTORS_ENABLED=false`` | ``site_detection_settings.py:47``, at call time |
| ``drift_watch`` | env ``DRIFT_WATCH_SHADOW_ENABLED=0`` | ``config.py:2493``, at import of ``src.config`` |
| ``statistical`` | ``src.config.LEGACY_ROLLING_Z_ENABLED['batch'] = False`` | ``profiles.py:68``, at import of the profiles |
| ``stuck_fault`` | ``src.config.LEGACY_DURATION_STUCK_ENABLED['batch'] = False`` | ``profiles.py:69`` |
| ``noise`` | ``src.config.LEGACY_NOISE_RULE_ENABLED['batch'] = False`` | ``profiles.py:76`` |

The three dict switches are internals ADR-014 plans to delete. When a dict or its
``'batch'`` key is gone, :func:`apply_switch` returns ``switch_unavailable``; the
arm then has its filter figure only. That is a line to update here, not a broken
score, and never a reason to look for another way to switch the detector off.

Import rule: this module imports nothing from ``src`` at the top. ``src.config`` is
imported inside :func:`apply_switch`, after the environment is set.
"""

from __future__ import annotations

import importlib
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Mapping

KIND_ENV = "env"
KIND_CONFIG_DICT = "config_dict"
CONFIG_MODULE = "src.config"
PROFILES_MODULE = "src.models.scoring.profiles"
BATCH_KEY = "batch"

STATUS_OK = "ok"
STATUS_UNAVAILABLE = "switch_unavailable"

TABLE_SITE = "site_detector_episodes"
TABLE_DRIFT = "drift_watch_episodes"


class SwitchTooLate(RuntimeError):
    """The switch would be read before it is set: the module that copies it is already imported."""


@dataclass(frozen=True)
class SwitchArm:
    """One switch arm.

    ``target`` is the environment variable (kind ``env``) or the ``src.config`` dict
    (kind ``config_dict``); ``value`` is what it is set to (for a dict: the value of
    its ``'batch'`` entry). ``left_out`` says how the arm's episodes are recognised:
    ``{'table': <table>}`` or ``{'source': <source>}``. ``read_at_import`` names the
    module that reads the switch once, at its import; the switch must be set before.
    """

    name: str
    kind: str
    target: str
    value: Any
    left_out: Mapping[str, str] = field(default_factory=dict)
    read_at_import: str | None = None
    key: str | None = None


SWITCH_ARMS: tuple[SwitchArm, ...] = (
    SwitchArm("site_detectors", KIND_ENV, "SITE_DETECTORS_ENABLED", "false",
              left_out={"table": TABLE_SITE}),
    SwitchArm("drift_watch", KIND_ENV, "DRIFT_WATCH_SHADOW_ENABLED", "0",
              left_out={"table": TABLE_DRIFT}, read_at_import=CONFIG_MODULE),
    SwitchArm("statistical", KIND_CONFIG_DICT, "LEGACY_ROLLING_Z_ENABLED", False,
              left_out={"source": "statistical"}, read_at_import=PROFILES_MODULE, key=BATCH_KEY),
    SwitchArm("stuck_fault", KIND_CONFIG_DICT, "LEGACY_DURATION_STUCK_ENABLED", False,
              left_out={"source": "stuck_fault"}, read_at_import=PROFILES_MODULE, key=BATCH_KEY),
    SwitchArm("noise", KIND_CONFIG_DICT, "LEGACY_NOISE_RULE_ENABLED", False,
              left_out={"source": "noise"}, read_at_import=PROFILES_MODULE, key=BATCH_KEY),
)
SWITCH_NAMES: tuple[str, ...] = tuple(a.name for a in SWITCH_ARMS)


def arm(name: str) -> SwitchArm:
    """The switch arm called ``name``; ``KeyError`` for any other name."""
    for a in SWITCH_ARMS:
        if a.name == name:
            return a
    raise KeyError(f"no switch arm {name!r}; the arms are {list(SWITCH_NAMES)}")


def extra_env(name: str) -> dict[str, str] | None:
    """The environment an ``env`` arm also hands to the upload (``episodes.run_upload`` forces
    ``SITE_DETECTORS_ENABLED`` on unless told otherwise); ``None`` for a dict arm."""
    a = arm(name)
    return {a.target: str(a.value)} if a.kind == KIND_ENV else None


def apply_switch(name: str) -> str:
    """Set the switch of arm ``name`` in THIS process; ``'ok'`` or ``'switch_unavailable'``.

    Call it before any upload module is imported. Raises :class:`SwitchTooLate` when
    the module that reads the switch once (``src.config`` for drift watch, the
    profiles for a dict arm) is already imported: setting it then would change
    nothing the upload reads.
    """
    a = arm(name)
    if a.read_at_import is not None and a.read_at_import in sys.modules:
        raise SwitchTooLate(
            f"switch {a.name!r}: {a.read_at_import} is already imported, so {a.target} was read before it was set; "
            "apply the switch in a fresh process before any upload module is imported"
        )
    if a.kind == KIND_ENV:
        os.environ[a.target] = str(a.value)
        return STATUS_OK
    if a.kind != KIND_CONFIG_DICT:
        raise ValueError(f"switch {a.name!r}: unknown kind {a.kind!r}")
    config = importlib.import_module(CONFIG_MODULE)
    table = getattr(config, a.target, None)
    if not isinstance(table, dict) or a.key not in table:
        return STATUS_UNAVAILABLE
    table[a.key] = a.value
    return STATUS_OK
