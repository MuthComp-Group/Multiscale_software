#!/usr/bin/env python3
"""Build the results page (HTML) for the reallocation work on Couette.

Inlines the SVG figures written by figures.py, computes the result tables
from the retained run directories, and writes results/figures/report.html.
A section whose runs are missing is left out with a printed note. The page
is self-contained apart from a Google Fonts stylesheet; the SVGs carry role
classes so the page can restyle them for a dark theme.

    python figures.py && python report_page.py
"""

import datetime
import pathlib
import re
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import figures  # noqa: E402

RESULTS = figures.RESULTS
FIG = figures.OUT
OUT = FIG / "report.html"
ARROW = " &rarr; "


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def inline_svg(name):
    path = FIG / name
    if not path.exists():
        return None
    svg = path.read_text()
    # drop the fixed pixel size so the figure scales with the column; keep viewBox
    svg = re.sub(r'\swidth="\d+"\sheight="\d+"', "", svg, count=1)
    return svg


def fmt(v, digits=1):
    return "-" if v is None else f"{v:.{digits}f}"


# ----------------------------------------------------------------------------- tables

def testbed_table():
    rows, _ = figures.testbed_probes()
    out = []
    for n in sorted({r[0] for r in rows}):
        sel = [r for r in rows if r[0] == n]
        out.append((n, len(sel), fmt(statistics.median(r[1] for r in sel), 2), fmt(min(r[1] for r in sel), 2),
                    fmt(statistics.median(r[2] for r in sel), 2), fmt(statistics.median(r[3] for r in sel), 2)))
    return out


def product_table():
    """One row per manager run: schedule, ranks, exchanges and cycle time per segment,
    transition costs, rank changes applied (from the segment records), the controller's
    consults and proposals (from decisions.jsonl) and the null-relaunch verdict."""
    out = []
    for d in figures.product_runs():
        segs, events = figures.segments(d)
        recs = figures.decisions(d)
        ranks, exchanges, cycle = [], [], []
        for rec in segs:
            seg = figures.segment_dir(d, rec["segment"])
            ranks.append(str(figures.md_ranks(rec)))
            exchanges.append(str(figures.manifest(seg, "md").get("exchanges", rec.get("exchanges", "-"))))
            st = figures.cycle_stats(seg)
            cycle.append(fmt(st["cycle_ms"]) if st else "-")
        costs = [fmt(ev["cost_s"], 3) for ev in events if ev.get("event") == "transition" and ev.get("cost_s") is not None]
        nulls = [ev.get("passed") for ev in events if ev.get("event") == "null_relaunch"]
        null = "-" if not nulls else ("passed" if all(nulls) else f"{nulls.count(False)} failed")
        if recs:
            s = figures.loop_summary(d)
            dec = f"{figures.loop_counts_text(s)}; {figures.rule_label(s)}"
        else:
            dec = "-"
        out.append((d.name, "automatic" if recs else "fixed schedule", ARROW.join(ranks), ", ".join(exchanges),
                    ", ".join(cycle), ", ".join(costs) or "-", figures.applied_changes(segs), dec, null))
    return out


def transition_table():
    """Table view of transitions.svg: the cost and its phases per relaunch."""
    out = []
    for d, ev, before, after in figures.transitions():
        parts = figures.transition_phases(ev) or [None] * len(figures.PHASES)
        k = ev.get("segment")
        out.append((d.name, f"seg{k - 1:02d}{ARROW}seg{k:02d}", f"{before}{ARROW}{after}", fmt(ev.get("cost_s"), 3),
                    *(fmt(p, 3) for p in parts), ev.get("first_chunk_basis", "-")))
    return out


def harness_table():
    """Segmented run.sh runs: ranks, exchanges and wall time per segment, and the time
    each later segment spent outside its coupled exchanges (restart read, relaunch, MUI
    setup), which needs that segment's monitor windows."""
    out = []
    for d in figures.harness_runs():
        segs, _ = figures.segments(d)
        out.append((d.name, figures.run_config(d).get("device", "-"),
                    ARROW.join(str(figures.md_ranks(r)) for r in segs),
                    ", ".join(str(r.get("md_exchanges", "-")) for r in segs),
                    ", ".join(fmt(r.get("wall_s"), 2) for r in segs),
                    ", ".join(fmt(v, 2) for v in harness_overheads(d, segs)) or "-"))
    return out


def harness_overheads(d, segs=None):
    """Seconds each later segment of a harness run spent outside its coupled exchanges:
    its wall time less its recorded exchange count times its median cycle. A segment
    without a recorded wall time, exchange count or monitor windows is left out."""
    if segs is None:
        segs, _ = figures.segments(d)
    out = []
    for rec in segs[1:]:
        st = figures.cycle_stats(figures.segment_dir(d, rec["segment"]))
        if st and "wall_s" in rec and "md_exchanges" in rec:
            out.append(rec["wall_s"] - rec["md_exchanges"] * st["cycle_ms"] / 1000.0)
    return out


# (label, first run, second run): raw blocks compared at every step both wrote.
CONTINUATION_PAIRS = [
    ("CPU DPD, 4 > 4 ranks, boundary at step 2000", "segments_det_continuous", "segments_det_segmented"),
    ("GPU DPD, 4 > 4 > 4 ranks, boundaries at steps 4000 and 6000", "segments_null_continuous", "segments_null_segmented"),
    ("negative control: wall speed 0.8 against 1.0, both single launches", "segments_null_continuous", "negative_wall08"),
]


def continuation_table():
    """Per pair: blocks compared, blocks identical in every column as written, and the
    largest per-bin |delta vx| in shared units on each peer."""
    out = []
    for label, a, b in CONTINUATION_PAIRS:
        da, db = RESULTS / a, RESULTS / b
        steps = sorted(figures.paired_steps(da) & figures.paired_steps(db))
        if not steps:
            continue
        identical, worst = [], {}
        for step in steps:
            same = True
            for peer in ("md", "dpd"):
                ra, rb = figures.blocks(da, peer)[step], figures.blocks(db, peer)[step]
                same = same and ra == rb
                vscale = figures.shared_map(da, peer)[2]
                dv = max((abs(ra[k][3] - rb[k][3]) * vscale for k in ra if k in rb), default=0.0)
                worst[peer] = max(worst.get(peer, 0.0), dv)
            if same:
                identical.append(str(step))
        out.append((label, f"{a} / {b}", ", ".join(map(str, steps)), ", ".join(identical) or "none",
                    fmt(worst["md"], 3), fmt(worst["dpd"], 3)))
    return out


def acceptance_table():
    """Per run with a recorded acceptance.json: verdict, blocks tested, blocks passed
    and the worst statistic/limit ratio per observable over the four criteria."""
    out = []
    for label, name in figures.ACCEPTANCE_RUNS:
        rep, rows = figures.recorded_acceptance(RESULTS / name)
        if not rows:
            continue
        blocks = rep.get("blocks", [])
        worst = {"vx": 0.0, "density": 0.0, "temp": 0.0}
        for cat, _, ratio, _, _ in rows:
            if ratio is not None:
                obs = cat.split()[1]
                worst[obs] = max(worst.get(obs, 0.0), ratio)
        out.append((name, "pass" if rep.get("pass") else "fail", rep.get("tested_blocks", len(blocks)),
                    f"{sum(bool(b.get('pass')) for b in blocks)}/{len(blocks)}",
                    fmt(worst["vx"], 2), fmt(worst["density"], 2), fmt(worst["temp"], 2)))
    return out


def table_html(headers, rows, numeric_cols=()):
    if not rows:
        return ""
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = []
    for row in rows:
        cells = []
        for i, v in enumerate(row):
            cls = ' class="num"' if i in numeric_cols else ""
            cells.append(f"<td{cls}>{v}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


# ----------------------------------------------------------------------------- tiles

def stat_tiles():
    tiles = []
    rows, _ = figures.testbed_probes()
    if rows:
        med = {n: statistics.median(r[1] for r in rows if r[0] == n) for n in {r[0] for r in rows}}
        best = min(med, key=med.get)
        floor = min(statistics.median(r[3] for r in rows if r[0] == n) for n in med)
        tiles.append(("Desktop optimum, fixed-rank probes", f"{best} ranks, {med[best]:.1f} ms",
                      f"accelerator active-service floor {floor:.1f} ms per exchange (host -O0 build)"))
    trans = [ev for _, ev, _, _ in figures.transitions()]
    if trans:
        costs = [ev["cost_s"] for ev in trans]
        nodes = sorted({str(ev.get("nodes", "?")) for ev in trans})
        paths = sorted({str(ev.get("launch_path", "?")) for ev in trans})
        tiles.append(("Product-path relaunch cost", f"{statistics.median(costs):.2f} s",
                      f"median of {len(costs)} ({min(costs):.2f}-{max(costs):.2f} s), "
                      f"{'/'.join(nodes)} node, {'/'.join(paths)} launch"))
    per_run = [v for v in (harness_overheads(d) for d in figures.harness_runs()) if v]
    overhead = [x for v in per_run for x in v]
    if overhead:
        tiles.append(("Harness non-loop time per boundary", f"{statistics.median(overhead):.2f} s",
                      f"median of {len(overhead)} boundaries in {len(per_run)} run.sh segmented "
                      f"run{'s' if len(per_run) > 1 else ''} with monitor windows: restart read, relaunch, MUI setup"))
    for d in (d for d in figures.product_runs() if figures.decisions(d)):
        # one tile per run: runs can carry different decision rules, so their counts are not summed
        s = figures.loop_summary(d)
        tiles.append((f"Automatic loop: {esc(d.name)}", f"{s['applied']} rank changes applied",
                      f"{esc(figures.loop_counts_text(s))}; {esc(figures.rule_label(s))}"))
    acc = acceptance_table()
    if acc:
        passed = [r[0] for r in acc if r[1] == "pass"]
        refs = sorted({r for _, name in figures.ACCEPTANCE_RUNS
                       for r in figures.recorded_acceptance(RESULTS / name)[0].get("references", [])})
        present = sum((figures.HERE / r).exists() for r in refs)
        basis = (f"recorded against {len(refs)} reference seed runs, {present} still retained"
                 + ("; not re-evaluable" if present < len(refs) else ""))
        tiles.append(("Recorded acceptance verdicts", f"{len(passed)} of {len(acc)} pass",
                      basis + "; failing: " + (", ".join(r[0] for r in acc if r[1] != "pass") or "none")))
    return tiles


def figure_block(name, caption):
    svg = inline_svg(name)
    if not svg:
        print(f"  {name} not present; its figure block is left out")
        return ""
    return f'<figure class="fig">{svg}<figcaption>{caption}</figcaption></figure>'


def section(title, intro, parts):
    """A numbered section, or nothing when none of its figures and tables has data."""
    body = "".join(p for p in parts if p)
    if not body:
        print(f"  section '{title}' has no data; left out")
        return ""
    return f"<h2>{title}</h2>\n<p>{intro}</p>\n{body}\n"


# ----------------------------------------------------------------------------- page

def captions():
    """Captions with the numbers the retained runs give."""
    cap = {}
    trans = [(ev, figures.transition_phases(ev)) for _, ev, _, _ in figures.transitions()]
    split = [p for _, p in trans if p]
    if split:
        med = [statistics.median(p[i] for p in split) for i in range(len(figures.PHASES))]
        big = max(range(len(med)), key=med.__getitem__)
        cap["transitions"] = (
            f"Each bar is one relaunch of a retained product-path run on the desktop, split by the host "
            f"stamps both peers write. The largest phase is {figures.PHASES[big]} (median {med[big]:.2f} s "
            f"of {len(split)}); stopping and writing the restarts takes {med[0]:.2f} s and the run setup after "
            f"the replay {med[3]:.2f} s. The first chunk's own loop time is excluded from the cost; its basis is "
            f"the chunk's LAMMPS loop time or the first monitor window. The table below is the same data.")
    loop = []
    for d in (d for d in figures.product_runs() if figures.decisions(d)):
        segs, _ = figures.segments(d)
        st = figures.cycle_stats(figures.segment_dir(d, segs[-1]["segment"]))
        summary = figures.loop_summary(d)
        text = (f"<strong>{esc(d.name)}</strong> ({esc(figures.rule_label(summary))}): MD ranks "
                f"{esc(summary['sequence'])}, {summary['applied']} rank changes applied (segment records); "
                f"{esc(figures.loop_counts_text(summary))} (decision records).")
        if st:
            pace = "accelerator" if st["dpd_active_ms"] > st["md_active_ms"] else "CPU"
            text += (f" Over its last segment's windows the median cycle is {st['cycle_ms']:.1f} ms, the CPU peer's "
                     f"active service {st['md_active_ms']:.1f} ms and the accelerator peer's {st['dpd_active_ms']:.1f} ms, "
                     f"so the {pace} peer sets the pace.")
        loop.append(text + f" Last controller record: “{esc(summary['last_reason'] or 'no reason recorded')}”.")
    if loop:
        cap["loop"] = ("Window means as the fix wrote them, one panel per automatic run. A rank change is counted "
                       "where consecutive segment records differ; a controller proposal the manager did not act on "
                       "(too few cycles left, no slots granted, no fresh stop cycle) is not one. " + " ".join(loop))
    acc = []
    for _, name in figures.ACCEPTANCE_RUNS:
        rep, rows = figures.recorded_acceptance(RESULTS / name)
        if rows:
            acc.append((name, rep, rows))
    if acc:
        text = ("Every recorded acceptance statistic divided by its recorded limit, for the four criteria of "
                "<code>acceptance.py</code>'s rule (shape, offset, slope, outlier bins); a block passes only when "
                "all four hold, and a statistic equal to its limit passes.")
        any_fail = False
        for name, rep, rows in acc:
            failing, unexplained = figures.acceptance_failures(rep, rows)
            if failing:
                any_fail = True
                kinds = sorted({r[1] for r in failing})
                cats = sorted({r[0] for r in failing})
                shown = [r[2] for r in failing if r[2] is not None]
                lo, hi = (f"{min(shown):.1f}", f"{max(shown):.1f}") if shown else (None, None)
                span = "" if lo is None else (f" ({lo} times the limit)" if lo == hi
                                              else f" ({lo} to {hi} times the limit)")
                count = "1 criterion fails" if len(failing) == 1 else f"{len(failing)} criteria fail"
                text += f" {name}: {count}{span}, {', '.join(kinds)}, in {', '.join(cats)}."
            if unexplained:
                any_fail = True
                text += (f" {name}: {len(unexplained)} blocks are recorded as failing with every shown criterion "
                         f"within its limit (written by another rule).")
        if not any_fail:
            text += " No criterion fails."
        cap["acceptance"] = text
    return cap


TEXT = {
    "summary": (
        "The retained evidence for CPU-rank reallocation on the MUI-coupled CPU-MD / GPU-DPD Couette channel: "
        "the desktop testbed's fixed-rank probes; the product path (<code>python -m mscouple</code>) stopping "
        "both peers at an agreed cycle and relaunching the CPU peer at scheduled and automatic boundaries; "
        "the <code>run.sh</code> harness's segmented continuation; and the physics checks around a relaunch. "
        "Runs produced by code that no longer exists were archived on 2026-09-25; the claims that rested on them "
        "wait for the Gate B and E0 runs."),
    "testbed": (
        "Each probe is a separate coupled run at a fixed MD rank count, launched by <code>autotune.py</code>. "
        "Active service is the loop time minus the MUI barrier wait. The coupled cycle follows the CPU peer at "
        "low rank counts and the accelerator peer's host-service floor beyond; at eight ranks the MD ranks and "
        "the accelerator host rank contend for the performance cores and the accelerator's cycle grows. This is "
        "the offline comparison baseline; the loop takes nothing from it. The accelerator peer's host code in "
        "these probes was compiled without optimization (<code>lammps/build_kk</code> has an empty "
        "<code>CMAKE_CXX_FLAGS_RELEASE</code>): its floor is mostly unoptimized MUI work, and an -O3 build "
        "(<code>lammps/build_kk_ada89</code>) puts it at about 12.5 ms per exchange (REALLOCATION.md, Status "
        "2026-10-13)."),
    "product": (
        "The manager replays the unmodified user scripts through the driver, stops both peers at the same cycle, "
        "checks their manifests and relaunches the CPU peer at the new count. The fixed-schedule runs test that "
        "mechanism; the automatic runs make a null relaunch at the same count and then consult the controller. "
        "Each consult writes one decision record, which is a proposal: rank changes are counted from the segment "
        "records."),
    "physics": (
        "On the CPU, a same-rank segmentation through <code>run.sh</code> reproduces the single launch bit for "
        "bit up to the first boundary; after it the thermostats and the DPD pair style reseed, so continuity is "
        "statistical. On the GPU even the block that closes the first segment, before any relaunch, differs "
        "between the two launches, so the null segmented run's per-bin differences are set beside those of the "
        "negative control, a 20% slower wall. The acceptance statistics were "
        "computed against an eight-seed reference ensemble that has since been deleted: they are shown as "
        "recorded and cannot be re-evaluated until the ensemble is regenerated (see the README)."),
}


CEILING = re.compile(r"rank ceiling (\d+)")


def product_intro():
    """TEXT['product'] followed by one sentence group per automatic run, computed from its
    records: start count, null relaunch, consults, and which decision rule wrote them."""
    parts = [TEXT["product"]]
    for d in (d for d in figures.product_runs() if figures.decisions(d)):
        s = figures.loop_summary(d)
        log = d / "manager.log"
        found = CEILING.search(log.read_text(errors="replace")) if log.exists() else None
        start = f"{s['start']} MD ranks"
        if found and s["start"] is not None and int(found.group(1)) == s["start"]:
            start += " (the derived ceiling)"
        null = (f"makes its null relaunch at cycle {s['null_cycle']}" if s["null_cycle"] is not None
                else "records no null relaunch")
        text = (f"<code>{esc(d.name)}</code> starts at {start}, {null} and consults the controller "
                f"{s['consults']} times, with {s['applied']} rank changes applied.")
        if s["gate_b"]:
            text += (f" Its records come from the Gate B controller (each carries an action): "
                     f"{esc(figures.loop_counts_text(s))}.")
        else:
            holds = s["min_improvement_holds"]
            text += (" Its records predate Gate B (none carries an action)"
                     + (f"; {holds} of them hold on the Gate A minimum-improvement gate (review item P0.2)"
                        if holds else "")
                     + ", so it is evidence for the mechanism and the telemetry, not for the decision rule.")
        parts.append(text)
    return " ".join(parts)


STATUS = """<ul>
  <li><strong>Backed on the desktop.</strong> The product-path relaunch: scheduled rank changes, the null relaunch with its thermodynamic check, and the measured transition cost handed to the controller; the harness's segmented continuation; the fixed-rank testbed.</li>
  <li><strong>Archived or deleted.</strong> Runs produced by the pre-package driver and manager, the deleted <code>autotune_controller.py</code> or the resource objective: <code>revert_demo</code>, <code>rollback_test</code>, <code>plain_*</code>, <code>auto_*</code> and <code>smoke_*</code> were moved on 2026-09-25 to <code>demo_archive/md_dpd_couette_results_2026-09-25/</code> beside the repository; the <code>converge_*</code> runs and the seed ensemble were deleted earlier. Convergence from a mis-allocation, the revert of an over-release and the rollback of a rejected segment are to be re-established on current code.</li>
  <li><strong>Next.</strong> Gate B (the wall-time decision rule inside the held slots, the in-process controller, grid-aware candidate counts and the stop agreed through the coupling), then the cluster runs E0 and E1. See <code>REALLOCATION.md</code>.</li>
</ul>"""


CSS = """
:root {
  --page: #f7f7f4; --surface: #fcfcfb; --ink: #0b0b0b; --ink2: #52514e; --muted: #898781;
  --grid: #e1e0d9; --axis: #c3c2b7; --s1: #2a78d6; --s2: #eb6834; --s3: #1baf7a; --s4: #eda100; --border: rgba(11,11,11,0.10);
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --page: #0d0d0d; --surface: #1a1a19; --ink: #ffffff; --ink2: #c3c2b7; --muted: #898781;
    --grid: #2c2c2a; --axis: #383835; --s1: #3987e5; --s2: #d95926; --s3: #199e70; --s4: #c98500; --border: rgba(255,255,255,0.12);
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --page: #0d0d0d; --surface: #1a1a19; --ink: #ffffff; --ink2: #c3c2b7; --muted: #898781;
  --grid: #2c2c2a; --axis: #383835; --s1: #3987e5; --s2: #d95926; --s3: #199e70; --s4: #c98500; --border: rgba(255,255,255,0.12);
  color-scheme: dark;
}
body { margin: 0; background: var(--page); color: var(--ink); font: 15px/1.55 "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif; }
.wrap { max-width: 900px; margin: 0 auto; padding-block: 32px 64px; padding-inline: 16px; }
header h1 { font-size: 28px; font-weight: 600; letter-spacing: -0.01em; margin: 0 0 6px; text-wrap: balance; }
header .eyebrow { font-family: "IBM Plex Mono", ui-monospace, monospace; font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); margin-bottom: 10px; }
p { max-width: 68ch; color: var(--ink); }
p.lede { font-size: 17px; color: var(--ink2); }
h2 { font-size: 20px; font-weight: 600; margin: 40px 0 10px; text-wrap: balance; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin: 22px 0 8px; }
.tile { background: var(--surface); border: 1px solid var(--border); border-radius: 6px; padding: 12px 14px; }
.tile .label { font-size: 12px; color: var(--ink2); }
.tile .value { font-size: 22px; font-weight: 600; margin: 4px 0 2px; font-variant-numeric: tabular-nums; }
.tile .note { font-size: 12px; color: var(--muted); }
figure.fig { margin: 18px 0 6px; background: var(--surface); border: 1px solid var(--border); border-radius: 6px; padding: 8px; }
figure.fig svg { display: block; width: 100%; height: auto; }
figcaption { font-size: 13px; color: var(--ink2); padding: 8px 8px 4px; max-width: 78ch; }
.scroll { overflow-x: auto; margin: 12px 0; }
table { border-collapse: collapse; font-size: 13.5px; min-width: 100%; }
th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { color: var(--ink2); font-weight: 500; font-size: 12.5px; }
td.num { font-family: "IBM Plex Mono", ui-monospace, monospace; font-variant-numeric: tabular-nums; text-align: right; }
ul { max-width: 68ch; padding-left: 20px; } li { margin: 4px 0; }
code { font-family: "IBM Plex Mono", ui-monospace, monospace; font-size: 0.92em; }
/* retheme the inlined SVG figures through their role classes */
svg .c-surface { fill: var(--surface); } svg text.c-ink { fill: var(--ink); } svg text.c-ink2 { fill: var(--ink2); } svg text.c-muted { fill: var(--muted); }
svg line.c-grid { stroke: var(--grid); } svg line.c-axis { stroke: var(--axis); } svg line.c-muted, svg polyline.c-muted { stroke: var(--muted); } svg rect.c-muted { fill: var(--muted); }
svg line.c-ink2, svg polyline.c-ink2 { stroke: var(--ink2); } svg rect.c-ink2, svg polygon.c-ink2 { fill: var(--ink2); } svg circle.c-ink2 { fill: var(--ink2); stroke: var(--surface); }
svg path.c-s1, svg rect.c-s1, svg polygon.c-s1 { fill: var(--s1); } svg polyline.c-s1, svg line.c-s1 { stroke: var(--s1); } svg circle.c-s1 { fill: var(--s1); stroke: var(--surface); }
svg path.c-s2, svg rect.c-s2, svg polygon.c-s2 { fill: var(--s2); } svg polyline.c-s2, svg line.c-s2 { stroke: var(--s2); } svg circle.c-s2 { fill: var(--s2); stroke: var(--surface); }
svg path.c-s3, svg rect.c-s3, svg polygon.c-s3 { fill: var(--s3); } svg polyline.c-s3, svg line.c-s3 { stroke: var(--s3); } svg circle.c-s3 { fill: var(--s3); stroke: var(--surface); }
svg path.c-s4, svg rect.c-s4, svg polygon.c-s4 { fill: var(--s4); } svg polyline.c-s4, svg line.c-s4 { stroke: var(--s4); } svg circle.c-s4 { fill: var(--s4); stroke: var(--surface); }
"""


def main():
    tiles = "".join(
        f'<div class="tile"><div class="label">{lbl}</div><div class="value">{val}</div><div class="note">{note}</div></div>'
        for lbl, val, note in stat_tiles())
    cap = captions()
    sections = [
        section("Desktop testbed", TEXT["testbed"], [
            figure_block("testbed_scaling.svg", "Coupled cycle and each peer's active service per exchange against the MD rank count, one dot per probe. The minimum lies where the CPU peer's falling curve meets the accelerator's flat host-service floor, which comes from a host -O0 build."),
            table_html(["MD ranks", "probes", "coupled median (ms)", "coupled min (ms)", "CPU active (ms)", "accelerator active (ms)"],
                       testbed_table(), numeric_cols=(0, 1, 2, 3, 4, 5))]),
        section("Product path: relaunches and the automatic loop", product_intro(), [
            figure_block("loop_convergence.svg", cap.get("loop", "")),
            table_html(["Run", "schedule", "MD ranks per segment", "exchanges per segment", "cycle per segment (ms)",
                        "transition cost (s)", "rank changes applied", "controller consults", "null relaunch"],
                       product_table(), numeric_cols=(6,)),
            figure_block("transitions.svg", cap.get("transitions", "")),
            table_html(["Run", "boundary", "MD ranks", "cost (s)"] + figures.PHASES + ["first chunk basis"],
                       transition_table(), numeric_cols=(3, 4, 5, 6, 7))]),
        section("Harness segments", "Segmented runs of <code>md_dpd_couette/run.sh</code> (the experiment harness, not the product path): the wall time of each segment and, where monitor windows exist, the time a later segment spent outside its coupled exchanges.", [
            table_html(["Run", "device", "MD ranks per segment", "exchanges per segment", "wall per segment (s)",
                        "non-loop time per later segment (s)"], harness_table())]),
        section("Continuation and physics checks", TEXT["physics"], [
            figure_block("relaunch_profiles.svg", "Top: the null segmented run, its single-launch twin and the negative control at their common final block; the gray lines are the ideal Couette profiles for each wall speed between the wall surfaces z=2 and z=98. Bottom: the long single launch and the product-path automatic run, each at its own latest block, with different durations and samples per block. Agreement with an ideal line does not establish equal MD and DPD transport coefficients."),
            table_html(["Pair", "runs", "block steps compared", "identical blocks", "max |&Delta;vx| MD", "max |&Delta;vx| DPD"],
                       continuation_table(), numeric_cols=(4, 5)),
            figure_block("acceptance_recorded.svg", cap.get("acceptance", "")),
            table_html(["Run", "verdict", "blocks tested", "peer-observable blocks passed", "worst vx ratio", "worst density ratio", "worst temp ratio"],
                       acceptance_table(), numeric_cols=(2, 3, 4, 5, 6))]),
    ]
    numbered = []
    for body in (s for s in sections if s):
        numbered.append(body.replace("<h2>", f"<h2>{len(numbered) + 1}. ", 1))
    status = f"<h2>{len(numbered) + 1}. Status</h2>\n{STATUS}"

    html = f"""<title>Couette Reallocation Results</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>{CSS}</style>
<div class="wrap">
<header>
  <div class="eyebrow">MUI-coupled CPU-MD / GPU-DPD Couette channel, desktop; generated {datetime.date.today().isoformat()}</div>
  <h1>CPU-rank reallocation on a coupled Couette channel: retained evidence</h1>
  <p class="lede">{TEXT['summary']}</p>
  <div class="tiles">{tiles}</div>
</header>
{"".join(numbered)}
{status}
<p style="color:var(--muted);font-size:12.5px">Generated by <code>md_dpd_couette/report_page.py</code> from the retained run directories in <code>md_dpd_couette/results/</code>; figures by <code>figures.py</code>. Cycle times are medians over the monitor windows after each launch's first; profiles are raw <code>fix ave/chunk</code> blocks.</p>
</div>
"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html)
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
