#!/usr/bin/env python3
"""Transition-cost report for a segmented (checkpoint/relaunch) run.

Reads segments.jsonl plus each segment's LAMMPS logs and optional monitor
windows, and prints, per segment, the launcher wall time, the LAMMPS loop
time of the coupled runs, and the remainder (process start, system creation
or restart read, MUI setup, checkpoint write, teardown). With a matching
single-launch run given via --baseline, the per-boundary transition cost is
the extra non-loop time of the segmented run divided by the number of
boundaries. Standard library only; no smoothing, no fitting.
"""

import argparse
import json
import pathlib
import re
import sys

LOOP_RE = re.compile(r"^Loop time of (\S+) on (\d+) procs for (\d+) steps")


def loop_times(log_path):
    """Return [(seconds, procs, steps)] for every run in a LAMMPS log."""
    runs = []
    if not log_path.exists():
        return runs
    with open(log_path) as handle:
        for line in handle:
            match = LOOP_RE.match(line)
            if match:
                runs.append((float(match.group(1)), int(match.group(2)), int(match.group(3))))
    return runs


def monitor_windows(path):
    records = []
    if not path.exists():
        return records
    with open(path) as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def summarize(result_dir):
    result_dir = pathlib.Path(result_dir)
    segments_path = result_dir / "segments.jsonl"
    if not segments_path.exists():
        sys.exit(f"{segments_path} not found; run the launcher first")
    # A rejected attempt leaves an earlier record for the same segment; the
    # last verification record per segment is the accepted one. Acceptance
    # event lines carry no timing and are skipped.
    by_segment = {}
    with open(segments_path) as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                if "event" in record:
                    continue
                by_segment[record["segment"]] = record
    segments = [by_segment[key] for key in sorted(by_segment)]
    rows = []
    for seg in segments:
        seg_dir = pathlib.Path(seg["dir"])
        md_runs = loop_times(seg_dir / "md.log")
        dpd_runs = loop_times(seg_dir / "dpd.log")
        # Production and warmup runs have steps > 0; "run 0" stage changes do not.
        md_loop = sum(t for t, _, steps in md_runs if steps > 0)
        dpd_loop = sum(t for t, _, steps in dpd_runs if steps > 0)
        coupled_loop = max(md_loop, dpd_loop)
        windows = monitor_windows(seg_dir / "md_monitor.jsonl")
        first_window = windows[0]["cycle_ms_mean"] if windows else None
        steady = None
        if len(windows) >= 3:
            tail = windows[len(windows) // 2:]
            steady = sum(w["cycle_ms_mean"] for w in tail) / len(tail)
        rows.append({
            "segment": seg["segment"],
            "md_ranks": seg["md_ranks"],
            "cycles": seg["production_cycles"],
            "cycle_end": seg.get("cycle_end"),
            "wall_s": seg["wall_s"],
            "loop_s": coupled_loop,
            "overhead_s": seg["wall_s"] - coupled_loop,
            "restart_mb": (seg.get("md_restart_bytes", 0) + seg.get("dpd_restart_bytes", 0)) / 1e6,
            "first_window_ms": first_window,
            "steady_ms": steady,
        })
    return rows


def print_table(rows, title):
    print(title)
    print("| seg | MD ranks | cycles | end cycle | wall s | loop s | non-loop s | restart MB | first window ms | steady ms |")
    print("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in rows:
        fw = "-" if r["first_window_ms"] is None else f"{r['first_window_ms']:.2f}"
        st = "-" if r["steady_ms"] is None else f"{r['steady_ms']:.2f}"
        print(f"| {r['segment']} | {r['md_ranks']} | {r['cycles']} | {r['cycle_end']} | "
              f"{r['wall_s']:.2f} | {r['loop_s']:.2f} | {r['overhead_s']:.2f} | "
              f"{r['restart_mb']:.1f} | {fw} | {st} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("result_dir", help="segmented run directory containing segments.jsonl")
    parser.add_argument("--baseline", help="matching single-launch run directory")
    args = parser.parse_args()

    rows = summarize(args.result_dir)
    print_table(rows, f"Segmented run: {args.result_dir}")
    total_wall = sum(r["wall_s"] for r in rows)
    total_loop = sum(r["loop_s"] for r in rows)
    print(f"total wall {total_wall:.2f} s, coupled loop {total_loop:.2f} s, "
          f"non-loop {total_wall - total_loop:.2f} s over {len(rows)} launches")

    if args.baseline:
        base = summarize(args.baseline)
        print()
        print_table(base, f"Baseline run: {args.baseline}")
        base_wall = sum(r["wall_s"] for r in base)
        base_loop = sum(r["loop_s"] for r in base)
        boundaries = len(rows) - 1
        if boundaries > 0:
            extra_nonloop = (total_wall - total_loop) - (base_wall - base_loop)
            print()
            print(f"wall time: segmented {total_wall:.2f} s vs baseline {base_wall:.2f} s "
                  f"(+{total_wall - base_wall:.2f} s)")
            print(f"coupled loop: segmented {total_loop:.2f} s vs baseline {base_loop:.2f} s "
                  f"(+{total_loop - base_loop:.2f} s)")
            print(f"transition cost: {extra_nonloop / boundaries:.2f} s per boundary "
                  f"({boundaries} boundaries; extra non-loop time only, loop-time "
                  f"differences are reported separately above)")


if __name__ == "__main__":
    main()
