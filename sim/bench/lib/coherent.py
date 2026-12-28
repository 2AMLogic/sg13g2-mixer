"""Coherent single-bin DFT (bench mechanic M1) -- both halves, written here.

Record 0002 (spec/decision-records/0002-shared-bench-mechanics.md, M1)
decides this mechanic is written here, not stamped: upstream carries three
mutually inconsistent conventions (`dft_bin`, sine-referenced; `window_dft`,
real magnitude; `phasor_from_integrals`, cosine-referenced with a conjugate
sign), so a stamp would import the ambiguity instead of resolving it. This
repo's protocol (spec/target-spec.md, "Measurement protocol") fixes its own
convention: rectangular window, every tone on an exact bin centre, and the
peak amplitude read at a named bin. Upstream `window_dft`'s normalisation
(a real peak amplitude ``2 |sum x e^{-j w t}| / n``) is the reference this
module reproduces; the citation is not a copy.

Two halves, one convention (known-answer case 5 checks them against each
other to < 0.05 dB on every reported tone):

Python half
    :func:`dft_amplitude` -- the single-bin DFT over ``N`` uniformly spaced
    samples, returning the peak amplitude at bin ``k``:

        A(k) = (2 / N) * | sum_{n=0}^{N-1} x[n] * exp(-2j*pi*k*n/N) |

    For a tone of peak amplitude ``A`` exactly at bin ``k`` this returns
    ``A`` to numerical precision, whatever its phase. This half is the
    known-answer oracle for the deck half; it uses only the standard
    library (no numpy), so every bench that reads coherent tones can run
    without third-party dependencies.

    :func:`dft_phasor` is the same sum without the modulus: the complex
    peak amplitude (cosine-referenced to the window's first sample), whose
    angle is the tone's phase at that sample. :func:`dft_amplitude` is its
    modulus; B-S11 divides two such phasors (sim/s11-design).

Deck half
    :data:`DECK_RECIPE` -- the ngspice control-block expression that
    evaluates the same quantity in the simulator. With ``set
    specwindow=none`` (rectangular) and a record whose length is exactly a
    power of two sampled uniformly at the transient step, ``linearize np=N``
    followed by ``fft`` gives ``mag(v(x))[k]`` = peak amplitude of bin ``k``
    directly (ngspice 46 scales the one-sided spectrum by ``N/2``, which is
    the same normalisation as the Python half). Zero padding is avoided by
    making the linearised length exactly a power of two; a record of any
    other length is padded to the next power of two and the bin amplitude
    is diluted by ``N_padded / length``, so the benches never do that.
    :func:`window_fft` reads the bins; with ``phase`` it also prints
    ``ph(v(x))[k]`` (radians, referenced to the window's first sample like
    the Python half) for the benches that divide two tones.
    :func:`two_window_fft` is the protocol's schedule on top of it: every
    record is read twice, the analysis window and the following window,
    and only it pairs a window's label with the index it starts at.

The resampled record (issue #274)
    ``linearize`` joins the simulator's own, adaptively spaced points with
    straight lines, which moves a weak IM3 tone by tenths of a dB
    (``sim/bench/lib/resample.py``). The benches that read IM3 (KA4 and
    B-IP3) therefore run :data:`DECK_RECIPE` in two simulators' passes:
    :data:`RAW_RECIPE` writes the simulator's own points in binary, the
    runner resamples them onto the same uniform grid, and
    :func:`resampled_fft_deck` is a circuit-less second ``ngspice -b`` that
    loads each window of the resampled record and runs ``fft`` on it as it
    lies. The two halves of M1 read the same samples either way; only where
    the uniform samples come from has moved.
"""

from __future__ import annotations

import math

DECK_VS_PYTHON_MAX_DB = 0.05  # strict upper limit on M1 FFT/DFT disagreement

DECK_RECIPE = """\
set filetype=ascii
set specwindow=none
tran {tstep} {tstop} {tstart} {tstep}
linearize np={n_full} {vectors}
{wrdata}
set uniform = $curplot
"""
"""Prepare the shared uniform record used by the deck FFTs and Python DFTs.

``{vectors}`` names the saved node voltages (``v(x)``, or several on one
grid) and ``{wrdata}`` one ``wrdata <file> v(<node>)`` line per vector.
"""

RAW_RECIPE = """\
set specwindow=none
tran {tstep} {tstop} {tstart} {tstep}
set filetype=binary
write {raw} {vectors}
set filetype=ascii
"""
"""The resampled path's first pass: the transient, then the simulator's own
points of ``{vectors}`` in ``{raw}`` (binary raw: full double precision).

The grid is the same as :data:`DECK_RECIPE`'s; nothing is linearised here.
``resample.resample`` puts the record on that grid and
:func:`resampled_fft_deck` reads it.
"""


def window_fft(node, bins, n_window, window, start_index, phase=False):
    """Read the named bins from one window of the saved uniform plot.

    With ``phase``, also print each bin's phase in radians as
    ``a_<window>_<name>_ph`` (``ph()``, referenced to the window's first
    sample, as :func:`dft_phasor` is).
    """
    lines = ["setplot $uniform", f"let lin-tstart = time[{start_index}]",
             f"linearize np={n_window} v({node})", f"fft v({node})",
             f"let am = mag(v({node}))"]
    if phase:
        lines.append(f"let ap = ph(v({node}))")
    for name, index in bins.items():
        label = f"a_{window}_{name}"
        lines.extend((f"let {label} = am[{index}]", f"print {label}"))
        if phase:
            lines.extend((f"let {label}_ph = ap[{index}]", f"print {label}_ph"))
    return "\n".join(lines) + "\n"


WINDOWS = ("w1", "w2")
"""The record's two windows in order: the analysis window, from the record's
first sample, and the following window of the same length. Window ``i``
starts ``i * n_window`` samples into the uniform record, which is also how
the Python half slices it (``runner.windows``).
"""


def two_window_fft(n_window, reads, phase=False):
    """Read the named bins from both windows of the saved uniform plot.

    Each ``(node, bins)`` pair in ``reads`` (both as :func:`window_fft`
    names them, in the order given) is delegated to :func:`window_fft`
    for every window of :data:`WINDOWS`, window by window: the ``w1`` of
    every pair, then the ``w2`` of every pair. The labels are
    ``a_<window>_<name>``. ``reads`` may be any iterable, a one-shot
    iterator included: it is consumed once, before the first window.
    """
    reads = tuple(reads)
    return "".join(window_fft(node, bins, n_window, window, index * n_window, phase=phase)
                   for index, window in enumerate(WINDOWS) for node, bins in reads)


def resampled_fft_deck(records, reads, title):
    """The circuit-less second pass of the resampled path: the deck half of M1.

    ``records`` names, per window of :data:`WINDOWS`, a file
    ``resample.write_raw`` wrote with that window's samples. Each is
    ``load``ed and ``fft``ed as it lies, with the ``specwindow=none`` and
    ``a_<window>_<name>`` labels :func:`window_fft` prints; nothing is
    linearised again, so the deck reads exactly the samples the Python
    half does (re-linearising even a uniform record moves it by the 4.9
    GHz products' slope times the time round-off, 1e-14 V: all an empty
    bin reads). ngspice's batch mode exits 1 when no analysis ran, so the
    deck states the clean status itself.
    """
    lines = [f"* {title}: the deck half of M1 on the resampled record; no circuit.",
             ".control", "set specwindow=none"]
    for window in WINDOWS:
        lines.extend(("set filetype=binary", f"load {records[window]}", "set filetype=ascii",
                      "set uniform = $curplot"))
        for node, bins in reads:
            lines.extend((f"fft v({node})", f"let am = mag(v({node}))"))
            for name, index in bins.items():
                lines.extend((f"let a_{window}_{name} = am[{index}]", f"print a_{window}_{name}"))
    lines.extend(("set sim_status = 0", ".endc", ".end"))
    return "\n".join(lines) + "\n"


def dft_phasor(samples, bin_index):
    """Complex peak amplitude of ``bin_index`` over uniformly spaced ``samples``.

    The same single-bin DFT as :func:`dft_amplitude` before the modulus:
    ``(2/N) * sum x[n] * exp(-2j*pi*k*n/N)``, so ``x[n] = Re(P *
    exp(2j*pi*k*n/N))`` for a tone of phasor ``P`` exactly at the bin. Its
    angle is the tone's cosine-referenced phase at the first sample.
    """
    n = len(samples)
    if n <= 0:
        raise ValueError("no samples")
    if not 0 <= bin_index < n / 2:
        raise ValueError(f"bin {bin_index} outside (0, N/2) for N={n}")
    step = complex(math.cos(-2.0 * math.pi * bin_index / n),
                   math.sin(-2.0 * math.pi * bin_index / n))
    z = 1.0 + 0.0j
    acc = 0.0 + 0.0j
    for x in samples:
        acc += z * x
        z *= step
    return 2.0 * acc / n


def dft_amplitude(samples, bin_index):
    """Peak amplitude of ``bin_index`` over uniformly spaced ``samples``.

    ``samples`` is any sequence of ``N`` values taken at equal intervals,
    with every analysed tone on an exact bin centre (checked before this
    is called by the M2 stamp, ``coherence.coherence_problems``). Pure
    standard library: the complex phasor is advanced by recurrence, one
    multiply-add per sample, so no third-party dependency is needed to
    read a coherent tone. Returns the peak amplitude (volts for a voltage
    record), phase-independent for exact-bin tones.
    """
    return abs(dft_phasor(samples, bin_index))


def db(ratio):
    """20*log10 of a positive amplitude ratio (the dB the gates read)."""
    if ratio <= 0:
        raise ValueError(f"non-positive ratio {ratio}")
    return 20.0 * math.log10(ratio)
