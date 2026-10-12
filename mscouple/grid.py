#!/usr/bin/env python3
"""Processor-grid-aware candidate rank counts (REALLOCATION.md, P0.6b).

LAMMPS factorizes a rank count n into a px x py x pz grid of sub-domains,
choosing among the factorizations that honour the script's ``processors``
command the one with the smallest sub-domain surface (``ProcMap::
onelevel_grid`` and ``best_factors`` in ``lammps/src/procmap.cpp``). A
prime n can only form a 1 x n x 1 slab, far thinner than the ghost cutoff,
whose every ghost exchange takes many swaps; such a count can be twice as
slow as a balanced neighbour one rank away, so the controller must not land
on it. This module replicates LAMMPS's default grid choice and filters the
rank counts the controller may pick:

* ``procmap(n, box, pinned)``: the grid LAMMPS builds for n ranks (None
  when n cannot satisfy the pinned factors);
* ``swaps``: ghost-exchange swaps per dimension, LAMMPS's ``maxneed``
  (``comm_brick.cpp``), one when the sub-domain exceeds the cutoff;
* ``ghost_ratio``: ghost over owned volume of one interior sub-domain;
* ``cube_ghost_ratio``: the same for a cube of the per-rank volume (smooth
  in n; the controller's rollover shape);
* ``candidates``: counts that need at most one swap per dimension, or whose
  sub-domain shape is within GRID_TOLERANCE of the best count nearby; above
  the slots held, one count per whole node;
* ``snap``: a count moved onto the candidate set.

The replica covers the default one-level grid of an orthogonal box, which
is what LAMMPS uses unless the script asks for ``grid twolevel``, ``numa``
or ``custom`` (the driver fits those keywords away when the count cannot
form them, and says so in its status). Standard library only.
"""

import functools
import math

# A count is kept when its sub-domain shape factor (ghost ratio over that of
# a cube of the same volume) is within this fraction of the best count
# nearby. It is a separation bound, not a tuning value: on the example box
# a balanced grid and the next slab-like factorization differ by 2x or more
# in ghost volume (M8: 96 = 4x6x4 against 97 = 1x97x1, 3.4x), so any bound
# well below 1 separates them, and 10% admits the balanced grids that
# differ only in which axis carries the odd factor.
GRID_TOLERANCE = 0.10
# "Nearby": counts within this fraction of n, at least one count away. The
# shape factor is scale-free, so the window only has to be wide enough to
# contain a count with a balanced factorization; below a few thousand ranks
# every 1/8 interval holds several highly composite counts.
NEARBY_FRACTION = 1.0 / 8.0


def box_lengths(box):
    """(Lx, Ly, Lz) from a sequence of three lengths or a {"lo": [3], "hi": [3]} box."""
    if isinstance(box, dict):
        return tuple(float(hi) - float(lo) for lo, hi in zip(box["lo"], box["hi"]))
    lengths = tuple(float(v) for v in box)
    if len(lengths) != 3:
        raise ValueError(f"need three box lengths, got {len(lengths)}")
    return lengths


def _lengths(box):
    # the public functions name their argument box_lengths, shadowing the function
    return box_lengths(box)


def _pinned(pinned):
    """User factors as LAMMPS stores them: 0 for '*' (None, 0 or absent)."""
    if pinned is None:
        return (0, 0, 0)
    values = tuple(int(v) if v else 0 for v in pinned)
    return values if len(values) == 3 else (0, 0, 0)


def _periodic(periodic):
    return (True, True, True) if periodic is None else tuple(bool(v) for v in periodic)


def _divisors(n):
    small, large = [], []
    d = 1
    while d * d <= n:
        if n % d == 0:
            small.append(d)
            if d * d != n:
                large.append(n // d)
        d += 1
    return small + large[::-1]


def _factorizations(n, divisors):
    """All (px, py, pz) with px*py*pz = n, in the order of ProcMap::factor."""
    out = []
    for i in divisors:
        nyz = n // i
        for j in divisors:
            if j > nyz:
                break
            if nyz % j == 0:
                out.append([i, j, nyz // j])
    return out


def _cull(factors, keep):
    """Remove entries failing keep() the way ProcMap's cull_* do: swap in the last one."""
    n = len(factors)
    i = 0
    while i < n:
        if not keep(factors[i]):
            factors[i] = factors[n - 1]
            n -= 1
        else:
            i += 1
    del factors[n:]
    return factors


def _best_factors(factors, lengths):
    """ProcMap::best_factors for an orthogonal box, with its arithmetic and tie order."""
    xprd, yprd, zprd = lengths
    area = (xprd * yprd / 1, xprd * zprd / 1, yprd * zprd / 1)
    best = None
    bestsurf = 2.0 * (area[0] + area[1] + area[2])
    for f in factors:
        surf = area[0] / f[0] / f[1] + area[1] / f[0] / f[2] + area[2] / f[1] / f[2]
        if surf < bestsurf:
            bestsurf = surf
            best = (f[0], f[1], f[2])
    return best


def _procmap(n, lengths, user, dimension, divisors):
    factors = _factorizations(n, divisors)
    if dimension == 2:
        _cull(factors, lambda f: f[2] == 1)
    _cull(factors, lambda f: all(not u or f[k] == u for k, u in enumerate(user)))
    if not factors:
        return None
    return _best_factors(factors, lengths)


def procmap(n, box_lengths, pinned=(None, None, None), dimension=3):
    """The (px, py, pz) grid LAMMPS's default one-level map builds for n ranks.

    pinned holds the script's ``processors`` factors, None (or 0) for '*'.
    Returns None when no factorization of n satisfies them, where LAMMPS
    stops with "Could not create 3d grid of processors".
    """
    n = int(n)
    if n < 1:
        return None
    return _procmap(n, _lengths(box_lengths), _pinned(pinned), dimension, _divisors(n))


def swaps(grid, box_lengths, cutoff, periodic=None, dimension=3):
    """Ghost-exchange swaps per dimension for a grid, LAMMPS's maxneed (comm_brick.cpp).

    int(cutoff * p / L) + 1, limited to p - 1 along a non-periodic dimension
    and zero along z in 2d: one swap when the sub-domain exceeds the cutoff.
    """
    lengths, flags = _lengths(box_lengths), _periodic(periodic)
    out = []
    for k, (p, prd) in enumerate(zip(grid, lengths)):
        need = int(cutoff * p / prd) + 1
        if not flags[k]:
            need = min(need, p - 1)
        if dimension == 2 and k == 2:
            need = 0
        out.append(need)
    return tuple(out)


def _ghost_sides(p, periodic):
    """Ghost layers of an interior sub-domain along one dimension."""
    if periodic:
        return 2
    return min(2, p - 1)


def _ratio_of_grid(grid, lengths, cutoff, flags, dimension):
    owned, total = 1.0, 1.0
    for k in range(dimension):
        side = lengths[k] / grid[k]
        owned *= side
        total *= side + _ghost_sides(grid[k], flags[k]) * cutoff
    return (total - owned) / owned


def ghost_ratio(n, box_lengths, cutoff, pinned=(None, None, None), periodic=None, dimension=3):
    """Ghost over owned volume of an interior sub-domain of n's grid; inf when n is infeasible.

    Every dimension is taken as periodic unless ``periodic`` says otherwise
    (the conservative direction: a non-periodic edge only removes ghosts).
    """
    lengths = _lengths(box_lengths)
    grid = procmap(n, lengths, pinned, dimension)
    if grid is None:
        return math.inf
    return _ratio_of_grid(grid, lengths, cutoff, _periodic(periodic), dimension)


def _cube_ratio(n, lengths, cutoff, dimension):
    """Ghost ratio of a cube with the per-rank volume: the least any grid of n can have."""
    volume = 1.0
    for k in range(dimension):
        volume *= lengths[k]
    side = (volume / n) ** (1.0 / dimension)
    return ((side + 2.0 * cutoff) ** dimension - side ** dimension) / side ** dimension


def cube_ghost_ratio(n, box_lengths, cutoff, dimension=3):
    """Ghost over owned volume of a cube-shaped sub-domain of the box's per-rank volume.

    The least ghost ratio any grid of n ranks can have, a smooth function
    of n that carries the box and the ghost cutoff: the controller's
    rollover shape. A candidate's grid has a shape factor (its ratio over
    this one) within GRID_TOLERANCE of the best count nearby, so the
    candidates follow this form up to that factor, without the jumps
    between factorizations that the exact ratio makes.
    """
    return _cube_ratio(n, _lengths(box_lengths), float(cutoff), 2 if dimension == 2 else 3)


def describe(n, box_lengths, cutoff, pinned=(None, None, None), periodic=None, dimension=3):
    """{"grid", "swaps", "ghost_ratio", "one_swap"} for n ranks, None when n is infeasible."""
    lengths = _lengths(box_lengths)
    grid = procmap(n, lengths, pinned, dimension)
    if grid is None:
        return None
    need = swaps(grid, lengths, cutoff, periodic, dimension)
    return {"grid": list(grid), "swaps": list(need),
            "ghost_ratio": _ratio_of_grid(grid, lengths, cutoff, _periodic(periodic), dimension),
            "one_swap": max(need) <= 1}


def _divisor_sieve(limit):
    divisors = [[] for _ in range(limit + 1)]
    for d in range(1, limit + 1):
        for m in range(d, limit + 1, d):
            divisors[m].append(d)
    return divisors


def _grid_good(lo, hi, lengths, cutoff, user, flags, dimension):
    """Counts in [lo, hi] feasible under the pinned factors and passing the grid criterion."""
    divisors = _divisor_sieve(hi)
    info = []   # (n, one_swap, shape factor)
    for n in range(lo, hi + 1):
        grid = _procmap(n, lengths, user, dimension, divisors[n])
        if grid is None:
            continue
        one = max(swaps(grid, lengths, cutoff, flags, dimension)) <= 1
        ratio = _ratio_of_grid(grid, lengths, cutoff, flags, dimension)
        cube = _cube_ratio(n, lengths, cutoff, dimension)
        info.append((n, one, ratio / cube if cube > 0 else 1.0))
    # best shape factor within [n - w, n + w], w = max(1, n * NEARBY_FRACTION); both
    # window ends are non-decreasing in n, so a monotonic deque gives it in one pass
    good = []
    window = []     # indices into info with increasing shape factor
    head = right = 0
    for n, one, shape in info:
        w = max(1, int(n * NEARBY_FRACTION))
        while right < len(info) and info[right][0] <= n + w:
            while len(window) > head and info[window[-1]][2] >= info[right][2]:
                window.pop()
            window.append(right)
            right += 1
        while info[window[head]][0] < n - w:
            head += 1
        best = info[window[head]][2]
        if one or shape <= (1.0 + GRID_TOLERANCE) * best:
            good.append(n)
    return good


@functools.lru_cache(maxsize=64)
def _candidates(max_ranks, lengths, cutoff, user, node_slots, min_ranks, held_ranks, flags,
                dimension):
    lo, hi = max(1, min_ranks), max_ranks
    if hi < lo:
        return (lo,)
    good = _grid_good(lo, hi, lengths, cutoff, user, flags, dimension)
    if not good and any(user):
        # no count honours the pinned factors: the driver substitutes '*'
        good = _grid_good(lo, hi, lengths, cutoff, (0, 0, 0), flags, dimension)
    if not good:
        return (lo,)
    if node_slots and node_slots > 0:
        held = held_ranks
        if held is None:
            # the first node's share: the ceiling less the whole nodes above it
            held = hi - ((hi - 1) // node_slots) * node_slots
        kept = [n for n in good if n <= held]
        top = held
        while top < hi:
            band = [n for n in good if top < n <= min(top + node_slots, hi)]
            if band:
                kept.append(band[-1])
            top += node_slots
        good = kept or good[:1]
    return tuple(good)


def candidates(max_ranks, box_lengths, cutoff, pinned=(None, None, None), node_slots=None,
               min_ranks=1, held_ranks=None, periodic=None, dimension=3):
    """Sorted rank counts in [min_ranks, max_ranks] the controller may choose.

    A count is kept when its grid needs at most one ghost-exchange swap per
    dimension, or when its shape factor is within GRID_TOLERANCE of the
    best count within NEARBY_FRACTION of it. Counts must honour the pinned
    ``processors`` factors; when none in range can, the unpinned set is
    returned (the driver then substitutes '*' and logs it).

    node_slots: slots per node. Counts up to the slots held (``held_ranks``;
    by default the first node's share, the ceiling less whole nodes) are all
    kept; above them one count per whole node, the largest good count in
    each band of node_slots, so growth and release move in whole nodes.

    Never empty: falls back to [min_ranks].
    """
    lengths = _lengths(box_lengths)
    return list(_candidates(int(max_ranks), lengths, float(cutoff), _pinned(pinned),
                            int(node_slots) if node_slots else None, int(min_ranks),
                            None if held_ranks is None else int(held_ranks), _periodic(periodic),
                            int(dimension)))


def snap(n, candidates, direction="down"):
    """n moved onto the candidate set.

    "down": the largest candidate at or below n; "up": the smallest at or
    above n; "nearest": the closer of the two, ties going down. When no
    candidate lies in the asked direction, the nearest end of the set.
    """
    ordered = sorted(candidates)
    if not ordered:
        return int(n)
    below = [c for c in ordered if c <= n]
    above = [c for c in ordered if c >= n]
    if direction == "down":
        return below[-1] if below else ordered[0]
    if direction == "up":
        return above[0] if above else ordered[-1]
    if direction == "nearest":
        if not below:
            return above[0]
        if not above:
            return below[-1]
        return below[-1] if n - below[-1] <= above[0] - n else above[0]
    raise ValueError(f"unknown snap direction {direction!r}")
