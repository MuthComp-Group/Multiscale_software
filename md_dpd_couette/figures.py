#!/usr/bin/env python3
"""SVG figures for the reallocation results (REALLOCATION.md).

Reads the retained run directories under results/ and writes self-contained
SVG files to results/figures/. Standard library only; every number comes from
the monitor windows, segment and transition records, manifests, recorded
acceptance reports, probe summaries and raw fix ave/chunk blocks as written:
no smoothing, fits or extra temporal averaging. A figure whose runs are
missing is skipped with a printed note, and a stale copy of it is removed so
the results page never shows an image of data that is gone. Skipped figures
leave the exit status 0 so report_page.py still rebuilds the page; a figure
that fails on a record prints its traceback, the others are still written,
and the exit status is 1.

    testbed_scaling.svg      fixed-rank probes on the desktop (autotune.py)
    loop_convergence.svg     automatic product-path runs: cycle time and active service per window
    transitions.svg          product-path relaunches: phases of each transition
    relaunch_profiles.svg    raw velocity blocks of continuous, relaunched and perturbed runs
    acceptance_recorded.svg  acceptance statistics as recorded in each run's acceptance.json

    python figures.py            # writes results/figures/*.svg
"""

import json
import math
import pathlib
import re
import statistics
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import acceptance  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
RESULTS = HERE / "results"
OUT = RESULTS / "figures"

# Reference palette (light mode) from the data-viz method; roles, not decoration.
# Slots 1-4 pass the adjacent-pair checks in this order (validated light and
# dark); slots 3-4 sit below 3:1 on the light surface, so every figure that
# uses them has a table view on the results page.
SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]   # blue, orange, aqua, yellow: slots 1-4
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"
# Every colored element also carries a role class (c-<role>), so a page that
# inlines the SVG can restyle it for a dark theme through CSS variables while
# the standalone file keeps the light hex values.
ROLE = {SURFACE: "surface", INK: "ink", INK2: "ink2", MUTED: "muted", GRID: "grid", AXIS: "axis",
        SERIES[0]: "s1", SERIES[1]: "s2", SERIES[2]: "s3", SERIES[3]: "s4"}


def cls(color):
    return f' class="c-{ROLE.get(color, "x")}"'


# ----------------------------------------------------------------------------- data

def read_jsonl(path):
    rows = []
    path = pathlib.Path(path)
    if not path.exists():
        return rows
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue   # a line cut short by a run that is still writing
    return rows


def read_json(path):
    path = pathlib.Path(path)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}


def steady(rows):
    """Windows after the first (post-launch transient)."""
    return rows[1:] if len(rows) > 1 else rows


KEY_VALUE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def run_config(run_dir):
    """The launcher's key=value lines of run-config.txt; prose lines (the manager
    runs describe themselves in prose) are ignored."""
    cfg = {}
    path = pathlib.Path(run_dir) / "run-config.txt"
    if path.exists():
        for line in path.read_text().splitlines():
            if KEY_VALUE.match(line):
                key, value = line.split("=", 1)
                cfg[key] = value.strip()
    return cfg


def segments(run_dir):
    """(segment records in index order, event records) from segments.jsonl. A later
    record for the same index (a rerun after a rejection) replaces the earlier one."""
    segs, events = {}, []
    for rec in read_jsonl(pathlib.Path(run_dir) / "segments.jsonl"):
        if "event" in rec:
            events.append(rec)
        elif "segment" in rec:
            segs[rec["segment"]] = rec
    return [segs[k] for k in sorted(segs)], events


def segment_dir(run_dir, index):
    """segNN/ of a segmented run, else the flat run directory. The recorded "dir" can
    name the scratch location a run was copied from, so it is not used."""
    seg = pathlib.Path(run_dir) / f"seg{index:02d}"
    return seg if seg.is_dir() else pathlib.Path(run_dir)


def md_ranks(rec):
    """MD rank count of a segment record: the manager writes a "ranks" map, the
    run.sh harness an "md_ranks" field."""
    ranks = rec.get("ranks")
    if isinstance(ranks, dict):
        return ranks.get("md")
    return rec.get("md_ranks")


def product_runs():
    """Run directories written by the mscouple manager (segment records carry a ranks map)."""
    if not RESULTS.is_dir():
        return []
    runs = []
    for d in sorted(p for p in RESULTS.iterdir() if p.is_dir() and p.name != "figures"):
        segs, _ = segments(d)
        if segs and isinstance(segs[0].get("ranks"), dict):
            runs.append(d)
    return runs


def harness_runs():
    """Segmented run.sh runs (more than one segment record with an md_ranks field)."""
    if not RESULTS.is_dir():
        return []
    runs = []
    for d in sorted(p for p in RESULTS.iterdir() if p.is_dir() and p.name != "figures"):
        segs, _ = segments(d)
        if len(segs) > 1 and "md_ranks" in segs[0]:
            runs.append(d)
    return runs


def decisions(run_dir):
    return read_jsonl(pathlib.Path(run_dir) / "decisions.jsonl")


def is_proposal(rec):
    """Whether one decision record proposed a different rank count. A record is the
    controller's proposal, not an applied change: the manager can decline to act on it
    (too few cycles left, no slots granted, no fresh stop cycle) and consult again.
    Records from the in-process controller carry an "action"; older ones only the
    current count and the choice."""
    action = rec.get("action")
    if action is not None:
        return action in ("grow", "release", "revert")
    current = rec.get("current_ranks", rec.get("current"))
    choice = rec.get("choice")
    return current is not None and choice is not None and choice != current


SEG_NAME = re.compile(r"seg(\d+)$")


def record_segment(rec):
    """Index of the segment a decision record was written in: the in-process controller
    records it, older records give the next index or the segment directory."""
    if isinstance(rec.get("segment"), int):
        return rec["segment"]
    if isinstance(rec.get("next_index"), int):
        return rec["next_index"] - 1
    found = SEG_NAME.search(str(rec.get("segment_dir", "")).rstrip("/"))
    return int(found.group(1)) if found else None


def applied_changes(segs):
    """Rank changes the run actually made: consecutive segment records whose MD rank
    counts differ (a partial grant counts, a declined proposal does not)."""
    seq = [md_ranks(r) for r in segs]
    return sum(1 for a, b in zip(seq, seq[1:]) if a is not None and b is not None and a != b)


def loop_summary(run_dir):
    """What one manager run's records say about its loop, all counted from the files:
    MD rank sequence and applied changes (segments.jsonl), controller consults split at
    the null relaunch and the proposals among them (decisions.jsonl), and which decision
    rule wrote them. Records with an "action" key come from the Gate B in-process
    controller; a run whose records carry none predates Gate B. Records the manager
    appended itself (source "manager": the start snap, the probe, a carried verification)
    are neither consults nor controller proposals; they are counted apart."""
    segs, events = segments(run_dir)
    every = decisions(run_dir)
    recs = [r for r in every if r.get("source") != "manager"]
    manager_moves = [r for r in every if r.get("source") == "manager"]
    nulls = [ev for ev in events if ev.get("event") == "null_relaunch" and isinstance(ev.get("segment"), int)]
    null_segment = min((ev["segment"] for ev in nulls), default=None)
    null_seg_rec = next((r for r in segs if r.get("null_relaunch")), None)
    if null_segment is None:
        after = recs
    else:
        after = [r for r in recs if record_segment(r) is None or record_segment(r) >= null_segment]
    def consults(records):
        # a hold record written at the controller's geometric rate stands for "consults"
        # consults (controller.RECORD_STATE_KEYS); every other record for one
        return sum(max(int(r.get("consults") or 1), 1) for r in records)

    return {
        "sequence": " > ".join(str(md_ranks(r)) for r in segs),
        "start": md_ranks(segs[0]) if segs else None,
        "applied": applied_changes(segs),
        "consults": consults(recs),
        "after_null": consults(after),
        "before_null": consults(recs) - consults(after),
        "proposals": sum(map(is_proposal, after)),
        "null": None if null_segment is None else all(ev.get("passed") for ev in nulls),
        "null_cycle": null_seg_rec.get("stop_at_cycle") if null_seg_rec else None,
        "gate_b": any("action" in r for r in recs),
        "min_improvement_holds": sum(1 for r in recs if "below the minimum" in str(r.get("reason", ""))),
        "last_reason": recs[-1].get("reason") if recs else None,
        "manager_moves": len(manager_moves),
        "probes": sum(1 for r in manager_moves if r.get("probe")),
    }


def loop_counts_text(s):
    """One line of loop counts for a figure heading, table cell or tile note."""
    where = ("after the null relaunch" if s["null"] is not None else "(no null relaunch recorded)")
    text = f"{s['proposals']} proposals in {s['after_null']} consults {where}"
    if s["before_null"]:
        text += f", {s['before_null']} before it"
    return text


def rule_label(s):
    return "Gate B controller" if s["gate_b"] else "Gate A rule, predates Gate B"


def manifest(directory, peer):
    return read_json(pathlib.Path(directory) / f"{peer}.manifest.json")


def windows(directory, peer):
    return read_jsonl(pathlib.Path(directory) / f"{peer}_monitor.jsonl")


def cycle_stats(directory):
    """Median and range of the coupled cycle time and per-peer barrier wait over the
    steady windows of one flat run or segment directory."""
    md = steady(windows(directory, "md"))
    dpd = steady(windows(directory, "dpd"))
    if not md or not dpd:
        return None
    cycle = [w["cycle_ms_mean"] for w in md]
    return {
        "cycle_ms": statistics.median(cycle), "cycle_min": min(cycle), "cycle_max": max(cycle),
        "md_wait_ms": statistics.median(w["barrier_ms_mean"] for w in md),
        "dpd_wait_ms": statistics.median(w["barrier_ms_mean"] for w in dpd),
        "md_active_ms": statistics.median(w["cycle_ms_mean"] - w["barrier_ms_mean"] for w in md),
        "dpd_active_ms": statistics.median(w["cycle_ms_mean"] - w["barrier_ms_mean"] for w in dpd),
        "windows": len(md),
    }


PHASES = ["stop, restart write, exit", "relaunch, interpreter and imports",
          "LAMMPS open and script replay", "run setup to the first exchange"]


def transition_phases(event):
    """Split one manager transition record into PHASES from its host stamps. The cost
    runs from the earlier peer's stop to the later peer's first exchange, less the
    first chunk's loop time; the last phase is that cost's remainder after the later
    peer finished its replay. None when a stamp is missing or the split is inconsistent."""
    cost = event.get("cost_s")
    phases = event.get("phases") or {}
    if cost is None or not phases:
        return None
    try:
        start = min(p["t_stop_reached"] for p in phases.values())
        exited = event["t_mpirun_exit"]
        imported = max(p["t_imports"] for p in phases.values())
        replayed = max(p["t_replay_done"] for p in phases.values())
    except (KeyError, TypeError, ValueError):
        return None
    parts = [exited - start, imported - exited, replayed - imported, cost - (replayed - start)]
    return parts if min(parts) >= 0 else None


def transitions():
    """[(run dir, event, ranks before, ranks after)] for every product-path transition
    that recorded a cost."""
    rows = []
    for d in product_runs():
        segs, events = segments(d)
        by_index = {rec["segment"]: rec for rec in segs}
        for ev in events:
            k = ev.get("segment")
            if ev.get("event") != "transition" or not isinstance(k, int) or ev.get("cost_s") is None:
                continue
            rows.append((d, ev, md_ranks(by_index.get(k - 1, {})), md_ranks(by_index.get(k, {}))))
    return rows


# ------------------------------------------------------------------ raw profile blocks

def shared_map(run_dir, peer):
    """(length scale, z offset, velocity scale) of a peer's local-to-shared map: from its
    manifest (the fix's own record), else the launcher's run-config, else the default."""
    run_dir = pathlib.Path(run_dir)
    for d in [run_dir] + sorted(run_dir.glob("seg[0-9][0-9]")):
        m = manifest(d, peer)
        if m.get("length_scale"):
            lscale = float(m["length_scale"])
            offset = m.get("offset") or [0.0, 0.0, 0.0]
            return lscale, float(offset[2]), lscale / float(m.get("time_scale", 1.0))
    if peer == "md":
        return 1.0, 0.0, 1.0
    cfg = run_config(run_dir)
    return float(cfg.get("dpd_length_scale", 2.0)), 0.0, float(cfg.get("velocity_scale", 1.0))


def blocks(run_dir, peer):
    """{timestep: {chunk: row}} of one peer, merged over segments as written."""
    return acceptance.collect_blocks(run_dir, peer)


def shared_profile(run_dir, peer, step):
    """(shared z, shared vx) of one raw block with the peer's unit map applied; bins
    with no samples are left out."""
    rows = blocks(run_dir, peer).get(step)
    if rows is None:
        return []
    lscale, offset, vscale = shared_map(run_dir, peer)
    return [(r[1] * lscale + offset, r[3] * vscale) for _, r in sorted(rows.items()) if r[2] > 0]


def paired_steps(run_dir):
    """Block steps written by both peers."""
    return set(blocks(run_dir, "md")) & set(blocks(run_dir, "dpd"))


def wall_speed(run_dir):
    return float(run_config(run_dir).get("wall_velocity", 1.0))


# ----------------------------------------------------------------------------- svg helpers

def esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Canvas:
    def __init__(self, width, height, title, subtitle=None):
        self.w, self.h = width, height
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">',
            f'<title>{esc(title)}</title>',
            f'<rect width="{width}" height="{height}" fill="{SURFACE}"{cls(SURFACE)}/>',
            f'<text x="24" y="30" font-family="{FONT}" font-size="16" font-weight="600" fill="{INK}"{cls(INK)}>{esc(title)}</text>',
        ]
        if subtitle:
            self.parts.append(f'<text x="24" y="50" font-family="{FONT}" font-size="12" fill="{INK2}"{cls(INK2)}>{esc(subtitle)}</text>')

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, size=11, fill=INK2, anchor="start", weight="400", tabular=False):
        style = ' font-variant-numeric="tabular-nums"' if tabular else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" '
                 f'font-weight="{weight}" fill="{fill}"{cls(fill)} text-anchor="{anchor}"{style}>{esc(s)}</text>')

    def save(self, path):
        self.add("</svg>")
        pathlib.Path(path).write_text("\n".join(self.parts) + "\n")


def nice_ticks(lo, hi, n=5):
    span = hi - lo or 1.0
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if span / step <= n:
            break
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v <= hi + 1e-9:
        ticks.append(round(v, 10))
        v += step
    return ticks


class Axes:
    """A cartesian plot area with linear x and y axes."""

    def __init__(self, canvas, x0, y0, width, height, ylim, xlim=None):
        self.c, self.x0, self.y0, self.w, self.h = canvas, x0, y0, width, height
        self.ylo, self.yhi = ylim
        self.xlim = xlim

    def y(self, v):
        return self.y0 + self.h - (v - self.ylo) / (self.yhi - self.ylo) * self.h

    def x(self, v):
        lo, hi = self.xlim
        return self.x0 + (v - lo) / (hi - lo) * self.w

    def grid_y(self, ticks, fmt="{:g}", unit=""):
        for t in ticks:
            yy = self.y(t)
            self.c.add(f'<line x1="{self.x0}" y1="{yy:.1f}" x2="{self.x0 + self.w}" y2="{yy:.1f}" stroke="{GRID}"{cls(GRID)} stroke-width="1"/>')
            self.c.text(self.x0 - 8, yy + 4, fmt.format(t) + unit, size=11, fill=MUTED, anchor="end", tabular=True)
        self.c.add(f'<line x1="{self.x0}" y1="{self.y0 + self.h}" x2="{self.x0 + self.w}" y2="{self.y0 + self.h}" stroke="{AXIS}"{cls(AXIS)} stroke-width="1"/>')

    def x_ticks(self, ticks, fmt="{:g}"):
        for t in ticks:
            xx = self.x(t)
            self.c.text(xx, self.y0 + self.h + 18, fmt.format(t), size=11, fill=MUTED, anchor="middle", tabular=True)

    def ylabel(self, s):
        cx, cy = self.x0 - 52, self.y0 + self.h / 2
        self.c.add(f'<text x="{cx}" y="{cy}" font-family="{FONT}" font-size="11" fill="{INK2}"{cls(INK2)} text-anchor="middle" transform="rotate(-90 {cx} {cy})">{esc(s)}</text>')

    def xlabel(self, s):
        self.c.text(self.x0 + self.w / 2, self.y0 + self.h + 38, s, size=11, fill=INK2, anchor="middle")

    def polyline(self, points, color, width=2, tooltip=None, dash=None):
        d = " ".join(f"{self.x(px):.1f},{self.y(py):.1f}" for px, py in points)
        tip = f"<title>{esc(tooltip)}</title>" if tooltip else ""
        dashes = f' stroke-dasharray="{dash}"' if dash else ""
        self.c.add(f'<polyline points="{d}" fill="none" stroke="{color}"{cls(color)} stroke-width="{width}"{dashes} stroke-linejoin="round" stroke-linecap="round">{tip}</polyline>')

    def band(self, points_lo, points_hi, color):
        top = " ".join(f"{self.x(px):.1f},{self.y(py):.1f}" for px, py in points_hi)
        bottom = " ".join(f"{self.x(px):.1f},{self.y(py):.1f}" for px, py in reversed(points_lo))
        self.c.add(f'<polygon points="{top} {bottom}" fill="{color}"{cls(color)} opacity="0.15"/>')

    def marker(self, px, py, color, tooltip, r=4):
        self.c.add(f'<g><title>{esc(tooltip)}</title><circle cx="{self.x(px):.1f}" cy="{self.y(py):.1f}" r="{r}" fill="{color}"{cls(color)} stroke="{SURFACE}" stroke-width="2"/></g>')

    def vline(self, value, color=AXIS, label=None):
        xx = self.x(value)
        self.c.add(f'<line x1="{xx:.1f}" y1="{self.y0}" x2="{xx:.1f}" y2="{self.y0 + self.h}" stroke="{color}"{cls(color)} stroke-width="1"/>')
        if label:
            self.c.text(xx + 4, self.y0 + 12, label, size=10, fill=MUTED)


def legend(canvas, x, y, entries):
    """entries: [(label, color)] or [(label, color, dash)] as swatch + text, wrapping to
    new rows at the canvas edge. A dashed entry draws a line swatch. Returns the y of
    the last row."""
    cx, cy = x, y
    for entry in entries:
        label, color = entry[0], entry[1]
        dash = entry[2] if len(entry) > 2 else None
        width = 18 + 6.3 * len(label) + 22
        if cx + width > canvas.w - 16 and cx > x:
            cx, cy = x, cy + 18
        if dash:
            canvas.add(f'<line x1="{cx}" y1="{cy - 3}" x2="{cx + 12}" y2="{cy - 3}" stroke="{color}"{cls(color)} stroke-width="2" stroke-dasharray="{dash}"/>')
        else:
            canvas.add(f'<rect x="{cx}" y="{cy - 9}" width="12" height="12" rx="2" fill="{color}"{cls(color)}/>')
        canvas.text(cx + 18, cy, label, size=11, fill=INK2)
        cx += width
    return cy


def legend_rows(width, x, entries):
    """Rows the legend() wrap would use, to size a canvas before drawing."""
    rows, cx = 1, x
    for entry in entries:
        w = 18 + 6.3 * len(entry[0]) + 22
        if cx + w > width - 16 and cx > x:
            rows, cx = rows + 1, x
        cx += w
    return rows


# ----------------------------------------------------------------------------- figures
# Each figure function returns (Canvas, None) or (None, reason for skipping).

TESTBED = "autotune_verify_20260805"


def testbed_probes():
    """[(ranks, coupled ms, CPU active ms, accelerator active ms)] of the healthy
    fixed-rank probes, one row per repetition, as autotune.py recorded them."""
    rep = read_json(RESULTS / TESTBED / "autotune.json")
    rows = []
    for p in rep.get("probes", []):
        try:
            if p.get("ok"):
                rows.append((int(p["cpu_ranks"]), float(p["coupled_ms"]),
                             float(p["cpu"]["active_service_ms"]), float(p["gpu"]["active_service_ms"])))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(rows), rep


def fig_testbed():
    rows, rep = testbed_probes()
    if not rows:
        return None, f"no probes in results/{TESTBED}/autotune.json"
    counts = sorted({r[0] for r in rows})
    ymax = max(max(r[1:]) for r in rows) * 1.12
    c = Canvas(760, 450, "Desktop testbed: coupled cycle and active service against MD ranks",
               f"fixed-rank probes by autotune.py ({rep.get('generated', 'date not recorded')}); "
               "one dot per probe, lines join the per-count medians")
    ax = Axes(c, 80, 100, 640, 280, (0, ymax), xlim=(0.5, max(counts) + 0.5))
    ax.grid_y(nice_ticks(0, ymax, 5))
    ax.x_ticks(counts)
    ax.xlabel("MD ranks (one accelerator host rank beside them)")
    ax.ylabel("ms per exchange")
    series = [("coupled cycle", 1, INK2, 1.5), ("CPU peer active service", 2, SERIES[0], 2),
              ("accelerator peer active service", 3, SERIES[1], 2)]
    for label, col, color, width in series[1:] + series[:1]:   # the coupled cycle on top
        med = [(n, statistics.median(r[col] for r in rows if r[0] == n)) for n in counts]
        ax.polyline(med, color, width=width, tooltip=f"{label}, median per rank count")
        for r in rows:
            ax.marker(r[0], r[col], color, f"{label}: {r[0]} ranks, {r[col]:.2f} ms", r=3 if col == 1 else 4)
    legend(c, 80, 72, [(lbl, color) for lbl, _, color, _ in series])
    return c, None


def fig_loop():
    runs = [d for d in product_runs() if decisions(d)]
    if not runs:
        return None, "no automatic product-path run (a manager run with decisions.jsonl)"
    panels = []
    for d in runs:
        segs, _ = segments(d)
        cycle, md_act, dpd_act, starts = [], [], [], []
        for rec in segs:
            seg = segment_dir(d, rec["segment"])
            dpd_by_end = {w["cycle_end"]: w for w in windows(seg, "dpd")}
            md_rows = windows(seg, "md")
            if md_rows:
                starts.append((md_rows[0]["cycle_start"], md_ranks(rec)))
            for w in md_rows:
                x = w["cycle_end"]
                cycle.append((x, w["cycle_ms_mean"]))
                md_act.append((x, w["cycle_ms_mean"] - w["barrier_ms_mean"]))
                if x in dpd_by_end:
                    v = dpd_by_end[x]
                    dpd_act.append((x, v["cycle_ms_mean"] - v["barrier_ms_mean"]))
        if cycle:
            panels.append((d, cycle, md_act, dpd_act, starts, loop_summary(d)))
    if not panels:
        return None, "the automatic runs wrote no monitor windows"
    ph = 300
    c = Canvas(800, 96 + ph * len(panels), "Automatic loop on the product path: time per monitor window",
               "window means as the fix wrote them; vertical lines are relaunches, labelled with the MD rank count from there")
    series = [("coupled cycle", INK2, 1.5), ("CPU (MD) active service", SERIES[0], 2),
              ("accelerator (DPD) active service", SERIES[1], 2)]
    legend(c, 80, 72, [(lbl, color) for lbl, color, _ in series])
    for i, (d, cycle, md_act, dpd_act, starts, s) in enumerate(panels):
        top = 100 + i * ph
        # the floors keep a degenerate run (one window at cycle 0, zero times) drawable
        xmax = max(max(x for x, _ in cycle), 1)
        ymax = max(max(v for pts in (cycle, md_act, dpd_act) for _, v in pts) * 1.15, 1.0)
        ax = Axes(c, 80, top + 40, 690, ph - 106, (0, ymax), xlim=(0, xmax))
        c.text(80, top + 12, f"{d.name}: MD ranks {s['sequence']}; {s['applied']} rank changes applied "
               f"({rule_label(s)})", size=12, fill=INK, weight="500")
        c.text(80, top + 28, f"controller: {loop_counts_text(s)}; a proposal is not a change", size=11, fill=INK2)
        ax.grid_y(nice_ticks(0, ymax, 5))
        ax.x_ticks(nice_ticks(0, xmax, 6))
        ax.xlabel("coupling cycle (window end)")
        ax.ylabel("ms per exchange")
        placed = []   # (x in px, baseline offset) of the segment labels, stacked when close
        for k, (x, n) in enumerate(starts):
            xx = ax.x0 if k == 0 else ax.x(x - 1)
            if k:
                ax.vline(x - 1, color=AXIS)
            dy = placed[-1][1] + 12 if placed and xx - placed[-1][0] < 90 else 12
            c.text(xx + 4, ax.y0 + dy, f"{n} ranks" if k == 0 else f"relaunch at {x - 1}: {n} ranks",
                   size=10, fill=MUTED)
            placed.append((xx, dy))
        every = max(1, math.ceil(len(cycle) / 40))
        for (label, color, width), pts in zip(series, (cycle, md_act, dpd_act)):
            if not pts:
                continue
            ax.polyline(pts, color, width=width, tooltip=f"{d.name}: {label}")
            for x, v in pts[::every]:
                ax.marker(x, v, color, f"{d.name}: {label}, window ending at cycle {x}: {v:.2f} ms", r=3)
    return c, None


TRANSITION_AXIS_MIN_S = 0.1   # smallest seconds axis of transitions.svg (display only)


def fig_transitions():
    rows = transitions()
    if not rows:
        return None, "no transition records in a product-path run"
    split = [(d, ev, a, b, transition_phases(ev)) for d, ev, a, b in rows]
    # The manager clips a cost at 0 when the first chunk's compute covers the measured
    # span, so every recorded cost can be 0; the axis then keeps a 0.1 s display span.
    xmax = max(max(ev["cost_s"] for _, ev, _, _, _ in split) * 1.18, TRANSITION_AXIS_MIN_S)
    row_h = 44
    c = Canvas(760, 170 + row_h * len(split), "Product-path relaunches: where each transition's time goes",
               "cost = earlier peer's stop to the later peer's first exchange, less the first chunk's loop time; phases from host stamps")
    entries = [(p, SERIES[i]) for i, p in enumerate(PHASES)]
    last = legend(c, 24, 72, entries)
    top = last + 22
    ax = Axes(c, 24, top, 690, row_h * len(split), (0, len(split)), xlim=(0, xmax))
    for t in nice_ticks(0, xmax, 6):
        xx = ax.x(t)
        c.add(f'<line x1="{xx:.1f}" y1="{top}" x2="{xx:.1f}" y2="{top + ax.h}" stroke="{GRID}"{cls(GRID)} stroke-width="1"/>')
        c.text(xx, top + ax.h + 18, f"{t:g}", size=11, fill=MUTED, anchor="middle", tabular=True)
    ax.xlabel("seconds")
    for i, (d, ev, before, after, parts) in enumerate(split):
        y = top + i * row_h
        k = ev.get("segment")
        c.text(24, y + 14, f"{d.name}: seg{k - 1:02d} > seg{k:02d}, {before} > {after} MD ranks"
               f" (first chunk: {ev.get('first_chunk_basis', 'n/a')})", size=11, fill=INK2)
        cost = ev.get("cost_s")
        pieces = [(v, SERIES[j], PHASES[j]) for j, v in enumerate(parts)] if parts else [(cost, MUTED, "total (no phase stamps)")]
        x = 0.0
        for j, (v, color, name) in enumerate(pieces):
            x0, x1 = ax.x(x), ax.x(x + v)
            # 2px surface gap between stacked segments; the data end is rounded
            gap = 2 if j < len(pieces) - 1 else 0
            wdt = max(x1 - x0 - gap, 0.5)
            r = min(4, wdt / 2) if j == len(pieces) - 1 else 0
            c.add(f'<rect x="{x0:.1f}" y="{y + 20}" width="{wdt:.1f}" height="16" rx="{r:.1f}" fill="{color}"{cls(color)}>'
                  f'<title>{esc(f"{d.name} seg{k:02d}: {name} {v:.3f} s")}</title></rect>')
            x += v
        c.text(ax.x(x) + 6, y + 32, f"{cost:.3f} s", size=11, fill=INK2, tabular=True)
    return c, None


# Panels of raw velocity blocks: (title, block choice, [(legend label, run directory)]).
# "common" takes the latest block every run in the panel wrote on both peers;
# "latest" takes each run's own latest paired block.
# Each legend label gets the run's MD rank sequence appended.
PROFILE_PANELS = [
    ("Relaunch at matched blocks (run.sh harness, GPU DPD, same inputs)", "common", [
        ("single launch", "segments_null_continuous"),
        ("three segments", "segments_null_segmented"),
        ("wall speed 0.8, single launch (negative control)", "negative_wall08")]),
    ("Long runs, each at its own latest block", "latest", [
        ("run.sh single launch", "couette_long"),
        ("mscouple with a null relaunch", "gateA_auto_gpu")]),
]


def md_rank_sequence(run_dir):
    """MD ranks per segment ("4 > 4 > 4"), from the segment records, else the launcher's
    run-config, else the rank count LAMMPS printed in md.log; None when unknown."""
    segs, _ = segments(run_dir)
    if segs and all(md_ranks(r) is not None for r in segs):
        return " > ".join(str(md_ranks(r)) for r in segs)
    cfg = run_config(run_dir)
    if "md_ranks" in cfg:
        return cfg["md_ranks"]
    log = pathlib.Path(run_dir) / "md.log"
    if log.exists():
        found = re.search(r"^Loop time of \S+ on (\d+) procs", log.read_text(errors="replace"), re.M)
        if found:
            return found.group(1)
    return None


def ensemble_runs():
    """Independent-seed references (results/ens_seed*), when they exist."""
    return sorted(RESULTS.glob("ens_seed*"))


def fig_profiles():
    panels = []
    for title, choice, cases in PROFILE_PANELS:
        runs = [(lbl, RESULTS / name) for lbl, name in cases if paired_steps(RESULTS / name)]
        if not runs:
            print(f"  relaunch_profiles.svg: panel '{title}' has none of its runs")
            continue
        if choice == "common":
            common = set.intersection(*(paired_steps(d) for _, d in runs))
            if not common:
                print(f"  relaunch_profiles.svg: panel '{title}' has no block common to its runs")
                continue
            steps = {d: max(common) for _, d in runs}
        else:
            steps = {d: max(paired_steps(d)) for _, d in runs}
        panels.append((title, choice, runs, steps))
    if not panels:
        return None, "none of the profile runs is retained"
    width, ph = 760, 360
    c = Canvas(width, 70 + ph * len(panels), "Raw velocity blocks in shared units",
               "fix ave/chunk bin averages as written, DPD z and vx mapped by each run's manifest; solid MD, dashed DPD")
    for i, (title, choice, runs, steps) in enumerate(panels):
        top = 70 + i * ph
        c.text(80, top + 8, title, size=12, fill=INK, weight="500")
        entries = []
        labels = {}
        for j, (lbl, d) in enumerate(runs):
            seq = md_rank_sequence(d)
            labels[d] = lbl + (f", MD ranks {seq}" if seq else "")
            entries.append((labels[d] + (f", step {steps[d]}" if choice == "latest" else ""), SERIES[j]))
        entries.append(("ideal line", MUTED))
        ref = ensemble_runs()
        if choice == "common" and len(ref) > 1:
            entries.append((f"seed ensemble mean ± 2 sd ({len(ref)})", INK2))
        rows = legend_rows(width, 80, entries)
        legend(c, 80, top + 30, entries)
        plot_top = top + 30 + 18 * rows
        ax = Axes(c, 80, plot_top, 640, ph - (plot_top - top) - 56, (-0.05, 1.05), xlim=(0, 100))
        ax.grid_y(nice_ticks(0, 1.0, 5), fmt="{:.1f}")
        ax.x_ticks([0, 20, 40, 60, 80, 100])
        ax.xlabel("shared z" + (f"   (block at step {max(steps.values())})" if choice == "common" else ""))
        ax.ylabel("vx (shared units)")
        ax.vline(25, label="ownership z=25")
        if choice == "common" and len(ref) > 1:
            profile_band(ax, ref, max(steps.values()))
        for speed in sorted({wall_speed(d) for _, d in runs}):
            ax.polyline([(2, 0.0), (98, speed)], MUTED, width=1,
                        tooltip=f"ideal Couette line for wall speed {speed:g} between wall surfaces z=2 and z=98")
        for j, (lbl, d) in enumerate(runs):
            color = SERIES[j]
            for peer, dash in (("md", None), ("dpd", "5 3")):
                pts = shared_profile(d, peer, steps[d])
                if not pts:
                    continue
                ax.polyline(pts, color, dash=dash, tooltip=f"{peer.upper()} {labels[d]}, block at step {steps[d]}")
                for z, v in pts[::3]:
                    ax.marker(z, v, color, f"{peer.upper()} {labels[d]}: z={z:g}, vx={v:.4f}", r=3)
    return c, None


def profile_band(ax, ref, step):
    """Seed-ensemble mean and two-standard-deviation band of the raw blocks at `step`."""
    for peer in ("md", "dpd"):
        profiles = [p for p in (shared_profile(d, peer, step) for d in ref) if p]
        if len(profiles) < 2:
            continue
        n = min(len(p) for p in profiles)
        zs = [profiles[0][i][0] for i in range(n)]
        means = [statistics.fmean(p[i][1] for p in profiles) for i in range(n)]
        sds = [statistics.stdev(p[i][1] for p in profiles) for i in range(n)]
        ax.band([(z, m - 2 * s) for z, m, s in zip(zs, means, sds)],
                [(z, m + 2 * s) for z, m, s in zip(zs, means, sds)], INK2)
        ax.polyline(list(zip(zs, means)), INK2, width=1,
                    tooltip=f"{peer.upper()} seed ensemble mean ({len(profiles)} seeds), band = 2 sd")


# Runs whose acceptance.json is shown, in legend order and with the profile
# figure's colors for the same runs.
ACCEPTANCE_RUNS = [("single launch", "segments_null_continuous"),
                   ("three segments, 4 > 4 > 4 ranks", "segments_null_segmented"),
                   ("wall speed 0.8 (negative control)", "negative_wall08")]


CRITERIA = ["shape z_rms", "offset", "slope", "outliers"]   # acceptance.py's four pass conditions


def ratio_to(value, limit):
    """value/limit, or None when the limit is not positive (the ratio is undefined)."""
    return value / limit if limit > 0 else None


def recorded_acceptance(run_dir):
    """(report, [(peer observable, criterion, statistic/limit or None, step, criterion
    passes)]) from the acceptance.json that acceptance.py wrote; the limits are the
    recorded ones. A block passes when all four criteria of acceptance.py's rule hold:
    z_rms <= z_rms_max, |z_shift| <= z_shift_max, |z_slope| <= z_shift_max and
    outliers <= outliers_max; each criterion carries its own verdict."""
    rep = read_json(pathlib.Path(run_dir) / "acceptance.json")
    rows = []
    for b in rep.get("blocks", []):
        try:
            cat = f"{b['peer']} {b['observable']}"
            checks = [("shape z_rms", b["z_rms"], b["z_rms_max"]),
                      ("offset", abs(b["z_shift"]), b["z_shift_max"]),
                      ("slope", abs(b["z_slope"]), b["z_shift_max"]),
                      ("outliers", b["outliers"], b["outliers_max"])]
            block_rows = [(cat, kind, ratio_to(value, limit), b["step"], value <= limit)
                          for kind, value, limit in checks]
        except (KeyError, TypeError):
            continue
        rows.extend(block_rows)
    return rep, rows


def acceptance_failures(rep, rows):
    """(criteria that fail, blocks recorded as failing although every shown criterion
    holds). The second is non-empty only for a report written by another rule."""
    failing = [r for r in rows if not r[4]]
    failed_cats = {(r[0], r[3]) for r in failing}
    unexplained = [b for b in rep.get("blocks", []) if not b.get("pass")
                   and (f"{b.get('peer')} {b.get('observable')}", b.get("step")) not in failed_cats]
    return failing, unexplained


def fig_acceptance():
    per_run = []
    for i, (lbl, name) in enumerate(ACCEPTANCE_RUNS):
        rep, rows = recorded_acceptance(RESULTS / name)
        if rows:
            per_run.append((lbl, name, rep, rows, SERIES[i]))
    if not per_run:
        return None, "no acceptance.json in the listed runs"
    refs = sorted({r for _, _, rep, _, _ in per_run for r in rep.get("references", [])})
    present = sum((HERE / r).exists() for r in refs)
    cats = ["md vx", "md density", "md temp", "dpd vx", "dpd density", "dpd temp"]
    ratios = [r[2] for *_, rows, _ in per_run for r in rows if r[2] is not None]
    xmax = max([1.2] + [v * 1.08 for v in ratios])
    c = Canvas(760, 550, "Acceptance statistics as recorded, relative to their limits",
               f"one dot per block and criterion; 1.0 is the pass limit; references: {len(refs)} seed runs, "
               f"{present} still retained")
    ax = Axes(c, 110, 100, 610, 360, (0, len(cats)), xlim=(0, xmax))

    def row_y(cat):   # the first observable at the top, as in the table
        return len(cats) - 1 - cats.index(cat) + 0.5

    for cat in cats:
        yy = ax.y(row_y(cat))
        c.add(f'<line x1="{ax.x0}" y1="{yy:.1f}" x2="{ax.x0 + ax.w}" y2="{yy:.1f}" stroke="{GRID}"{cls(GRID)} stroke-width="1"/>')
        c.text(ax.x0 - 8, yy + 4, cat, size=11, fill=INK2, anchor="end")
    for tick in nice_ticks(0, xmax, 6):
        c.text(ax.x(tick), ax.y0 + ax.h + 18, f"{tick:g}", size=11, fill=MUTED, anchor="middle", tabular=True)
    ax.xlabel("statistic / limit")
    ax.vline(1.0, color=INK2, label="limit")
    # criteria from top to bottom within each observable, in CRITERIA order
    jitter = {"shape z_rms": 0.3, "offset": 0.1, "slope": -0.1, "outliers": -0.3}
    offsets = [0.06, 0.0, -0.06]
    for i, (lbl, name, rep, rows, color) in enumerate(per_run):
        verdict = {(f"{b.get('peer')} {b.get('observable')}", b.get("step")): b.get("pass")
                   for b in rep.get("blocks", [])}
        for cat, kind, ratio, step, ok in rows:
            if cat not in cats or ratio is None:
                continue
            yv = row_y(cat) + jitter[kind] + offsets[i % 3]
            block = "passes" if verdict.get((cat, step)) else "fails"
            ax.marker(ratio, yv, color, f"{name} step {step}: {cat} {kind} = {ratio:.2f} of limit, "
                      f"{'within it' if ok else 'above it'} (the block {block})", r=4)
    legend(c, 110, 72, [(f"{lbl}: {'pass' if rep.get('pass') else 'fail'}", color)
                        for lbl, _, rep, _, color in per_run])
    c.text(ax.x0 + ax.w, ax.y0 + ax.h + 56,
           "within each observable, top to bottom: shape z_rms, offset, slope, outlier bins", size=10, fill=MUTED, anchor="end")
    return c, None


FIGURES = {
    "testbed_scaling.svg": fig_testbed,
    "loop_convergence.svg": fig_loop,
    "transitions.svg": fig_transitions,
    "relaunch_profiles.svg": fig_profiles,
    "acceptance_recorded.svg": fig_acceptance,
}


def remove_stale(name):
    stale = OUT / name
    if stale.exists():
        stale.unlink()
        return "; removed the stale copy"
    return ""


def main():
    """Exit 0 when every figure was written or skipped for missing runs, so the documented
    `figures.py && report_page.py` rebuilds the page without them; exit 1 when a figure
    failed on a record it could not handle (the other figures are still written)."""
    OUT.mkdir(parents=True, exist_ok=True)
    failed = []
    for name, make in FIGURES.items():
        try:
            canvas, reason = make()
            if canvas is not None:
                canvas.save(OUT / name)
        except Exception:   # one bad record must not stop the other figures
            traceback.print_exc()
            failed.append(name)
            print(f"failed {name}{remove_stale(name)}", file=sys.stderr)
            continue
        if canvas is None:
            print(f"skipped {name}: {reason}{remove_stale(name)}")
            continue
        print(f"wrote {OUT / name}")
    if failed:
        print(f"{len(failed)} figure(s) failed: {', '.join(failed)}; the exit status stops "
              f"`figures.py && report_page.py` here (run report_page.py alone to rebuild the page "
              f"without them)", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
