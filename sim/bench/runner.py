"""Shared driver for the known-answer benches (V3).

Not a bench mechanic: record 0002's mechanics live in ``sim/bench/lib/``
(M1 coherent DFT, M2 coherence pre-flight, M3 PSD stack, M4 convergence
gate); this module is the plumbing that renders a deck, runs the pinned
ngspice once per step size, reads back the two halves of M1 (the deck's
``fft`` magnitudes from the log, the Python oracle from the written
samples), and slices the record into the analysis window and the
following window. It also holds the one IF power-gain conversion both
mixer benches report, and owns the bench entry-point scaffold every V3
bench shared until it was folded here: the common CLI, the M2 pre-flight
gate, the protocol keys every record repeats, the closing report, and the
settling-discard override a capped bench retries with (``--discard-windows``:
the one writer of ``DISCARD_S``).
One ``ngspice -b`` per run, sequentially, per the host rules; the benches
are single-corner behavioural decks.

Protocol constants (spec/target-spec.md "Measurement protocol" common
setup) are defined once here: 12.5 ps step, N = 2^19 analysis window,
rectangular window with coherent tones, >= 2 us of settling discarded
before the window, the tone bins with the frequencies derived from them,
and the following-window / step-halving legs the M4 gate reads.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import decimal
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from sim.bench.lib import coherent
from sim.bench.lib import coherence
from sim.bench.lib import convergence
from sim.bench.lib import resample

# --- protocol constants (spec/target-spec.md, "Measurement protocol") ------
DT_S = 12.5e-12            # transient step (6.25 ps for the halved leg)
N_WINDOW = 2 ** 19         # analysis window, points = 6.5536 us at DT_S
DISCARD_S = 3.2768e-6      # settling discard (>= 2 us, 2^18 samples, on-grid)
BIN_HZ = 1.0 / (N_WINDOW * DT_S)   # 152.587890625 kHz bin width
BIN_IF, BIN_RF = 64, 16000   # protocol tone bins ("Tone placement")
BIN_LO = BIN_RF - BIN_IF     # low-side LO: f_LO = f_RF - f_IF
F_IF = BIN_IF * BIN_HZ      # 9.765625 MHz
F_LO = BIN_LO * BIN_HZ      # 2.431640625 GHz (low-side)
F_RF = BIN_RF * BIN_HZ      # 2.44140625 GHz (the LNA protocol's f1)
N_WINDOWS = 2              # analysis window + the following window

RS_RF = 50.0               # RF source impedance (stated on every figure)
R_LOAD = 1000.0            # R9 load, differential 1 k || 2 pF, single-ended half
C_LOAD = 2e-12
P_AVAIL_W = 1e-7           # -40 dBm available (small-signal drive of B-CG)
V_RF_OC = math.sqrt(8.0 * RS_RF * P_AVAIL_W)   # 6.3246 mV peak, open circuit
P_AVAIL_DBM = 10.0 * math.log10(P_AVAIL_W / 1e-3)   # the watts in dBm, for every RF-drive label


def leg_steps():
    """The protocol legs' timesteps in run order: the step and its halving.

    Read at call time so the decks, the numeric record fields, the leg
    labels and the wall-clock keys all follow ``DT_S`` together.
    """
    return {"s1": DT_S, "s2": DT_S / 2.0}


def step_plan(dt_s):
    """Sample counts for one step size: (n_full, n_window, tstart, tstop)."""
    if dt_s > DT_S or abs(DT_S / dt_s - round(DT_S / dt_s)) > 1e-9:
        raise ValueError(f"step {dt_s} is not DT or a whole subdivision")
    ratio = int(round(DT_S / dt_s))
    n_window = N_WINDOW * ratio
    n_full = n_window * N_WINDOWS
    return n_full, n_window, DISCARD_S, DISCARD_S + n_full * dt_s


def source_frequency(hz, scale):
    """The mantissa of an ngspice frequency token; append ``g`` or ``meg``.

    ``scale`` is that suffix's value (``1e9``, ``1e6``). The M2 pre-flight
    approves the Python plan and never reads the deck, so nothing else ties
    a driven source to its bin: the mantissa is the shortest decimal that
    reads back as ``hz / scale``, which keeps the simulator's tone on the
    plan frequency to full double precision, where a rounding to fewer
    digits would move it off the bin centre unnoticed.
    """
    return repr(hz / scale)


def step_token(dt_s):
    """The one decimal spelling of a leg step, shared by deck and record.

    Nine significant digits keep every step the bench can pick (``DT_S``
    divided by a power of two) exact, so the token parses back to ``dt_s``.
    """
    return f"{dt_s:.9g}"


def record_block(dt_s, vectors, wrdata):
    """The M1 control block and its per-window sample count for one leg."""
    n_full, n_window, tstart, tstop = step_plan(dt_s)
    # Format the bounds directly so each token round-trips to the planned time.
    block = coherent.DECK_RECIPE.format(
        tstep=step_token(dt_s), tstart=tstart, tstop=tstop, n_full=n_full,
        vectors=vectors, wrdata=wrdata)
    return block, n_window


def render_deck(bins, body, node, dt_s, samples_path):
    """Fill the M1 deck-half template around a bench ``body`` (netlist).

    ``samples_path`` is interpolated verbatim into ``wrdata``, which cannot
    quote a path: pass a name relative to the simulator working directory
    (``run_ngspice`` runs there), never an absolute path that may contain
    spaces.
    """
    control, n_window = record_block(dt_s, f"v({node})", f"wrdata {samples_path} v({node})")
    reads = coherent.two_window_fft(n_window, ((node, bins),))
    return f"{body}\n.control\n{control}{reads}.endc\n.end\n"


def _real_error(text, needle):
    # Only lines that look like simulator/interpreter diagnostics count;
    # ngspice logs also contain print output and banner lines.
    for line in text.splitlines():
        if needle.lower() not in line.lower():
            continue
        stripped = line.strip()
        if stripped.startswith(("*", "Note:", "Warning:", "FFT:")):
            continue
        if re.match(r"^[A-Za-z_][\w()#.\[\]]*\s*=", stripped):
            continue  # a print output line that happens to contain it
        return True
    return False


class CapExceeded(RuntimeError):
    """A leg reached the wall-clock cap and was killed; nothing converged."""

    def __init__(self, tag, cap_s, wall_s):
        super().__init__(f"{tag}: {cap_s:g} s wall-clock cap reached without a converged leg")
        self.tag = tag
        self.wall_s = wall_s
        self.completed_wall_s = {}
        self.capped_wall_s = {tag: wall_s}


def _launch_ngspice(ngspice, deck_text, workdir, tag, cap_s=None, on_interval=None):
    """The one ``ngspice -b`` launch behind :func:`run_ngspice` and :func:`run_capped`.

    Writes ``deck-<tag>.cir`` in ``workdir``, runs it with its log at
    ``run-<tag>.log``, and returns (log_text, wall_s), the simulator's
    wall-clock time. A nonzero exit and a real diagnostic in the log both
    raise ``RuntimeError``, the same for every caller. With ``cap_s`` the
    launch takes the capped policy (one thread, killed at the cap) and a leg
    that reaches it raises :class:`CapExceeded`; without, it inherits the
    environment and has no timeout.
    """
    deck = os.path.join(workdir, f"deck-{tag}.cir")
    log = os.path.join(workdir, f"run-{tag}.log")
    with open(deck, "w", encoding="utf-8") as fh:
        fh.write(deck_text)
    command = [ngspice, "-b", "-o", log, deck]

    def elapsed(start):
        end = time.monotonic()
        if on_interval is not None:
            on_interval((start, end))
        return end - start

    t0 = time.monotonic()
    if cap_s is None:
        proc = subprocess.run(command, capture_output=True, text=True, cwd=workdir)
    else:
        try:
            # The site spinit may request multiple OpenMP threads.
            proc = subprocess.run(command, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                                  capture_output=True, text=True, cwd=workdir, timeout=cap_s)
        except subprocess.TimeoutExpired as exc:
            raise CapExceeded(tag, cap_s, elapsed(t0)) from exc
    wall = elapsed(t0)
    if proc.returncode != 0:
        raise RuntimeError(f"ngspice exited {proc.returncode} ({tag}): {proc.stderr[-2000:]}")
    with open(log, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    for bad in ("Error:", "couldn't find", "failed"):
        if _real_error(text, bad):
            raise RuntimeError(f"ngspice reported an error ({tag}); see {log}")
    return text, wall


def run_ngspice(ngspice, deck_text, workdir, tag):
    """Run one ``ngspice -b`` in ``workdir``; return (log_text, wall_s).

    The behavioural benches' launch: the environment is inherited and there
    is no cap. :func:`_launch_ngspice` is the one implementation.
    """
    return _launch_ngspice(ngspice, deck_text, workdir, tag)


def run_capped(ngspice, deck_text, workdir, tag, cap_s, *, on_interval=None):
    """One ``ngspice -b`` on one thread under ``cap_s`` seconds (a PDK leg).

    If supplied, on_interval receives the monotonic (start, end) of the
    simulator process, including a killed process.

    The design benches' leg (V5's rule): the cap is stated before the
    launch, a leg that reaches it is killed and raises :class:`CapExceeded`
    naming the leg, and everything else (the command, the deck and log
    names, the exit handling and the error scan) is ``run_ngspice``'s,
    because both are :func:`_launch_ngspice`. The behavioural benches keep
    ``run_ngspice``, which has no cap.
    """
    return _launch_ngspice(ngspice, deck_text, workdir, tag, cap_s, on_interval)


_PRINT_RE = re.compile(r"^\s*(a_\w+)\s*=\s*(\S+)\s*$", re.MULTILINE)


def finite(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"non-finite measurement: {value}")
    return value


def parse_prints(log_text):
    """The printed FFT amplitudes, indexed by window and tone."""
    return {name: finite(val) for name, val in _PRINT_RE.findall(log_text)}


def parse_samples(path):
    """Read ngspice wrdata time/value pairs, rejecting malformed records."""
    vals = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            timestamp, amplitude = line.split()
            finite(timestamp)
            vals.append(finite(amplitude))
    return vals


def windows(samples, n_window):
    """Split the uniform record into (analysis window, following window)."""
    if len(samples) != 2 * n_window:
        raise ValueError(f"record has {len(samples)} samples, expected {2 * n_window}")
    return samples[:n_window], samples[n_window:]


def two_step_run(ngspice, body, bins, node, workdir):
    """Both protocol legs (12.5 ps and 6.25 ps), sequentially.

    Returns {tag: {dt_s, n_window, prints, samples, wall_s}} with tag
    ``s1`` for the full step and ``s2`` for the halved step.
    """
    workdir = tempfile.mkdtemp(dir=os.path.abspath(workdir), prefix="run-")
    out = {}
    for tag, dt in leg_steps().items():
        n_full, n_window, _, _ = step_plan(dt)
        samples = os.path.join(workdir, f"samples-{tag}.txt")
        deck = render_deck(bins, body, node, dt, os.path.basename(samples))
        log, wall = run_ngspice(ngspice, deck, workdir, tag)
        out[tag] = {"dt_s": dt, "n_window": n_window,
                    "prints": parse_prints(log), "samples": parse_samples(samples),
                    "wall_s": wall}
    return out


# --- the resampled path (issue #274): the simulator's own points, resampled in
# Python, then the deck half of M1 in a circuit-less second pass --------------


RAW_MARGIN_STEPS = 16
"""Protocol steps saved either side of the grid: no step exceeds one, so each
side holds at least the half stencil ``resample.resample`` centres on."""


def raw_record_block(dt_s, vectors, raw_file):
    """The resampled path's record block: the transient, then the raw points in binary.

    The points are saved from :data:`RAW_MARGIN_STEPS` protocol steps before
    the grid to as many after it, so that every grid sample has raw points on
    both sides of it. Only what is stored changes, not where the grid lies.
    """
    n_full, n_window, tstart, tstop = step_plan(dt_s)
    margin = RAW_MARGIN_STEPS * dt_s
    block = coherent.RAW_RECIPE.format(
        tstep=step_token(dt_s), tstart=float(f"{tstart - margin:.9g}"), tstop=float(f"{tstop + margin:.9g}"),
        raw=raw_file, vectors=vectors)
    return block, n_window


def render_raw_deck(body, node, dt_s, raw_file):
    """The resampled path's circuit deck: ``body`` around a raw record of ``node``.

    No bin is read here: the deck half of M1 runs in :func:`fft_pass` once
    the record is resampled. ``raw_file`` is interpolated verbatim into
    ``write``, so it is a name relative to the simulator working directory,
    as ``render_deck``'s ``samples_path`` is.
    """
    control, n_window = raw_record_block(dt_s, f"v({node})", raw_file)
    return f"{body}\n.control\n{control}.endc\n.end\n", n_window


def resample_file(raw_path, dt_s):
    """(grid, samples, raw_points): the raw record of one leg on the protocol grid.

    The grid is ``step_plan``'s: ``n_full`` samples from the settling
    discard, the same grid ``linearize np=n_full`` lays down.
    """
    n_full, _, tstart, _ = step_plan(dt_s)
    names, columns = resample.read_raw(raw_path)
    if len(names) != 2 or names[0] != "time":
        raise ValueError(f"{raw_path}: expected time and one vector, found {names}")
    times, values = columns
    grid = [tstart + i * dt_s for i in range(n_full)]
    return grid, resample.resample(times, values, tstart, dt_s, n_full), len(times)


def fft_pass(ngspice, workdir, tag, dt_s, grid, samples, bins, node, title, *, cap_s=None):
    """Write the resampled record window by window and run the deck half of M1 on it: (prints, wall_s).

    With ``cap_s`` the pass runs as a PDK leg does (:func:`run_capped`: one
    thread, killed at the cap with :class:`CapExceeded`).
    """
    _, n_window, _, _ = step_plan(dt_s)
    records = {}
    for window, times, values in zip(coherent.WINDOWS, windows(grid, n_window), windows(samples, n_window)):
        records[window] = f"record-{tag}-{window}.bin"
        resample.write_raw(os.path.join(workdir, records[window]), times, values, f"v({node})")
    deck = coherent.resampled_fft_deck(records, ((node, bins),), title)
    if cap_s is None:
        log, wall = run_ngspice(ngspice, deck, workdir, f"{tag}-fft")
    else:
        log, wall = run_capped(ngspice, deck, workdir, f"{tag}-fft", cap_s)
    return parse_prints(log), wall


def two_step_resampled_run(ngspice, body, bins, node, workdir, title):
    """Both protocol legs on the resampled path, sequentially (the IM3 benches).

    Returns {tag: {dt_s, n_window, prints, samples, wall_s, fft_wall_s,
    raw_time_points}}: ``wall_s`` is the transient's simulator time,
    ``fft_wall_s`` the circuit-less pass's, ``raw_time_points`` the number
    of the simulator's own points the record was resampled from.
    """
    workdir = tempfile.mkdtemp(dir=os.path.abspath(workdir), prefix="run-")
    out = {}
    for tag, dt in leg_steps().items():
        n_full, n_window, _, _ = step_plan(dt)
        raw = f"raw-{tag}.bin"
        deck, _ = render_raw_deck(body, node, dt, raw)
        _, wall = run_ngspice(ngspice, deck, workdir, tag)
        grid, samples, points = resample_file(os.path.join(workdir, raw), dt)
        prints, fft_wall = fft_pass(ngspice, workdir, tag, dt, grid, samples, bins, node, title)
        out[tag] = {"dt_s": dt, "n_window": n_window, "prints": prints, "samples": samples,
                    "wall_s": wall, "fft_wall_s": fft_wall, "raw_time_points": points}
    return out


def tone_readings(runs, bins, hann=None):
    """Read every tone in both windows on both legs, in peak volts."""
    readings = {}
    for leg, run in runs.items():
        readings[leg] = {}
        for window, samples in zip(("w1", "w2"), windows(run["samples"], run["n_window"])):
            tones = {}
            for name, index in bins.items():
                methods = {
                    "deck_fft_v": finite(run["prints"][f"a_{window}_{name}"]),
                    "python_dft_v": finite(coherent.dft_amplitude(samples, index)),
                }
                if hann is not None:
                    methods["hann_fft_v"] = finite(hann(samples, run["dt_s"]))
                tones[name] = methods
            readings[leg][window] = tones
    return readings


def grade_tones(readings, tones, *, spread_tolerance_db=None):
    """Grade agreement of methods and M4 convergence on every reported tone.

    Each summary is the worst delta across the two steps and two windows.
    Numerical-floor bins are recorded separately by the calling bench. M1
    is graded against ``coherent.DECK_VS_PYTHON_MAX_DB``, read at call time:
    the one limit, the same ``protocol_tolerances`` records.
    """
    m1_max_db = coherent.DECK_VS_PYTHON_MAX_DB
    deltas = dict(m1_deck_vs_python_db=0.0, following_window_db=0.0, step_halving_db=0.0)
    failures = []
    for leg, windows_read in readings.items():
        for window, tone_values in windows_read.items():
            for tone in tones:
                methods = tone_values[tone]
                where = f"{leg}/{window} {tone}"
                m1 = abs(db20(methods["deck_fft_v"] / methods["python_dft_v"]))
                deltas["m1_deck_vs_python_db"] = max(deltas["m1_deck_vs_python_db"], m1)
                if m1 >= m1_max_db:
                    failures.append(f"{where} deck FFT vs DFT: {m1:.4f} dB >= {m1_max_db}")
                if spread_tolerance_db is not None:
                    three = (methods["deck_fft_v"], methods["hann_fft_v"], methods["python_dft_v"])
                    spread = db20(max(three) / min(three))
                    deltas["reading_spread_db"] = max(deltas.get("reading_spread_db", 0), spread)
                    if spread >= spread_tolerance_db:
                        failures.append(f"{where} reading spread: {spread:.4f} dB >= {spread_tolerance_db}")
                for method, value in methods.items():
                    # Each edge of the four measurements is graded once.
                    following = abs(db20(value / windows_read["w2"][tone][method]))
                    halving = abs(db20(value / readings["s2"][window][tone][method]))
                    deltas["following_window_db"] = max(deltas["following_window_db"], following)
                    deltas["step_halving_db"] = max(deltas["step_halving_db"], halving)
                    failures.extend(convergence.convergence_failures(
                        following, halving, name=f"{where} {method}"))
    return deltas, failures


def grade_known_answer(readings, measure_db, expected_db, tolerance_db, label):
    """Compare each independent IF reading with the closed form."""
    worst = 0.0
    failures = []
    for leg, windows_read in readings.items():
        for window, tones in windows_read.items():
            for method, amplitude in tones["if"].items():
                delta = abs(finite(measure_db(amplitude)) - expected_db)
                worst = max(worst, delta)
                if delta >= tolerance_db:
                    failures.append(f"{leg}/{window} {method} {label}: "
                                    f"{delta:.4f} dB >= {tolerance_db}")
    return worst, failures


def power_gain_db(if_amplitude):
    """Measured row-R5 conversion gain: IF-tone power in the stated load
    over RF available power.

    The one conversion KA1 and KA2 report (KA1's graded B-CG, KA2's
    expected and measured diagnostic); each bench derives its closed form
    without it.
    """
    p_if = if_amplitude ** 2 / (2.0 * R_LOAD)
    return db10(p_if / P_AVAIL_W)


def write_record(path, record, *, replace=False):
    """Publish strict JSON atomically. Replacing an output is opt-in for scratch."""
    payload = json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + "\n"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(payload.encode("utf-8"))
            tmp.close()
            if replace:
                os.replace(tmp.name, path)
            else:
                os.link(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def save_bench_record(bench_dir, requested_path, record, *, suffix="v3"):
    """Write ``record`` to ``requested_path``, or to a new UTC-stamped
    ``<bench>/records/<stamp>-<suffix>.json`` when no path is requested.

    One construction serves every bench: the V3 benches take the default
    suffix, and a bench with case-dependent records (KA4) names its own.
    """
    directory = Path(bench_dir, "records")
    if requested_path is None:
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H%M%S%fZ")
        path = directory / f"{stamp}-{suffix}.json"
    else:
        path = Path(requested_path)
    # All sim/<bench>/records trees hold append-only evidence, even if named
    # explicitly. The signoff inventory names reusable outputs under .tools/.
    sim_dir = directory.parent.parent.resolve()
    parent = path.parent.resolve()
    evidence = any(p.name == "records" and p.parent.parent == sim_dir
                   for p in (parent, *parent.parents))
    write_record(path, record, replace=not evidence)
    return path


# --- shared entry-point scaffold (one master; benches keep only their own
# deck, closed form, graded tones and bench-specific record keys) ----------


def add_bench_args(ap, workdir, *,
                   record_help="output path (default: new UTC-stamped evidence record)"):
    """Register the common bench CLI options on ``ap``, in their shared order.

    ``--ngspice`` (default from ``$NGSPICE``), ``--record`` (``record_help``
    names the bench's own default record), ``--workdir`` (default ``workdir``,
    the bench's scratch directory under the repo's gitignored ``.tools/``) and
    ``--dump-deck``. A bench with options of its own calls this between them,
    so every bench spells and resolves these four the same way.
    """
    ap.add_argument("--ngspice", type=ngspice_command,
                    default=os.environ.get("NGSPICE", "ngspice"))
    ap.add_argument("--record", help=record_help)
    ap.add_argument("--workdir", default=workdir)
    ap.add_argument("--dump-deck", action="store_true")
    return ap


def bench_args(workdir, argv=None):
    """Parse the common V3 bench CLI: ``add_bench_args`` on a bare parser."""
    return add_bench_args(argparse.ArgumentParser(), workdir).parse_args(argv)


def add_capped_args(ap, cap_minutes):
    """Register ``--discard-windows`` and ``--cap-minutes`` on ``ap``, in that order.

    The two options a bench with the settling-discard retry takes beside
    ``add_bench_args``' four (V5, B-S11 and B-ISO): ``cap_minutes`` is the
    bench's own default wall-clock cap per leg. ``check_capped_args`` then
    range-checks the parsed pair and ``discard_override`` applies the
    discard, so every such bench spells, checks and applies both alike.
    """
    ap.add_argument("--discard-windows", type=int, default=0,
                    help="settling discard as K whole analysis windows instead of the runner's "
                         "3.2768 us (lengthen and repeat when the following-window gate fails)")
    ap.add_argument("--cap-minutes", type=float, default=cap_minutes,
                    help="wall-clock cap per ngspice leg in minutes (default: %(default)s)")
    return ap


def check_capped_args(ap, args):
    """Require a nonnegative discard and a finite, positive timeout."""
    if args.discard_windows < 0:
        ap.error("--discard-windows must be 0 or more")
    if args.cap_minutes <= 0:
        ap.error("--cap-minutes must be positive")
    if not math.isfinite(args.cap_minutes * 60):
        ap.error("--cap-minutes must give a finite timeout in seconds")


@contextlib.contextmanager
def discard_override(windows):
    """``DISCARD_S`` as ``windows`` whole analysis windows for the ``with`` block.

    The one writer of the settling discard outside its definition.
    ``step_plan``, ``protocol_common`` and ``coherence_gate`` read the module
    global at call time, so every deck, gate and record composed inside the
    block follows the same value, ``--dump-deck`` included; ``0`` keeps the
    protocol's 3.2768 us. The value found on entry is restored however the
    block ends.
    """
    global DISCARD_S
    saved = DISCARD_S
    if windows:
        DISCARD_S = windows * N_WINDOW * DT_S
    try:
        yield
    finally:
        DISCARD_S = saved


def dump_deck(bins, body, node):
    """``--dump-deck``: print the 12.5 ps deck, nothing runs."""
    sys.stdout.write(render_deck(bins, body, node, DT_S, "samples-s1.txt"))
    return 0


_OPTION = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=([A-Za-z0-9_.eE+-]+)$")


def parse_options(tokens):
    """Solver options from ``NAME=VALUE`` tokens, as an ordered dict.

    A token may hold several settings separated by commas. A name and a bare
    value are the only spellings accepted: neither can contain whitespace, so
    a token can never introduce a card or a control line of its own. A
    malformed or repeated name is a ``ValueError``.
    """
    options = {}
    for token in tokens:
        for item in token.split(","):
            match = _OPTION.match(item.strip())
            if not match or match.group(1) in options:
                raise ValueError(f"bad or repeated solver option {item!r}; expected NAME=VALUE")
            options[match.group(1)] = match.group(2)
    return options


def options_card(options):
    """The ``.options`` card carrying ``options``; empty when there are none
    (the simulator's defaults, which is what a deck without the card runs)."""
    return ".options " + " ".join(f"{name}={value}" for name, value in options.items()) + "\n" \
        if options else ""


def coherence_gate(bench, tones_hz):
    """Return whether the tone plan is coherent and report any problems."""
    problems = coherence.coherence_problems(
        tones_hz, N_WINDOW * DT_S, DT_S, settle_discard_s=DISCARD_S)
    if problems:
        print(f"{bench}: coherence pre-flight FAILED:", *problems,
              sep="\n  ", file=sys.stderr)
    return not problems


def step_ps(dt_s):
    """A timestep in picoseconds as the schema-2 records spell it.

    Derived from ``step_token``, the exact string the deck's ``tran`` line
    carries, so the record labels and wall-clock keys can never name a
    different step than the deck. Trailing zeros are dropped, which keeps
    the pinned spellings ``12.5`` and ``6.25`` (``12.5 ps``,
    ``ngspice_12.5ps``) that record readers match.
    """
    ps = decimal.Decimal(step_token(dt_s)).scaleb(12).normalize()
    return format(ps, "f")


def protocol_common():
    """The protocol keys every V3 evidence record repeats, verbatim."""
    steps = leg_steps()
    return {
        "legs": {tag: f"{step_ps(dt)} ps" for tag, dt in steps.items()},
        "windows": {"w1": "analysis", "w2": "following"},
        "step_s": steps["s1"], "step_halved_s": steps["s2"],
        "window_points": N_WINDOW,
        "window_s": N_WINDOW * DT_S,
        "settle_discard_s": DISCARD_S,
    }


def protocol_tolerances():
    """The common M1 and M4 grading limits for the evidence record, in dB."""
    return {
        "m1_deck_vs_python": coherent.DECK_VS_PYTHON_MAX_DB,
        "following_window": convergence.FOLLOWING_WINDOW_MAX_DB,
        "step_halving": convergence.STEP_HALVING_MAX_DB,
    }


def wall_clock(runs, post_s):
    """The wall-clock block shared by every record, one key per leg step."""
    clock = {f"ngspice_{step_ps(dt)}ps": runs[tag]["wall_s"]
             for tag, dt in leg_steps().items()}
    clock["post_processing"] = post_s
    return clock


def record_date():
    """The UTC date stamp of a record."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def bench_report(summary, path, failures):
    """Closing printout shared by the benches; returns the exit code."""
    print(summary)
    print(f"record: {path}  pass={not failures}")
    for line in failures:
        print("FAIL:", line, file=sys.stderr)
    return 1 if failures else 0


def ngspice_command(command):
    """Resolve caller-relative paths before the simulator changes directory."""
    return os.path.abspath(command) if os.sep in command else command


TOOLCHAIN_MANIFEST = Path(__file__).resolve().parents[1] / "toolchain.json"


def pinned_ngspice_major():
    """The required ngspice major, from sim/toolchain.json."""
    with open(TOOLCHAIN_MANIFEST, encoding="utf-8") as fh:
        return int(json.load(fh)["ngspice"]["major"])


def require_pinned_ngspice(ngspice, bench):
    """The detected banner, after checking the major against the pin.

    One gate shared by every bench entry point: the expected major is read
    from sim/toolchain.json (resolved next to this runner), never repeated
    per bench, so bumping the pin alone moves every bench with it. Raises
    SystemExit (nonzero exit) naming the bench and both majors before any
    simulator batch starts; on match the detected banner is returned for
    the evidence record.
    """
    major, banner = ngspice_major(ngspice)
    pinned = pinned_ngspice_major()
    if major != pinned:
        raise SystemExit(
            f"{bench}: ngspice major {major} != {pinned} pinned by sim/toolchain.json")
    return banner


def ngspice_major(ngspice):
    """(major, version-bearing banner line) of an ngspice binary, or raises."""
    try:
        proc = subprocess.run([ngspice, "--version"], capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"cannot run {ngspice}: {exc}") from exc
    for line in (proc.stdout + "\n" + proc.stderr).splitlines():
        match = re.search(r"ngspice-(\d+)\b", line)
        if match:
            return int(match.group(1)), line.strip()
    raise RuntimeError(f"{ngspice}: no version string")


def db20(ratio):
    return coherent.db(ratio)


def db10(ratio):
    return 10.0 * math.log10(ratio)
