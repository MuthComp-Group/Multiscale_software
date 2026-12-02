#!/usr/bin/env python3
"""Run an unmodified LAMMPS input script under the mscouple manager.

One driver process per MPI rank owns a LAMMPS instance through the library
interface and feeds it the user's script one command at a time. Only the
`fix mui` line receives extra keywords (telemetry, manifest,
resume), which configure the coupling fix itself, not the user's physics.

    mpirun -np N python driver.py [driver options] -- <LAMMPS options> -in SCRIPT
           : -np M python driver.py --lib /path/liblammps.so [...] -- -k on g M -sf kk ... -in SCRIPT2

`python -m mscouple` builds this command line; users do not call it directly.

What the driver adds to a plain `lmp -in SCRIPT`:

* `run` commands execute in chunks of one telemetry window (a fixed number of
  coupling cycles), so the run can stop after any exchange. Chunks after the
  first use `pre no post no`; `start`/`stop` keywords are forwarded to every
  chunk, so ramping fixes see the original run span.
* After every chunk rank 0 reads the coupling manifest the fix wrote, records
  the peer's position in `<peer>.status.json`, and reads the control file; it
  reads the control file again before each chunk, so a stop written before a
  resumed segment's launch also bounds that segment's first chunk.
* The two peers stop together or not at all. A request `{"stop_at_cycle": S}`
  is handed to the coupling fix before the next chunk (`fix_modify ID stop
  S`, an internal keyword); each fix pushes its request on every exchange and
  fetches the other peer's, and the stop is agreed when both requests name S
  at an exchange at or before S, that is, when both drivers handed S over at
  a chunk boundary at or before S-1. Chunks are cut to end exactly at S.
  There the driver writes the solver's restart and `<peer>.checkpoint.json`
  and exits if the stop was agreed; otherwise it runs on and reports the
  stop "declined" (status key `stop`), and the manager issues a fresh one.
  A peer that never saw the request never pushes it, so neither peer stops
  and neither is left waiting on an exchange its partner will not make.
* `--resume CHECKPOINT` replays the same script from the top: commands that
  create state already held in the restart are skipped, `read_restart` is
  issued where the script created its system, completed `run` commands are
  skipped and a straddling one is shortened, and everything the restart does
  not store (regions, fixes, computes, dynamic groups, settings) is re-issued.
  The coupling fix gets `resume C`.
* `if` commands are evaluated by LAMMPS but their branch commands are
  dispatched by the driver, so a `run` or `velocity` inside a branch is still
  chunked or skipped. `include` files are followed by the driver.
* `jump` loops and `run ... every` are not supported and stop the driver with
  a clear message.
* An `unfix` of the coupling fix ends the coupled phase: later runs are
  chunked as uncoupled runs and no stop is handed to a fix that no longer
  exists; a coupling fix defined afterwards starts without a stop request.
* The user's `processors` command is issued just before the system is
  created (on replay, before read_restart, since the restart does not store
  it), fitted to the rank count of this launch: a grid LAMMPS can build is
  issued as written; otherwise a `grid twolevel`, `custom` or `numa` style
  that no grid of the count satisfies is removed and pinned factors that
  would leave no grid become `*` (fit_processors). A `-np auto` launch or a
  rank change therefore does not stop on a grid written for another count.
  `dimension` (Pz = 1 in 2d) is read from the script, which is why the
  command waits for the system creator. This happens on the first launch as
  well as on replay; every change is written to the status
  (`processors_notice`) for the manager's log, and the factors the user
  pinned (`processors_pinned`, before any fit) let the manager prefer rank
  counts that keep them.
* Before the first run of each launch, a peer of several ranks has its
  ranks' pair work balanced once (balance_ranks): `run 0`, then `balance
  1.0 shift z 20 1.0 weight neigh 1.0` over the dimensions the grid splits
  and the box does not wrap (balance_dims), which moves LAMMPS's cuts until
  every slab of ranks holds the same number of neighbor pairs. With
  `newton on`, a cut through a non-periodic dimension leaves every pair
  across it to the ranks on one side, so a grid of two layers there runs
  at the pace of the heavier layer. Periodic dimensions keep their cuts:
  a fluid's load along them moves with the atoms. Only the owner of each
  atom changes, not the physics. Skipped with KOKKOS, for a first run with
  `pre no`, when no dimension qualifies, and when the script balances or
  sets a comm style itself.
* When the peer's ranks span several hosts, the first chunk of a launch
  also measures each host's Pair time per atom (fix mui's first window),
  and balance_hosts narrows the slabs of slower hosts along the periodic
  dimension that separates them (`balance 1.0 x ...`, host_speed_cuts),
  so every rank's pair work takes about as long; the next chunk runs with
  a setup. The controller drops that first window as the post-restart
  transient. The outcome is written to every later status record
  (`host_balance`), from which the manager prices replacing a slow host
  (manager.slow_cores).
* Every status record also carries the geometry the manager builds its
  candidate rank counts from: `box` (lo, hi, periodic), `dimension`, the grid
  LAMMPS built (`procgrid`) and `ghost_cutoff`, the communication cutoff
  that sets each rank's ghost shell. The library interface has no accessor
  for the cutoff, so the driver asks `info communication` after the first
  chunk of each run, once the neighbor settings are initialized.
* In GPU-node growth (`--device-per-host`, given by the manager to the
  Kokkos peer it grows over GPU nodes) each rank takes the GPU of its
  ordinal among the peer's ranks on its host: `d <ordinal>` is appended to
  the `-k on ...` keywords before LAMMPS opens (kokkos_device_args). The
  manager places at most one such rank per GPU on a node, so the device no
  longer depends on how mpirun numbers the node-local ranks of two app
  contexts.
* Rank 0 stamps the wall time of each launch phase (`phases` in the status
  file) and of the stop (`t_stop_reached`, `t_restart_written`, `t_exit` in
  the checkpoint), and records which hosts the peer's ranks run on, so the
  manager can measure a boundary's full cost.

Standard library plus the `lammps` and `mpi4py` modules. Two peers launched as
one MPMD `mpirun` are split by MPI_APPNUM, the same way `mui::mpi_split_by_app`
splits the executables. GPU-node growth over several nodes launches both as
one app context instead (Open MPI 5 aborts an MPMD launch under --map-by
seq): every rank runs `driver.py --mpmd TABLE`, takes its peer's arguments
from the table by its world rank (mpmd_argv) and splits the world by the
table's row. MUI pairs the peers by the hash of the interface's domain, so
it does not need the app numbers.
"""

import time

T_START = time.time()   # phase t_start, taken before every other import

import argparse  # noqa: E402
import bisect  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import pathlib  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import socket  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402

# Two-sided bound of the host balance's test, at the controller's decision
# rate (controller.FALSE_DECISION_RATE; this script imports the standard
# library only).
Z_HOSTS = statistics.NormalDist().inv_cdf(1.0 - 0.025)

# Commands that define the simulation box or its global settings. They are
# stored in the restart and may not be repeated after read_restart. The
# `processors` command is not stored; it is issued, fitted to the rank count,
# just before the system is created (fit_processors). `dimension` is recorded
# for that fit.
BOX_DEFINING = {"units", "dimension", "boundary", "atom_style", "atom_modify"}
# Commands that create or modify particle state. After read_restart they would
# regenerate or perturb what the restart restored, so replay skips them.
STATE_CREATING = {"read_data", "create_box", "create_atoms", "read_restart", "replicate",
                  "read_dump", "velocity", "displace_atoms", "delete_atoms", "set",
                  "change_box", "create_bonds", "delete_bonds"}
# The first of these in the script is where read_restart is issued instead.
SYSTEM_CREATORS = {"read_data", "create_box", "read_restart"}
UNSUPPORTED = {"jump"}
# Commands that advance the state like a run but are not chunked. A checkpoint
# is only written inside a later run, so on replay they have completed.
REPLAY_COMPLETED = {"minimize"}
# Static groups are stored in the restart and the group command is cumulative,
# so re-issuing one after read_restart could change membership. Dynamic groups
# lose their dynamic property in the restart and must be re-declared.
GROUP_KEEP = {"dynamic", "delete", "clear"}
# Commands whose arguments name files LAMMPS reads. Only these get relative
# paths resolved against the script's directory when the driver runs in a
# per-segment working directory; output commands (dump, fix ... file,
# write_*) must keep writing into the segment directory.
FILE_READERS = {"read_data", "read_restart", "read_dump", "molecule", "pair_coeff", "bond_coeff",
                "angle_coeff", "dihedral_coeff", "improper_coeff", "kspace_modify", "rerun"}
VARIABLE_FILE_STYLES = {"file", "atomfile"}
COUPLING_STYLE = "mui"
FIX_ARG_EVERY = 7   # fix ID group mui URI push receive EVERY ...
# Info::command prints Comm::get_comm_cutoff() in single mode, one cutoff per
# neighbor collection in multi mode and one per atom type in multi/old mode.
COMM_CUTOFF = re.compile(r"^Communication cutoff(?: for (?:collection|type) \d+)? = (\S+)", re.M)


# ----------------------------------------------------------------------------- input text

def tokenize(line):
    """Split a LAMMPS command into tokens, honoring single, double and triple quotes.

    Quotes are stripped from the returned tokens; a token that was quoted is
    returned as (text, True) so callers can tell `if` branch commands apart.
    """
    tokens = []
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c.isspace():
            i += 1
            continue
        if line.startswith('"""', i):
            j = line.find('"""', i + 3)
            if j < 0:
                raise ValueError(f"unterminated triple quote: {line}")
            tokens.append((line[i + 3:j], True))
            i = j + 3
            continue
        if c in "\"'":
            j = line.find(c, i + 1)
            if j < 0:
                raise ValueError(f"unterminated quote: {line}")
            tokens.append((line[i + 1:j], True))
            i = j + 1
            continue
        j = i
        while j < n and not line[j].isspace():
            j += 1
        tokens.append((line[i:j], False))
        i = j
    return tokens


def strip_comment(line):
    """Remove a trailing # comment that is outside quotes."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if line.startswith(quote, i):
                i += len(quote)
                quote = None
                continue
        elif line.startswith('"""', i):
            quote = '"""'
            i += 3
            continue
        elif c in "\"'":
            quote = c
        elif c == "#":
            return line[:i]
        i += 1
    return line


def logical_lines(path):
    """Yield the script's logical commands with continuations joined and comments removed."""
    text = pathlib.Path(path).read_text()
    buf = ""
    in_triple = False
    for raw in text.splitlines():
        line = raw.rstrip("\n")
        if in_triple:
            buf += "\n" + line
            if '"""' in line:
                in_triple = False
            else:
                continue
        else:
            if line.count('"""') % 2 == 1:
                in_triple = True
                buf = line if not buf else buf + " " + line
                continue
            line = strip_comment(line)
            buf = line if not buf else buf.rstrip() + " " + line.strip()
        stripped = buf.rstrip()
        if stripped.endswith("&"):
            buf = stripped[:-1]
            continue
        if stripped.strip():
            yield stripped.strip()
        buf = ""
    if buf.strip():
        yield buf.strip()


def command_word(line):
    toks = tokenize(line)
    return toks[0][0] if toks else ""


def parse_if(line):
    """Split an `if` command into [(condition or None, [branch commands])]; None = else."""
    toks = tokenize(line)
    assert toks and toks[0][0] == "if"
    branches = []
    i = 1
    cond = toks[i][0]
    i += 1
    if i >= len(toks) or toks[i][0] != "then":
        raise ValueError(f"malformed if command: {line}")
    i += 1
    cmds = []
    while i < len(toks):
        text, quoted = toks[i]
        if not quoted and text == "elif":
            branches.append((cond, cmds))
            cond = toks[i + 1][0]
            cmds = []
            i += 2
            continue
        if not quoted and text == "else":
            branches.append((cond, cmds))
            cond = None
            cmds = []
            i += 1
            continue
        cmds.append(text)
        i += 1
    branches.append((cond, cmds))
    return branches


def parse_run(line):
    """Return (steps_expression, options) for a run command."""
    toks = [t for t, _ in tokenize(line)]
    if len(toks) < 2:
        raise ValueError(f"run without a step count: {line}")
    opts = {"upto": False, "start": None, "stop": None, "pre": None, "post": None}
    i = 2
    while i < len(toks):
        key = toks[i]
        if key == "upto":
            opts["upto"] = True
            i += 1
        elif key in ("start", "stop", "pre", "post"):
            opts[key] = toks[i + 1]
            i += 2
        elif key == "every":
            raise ValueError("run ... every is not supported under the driver")
        else:
            raise ValueError(f"unknown run keyword {key}: {line}")
    return toks[1], opts


def factor_triples(n):
    """Every (Px, Py, Pz) with Px*Py*Pz == n, as ProcMap::factor lists them."""
    triples = []
    for a in range(1, n + 1):
        if n % a == 0:
            m = n // a
            triples.extend((a, b, m // b) for b in range(1, m + 1) if m % b == 0)
    return triples


def pins_match(triple, pins):
    """ProcMap::cull_user: every pinned factor (not None) equals the triple's."""
    return all(p is None or v == p for v, p in zip(triple, pins))


def procs_per_numa(hosts, numa_nodes):
    """Ranks per NUMA domain as ProcMap::numa_grid derives them, or None without a host map.

    LAMMPS takes the rank count of the first host in name order (a std::map)
    and divides it by `numa_nodes`, with a minimum of 1.
    """
    if not hosts:
        return None
    return max(1, hosts[min(hosts)] // numa_nodes)


def grid_feasible(pins, nprocs, dimension=3, style=("onelevel",)):
    """Whether LAMMPS can build a processor grid of `nprocs` ranks (procmap.cpp).

    pins: (Px, Py, Pz), None = free. style: ("onelevel",),
    ("twolevel", ncores, core_pins), ("numa", ranks per NUMA domain or None)
    or ("custom", (Px, Py, Pz) of the file or None); None means the driver
    cannot tell, and the grid is taken as feasible. A 2d box needs Pz = 1.
    """
    flat = (lambda t: t[2] == 1) if dimension == 2 else (lambda t: True)
    kind = style[0]
    if kind == "twolevel":
        ncores, core_pins = style[1], style[2]
        if ncores <= 0 or nprocs % ncores:
            return False
        nodes = [t for t in factor_triples(nprocs // ncores) if flat(t)]
        cores = [t for t in factor_triples(ncores) if flat(t) and pins_match(t, core_pins)]
        return any(pins_match(tuple(a * b for a, b in zip(nt, ct)), pins) for nt in nodes for ct in cores)
    if kind == "numa":
        per = style[1]
        if per is None:
            return True
        if nprocs % per or any(p is not None and p > 1 for p in pins):
            return False
        numa_pins = [1 if p == 1 else None for p in pins]
        return (any(flat(t) and pins_match(t, pins) for t in factor_triples(nprocs // per))
                and any(flat(t) and pins_match(t, numa_pins) for t in factor_triples(per)))
    if kind == "custom":
        grid = style[1]
        if grid is None:
            return True
        return grid[0] * grid[1] * grid[2] == nprocs and flat(grid) and pins_match(grid, pins)
    return any(flat(t) and pins_match(t, pins) for t in factor_triples(nprocs))


def read_custom_grid(path):
    """Px Py Pz of a `processors ... grid custom` file, or None if it cannot be read.

    Like ProcMap::custom_grid: the first line that is not blank after
    removing a # comment holds the three factors.
    """
    try:
        with open(path) as handle:
            for raw in handle:
                text = raw.split("#", 1)[0]
                if text.strip():
                    values = text.split()[:3]
                    return tuple(int(v) for v in values) if len(values) == 3 else None
    except (OSError, ValueError):
        return None
    return None


def processors_readers(expand):
    """(value, factor) token readers of a processors command; `expand` substitutes ${...}.

    factor(text) is the pinned count or None for a free factor (`*` or 0, as
    Comm::set_processors); it raises ValueError for anything else.
    """
    def value(text):
        return expand(text) if "$" in text else text

    def factor(text):
        if text == "*":
            return None
        number = int(value(text))
        if number < 0:
            raise ValueError(text)
        return number or None        # 0 is free, like `*`
    return value, factor


def processors_keywords(words, value, factor):
    """(grid keywords as [(first token, token count, style)], numa_nodes) of a processors command.

    Raises ValueError (or IndexError) for a keyword the driver does not know
    or a value that is not an integer; the caller then leaves the command to
    LAMMPS.
    """
    grids = []
    numa_nodes = 2
    i = 4
    while i < len(words):
        key = words[i]
        if key == "grid":
            sub = words[i + 1]
            if sub == "twolevel":
                core_pins = [factor(t) for t in words[i + 3:i + 6]]
                if len(core_pins) != 3:
                    raise ValueError("grid twolevel needs Nc Cx Cy Cz")
                style, span = ("twolevel", int(value(words[i + 2])), core_pins), 6
            elif sub == "custom":
                style, span = ("custom", value(words[i + 2])), 3
            elif sub in ("onelevel", "numa"):
                style, span = (sub,), 2
            else:
                raise ValueError(f"unknown grid style {sub}")
            grids.append((i, span, style))
            i += span
        elif key == "numa_nodes":
            numa_nodes = int(value(words[i + 1]))
            numa_nodes = numa_nodes if numa_nodes >= 1 else 2   # as LAMMPS
            i += 2
        elif key in ("map", "file"):
            i += 2
        elif key == "part":
            i += 4
        else:
            raise ValueError(f"unknown keyword {key}")
    return grids, numa_nodes


def fit_processors(line, nprocs, expand=lambda text: text, dimension=3, hosts=None,
                   custom_grid=read_custom_grid):
    """The `processors` command made compatible with `nprocs` ranks.

    Returns (command, notes). A command LAMMPS accepts at this count is
    returned unchanged; feasibility follows procmap.cpp (grid_feasible),
    including Pz = 1 for a 2d box (`dimension`). Otherwise:

    * a `grid` style that no grid of this count satisfies is removed, so
      LAMMPS uses its default one-level grid: `twolevel Nc` when the count is
      not a multiple of Nc, `custom FILE` when the file's grid is not this
      count, `numa` when the count is not a multiple of the ranks per NUMA
      domain (derived from `hosts`, {host: ranks}, as LAMMPS does);
    * pinned factors are then kept while a grid still exists, pins of 1 first
      in z, y, x order (an axis the script never splits; Pz = 1 for 2d), then
      the others in x, y, z order; the rest become `*`.

    Other keywords are kept. `expand` substitutes ${...} in a token and
    `custom_grid(path)` reads a custom grid file's (Px, Py, Pz) or returns
    None. A value that is not an integer after expansion, an unknown keyword
    or an unreadable custom file leaves that part for LAMMPS to judge.
    """
    toks = tokenize(line)
    if len(toks) < 4:
        return line, []
    value, factor = processors_readers(expand)
    words = [t for t, _ in toks]
    try:
        factors = [factor(t) for t in words[1:4]]
        grids, numa_nodes = processors_keywords(words, value, factor)
    except (IndexError, TypeError, ValueError):
        return line, []
    style = grids[-1][2] if grids else ("onelevel",)   # the last grid keyword takes effect
    if style[0] == "numa":
        style = ("numa", procs_per_numa(hosts, numa_nodes))
    elif style[0] == "custom":
        style = ("custom", custom_grid(style[1]))
    if grid_feasible(factors, nprocs, dimension, style):
        return line, []
    notes = []
    drop_grids = not grid_feasible([None] * 3, nprocs, dimension, style)
    if drop_grids:
        start, span, _ = grids[-1]
        if style[0] == "twolevel":
            reason = f"{nprocs} ranks are not a multiple of {style[1]}"
        elif style[0] == "custom":
            reason = f"its {'x'.join(map(str, style[1]))} grid is not {nprocs} ranks"
        else:
            reason = f"{nprocs} ranks are not a multiple of the {style[1]} per NUMA domain"
        notes.append(f"'{' '.join(words[start:start + span])}' dropped ({reason})")
        style = ("onelevel",)
    order = [i for i in (2, 1, 0) if factors[i] == 1] + [i for i in (0, 1, 2) if factors[i] not in (None, 1)]
    fitted = [None] * 3
    for i in order:
        trial = list(fitted)
        trial[i] = factors[i]
        if grid_feasible(trial, nprocs, dimension, style):
            fitted = trial
    notes[:0] = [f"P{axis} {f} -> *" for axis, f, g in zip("xyz", factors, fitted) if f is not None and g is None]
    # every grid keyword goes, so an earlier one does not take effect instead
    dropped = {k for start, span, _ in (grids if drop_grids else []) for k in range(start, start + span)}
    rest = [shlex.quote(t) if q else t for k, (t, q) in enumerate(toks) if k >= 4 and k not in dropped]
    grid = [t if f is not None else "*" for t, f in zip(words[1:4], fitted)]
    return " ".join([words[0], *grid, *rest]), notes


def pinned_factors(line, expand=lambda text: text, custom_grid=read_custom_grid):
    """[Px, Py, Pz] the user's `processors` command pins, None where a factor is free.

    The factors as written, before fit_processors changes anything, so the
    manager can prefer rank counts that keep them. A `grid custom` file (the
    last grid keyword takes effect) pins its whole grid, because
    ProcMap::custom_grid requires written factors to match the file. A
    factor that is not an integer after expansion is reported free; LAMMPS
    judges the command itself.
    """
    words = [t for t, _ in tokenize(line)]
    value, factor = processors_readers(expand)
    pins = []
    for text in (words[1:4] + ["*"] * 3)[:3]:
        try:
            pins.append(factor(text))
        except (TypeError, ValueError):
            pins.append(None)
    try:
        grids, _ = processors_keywords(words, value, factor)
    except (IndexError, TypeError, ValueError):
        grids = []
    if grids and grids[-1][2][0] == "custom":
        grid = custom_grid(grids[-1][2][1])
        if grid:
            pins = [p if p is not None else g for p, g in zip(pins, grid)]
    return pins


# `$x` and `${name}` references; an immediate `$(...)` is left as written (its value needs LAMMPS)
VARIABLE_REF = re.compile(r"\$\{(\w+)\}|\$(\w)")
FIRST_VALUE_STYLES = {"index", "world", "universe", "uloop"}   # the first value holds on one partition
SCRIPT_SCAN_MAX_FILES = 64    # bound on the script and include files read (include cycles)


def script_processors(script, variables=None, workdir=None, environ=None):
    """The `processors` command a script issues before it creates its system, read from its text.

    Returns dict(line, pins, dimension, unknown): the last such command with
    its variables substituted (None when the script has none), the factors
    it pins (pinned_factors: None for a free factor, a `grid custom` file's
    grid included), the script's `dimension`, and `unknown`, why the text
    cannot tell (None when it can). The manager reads this before the first
    launch, so that a start it derives keeps literal pinned factors (owner
    decision 2); what the text cannot tell is left to the status this
    driver writes once LAMMPS has seen the command (processors_pinned).
    Text only: no LAMMPS, no MPI.

    The top-level commands, `if` branches and `include` files (beside the
    script, else in `workdir`) are read up to the first system creator,
    where dispatch() issues the command. `$x` and `${x}` are substituted
    from `variables` (the -var values, which LAMMPS defines first) and the
    script's index, string and getenv variables defined before the command;
    a variable of any other style, or one defined inside an `if` branch,
    has no value the text gives. The result is unknown when a processors
    token or the dimension still holds a `$` (such a variable, an immediate
    `$(...)`), when a processors, dimension or include command sits inside
    an `if` branch, or when a file (an include, a custom grid) cannot be
    read.
    """
    values = dict(variables or {})
    given = set(values)
    environ = os.environ if environ is None else environ
    roots = [pathlib.Path(script).resolve().parent] + ([pathlib.Path(workdir)] if workdir else [])
    out = dict(line=None, pins=None, dimension=3, unknown=None)
    stack, read = [], [0]

    def expand(text):
        return VARIABLE_REF.sub(lambda m: values.get(m.group(1) or m.group(2), m.group(0)), text)

    def find(name):
        path = pathlib.Path(name)
        for cand in ([path] if path.is_absolute() else [base / path for base in roots]):
            if cand.is_file():
                return cand
        return None

    def unknown(reason):
        out["unknown"] = reason
        return True

    def variable(words, in_branch):
        name, style = words[1], words[2]
        if style == "delete":
            values.pop(name, None)
            given.discard(name)
        elif name in given:
            pass                                      # a -var value is not redefined
        elif in_branch or len(words) < 4 or style not in FIRST_VALUE_STYLES | {"string", "getenv"}:
            values[name] = "${" + name + "}"          # no value the text gives: stays a reference
        elif style in FIRST_VALUE_STYLES:
            values.setdefault(name, expand(words[3]))
        elif style == "string":
            values[name] = expand(words[3])
        else:
            values.setdefault(name, environ.get(words[3], ""))

    def processors(toks):
        texts = [(expand(t), q) for t, q in toks]
        if any("$" in t for t, _ in texts):
            return unknown("a processors token comes from a variable the text does not give")
        line = " ".join(shlex.quote(t) if q else t for t, q in texts)
        words = [t for t, _ in texts]
        custom = [words[k + 2] for k in range(4, len(words) - 2)
                  if words[k] == "grid" and words[k + 1] == "custom"]
        if custom and read_custom_grid(find(custom[-1]) or custom[-1]) is None:
            return unknown(f"the custom grid file {custom[-1]} cannot be read")
        out["line"] = line
        out["pins"] = pinned_factors(line, custom_grid=lambda name: read_custom_grid(find(name) or name))
        return False

    def command(line, in_branch=False):
        """Take one command; True when the scan ends (system created, or the text cannot tell)."""
        try:
            toks = tokenize(line)
        except ValueError:
            return False
        if not toks:
            return False
        words = [t for t, _ in toks]
        word = words[0]
        if word in SYSTEM_CREATORS or word in UNSUPPORTED:
            return True
        if in_branch and word in ("processors", "dimension", "include"):
            return unknown(f"a '{word}' command inside an if branch")
        if word == "if":
            try:
                branches = parse_if(line)
            except (IndexError, ValueError):
                return unknown("an if command the driver cannot parse")
            for _, cmds in branches:
                for cmd in cmds:
                    if command(cmd, in_branch=True):
                        return True
        elif word == "include" and len(words) > 1:
            name = expand(words[1])
            path = None if "$" in name else find(name)
            if path is None:
                return unknown(f"include {words[1]} cannot be followed")
            return visit(path.resolve())
        elif word == "variable" and len(words) >= 3:
            variable(words, in_branch)
        elif word == "dimension" and len(words) > 1:
            try:
                out["dimension"] = int(expand(words[1]))
            except ValueError:
                return unknown(f"dimension {words[1]} is not given by the text")
        elif word == "processors":
            return processors(toks)
        return False

    def visit(path):
        if path in stack or read[0] >= SCRIPT_SCAN_MAX_FILES:
            return unknown(f"include files nest too deep at {path.name}")
        stack.append(path)
        read[0] += 1
        try:
            lines = list(logical_lines(path))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            return unknown(f"{path.name} cannot be read ({type(exc).__name__})")
        for line in lines:
            if command(line):
                return True
        stack.pop()
        return False

    visit(pathlib.Path(script).resolve())
    return out


def parse_comm_cutoff(text):
    """The ghost cutoff in `info communication` output, or None.

    In multi mode the largest collection's and in multi/old mode the largest
    type's, since the widest ghost shell sets the number of exchange swaps.
    """
    values = []
    for match in COMM_CUTOFF.finditer(text):
        try:
            values.append(float(match.group(1)))
        except ValueError:
            pass
    return max(values) if values else None


def control_stop(control):
    """The stop cycle a control record asks for, or None."""
    try:
        value = (control or {}).get("stop_at_cycle")
        return int(value) if value is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def agreed_stop(manifest):
    """The stop both coupling fixes agreed on (manifest `stop_agreed`), 0 for none."""
    try:
        return int((manifest or {}).get("stop_agreed") or 0)
    except (TypeError, ValueError):
        return 0


def stop_block(requested, cycle, agreed):
    """The status record of the stop: {"requested": S|None, "state": ..., "cycle": c}.

    `cycle` is the peer's coupling cycle when the record was made (None
    before the coupling fix has exchanged). The state is "agreed" while an
    agreed stop is at or ahead of the cycle (it is then the stop reported,
    whatever the control file says), "pending" for a requested stop still
    ahead, "declined" for one the peer reached or passed without agreement,
    and "none" without a request.
    """
    if agreed and (cycle is None or agreed >= cycle):
        return dict(requested=agreed, state="agreed", cycle=cycle)
    if requested is None:
        return dict(requested=None, state="none", cycle=cycle)
    if cycle is None or requested > cycle:
        return dict(requested=requested, state="pending", cycle=cycle)
    return dict(requested=requested, state="declined", cycle=cycle)


def processor_name():
    """MPI processor name when mpi4py is loaded (the launch), else the host name (tests)."""
    mpi = sys.modules.get("mpi4py.MPI")
    if mpi is not None:
        return mpi.Get_processor_name()
    return socket.gethostname()


def kokkos_enabled(cmdargs):
    """Whether a LAMMPS command line turns KOKKOS on (`-k on` or `-kokkos on`)."""
    return any(a in ("-k", "-kokkos") and i + 1 < len(cmdargs) and cmdargs[i + 1] == "on"
               for i, a in enumerate(cmdargs))


def kokkos_device_args(cmdargs, device):
    """The LAMMPS options with `d <device>` appended to the `-k on ...` keywords (GPU-node growth).

    LAMMPS reads the keywords after `-k on` up to the next option starting
    with '-', in order, and a `d` after `g N` replaces the device that `g N`
    derives from the node-local MPI rank (lammps/src/KOKKOS/kokkos.cpp), so
    the device no longer depends on how the launcher numbers the local ranks
    of two app contexts on one node.
    """
    args = list(cmdargs)
    for i, a in enumerate(args):
        if a in ("-k", "-kokkos") and i + 1 < len(args) and args[i + 1] == "on":
            end = i + 2
            while end < len(args) and not args[end].startswith("-"):
                end += 1
            return args[:end] + ["d", str(int(device))] + args[end:]
    return args


def visible_gpus(env=None):
    """Entries of CUDA_VISIBLE_DEVICES when it is set, else None (every GPU of the node is visible)."""
    value = (os.environ if env is None else env).get("CUDA_VISIBLE_DEVICES")
    if value is None:
        return None
    return len([d for d in value.split(",") if d.strip() and d.strip() not in ("NoDevFiles", "-1")])


def device_ordinal(names, rank):
    """This rank's ordinal among the ranks of its peer on its host: the GPU it takes (GPU-node growth)."""
    return names[:rank].count(names[rank])


def host_speed_cuts(rank_hosts, rank_lo, rank_atoms, box_lo, box_hi, procgrid, periodic, by_host):
    """Cuts along one dimension that give every host's ranks pair work in proportion to its speed.

    rank_hosts, rank_lo (sub-domain lower corner) and rank_atoms hold one
    entry per rank of the peer; by_host is a monitor window's
    solver_by_host (fix mui), keyed like rank_hosts. A host's cost is its
    ranks' mean Pair time per exchange per atom. Its error comes from the
    spread of its ranks' Pair times (their maximum over the mean, as the
    largest of n normal draws), pooled over the hosts and divided by the
    root of the host's ranks. The ranks of each host form a block of the
    processor grid (the manager's hostfile places them contiguously, and
    LAMMPS's default map numbers the grid with x slowest), so along one
    dimension most slabs lie on one host. Every step waits for
    the slowest rank, so a slab's width becomes inversely proportional to
    the largest cost among the hosts its ranks run on. Only periodic
    dimensions are cut this way: their load moves with the atoms and is the
    same from slab to slab on average, so a slab's work follows its width.
    Of those that the grid splits, the one with the largest predicted gain
    is cut: the slowest slab's time now (width x cost), over the time all
    slabs share after.

    Returns dict(axis, fractions (the cut positions as fractions of the box,
    inner ones only), gain, costs (us of Pair per exchange per atom, by
    host), cost_se (relative)), or dict(reason) when the hosts do not
    differ beyond Z_HOSTS errors, a host's numbers are missing, or no
    dimension separates them.
    """
    hosts = sorted(set(rank_hosts))
    if len(hosts) < 2:
        return dict(reason="one host")
    ranks = {h: rank_hosts.count(h) for h in hosts}
    atoms = {h: 0 for h in hosts}
    for h, n in zip(rank_hosts, rank_atoms):
        atoms[h] += n
    costs, spreads = {}, []
    for h in hosts:
        v = (by_host or {}).get(h)
        mean = v.get("pair_ms_mean") if isinstance(v, dict) else None
        top = v.get("pair_ms_max") if isinstance(v, dict) else None
        if not isinstance(mean, (int, float)) or not isinstance(top, (int, float)) or mean <= 0 \
                or atoms[h] <= 0:
            return dict(reason=f"no Pair time per host for {h}")
        costs[h] = mean * ranks[h] / atoms[h]
        if ranks[h] >= 2:
            spreads.append((top - mean) / mean / math.sqrt(2.0 * math.log(ranks[h])))
    if not spreads:
        return dict(reason="no host runs two ranks, so no error of the costs")
    sigma = statistics.median(spreads)
    se = {h: sigma / math.sqrt(ranks[h]) for h in hosts}
    slow, fast = max(hosts, key=costs.get), min(hosts, key=costs.get)
    rise = costs[slow] / costs[fast] - 1.0
    numbers = dict(costs={h.split(".", 1)[0]: round(1000.0 * c, 3) for h, c in costs.items()},
                   cost_se=round(math.hypot(se[slow], se[fast]), 4))
    if rise <= Z_HOSTS * math.hypot(se[slow], se[fast]):
        return dict(reason=f"hosts within their errors ({rise:.1%} apart)", **numbers)
    best = None
    for d, p in enumerate(procgrid):
        if p < 2 or not periodic[d]:
            continue
        starts = sorted({round(lo[d], 9) for lo in rank_lo})
        if len(starts) != p:
            continue
        length = box_hi[d] - box_lo[d]
        widths = [b - a for a, b in zip(starts, starts[1:] + [box_hi[d]])]
        worst = [0.0] * p
        for h, lo in zip(rank_hosts, rank_lo):
            i = bisect.bisect_right(starts, round(lo[d], 9)) - 1
            worst[i] = max(worst[i], costs[h])
        gain = max(w * c for w, c in zip(widths, worst)) * sum(1.0 / c for c in worst) / length
        if best is None or gain > best[0]:
            best = (gain, d, worst)
    if best is None or best[0] <= 1.0 + 1e-9:
        return dict(reason="no periodic dimension of the grid separates the hosts", **numbers)
    gain, d, worst = best
    inverse = [1.0 / c for c in worst]
    total, run, fractions = sum(inverse), 0.0, []
    for x in inverse[:-1]:
        run += x
        fractions.append(run / total)
    return dict(axis="xyz"[d], fractions=fractions, gain=round(gain, 4), **numbers)


def write_json_atomic(path, rec):
    """Replace a JSON file in one step so a concurrent reader sees old or new, never part."""
    path = pathlib.Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(rec) + "\n")
    os.replace(tmp, path)


# ----------------------------------------------------------------------------- driver

class Driver:
    def __init__(self, args, lammps_args, comm, phases=None):
        self.args = args
        self.comm = comm
        self.rank = comm.Get_rank()
        self.run_dir = pathlib.Path(args.run_dir).resolve()
        self.seg_dir = self.run_dir / f"seg{args.segment:02d}" if args.segment is not None else self.run_dir
        self.peer = args.peer
        self.script, self.cmdargs = self.split_lammps_args(lammps_args)
        self.script_dir = self.script.parent.resolve()
        self.control_path = pathlib.Path(args.control) if args.control else self.run_dir / "control.json"
        self.checkpoint = None
        if args.resume:
            self.checkpoint = json.loads(pathlib.Path(args.resume).read_text())
        self.replaying = self.checkpoint is not None
        self.restored = False
        self.created = False         # the script's first system creator has been issued
        self.dimension = 3           # the script's `dimension`, for fitting `processors`
        self.pending_processors = []
        self.processors_pinned = None   # factors the user's processors command pins (status)
        self.processors_notice = None   # how the driver changed that command, if it did (status)
        self.ghost_cutoff = None        # LAMMPS's communication cutoff, read after each run's setup
        self.cutoff_missing_logged = False
        self.sim_step = 0            # LAMMPS timestep the script would show (follows reset_timestep)
        self.sim_total = 0           # steps the script has executed so far, across resets
        self.steps_total = int(self.checkpoint["steps_total"]) if self.checkpoint else 0
        self.fix_id = None           # the coupling fix while it exists (cleared by its unfix)
        self.every = None
        self.manifest_stale = False  # the manifest file is from a coupling fix since removed
        self.window_cycles = args.window
        self.stop_at = None          # the stop the control file asks for
        self.stop_handed = 0         # the stop this peer's coupling fix pushes to the other peer
        self.stop = stop_block(None, None, 0)   # status record of the stop
        self.stop_logged = None      # (state, stop) last logged by note_stop
        self.stop_kept_logged = None
        self.stopped = False
        self.run_total = 0           # steps of the run command in progress, for the manager's horizon
        self.run_done = 0
        self.lmp = None
        self.log = None
        # Wall-clock launch phases (epoch seconds, rank 0's clock) for the
        # manager's transition cost; written into every status record.
        self.phases = dict(t_start=T_START, t_imports=None, t_lammps_open=None,
                           t_replay_done=None, t_first_exchange=None)
        self.phases.update(phases or {})
        self.hosts = None            # {host: ranks} of this peer, on rank 0
        self.rank_hosts = None       # every rank's host, in rank order, on rank 0
        self.checkpoint_record = None
        self.kokkos = kokkos_enabled(self.cmdargs)
        self.balanced = False           # balance_ranks ran in this launch
        self.own_decomposition = False  # the script issued balance, fix balance or comm_style
        self.live_chunks = 0            # run chunks executed in this launch
        self.host_balance = None        # balance_hosts' outcome in this launch (status), None before it
        self.setup_next = False         # the next chunk needs a run setup (atoms moved between ranks)

    # -- setup -----------------------------------------------------------------

    @staticmethod
    def split_lammps_args(lammps_args):
        script = None
        rest = []
        i = 0
        while i < len(lammps_args):
            a = lammps_args[i]
            if a in ("-in", "-i"):
                script = pathlib.Path(lammps_args[i + 1])
                i += 2
                continue
            rest.append(a)
            i += 1
        if script is None:
            raise SystemExit("the LAMMPS arguments must contain -in SCRIPT")
        return script, rest

    def say(self, msg):
        if self.rank == 0:
            stamp = time.strftime("%H:%M:%S")
            line = f"[driver {self.peer} {stamp}] {msg}"
            print(line, flush=True)
            if self.log:
                self.log.write(line + "\n")
                self.log.flush()

    def open(self):
        import_lammps()
        self.phases["t_imports"] = time.time()
        if self.rank == 0:
            self.seg_dir.mkdir(parents=True, exist_ok=True)
            self.log = open(self.seg_dir / f"{self.peer}.driver.log", "a")
        self.comm.Barrier()
        self.hosts = self.gather_hosts()
        if getattr(self.args, "device_per_host", False) and self.kokkos:
            self.choose_device()
        if self.args.workdir:
            os.chdir(self.args.workdir)
        self.lmp = open_lammps(self.args.lib, self.cmdargs, self.comm)
        self.phases["t_lammps_open"] = time.time()
        self.say(f"LAMMPS {self.lmp.version()} lib={self.args.lib or 'default'} ranks={self.comm.Get_size()} "
                 f"hosts={len(self.hosts or {})} script={self.script} "
                 f"resume={'yes' if self.replaying else 'no'} cwd={os.getcwd()}")

    def choose_device(self):
        """Give each rank the GPU of its ordinal among this peer's ranks on its host (collective).

        GPU-node growth (the manager's --device-per-host): the manager places
        at most one rank of the GPU peer per GPU on each node, so the ordinal
        names a distinct device; it is appended to the Kokkos keywords as
        `d <ordinal>` (kokkos_device_args). A host whose CUDA_VISIBLE_DEVICES
        lists fewer devices than ranks stops the launch here with the reason.
        """
        names = self.comm.allgather(processor_name())
        ordinal = device_ordinal(names, self.rank)
        visible = visible_gpus()
        bad = visible is not None and ordinal >= visible
        if any(self.comm.allgather(bad)):
            # every rank raises, so the launch ends at once (main: the error, then MPI_Abort)
            raise RuntimeError(f"peer {self.peer}: more ranks on a host than the GPUs CUDA_VISIBLE_DEVICES lists "
                               f"there (rank {self.rank} on {names[self.rank]} would take device {ordinal}, "
                               f"{visible} visible)" if bad else f"peer {self.peer}: a host has more ranks than "
                               f"CUDA_VISIBLE_DEVICES lists GPUs")
        self.cmdargs = kokkos_device_args(self.cmdargs, ordinal)
        if self.rank == 0:
            per_host = {}
            for name in names:
                per_host[name] = per_host.get(name, 0) + 1
            self.say("GPU of each rank: its ordinal on its host (Kokkos d K): "
                     + ", ".join(f"{h} 0-{n - 1}" if n > 1 else f"{h} 0" for h, n in per_host.items()))

    def gather_hosts(self):
        """{host: ranks} over this peer's communicator on rank 0 (collective), None elsewhere."""
        names = self.comm.gather(processor_name(), root=0)
        if self.rank != 0:
            return None
        self.rank_hosts = list(names)
        hosts = {}
        for name in names:
            hosts[name] = hosts.get(name, 0) + 1
        return hosts

    def close(self, record_exit=False):
        if self.lmp is not None:
            lib = self.lmp.lib
            self.lmp.close()
            self.lmp = None
            # The executable finalizes Kokkos before MPI in main(); the library
            # leaves that to the caller. Without it a CUDA build reports an
            # unfinalized device at process exit. MPI is finalized by mpi4py.
            try:
                lib.lammps_kokkos_finalize()
            except (AttributeError, OSError):
                pass
        if record_exit and self.rank == 0 and self.checkpoint_record is not None:
            # Last stamp before MPI finalizes: LAMMPS and Kokkos are closed.
            self.checkpoint_record["t_exit"] = time.time()
            write_json_atomic(self.seg_dir / f"{self.peer}.checkpoint.json", self.checkpoint_record)
        if self.log:
            self.log.close()

    # -- LAMMPS helpers ----------------------------------------------------------

    def evaluate(self, expr):
        """Numeric value of a LAMMPS expression such as 1000, ${n} or $(2*v_n)."""
        self.lmp.command(f"variable __drv_eval equal {expr}")
        return self.lmp.extract_variable("__drv_eval")

    def expand_string(self, text):
        """Text with ${...} substituted by LAMMPS."""
        if "$" not in text:
            return text
        self.lmp.command(f"variable __drv_str string {text}")
        return self.lmp.extract_variable("__drv_str")

    def current_step(self):
        return int(self.lmp.get_thermo("step"))

    def resolve_inputs(self, line):
        """Rewrite input-file tokens of file-reading commands to absolute paths.

        Needed when the driver runs in a per-segment working directory while
        the user's script refers to data or potential files next to itself.
        Only commands that read files are touched, so an output file that
        happens to exist next to the script is never redirected there.
        """
        if self.script_dir == pathlib.Path(os.getcwd()).resolve():
            return line
        toks = tokenize(line)
        word = toks[0][0] if toks else ""
        reads = word in FILE_READERS or (word == "variable" and len(toks) > 2 and toks[2][0] in VARIABLE_FILE_STYLES)
        if not reads:
            return line
        changed = False
        out = []
        for text, quoted in toks:
            cand = self.script_dir / text
            if (not quoted and "/" not in text[:1] and cand.is_file()
                    and not pathlib.Path(text).is_file()):
                text = str(cand)
                changed = True
            out.append(shlex.quote(text) if quoted or " " in text else text)
        if changed:
            new = " ".join(out)
            self.say(f"resolved input file path: {new}")
            return new
        return line

    # -- coupling fix ----------------------------------------------------------

    def augment_coupling_fix(self, line):
        toks = [t for t, _ in tokenize(line)]
        if len(toks) <= FIX_ARG_EVERY:
            raise ValueError(f"coupling fix has too few arguments: {line}")
        self.fix_id = toks[1]
        self.every = int(round(self.evaluate(toks[FIX_ARG_EVERY])))
        # A new fix (also one replacing a fix of the same ID) starts with no stop
        # request, so a stop still wanted is handed to it again.
        self.stop_handed = 0
        self.stop_kept_logged = None
        extra = (f" monitor {self.seg_dir / (self.peer + '_monitor.jsonl')} window {self.window_cycles}"
                 f" manifest {self.seg_dir / (self.peer + '.manifest.json')}")
        if self.replaying and self.checkpoint:
            extra += f" resume {int(self.checkpoint['cycle'])}"
        self.say(f"coupling fix {self.fix_id}: every={self.every}; appended:{extra}")
        return line + extra

    def coupling_fix_removed(self):
        """After `unfix` of the coupling fix: later runs are uncoupled and nothing is handed to it.

        Its manifest stays on disk as the last coupled position (the status
        keeps reporting that cycle), but it no longer describes a fix: a
        coupling fix defined later counts from the checkpoint or the timestep
        until it has written its own.
        """
        self.say(f"coupling fix {self.fix_id} removed; later runs are chunked as uncoupled")
        self.fix_id = None
        self.every = None
        self.stop_handed = 0
        self.stop_kept_logged = None
        self.manifest_stale = True

    @staticmethod
    def read_json(path):
        """A JSON file's content, or None when it is absent, vanishes while read or is not JSON.

        The manager removes control.json while a segment runs (a dropped
        boundary), so a file seen a moment ago may be gone when it is opened.
        """
        try:
            return json.loads(pathlib.Path(path).read_text())
        except (OSError, ValueError):     # ValueError covers JSONDecodeError and UnicodeDecodeError
            return None

    def read_manifest(self):
        return self.read_json(self.seg_dir / f"{self.peer}.manifest.json")

    def read_control(self):
        return self.read_json(self.control_path)

    def on_rank0(self, produce):
        """produce() evaluated on rank 0 and broadcast; collective.

        An exception on rank 0 is broadcast too and raised on every rank, so
        all ranks leave together instead of rank 0 alone while the others
        wait in the broadcast.
        """
        payload = error = None
        if self.rank == 0:
            try:
                payload = ("ok", produce())
            except Exception as exc:   # noqa: BLE001 - re-raised below on every rank
                error = exc
                payload = ("error", f"{type(exc).__name__}: {exc}")
        kind, value = self.comm.bcast(payload, root=0)
        if kind == "error":
            if error is not None:
                raise error
            raise RuntimeError(f"rank 0 of peer {self.peer} failed: {value}")
        return value

    def write_status(self, **fields):
        rec = dict(peer=self.peer, segment=self.args.segment, timestep=self.current_step(),
                   wall=time.time(), every=self.every, run_total_steps=self.run_total,
                   run_done_steps=self.run_done, **fields)
        rec.setdefault("stop", self.stop)
        rec.update(phases=dict(self.phases), hosts=self.hosts, host_balance=self.host_balance)
        rec.update(self.geometry(), ghost_cutoff=self.ghost_cutoff,
                   processors_pinned=self.processors_pinned, processors_notice=self.processors_notice)
        write_json_atomic(self.seg_dir / f"{self.peer}.status.json", rec)

    def geometry(self):
        """Box, dimension and processor grid LAMMPS holds now, for the manager's candidate counts.

        Plain reads of global pointers (lammps_extract_global and
        lammps_extract_setting), safe on rank 0 alone; lammps_extract_box would
        also run Domain::init. `procgrid` is None for a tiled layout and
        `tilt` (xy, xz, yz) appears for a triclinic box only.
        """
        lmp = self.lmp
        try:
            box = dict(lo=lmp.extract_global("boxlo"), hi=lmp.extract_global("boxhi"),
                       periodic=[bool(p) for p in lmp.extract_global("periodicity")])
            if lmp.extract_global("triclinic"):
                box["tilt"] = [lmp.extract_global(k) for k in ("xy", "xz", "yz")]
            return dict(box=box, dimension=lmp.extract_setting("dimension"),
                        procgrid=lmp.extract_global("procgrid"))
        except (AttributeError, TypeError, ValueError):
            return dict(box=None, dimension=self.dimension, procgrid=None)

    def read_ghost_cutoff(self):
        """The communication cutoff LAMMPS uses for ghost atoms (collective; the value on rank 0).

        The library interface has no accessor for it; `info communication`
        prints Comm::get_comm_cutoff(), the larger of the neighbor cutoff
        (largest pair cutoff plus skin) and a `comm_modify cutoff`, which
        CommBrick::setup takes as the ghost shell. Neighbor::init sets the
        first, so the value is valid only after a run's setup. Info writes the
        file on rank 0 only and returns at once on the others.
        """
        path = self.seg_dir / f"{self.peer}.comm_info.txt"
        self.lmp.command(f"info communication out overwrite {shlex.quote(str(path))}")
        if self.rank != 0:
            return None
        try:
            text = path.read_text()
            path.unlink()
        except OSError:
            return None
        return parse_comm_cutoff(text)

    # -- run handling ----------------------------------------------------------

    def run_steps(self, total, opts):
        """Execute `run total` in window-sized chunks, honoring a pending stop request."""
        if total <= 0:
            if total < 0:
                raise ValueError(f"negative run length {total}")
            self.lmp.command("run 0" + self.run_suffix(opts, first=True, last=True))
            return
        done = 0
        first = True
        self.run_total, self.run_done = total, 0
        while done < total:
            remaining = total - done
            chunk = remaining
            if self.every:
                # The control file is read here as well as after each chunk: a
                # resumed segment's first live chunk has no chunk before it, and a
                # scheduled stop written before launch may fall inside that chunk.
                manifest, self.stop_at = self.on_rank0(
                    lambda: (self.read_manifest(), control_stop(self.read_control())))
                if self.manifest_stale:
                    manifest = None      # written by a coupling fix since removed (unfix)
                cycle_now = self.cycle_before_chunk(manifest)
                chunk = min(chunk, self.window_cycles * self.every)
                target = self.hand_stop(self.stop_at, cycle_now, agreed_stop(manifest))
                if target is not None:
                    chunk = min(chunk, (target - cycle_now) * self.every)
            elif self.args.uncoupled_chunk > 0:
                chunk = min(chunk, self.args.uncoupled_chunk)
            last = done + chunk >= total
            setup, self.setup_next = self.setup_next, False
            self.lmp.command(f"run {chunk}" + self.run_suffix(opts, first=first, last=last, setup=setup))
            if self.fix_id:
                self.manifest_stale = False   # the coupling fix rewrote it at the end of the chunk
            if first:
                # after this run's setup; a later run may change the pair style or comm_modify
                cutoff = self.read_ghost_cutoff()
                self.ghost_cutoff = cutoff if cutoff is not None else self.ghost_cutoff
                if self.ghost_cutoff is None and self.rank == 0 and not self.cutoff_missing_logged:
                    self.cutoff_missing_logged = True
                    self.say("no communication cutoff in the output of 'info communication'; the status "
                             "carries no ghost_cutoff, so the manager cannot rank grid candidates")
            done += chunk
            first = False
            self.steps_total += chunk
            self.sim_total += chunk
            self.run_done = done
            self.live_chunks += 1
            self.after_chunk()
            if self.stopped:
                return
            if self.live_chunks == 1 and done < total:
                self.balance_hosts(opts)

    def cycle_before_chunk(self, manifest):
        """The coupling cycle LAMMPS is at before a chunk.

        The segment's manifest when the fix has written one (it does so after
        each run). Before that, a resumed segment counts from its checkpoint,
        whose cycle the fix's `resume` check pins to this timestep; a first
        segment falls back to timestep / every, which holds for a zero shared
        time offset.
        """
        if manifest:
            return manifest["cycle"]
        if self.checkpoint:
            steps = self.current_step() - int(self.checkpoint["timestep"])
            return int(self.checkpoint["cycle"]) + steps // self.every
        return self.current_step() // self.every

    @staticmethod
    def run_suffix(opts, first, last, setup=False):
        """The chunk's run keywords: the run's own start/stop, pre for its first chunk (or `pre yes`
        where setup is needed, after balance_hosts), post for its last; `pre no` and `post no` between."""
        parts = []
        if opts["start"] is not None:
            parts.append(f"start {opts['start']}")
        if opts["stop"] is not None:
            parts.append(f"stop {opts['stop']}")
        pre = opts["pre"] if first else ("yes" if setup else "no")
        post = opts["post"] if last else "no"
        if pre is not None and (not first or pre != "yes"):
            parts.append(f"pre {pre}")
        if post is not None and (not last or post != "yes"):
            parts.append(f"post {post}")
        return (" " + " ".join(parts)) if parts else ""

    def hand_stop(self, requested, cycle, agreed):
        """Give the coupling fix the stop it asks the other peer for during the next chunk.

        Collective: every rank issues the same `fix_modify` from broadcast
        values. Returns the cycle the chunk must end at, or None. A stop both
        fixes agreed on and still ahead is kept whatever the control file
        says now, because the other peer stops there too; otherwise a
        requested stop ahead of `cycle` is handed over, and one that is at or
        behind `cycle` (declined) or withdrawn is taken back, so the fix
        pushes 0 again.
        """
        if agreed > cycle:
            wanted = agreed
            if requested != agreed and self.stop_kept_logged != requested:
                self.stop_kept_logged = requested
                asked = f"a stop at {requested}" if requested is not None else "no stop"
                self.say(f"control asks for {asked}; keeping the stop at cycle {agreed} agreed with the peer")
        elif requested is not None and requested > cycle:
            wanted = requested
        else:
            wanted = 0
        if wanted != self.stop_handed:
            try:
                self.lmp.command(f"fix_modify {self.fix_id} stop {wanted}")
            except Exception as exc:   # noqa: BLE001 - LAMMPS raises a plain Exception
                if "Could not find fix_modify ID" in str(exc):
                    raise RuntimeError(f"coupling fix {self.fix_id} no longer exists in LAMMPS; cannot hand "
                                       f"it the stop at cycle {wanted} ({exc})") from exc
                raise RuntimeError(f"coupling fix {self.fix_id} refused 'fix_modify {self.fix_id} stop "
                                   f"{wanted}' ({exc}); this LAMMPS build predates the collective stop, "
                                   f"rebuild it with the mscouple fix sources") from exc
            if wanted:
                self.say(f"stop at cycle {wanted} requested from the peer at cycle {cycle}")
            else:
                self.say(f"stop request at cycle {self.stop_handed} withdrawn at cycle {cycle}")
            self.stop_handed = wanted
        return wanted or None

    def after_chunk(self):
        """Rank 0 reads manifest and control; the decision is broadcast to all ranks.

        The peer stops iff its coupling fix reports a stop agreed with the
        other peer at this cycle (manifest `stop_agreed`); the other fix
        judged the same pair of requests at the same exchange, so the other
        peer stops at the same cycle. A requested stop reached without
        agreement is reported "declined" and the run goes on.
        """
        chunk_end = time.time()

        def decide():
            manifest = self.read_manifest()
            if manifest is None and self.fix_id:
                raise RuntimeError(f"coupling fix {self.fix_id} wrote no manifest after a run chunk; "
                                   f"expected {self.seg_dir / (self.peer + '.manifest.json')}")
            cycle = manifest["cycle"] if manifest else None
            # The fix is created anew in every segment, so its exchange count
            # is this segment's; the first chunk that exchanged ends the launch.
            if (self.phases["t_first_exchange"] is None and self.fix_id and manifest
                    and (manifest.get("exchanges") or 0) >= 1):
                self.phases["t_first_exchange"] = chunk_end
            stop_at = control_stop(self.read_control())
            # after an unfix the manifest is the removed fix's: nothing can be agreed any more
            agreed = agreed_stop(manifest) if self.fix_id else 0
            stop = stop_block(stop_at, cycle, agreed)
            self.write_status(cycle=cycle, stop_at_cycle=stop_at, stop=stop)
            return dict(cycle=cycle, stop_at=stop_at, agreed=agreed, stop=stop)
        decision = self.on_rank0(decide)
        self.stop_at, cycle, agreed = decision["stop_at"], decision["cycle"], decision["agreed"]
        self.note_stop(decision["stop"])
        if agreed and cycle is not None and cycle >= agreed:
            if cycle > agreed:
                raise RuntimeError(f"ran past the stop at cycle {agreed} agreed with the peer: at {cycle}")
            self.checkpoint_and_stop(cycle, chunk_end)

    def note_stop(self, stop):
        """Keep the status record of the stop and log when it becomes agreed or declined."""
        key = (stop["state"], stop["requested"])
        if stop["state"] in ("agreed", "declined") and self.stop_logged != key:
            self.stop_logged = key
            if stop["state"] == "agreed":
                self.say(f"stop at cycle {stop['requested']} agreed with the peer (at cycle {stop['cycle']})")
            else:
                self.say(f"stop at cycle {stop['requested']} was not agreed with the peer in time; "
                         f"running on at cycle {stop['cycle']}")
        self.stop = stop

    def checkpoint_and_stop(self, cycle, stop_reached=None):
        stop_reached = time.time() if stop_reached is None else stop_reached
        restart = self.seg_dir / f"{self.peer}.restart"
        self.lmp.command(f"write_restart {restart}")
        restart_written = time.time()
        if self.rank == 0:
            manifest = self.read_manifest() or {}
            rec = dict(peer=self.peer, restart=str(restart), timestep=self.current_step(),
                       steps_total=self.steps_total, cycle=int(cycle), segment=self.args.segment,
                       script=str(self.script), manifest=manifest,
                       t_stop_reached=stop_reached, t_restart_written=restart_written)
            self.checkpoint_record = rec
            write_json_atomic(self.seg_dir / f"{self.peer}.checkpoint.json", rec)
            self.write_status(cycle=cycle, stop_at_cycle=self.stop_at, checkpoint=str(restart))
        self.say(f"stopped at cycle {cycle}, timestep {self.current_step()}; restart {restart}")
        self.stopped = True

    # -- dispatch ----------------------------------------------------------------

    def dispatch(self, line):
        """Issue one logical command, applying chunking and the replay rule."""
        word = command_word(line)
        if not word:
            return
        if word in UNSUPPORTED:
            raise ValueError(f"'{word}' is not supported under the driver: {line}")
        if word == "include":
            path = self.expand_string(tokenize(line)[1][0])
            if not pathlib.Path(path).is_file() and (self.script_dir / path).is_file():
                path = str(self.script_dir / path)
            self.say(f"include {path}")
            for sub in logical_lines(path):
                self.dispatch(sub)
                if self.stopped:
                    return
            return
        if word == "if":
            self.dispatch_if(line)
            return
        if word == "run":
            self.dispatch_run(line)
            return
        if word == "fix" and len(tokenize(line)) > 3 and tokenize(line)[3][0] == COUPLING_STYLE:
            if self.replaying and not self.restored:
                raise ValueError("the coupling fix appears before the system is created; cannot resume")
            self.lmp.command(self.augment_coupling_fix(line))
            return
        if word == "unfix" and self.fix_id and len(tokenize(line)) > 1 \
                and self.expand_string(tokenize(line)[1][0]) == self.fix_id:
            self.lmp.command(line)
            self.coupling_fix_removed()
            return
        if word == "dimension":
            self.dimension = self.read_dimension(line)
        if word in ("balance", "comm_style") or (word == "fix" and len(tokenize(line)) > 3
                                                  and tokenize(line)[3][0] == "balance"):
            self.own_decomposition = True   # the script manages its decomposition (balance_ranks)
        if word == "processors" and not self.created:
            # issued once the dimension is known, right before the box exists
            self.pending_processors.append(line)
            return
        if word in SYSTEM_CREATORS and not self.created:
            self.created = True
            for pending in self.pending_processors:
                self.lmp.command(self.fitted_processors(pending))
            self.pending_processors = []
        if self.replaying:
            if not self.restored:
                if word in BOX_DEFINING:
                    return
                if word in SYSTEM_CREATORS:
                    restart = self.checkpoint["restart"]
                    self.say(f"replay: '{word}' replaced by read_restart {restart}")
                    self.lmp.command(f"read_restart {restart}")
                    self.restored = True
                    actual = self.current_step()
                    if actual != int(self.checkpoint["timestep"]):
                        raise RuntimeError(f"restart at timestep {actual}, checkpoint says {self.checkpoint['timestep']}")
                    return
            if word in STATE_CREATING:
                if word == "velocity" or word == "set" or self.restored:
                    self.say(f"replay: skipped '{line[:60]}'")
                    return
            if word == "group" and self.restored:
                toks = [x for x, _ in tokenize(line)]
                if len(toks) < 3 or toks[2] not in GROUP_KEEP:
                    self.say(f"replay: skipped static group '{line[:60]}'")
                    return
            if word in REPLAY_COMPLETED:
                self.say(f"replay: skipped completed '{line[:60]}'")
                return
            if word == "reset_timestep":
                self.sim_step = int(self.evaluate(tokenize(line)[1][0]))
                self.say(f"replay: skipped reset_timestep; script timestep counter now {self.sim_step}")
                return
        self.lmp.command(self.resolve_inputs(line))

    def read_dimension(self, line):
        """The value of a `dimension` command (3 if the driver cannot read it; LAMMPS judges)."""
        toks = tokenize(line)
        try:
            return int(self.expand_string(toks[1][0]))
        except (IndexError, TypeError, ValueError):
            return 3

    def custom_grid_file(self, line, values):
        """The command with a relative `grid custom FILE` found only next to the script made absolute.

        LAMMPS opens the file relative to the working directory, which is the
        segment directory under the manager. Only this input file is
        resolved; the `file` keyword names an output.
        """
        words = [t for t, _ in tokenize(line)]
        for k in range(4, len(words) - 2):
            if words[k] == "grid" and words[k + 1] == "custom":
                name = values.get(words[k + 2], words[k + 2])
                cand = self.script_dir / name
                if not pathlib.Path(name).is_absolute() and not pathlib.Path(name).is_file() and cand.is_file():
                    toks = tokenize(line)
                    toks[k + 2] = (str(cand), True)
                    return " ".join(shlex.quote(t) if q else t for t, q in toks)
        return line

    def fitted_processors(self, line):
        """The script's processors command for this launch's rank count (fit_processors).

        Variables are expanded by LAMMPS on every rank; the fit needs the host
        map and file reads, done on rank 0, and its result is broadcast so all
        ranks issue the same command. The written pins (the last command's,
        since each processors command resets them in LAMMPS) and any change
        go into the status for the manager.
        """
        nprocs = self.comm.Get_size()
        values = {text: self.expand_string(text) for text, _ in tokenize(line) if "$" in text}

        def fit():
            written = self.custom_grid_file(line, values)
            expand = lambda text: values.get(text, text)   # noqa: E731
            fitted, notes = fit_processors(written, nprocs, expand, self.dimension, self.hosts)
            if written != line:
                notes.insert(0, "custom grid file resolved next to the script")
            return fitted, notes, pinned_factors(written, expand)
        fitted, notes, self.processors_pinned = self.on_rank0(fit)
        if fitted != line:
            notice = f"issued '{fitted}' for {nprocs} ranks in place of '{line}' ({'; '.join(notes)})"
            earlier = [self.processors_notice] if self.processors_notice else []
            self.processors_notice = " | ".join(earlier + [notice])
            self.say(notice)
        else:
            self.say(f"issued '{line}' for {nprocs} ranks")
        return fitted

    def dispatch_if(self, line):
        branches = parse_if(line)
        self.lmp.command("variable __drv_branch equal 0")
        probe = []
        for k, (cond, _) in enumerate(branches, start=1):
            marker = f'"variable __drv_branch equal {k}"'
            if cond is None:
                probe.append(f"else {marker}")
            elif k == 1:
                probe.append(f'if "{cond}" then {marker}')
            else:
                probe.append(f'elif "{cond}" {marker}')
        self.lmp.command(" ".join(probe))
        chosen = int(round(self.lmp.extract_variable("__drv_branch")))
        if chosen == 0:
            return
        for cmd in branches[chosen - 1][1]:
            self.dispatch(cmd)
            if self.stopped:
                return

    def dispatch_run(self, line):
        expr, opts = parse_run(line)
        n = int(round(self.evaluate(expr)))
        if self.replaying and not self.restored:
            raise ValueError("run before the system is created; cannot resume")
        if opts["upto"]:
            base = self.sim_step if self.replaying else self.current_step()
            n = max(0, n - base)
        if self.replaying:
            # Position in the script is measured in steps executed, which is
            # unaffected by reset_timestep between runs.
            begin, end = self.sim_total, self.sim_total + n
            if end <= self.steps_total:
                self.sim_total = end
                self.sim_step += n
                self.say(f"replay: skipped completed run of {n} steps ({begin}->{end} of {self.steps_total})")
                return
            if begin < self.steps_total:
                n = end - self.steps_total
                self.say(f"replay: resuming inside a run; {n} of its steps remain")
            self.sim_total = self.steps_total
            self.replaying = False   # live from here on
            if self.current_step() != int(self.checkpoint["timestep"]):
                raise RuntimeError(f"replay misaligned: LAMMPS at {self.current_step()}, "
                                   f"checkpoint at {self.checkpoint['timestep']}")
        if n > 0:
            self.balance_ranks(opts)
        if self.phases["t_replay_done"] is None:
            # the first run this process executes: setup and replay are over
            self.phases["t_replay_done"] = time.time()
        self.run_steps(n, opts)
        self.sim_step = self.current_step()

    def balance_ranks(self, opts):
        """Even out the ranks' pair work once per launch, before its first run.

        LAMMPS cuts the box into equal volumes, and with `newton on` (its
        default) a pair across a cut is computed by one of its two ranks
        only: the stencil keeps the neighbors above, so where the grid splits
        a non-periodic dimension into two layers, the lower layer computes
        every pair across the cut and the upper none. In E3's job 19048966
        (example_couette, 286 md ranks as 13 x 11 x 2, the cut at mid z)
        the ranks held 178 atoms each on average with one spread, but their
        neighbor pairs fell into two groups, about 70,000 and 53,000 per rank
        (end of run, md.log). Every step waits for the slowest rank, so the
        step ran at the heavier layer's pace: the Pair time's maximum over
        ranks was 1.31 times its mean, 1.08 at 62 ranks (31 x 2 x 1, no z
        cut). `balance ... shift ... weight neigh` weights every atom by its
        rank's neighbor pairs per atom and moves the cuts until each slab of
        ranks holds the same weight. It changes which rank owns an atom, not
        the physics. The lists it weighs exist only after a run's setup (a
        resumed launch has none before its first run), hence the `run 0`.

        Only the dimensions balance_dims names: walls and the box's edges
        give a non-periodic dimension a load profile that lasts, while along
        a periodic one a fluid's load moves with the atoms, and cuts fitted
        to one moment fit that motion or a passing structure. In job
        19207362 the 62 ranks shifted x as well, at step 0, whose starting
        configuration was uneven along x (imbalance 1.17 in LAMMPS's log),
        and kept a neighbor pair imbalance of 1.15 to the end of the run
        against 1.06 unbalanced in job 19048966. Replayed through LAMMPS's
        neighbor rule on that example's trajectories (one frame per ps),
        shifting z alone left 190 and 286 ranks as even as shifting x, y
        and z did (about 1.12 and 1.14 instead of 1.26 and 1.28). Once per
        launch: what is left, about 3% per rank, moves with the atoms and
        changes within a few ps. In the same replay rcb fitted at launch
        did no better, and rcb repeated every ps (comm_style tiled) reached
        1.10-1.11.

        Skipped for one rank; with KOKKOS (LAMMPS skips the neighbor weight
        when the lists are on a GPU); when the script issued balance, fix
        balance or comm_style itself (shift needs the brick comm style, and
        its own choice stands); when the run says `pre no`, which would
        skip the setup the moved atoms need; and when no dimension
        qualifies, which skips the `run 0` as well.
        """
        if (self.balanced or self.own_decomposition or self.kokkos or self.comm.Get_size() < 2
                or opts.get("pre") == "no"):
            return
        self.balanced = True
        dims = self.balance_dims()
        if not dims:
            return
        self.lmp.command("run 0 post no")
        self.lmp.command(f"balance 1.0 shift {dims} 20 1.0 weight neigh 1.0")
        self.say(f"balanced the {self.comm.Get_size()} ranks' neighbor pairs before the run "
                 f"(balance shift {dims}, weight neigh; LAMMPS logs the imbalance factor before and after)")

    def balance_dims(self):
        """The dimensions balance_ranks shifts, as in "z": those the processor grid splits and
        the box does not wrap. "" when there are none, or when the grid or the box cannot
        be read (geometry); the same on every rank, since all read the same global state."""
        geo = self.geometry()
        grid, box = geo["procgrid"], geo["box"]
        if not grid or not box:
            return ""
        return "".join(axis for d, axis in enumerate("xyz"[:geo["dimension"]])
                       if grid[d] > 1 and not box["periodic"][d])

    def balance_hosts(self, opts):
        """After the first chunk of a launch over several hosts, give faster hosts' ranks more atoms.

        Hosts' cores differ in speed. In E3's jobs the GPU node's ranks took
        24.4-24.9 us of Pair time per exchange per atom against 20.0-24.1 on
        the satellites (EPYC 9654: 22.4), and every step waits for the
        slowest rank: at 190 ranks (job 19207362) the GPU node's ranks
        reached 7.39 ms of Pair per exchange, the satellite's 6.95. The
        first window measures every host's Pair time per atom (fix mui's
        solver_by_host), and host_speed_cuts turns it into cuts along the
        periodic dimension that separates the hosts, each slab's width in
        inverse proportion to its slowest host's cost. `balance 1.0 x ...`
        sets those cuts alone (the z cut balance_ranks set stays), and the
        next chunk runs with a setup, which rebuilds the neighbor lists of the
        moved atoms. The controller drops a launch's first window as the
        post-restart transient, so its regime holds only windows with the new
        cuts; the manager reads the outcome from the status (host_balance)
        to price replacing a slow host by its lost speed (slow_cores).

        Once per launch, after its first chunk, when the run goes on past it.
        Skipped as balance_ranks is (one rank, KOKKOS, the script's own
        decomposition, `pre no`), without the coupling fix's window record,
        and when host_speed_cuts finds nothing to gain. Collective.
        """
        if self.host_balance is not None:
            return
        reason = None
        if self.kokkos or self.comm.Get_size() < 2 or self.own_decomposition or opts.get("pre") == "no":
            reason = "not balanced in this launch (one rank, KOKKOS, the script's own decomposition or pre no)"
        elif not (self.fix_id and self.every):
            reason = "no coupling fix, so no window record"
        elif self.on_rank0(lambda: len(self.hosts or {})) < 2:
            reason = "one host"
        if reason:
            self.host_balance = dict(applied=False, reason=reason)
            return
        try:
            mine = (list(self.lmp.extract_global("sublo")), int(self.lmp.extract_global("nlocal")))
        except (AttributeError, TypeError, ValueError):
            mine = None          # every rank still joins the gather; rank 0 then declines
        ranks = self.comm.gather(mine, root=0)

        def decide():
            geo = self.geometry()
            by_host = self.first_window_hosts()
            if by_host is None or not geo["box"] or not geo["procgrid"] or any(r is None for r in ranks):
                return dict(applied=False, reason="no first window record, box, processor grid or "
                                                  "sub-domain"), None
            out = host_speed_cuts(self.rank_hosts, [lo for lo, _ in ranks], [n for _, n in ranks],
                                  geo["box"]["lo"], geo["box"]["hi"], geo["procgrid"],
                                  geo["box"]["periodic"], by_host)
            if "axis" not in out:
                return dict(applied=False, **out), None
            command = f"balance 1.0 {out['axis']} " + " ".join(f"{f:.8f}" for f in out["fractions"])
            return dict(applied=True, **out), command
        outcome, command = self.on_rank0(decide)
        self.host_balance = outcome
        if command:
            self.lmp.command(command)
            self.setup_next = True
            self.say(f"balanced the hosts' speeds along {outcome['axis']} after the first window: Pair "
                     f"per exchange per atom (us) {outcome['costs']}; the slowest ranks' pair time "
                     f"predicted {1.0 - 1.0 / outcome['gain']:.1%} shorter")
        else:
            self.say(f"hosts not balanced: {outcome['reason']}")

    def first_window_hosts(self):
        """solver_by_host of this launch's first monitor window (fix mui), None if it is not the latest.

        Rank 0, right after the first chunk, whose end the fix's first window
        shares (the chunk is one window long): the last line of the monitor
        file must be window 0 and end at the manifest's cycle.
        """
        try:
            lines = (self.seg_dir / f"{self.peer}_monitor.jsonl").read_text().splitlines()
            rec = json.loads(lines[-1]) if lines else {}
        except (OSError, ValueError):
            return None
        manifest = self.read_manifest() or {}
        if rec.get("window") != 0 or rec.get("cycle_end") != manifest.get("cycle"):
            return None
        hosts = rec.get("solver_by_host")
        return hosts if isinstance(hosts, dict) and hosts else None

    # -- main --------------------------------------------------------------------

    def execute(self):
        for line in logical_lines(self.script):
            self.dispatch(line)
            if self.stopped:
                break
        if not self.stopped and self.rank == 0:
            self.write_status(cycle=(self.read_manifest() or {}).get("cycle"), finished=True)
        self.say("script finished" if not self.stopped else "exited at checkpoint")


def import_lammps():
    """Import the `lammps` module (phase t_imports); its shared library loads with the instance."""
    import lammps.core  # noqa: F401


def open_lammps(lib, cmdargs, comm):
    """LAMMPS instance from the `lammps` Python module.

    `lib` is '' for the module's own liblammps.so, a suffix such as 'kk' for
    liblammps_kk.so next to the module, or a path to a shared library, which
    is how the launcher selects the build that belongs to the executable the
    user named. The module has no path argument, so its CDLL lookup of the
    library file is redirected to that path while the instance opens.
    """
    import lammps.core as core
    if not lib or "/" not in lib:
        return core.lammps(name=lib, cmdargs=cmdargs, comm=comm)
    path = str(pathlib.Path(lib).resolve())
    original = core.CDLL

    def cdll(name, *args, **kwargs):
        if pathlib.Path(str(name)).name.startswith("liblammps"):
            name = path
        return original(name, *args, **kwargs)

    core.CDLL = cdll
    try:
        return core.lammps(cmdargs=cmdargs, comm=comm)
    finally:
        core.CDLL = original


def split_by_app(color=None):
    """This peer's communicator: the world split by MPI_APPNUM, or by `color` (mpmd_argv's row)."""
    from mpi4py import MPI
    world = MPI.COMM_WORLD
    if color is None:
        color = world.Get_attr(MPI.APPNUM)
    if color is None:
        color = 0
    return world.Split(color, world.Get_rank())


def mpmd_argv(path):
    """(driver arguments, peer index) of this rank in a launch of both peers as one app context.

    The manager launches GPU-node growth over several nodes as one app
    context (Open MPI 5's --map-by seq aborts an MPMD launch): `path` is a
    JSON list of {peer, ranks, argv}, one row per peer in world-rank order.
    This rank takes the row its world rank falls in; the row's index splits
    the world in place of MPI_APPNUM (split_by_app).
    """
    from mpi4py import MPI
    world = MPI.COMM_WORLD
    with open(path) as f:
        table = json.load(f)
    total = sum(int(row["ranks"]) for row in table)
    if total != world.Get_size():
        raise SystemExit(f"{path}: {total} ranks in the table, {world.Get_size()} launched")
    rank, start = world.Get_rank(), 0
    for index, row in enumerate(table):
        start += int(row["ranks"])
        if rank < start:
            return list(row["argv"]), index
    raise SystemExit(f"{path}: no row for rank {rank}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    color = None
    if argv[:1] == ["--mpmd"] and len(argv) == 2:
        argv, color = mpmd_argv(argv[1])     # both peers as one app context (manager.command)
    if "--" not in argv:
        raise SystemExit("usage: driver.py [driver options] -- <LAMMPS options> -in SCRIPT")
    split = argv.index("--")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--peer", required=True, help="peer name used for file names (e.g. md, dpd)")
    parser.add_argument("--run-dir", required=True, help="directory for telemetry, manifests, restarts")
    parser.add_argument("--segment", type=int, help="segment index; files go to run-dir/segNN")
    parser.add_argument("--lib", default="", help="LAMMPS shared library: '', a suffix such as 'kk', or a path")
    parser.add_argument("--window", type=int, default=20, help="coupling cycles per telemetry window and run chunk")
    parser.add_argument("--uncoupled-chunk", type=int, default=0,
                        help="steps per chunk before the coupling fix exists (0 = whole run)")
    parser.add_argument("--control", help="control file to poll (default run-dir/control.json)")
    parser.add_argument("--resume", help="checkpoint JSON written by a previous segment of this peer")
    parser.add_argument("--workdir", help="change to this directory before starting LAMMPS")
    parser.add_argument("--device-per-host", action="store_true",
                        help="Kokkos: each rank takes the GPU of its ordinal among this peer's ranks on its "
                             "host (GPU-node growth)")
    args = parser.parse_args(argv[:split])
    comm = split_by_app(color)
    driver = Driver(args, argv[split + 1:], comm)
    code = 0
    try:
        driver.open()
        driver.execute()
    except Exception as exc:   # noqa: BLE001 - report and fail the whole job
        driver.say(f"ERROR: {exc}")
        code = 1
    finally:
        driver.close(record_exit=not code)
    if code:
        comm.Abort(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
