"""One loader for a sibling bench, and the design-stage preflight entry.

The bench directories under ``sim/`` are not packages, so a bench that needs
a neighbour imports it by path: B-ISO takes B-S11's leg runner and clock,
and B-P1 and B-IP3 the V5 fixture. ``load(directory)`` does that once per
process and ``v5()`` is the V5 bench on it; ``design_preflight(work)`` is
the gate every design entry point runs before a simulator starts
(``sim/bench/preflight.py``).

Neither the gate nor the design generator is imported at module level: a
bench loads this module with its own body, and the known-answer stage of a
bench is kept free of the design files, so the gate is taken on the design
path only.
"""

from __future__ import annotations

import functools
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@functools.lru_cache(maxsize=None)
def load(directory):
    """A sibling bench module, imported by path (their directories are not packages)."""
    name = directory.replace("-", "_") + "_bench"
    spec = importlib.util.spec_from_file_location(name, ROOT / "sim" / directory / "bench.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def v5():
    """The V5 bench module, loaded on first use (design stage only)."""
    return load("v5-design-cg")


def design_preflight(work):
    """The design-stage gate, then the run directory (``sim/bench/preflight.py``).

    Imported here, on the design path only: the gate loads the design generator.
    """
    from sim.bench import preflight
    preflight.prepare(work, flag="--design")
