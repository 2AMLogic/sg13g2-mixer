"""Resampling the simulator's own time points onto the protocol's uniform grid.

Why this module exists (issue #274). ngspice keeps its own time points: the
truncation-error check cuts the step below the ``tran`` line's maximum
wherever it fails, and at a tight ``reltol`` that happens often. The M1
record was those points joined with straight lines (``linearize``, degree-1
interpolation in ngspice 46, ``ft_interpolate``). For the IF node that is
not accurate enough. The node carries the RF-by-LO sum products at 4.9 GHz
at the fundamental's amplitude, 16 samples per period at the 12.5 ps step,
and the chord error of those products is tens of uV: a smooth, repeatable
error while the step pattern is uniform, but every cut changes it, and the
changed part spreads into every bin, the IM3 bins included, at the IM3
tones' own level (210 nV at -34 dBm per tone). The deck FFT and the Python
DFT agreed because both read the same interpolated samples.

The simulator's values at its own points are accurate (KA4's are the
closed form to 1.2 nV); only the resampling was wrong. ngspice offers no
better in-simulator interpolation: ``linearize`` is degree 1 by construction,
and the one degree-setting entry point, ``interpolate()``, fits a Vandermonde
matrix written in absolute time (about 1e-5 s with 1e-11 s spacing), which
loses its digits beyond degree 3 -- measured: ``polydegree=9`` on the KA4
record misses the closed form by 3 mV. So the raw points are written out
(``write`` in binary raw format, full double precision; ``wrdata`` prints
nine significant digits, 10 fs on a 12.5 ps step) and resampled here.

The resampling is local polynomial interpolation: each target lies in the
central interval of :data:`STENCIL` consecutive raw points and gets the
Lagrange polynomial through them. Ten points (degree 9) hold the error on
the 4.9 GHz products to 0.3 nV on every step pattern tried, where straight
lines move the IM3 bin by up to 0.5 dB; on the KA4 record at
``reltol=1e-5`` the resampled samples miss the closed form by 1.0 nV, the
raw points' own error, where ``linearize`` misses by 57 uV.

Two paths over the same polynomial. When the stencil's steps are all the
protocol step (the simulator cut nothing nearby) the Lagrange weights depend
only on where the target sits in its interval, and consecutive targets sit
at the same place, so the weights are reused. Otherwise the weights follow
the actual node positions; they are carried forward one node at a time as
the stencil slides (the barycentric form), and recomputed from the nodes
when the stencil jumps or has slid far. ``tests/test_resample.py`` checks
that the two paths agree on a uniform grid and that both are exact for
polynomials of the stencil's degree.

Binary raw files are ngspice's own format (``write``): an ASCII header
ending in ``Binary:`` then, per point, one native-endian ``double`` per
variable, the scale first. :func:`write_raw` writes one so a second
``ngspice -b`` can ``load`` the resampled record and run the deck half of
M1 (``fft``) on exactly the samples the Python half reads.
"""

from __future__ import annotations

import array
import math

STENCIL = 10                 # Lagrange points; the target sits in the central interval
_HALF = STENCIL // 2         # stencil points at or below the target's interval: 5 (indices 0..4)
STEP_TOL = 4e-9              # a step within this of dt is the protocol step (time round-off is 3e-10)
_U_CACHE_TOL = 1e-9          # reuse the uniform weights while the target's place moves less than this
_SLIDE_MAX = 3               # farther jumps recompute the node products from the nodes
_SLIDE_LIMIT = 4096          # ... as does a stencil this many slides from its last recomputation
MAX_AMPLIFICATION = 1e3      # largest sum of |weights| (Lebesgue function) a target may have

_C = [1.0 / (math.factorial(j) * math.factorial(STENCIL - 1 - j) * (-1.0) ** (STENCIL - 1 - j))
      for j in range(STENCIL)]     # 1 / prod_{m != j} (j - m): the unit stencil's barycentric factors


def _uniform_weights(v):
    """Lagrange weights at stencil position ``v`` for the unit-spaced stencil 0..STENCIL-1."""
    ell = 1.0
    for m in range(STENCIL):
        ell *= (v - m)
    return [ell / (v - j) * _C[j] for j in range(STENCIL)]


def _node_products(raw_time, s):
    """prod_{m != j} (x_j - x_m) for the nodes ``raw_time[s .. s + STENCIL - 1]``.

    The denominators of the barycentric weights: with ``ell = prod_j (t - x_j)``
    the Lagrange weight of node ``j`` is ``ell / ((t - x_j) * product_j)``.
    """
    x = raw_time[s:s + STENCIL]
    w = [1.0] * STENCIL
    for a in range(STENCIL - 1):
        xa = x[a]
        for b in range(a + 1, STENCIL):
            diff = xa - x[b]
            w[a] *= diff
            w[b] *= -diff
    return w


def _slide(products, raw_time, a):
    """The node products of stencil ``a + 1`` from those of stencil ``a``.

    The node ``raw_time[a]`` leaves, so its factor divides out of the
    products of the nodes that stay, and ``raw_time[a + STENCIL]`` enters,
    so its factor multiplies in; the entering node gets the product of its
    distances to all the others.
    """
    x_out = raw_time[a]
    x_in = raw_time[a + STENCIL]
    out = [0.0] * STENCIL
    product = 1.0
    for j in range(STENCIL - 1):
        xj = raw_time[a + 1 + j]
        out[j] = products[j + 1] * (xj - x_in) / (xj - x_out)
        product *= (x_in - xj)
    out[STENCIL - 1] = product
    return out


def resample(raw_time, raw_value, t0, dt, n):
    """Uniform samples at ``t0 + i * dt`` (``i < n``) from the raw (time, value) points.

    ``raw_time`` strictly increasing, ``raw_value`` one value per time, at
    least :data:`STENCIL` of them, and the grid inside the raw record:
    nothing is extrapolated. The simulator stores its first point at or
    after the ``tran`` start, so the caller saves a margin before ``t0``
    (``runner.raw_record_block``). A target whose weights sum in magnitude
    to more than :data:`MAX_AMPLIFICATION` (points bunched to one side of
    it) raises rather than returning a value that the differences of large
    terms have made up. Standard library only; the loop is plain Python, 1 us per target on an uncut record and
    about 3 us where the simulator cut steps.
    """
    m = len(raw_time)
    if len(raw_value) != m:
        raise ValueError(f"raw record has {m} times and {len(raw_value)} values")
    if m < STENCIL:
        raise ValueError(f"raw record has {m} points; {STENCIL} are needed to resample")
    if n <= 0:
        raise ValueError("no samples requested")
    last = t0 + (n - 1) * dt
    if raw_time[0] > t0:
        raise ValueError(f"raw record starts at {raw_time[0]!r} after the grid's first sample {t0!r}")
    if raw_time[-1] < last:
        raise ValueError(f"raw record ends at {raw_time[-1]!r} before the grid's last sample {last!r}")
    # full[j]: the step raw_time[j] -> raw_time[j + 1] is dt. prefix[j] counts the
    # full steps among the first j steps; the stencil around interval k uses steps
    # k - _HALF + 1 .. k + _HALF - 1, all full iff their count is STENCIL - 1.
    full = []
    for j in range(m - 1):
        step = raw_time[j + 1] - raw_time[j]
        if step <= 0.0:
            raise ValueError(f"raw record is not strictly increasing at point {j}: {raw_time[j]!r}")
        full.append(abs(step - dt) <= STEP_TOL * dt)
    prefix = [0] * m
    for j in range(m - 1):
        prefix[j + 1] = prefix[j] + full[j]
    uniform = [0 <= k - _HALF + 1 and k + _HALF <= m - 1
               and prefix[k + _HALF] - prefix[k - _HALF + 1] == STENCIL - 1 for k in range(m)]
    last_s = m - STENCIL
    out = [0.0] * n
    k = 0
    cached_u = None
    weights = None
    bar = None            # node products of the stencil that starts at bar_s
    bar_s = -1
    slides = 0
    for i in range(n):
        t = t0 + i * dt
        while k < m - 2 and raw_time[k + 1] <= t:
            k += 1
        s = k - _HALF + 1
        if s < 0:
            s = 0
        elif s > last_s:
            s = last_s
        if uniform[k]:
            u = (t - raw_time[k]) / dt
            if u == 0.0:                      # the target is the node k itself
                out[i] = raw_value[k]
                continue
            if cached_u is None or abs(u - cached_u) > _U_CACHE_TOL:
                weights = _uniform_weights(_HALF - 1 + u)
                cached_u = u
            bar = None
        else:
            cached_u = None
            if bar is None or not bar_s <= s <= bar_s + _SLIDE_MAX or slides > _SLIDE_LIMIT:
                bar = _node_products(raw_time, s)
                bar_s = s
                slides = 0
            else:
                while bar_s < s:
                    bar = _slide(bar, raw_time, bar_s)
                    bar_s += 1
                    slides += 1
            x = raw_time[s:s + STENCIL]
            d = [t - xj for xj in x]
            ell = math.prod(d)
            if ell == 0.0:                    # the target is one of the stencil's nodes
                out[i] = raw_value[s + d.index(0.0)]
                continue
            acc = 0.0
            size = 0.0
            for j in range(STENCIL):
                weight = ell / (d[j] * bar[j])
                acc += weight * raw_value[s + j]
                size += abs(weight)
            if not size <= MAX_AMPLIFICATION:
                raise ValueError(f"ill-conditioned stencil at t = {t!r}: the weights sum to {size:.3g} "
                                 f"in magnitude (limit {MAX_AMPLIFICATION:g}); the raw points around "
                                 "it are too unevenly spaced to interpolate")
            out[i] = acc
            continue
        acc = 0.0
        for w, y in zip(weights, raw_value[s:s + STENCIL]):
            acc += w * y
        out[i] = acc
    return out


def read_raw(path):
    """(names, columns) of a binary raw file: the scale first, as ngspice wrote it."""
    with open(path, "rb") as fh:
        data = fh.read()
    marker = b"Binary:\n"
    cut = data.find(marker)
    if cut < 0:
        raise ValueError(f"{path}: not a binary raw file (no 'Binary:' header)")
    fields = {}
    names = []
    in_vars = False
    for line in data[:cut].decode("utf-8", errors="replace").splitlines():
        if line.startswith("Variables:"):
            in_vars = True
        elif in_vars and line.startswith("\t"):
            names.append(line.split()[1])
        else:
            key, _, value = line.partition(":")
            if not line.startswith("\t") and value:
                fields[key.strip()] = value.strip()
            in_vars = False
    try:
        nvars, npoints = int(fields["No. Variables"]), int(fields["No. Points"])
    except KeyError as exc:
        raise ValueError(f"{path}: raw header lacks {exc.args[0]}") from None
    if len(names) != nvars:
        raise ValueError(f"{path}: header names {len(names)} variables, declares {nvars}")
    body = data[cut + len(marker):]
    if len(body) < 8 * nvars * npoints:
        raise ValueError(f"{path}: {len(body)} data bytes for {npoints} points of {nvars} variables")
    values = array.array("d")
    values.frombytes(body[:8 * nvars * npoints])
    return names, [values[c::nvars].tolist() for c in range(nvars)]


def write_raw(path, times, values, name):
    """A binary raw file of one real vector against ``time``, for ``load``.

    ``name`` is the vector's name in the plot (``v(if)``); the file declares
    a transient plot so ``linearize`` and ``fft`` accept it.
    """
    if len(times) != len(values):
        raise ValueError(f"{len(times)} times and {len(values)} values")
    header = ("Title: resampled record\nDate: none\nPlotname: Transient Analysis\nFlags: real\n"
              f"No. Variables: 2\nNo. Points: {len(times)}\nVariables:\n"
              f"\t0\ttime\ttime\n\t1\t{name}\tvoltage\nBinary:\n")
    interleaved = array.array("d")
    for t, v in zip(times, values):
        interleaved.append(t)
        interleaved.append(v)
    with open(path, "wb") as fh:
        fh.write(header.encode("utf-8"))
        fh.write(interleaved.tobytes())
