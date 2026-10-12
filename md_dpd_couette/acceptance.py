#!/usr/bin/env python3
"""Statistical acceptance test for a coupled-run segment (REALLOCATION.md, Step 2).

Compares the raw ``fix ave/chunk`` blocks of one run or segment directory
against an ensemble of reference runs at the same timesteps. For every
peer, block, and observable (vx, number density, temperature per bin) it
tests the profile's offset and slope, each against the ensemble of the
references' own values, and the profile's remaining shape per bin with
the spread pooled over bins. Thresholds carry the finite-sample factor
sqrt(1 + 1/N) and the Student-t inflation of the relevant degrees of
freedom; at least four references are required.

Pass rule per peer, block, and observable (c and c' are the finite-sample
and Student-t factors for the pooled bins and for the N reference means):

    z_rms             <= z_max * c            (shape after removing offset and slope)
    |z_shift|         <= z_shift_max * c'     (profile offset)
    |z_slope|         <= z_shift_max * c'     (profile slope)
    count(|z| > 3c)   <= ceil(outlier_frac * nbins)

A block passes when every observable on both peers passes; the directory
passes when every block that has a reference passes. Blocks without a
reference at the same timestep are listed and skipped. The bin averages
are used exactly as LAMMPS wrote them: no smoothing, no fitting.

Default thresholds (z_max 2.0, z_shift_max 4.0, outlier_frac 0.10) were set
on the Couette reference case with eight seeds and 200-sample blocks so that
every leave-one-out reference and every null segmented run passes while a
20% wall-velocity change fails by an order of magnitude on the DPD offset
and slope. Neighbouring bins fluctuate together, so Gaussian tail rates
understate the real false-rejection rate; expect roughly one rejected
segment per ten with this ensemble size, each costing one rerun.

Exit status: 0 pass, 1 fail, 2 usage error. A JSON report is written next
to the tested velocity files unless --json names another path.

Example:

    python acceptance.py results/segments_null_segmented/seg01 \\
        --reference 'results/ens_seed*'
"""

import argparse
import glob
import json
import math
import pathlib
import statistics
import sys

OBSERVABLES = {"vx": 3, "density": 4, "temp": 5}


def read_blocks(path):
    """Return {timestep: {chunk_id: row}} from one fix ave/chunk file."""
    blocks = {}
    lines = pathlib.Path(path).read_text().splitlines()
    i = 0
    while i < len(lines):
        parts = lines[i].split()
        if lines[i].startswith("#") or len(parts) != 3 or not (
            parts[0].isdigit() and parts[1].isdigit()
        ):
            i += 1
            continue
        step, nchunk = int(parts[0]), int(parts[1])
        rows = {}
        for j in range(nchunk):
            values = [float(v) for v in lines[i + 1 + j].split()]
            rows[int(values[0])] = values
        blocks[step] = rows
        i += 1 + nchunk
    return blocks


def collect_blocks(run_dir, peer):
    """Blocks of one peer from a flat run directory or a segmented one."""
    run_dir = pathlib.Path(run_dir)
    paths = sorted(run_dir.glob(f"seg[0-9][0-9]/velocity_{peer}.out"))
    flat = run_dir / f"velocity_{peer}.out"
    if flat.exists():
        paths.insert(0, flat)
    merged = {}
    for path in paths:
        merged.update(read_blocks(path))
    return merged


def t_scale(dof):
    """RMS inflation of a Student-t variable with `dof` degrees of freedom."""
    return math.sqrt(dof / (dof - 2.0)) if dof > 2 else float("inf")


def fit_modes(coords, values):
    """Least-squares offset and slope of a profile over the bin coordinate."""
    xbar = statistics.fmean(coords)
    ybar = statistics.fmean(values)
    sxx = sum((x - xbar) ** 2 for x in coords)
    slope = sum((x - xbar) * (y - ybar) for x, y in zip(coords, values)) / sxx if sxx > 0 else 0.0
    return (ybar, slope, xbar)


def mode_value(mode, coords, index):
    offset, slope, xbar = mode
    return offset + slope * (coords[index] - xbar)


def evaluate_block(test_rows, ref_rows_list, observable, args):
    """z statistics of one observable for one block against the references.

    The bin-averaged offset of the profile is tested against the ensemble
    of the references' offsets; the shape about that offset is tested per
    bin. The per-bin spread of the shape is pooled over bins (RMS of the
    per-bin standard deviations), because a handful of references cannot
    estimate a spread per bin; a bin whose own spread exceeds the pool keeps
    it. Every z carries the finite-sample factor sqrt(1 + 1/N) and the
    Student-t inflation for the relevant degrees of freedom.
    """
    column = OBSERVABLES[observable]
    chunks = sorted(
        cid for cid, row in test_rows.items()
        if row[2] > 0 and all(cid in ref and ref[cid][2] > 0 for ref in ref_rows_list)
    )
    if len(chunks) < 3:
        return None
    if len(chunks) < 4:
        return None
    nrefs = len(ref_rows_list)
    # Split every profile into two run-level modes, its offset and its slope
    # across the bin coordinate, and the shape left after removing them. The
    # modes are tested once each against the ensemble of reference modes;
    # the shape is tested per bin. Without the split a coherent shift or
    # tilt of the whole profile, ordinary run-to-run variability of a small
    # slab's mean flow and shear, would be counted once per bin.
    coords = [test_rows[cid][1] for cid in chunks]
    test_mode = fit_modes(coords, [test_rows[cid][column] for cid in chunks])
    ref_modes = [fit_modes(coords, [ref[cid][column] for cid in chunks]) for ref in ref_rows_list]
    test_mean = test_mode[0]
    ref_means = [mode[0] for mode in ref_modes]
    means, sds = {}, {}
    for index, cid in enumerate(chunks):
        values = [ref[cid][column] - mode_value(mode, coords, index)
                  for ref, mode in zip(ref_rows_list, ref_modes)]
        means[cid] = statistics.fmean(values)
        sds[cid] = statistics.stdev(values)
    pooled = math.sqrt(statistics.fmean(sd * sd for sd in sds.values()))
    finite = math.sqrt(1.0 + 1.0 / nrefs)
    dof_pooled = (nrefs - 1) * len(chunks)
    c_bin = finite * t_scale(dof_pooled)
    zs = []
    for index, cid in enumerate(chunks):
        sd = max(sds[cid], pooled, 1e-12)
        zs.append((test_rows[cid][column] - mode_value(test_mode, coords, index) - means[cid]) / sd)
    nbins = len(zs)
    z_rms = math.sqrt(statistics.fmean(z * z for z in zs))
    outliers = sum(1 for z in zs if abs(z) > 3.0 * c_bin)
    max_outliers = math.ceil(args.outlier_frac * nbins)

    sd_means = max(statistics.stdev(ref_means), 1e-12)
    c_shift = finite * t_scale(nrefs - 1)
    z_shift = (test_mean - statistics.fmean(ref_means)) / sd_means
    ref_slopes = [mode[1] for mode in ref_modes]
    sd_slopes = max(statistics.stdev(ref_slopes), 1e-12)
    z_slope = (test_mode[1] - statistics.fmean(ref_slopes)) / sd_slopes

    result = {
        "observable": observable,
        "nbins": nbins,
        "nrefs": nrefs,
        "pooled_sd": pooled,
        "z_rms": z_rms,
        "z_rms_max": args.z_max * c_bin,
        "z_shift": z_shift,
        "z_shift_max": args.z_shift_max * c_shift,
        "z_slope": z_slope,
        "max_abs_z": max(abs(z) for z in zs),
        "outliers": outliers,
        "outliers_max": max_outliers,
    }
    result["pass"] = (
        z_rms <= result["z_rms_max"]
        and abs(z_shift) <= result["z_shift_max"]
        and abs(z_slope) <= result["z_shift_max"]
        and outliers <= max_outliers
    )
    return result


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("test_dir", help="run or segment directory to test")
    parser.add_argument("--reference", action="append", required=True, metavar="PATTERN",
                        help="reference run directories: a glob pattern or a comma-separated "
                             "list; repeatable (one argument each, so the tested directory "
                             "can follow as the last argument)")
    parser.add_argument("--peers", default="md,dpd")
    parser.add_argument("--observables", default="vx,density,temp")
    parser.add_argument("--z-max", type=float, default=2.0,
                        help="RMS z threshold before t-scaling")
    parser.add_argument("--z-shift-max", type=float, default=4.0,
                        help="threshold on the bin-averaged shift in ensemble standard "
                             "deviations before t-scaling")
    parser.add_argument("--outlier-frac", type=float, default=0.10)
    parser.add_argument("--min-refs", type=int, default=4)
    parser.add_argument("--json", help="report path (default: <test_dir>/acceptance.json)")
    parser.add_argument("--allow-untested", action="store_true",
                        help="pass (with a warning) when no block has a reference timestep")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    if args.min_refs < 4:
        parser.error("--min-refs must be at least 4 (t-scaling needs nu > 2)")
    reference_dirs = []
    for pattern in args.reference:
        for item in pattern.split(","):
            matches = sorted(glob.glob(item)) if any(ch in item for ch in "*?[") else [item]
            reference_dirs.extend(m for m in matches if pathlib.Path(m).is_dir())
    reference_dirs = sorted(set(reference_dirs))
    test_path = pathlib.Path(args.test_dir).resolve()
    reference_dirs = [d for d in reference_dirs if pathlib.Path(d).resolve() != test_path]
    if len(reference_dirs) < args.min_refs:
        print(f"only {len(reference_dirs)} reference directories matched; need {args.min_refs}",
              file=sys.stderr)
        return 2
    args.reference = reference_dirs
    peers = [p for p in args.peers.split(",") if p]
    observables = [o for o in args.observables.split(",") if o]
    for observable in observables:
        if observable not in OBSERVABLES:
            parser.error(f"unknown observable {observable}")

    references = {peer: [collect_blocks(d, peer) for d in args.reference] for peer in peers}
    report = {"test_dir": str(args.test_dir), "references": list(args.reference),
              "thresholds": {"z_max": args.z_max, "z_shift_max": args.z_shift_max,
                             "outlier_frac": args.outlier_frac},
              "blocks": [], "skipped": []}
    overall = True
    rows = []
    for peer in peers:
        test_blocks = collect_blocks(args.test_dir, peer)
        if not test_blocks:
            print(f"{args.test_dir}: no velocity_{peer}.out blocks found", file=sys.stderr)
            return 2
        for step in sorted(test_blocks):
            ref_rows_list = [ref[step] for ref in references[peer] if step in ref]
            if len(ref_rows_list) < args.min_refs:
                report["skipped"].append({"peer": peer, "step": step,
                                          "references_with_step": len(ref_rows_list)})
                continue
            for observable in observables:
                result = evaluate_block(test_blocks[step], ref_rows_list, observable, args)
                if result is None:
                    report["skipped"].append({"peer": peer, "step": step,
                                              "observable": observable,
                                              "reason": "fewer than 3 common bins"})
                    continue
                result.update({"peer": peer, "step": step})
                report["blocks"].append(result)
                rows.append(result)
                overall = overall and result["pass"]

    tested = len(report["blocks"])
    report["tested_blocks"] = tested
    if tested == 0:
        print("no block had a reference at the same timestep; nothing tested",
              file=sys.stderr)
        report["pass"] = bool(args.allow_untested)
    else:
        report["pass"] = overall

    if not args.quiet:
        print(f"acceptance test: {args.test_dir}")
        print(f"references: {len(args.reference)} runs; thresholds z_rms<={args.z_max}c, "
              f"|z_shift|<={args.z_shift_max}c', outliers<=ceil({args.outlier_frac} n)")
        print("| peer | step | obs | bins | z_rms | limit | z_shift | z_slope | limit | max|z| | outliers | result |")
        print("| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
        for r in rows:
            print(f"| {r['peer']} | {r['step']} | {r['observable']} | {r['nbins']} | "
                  f"{r['z_rms']:.2f} | {r['z_rms_max']:.2f} | {r['z_shift']:+.2f} | "
                  f"{r['z_slope']:+.2f} | {r['z_shift_max']:.2f} | {r['max_abs_z']:.2f} | "
                  f"{r['outliers']}/{r['outliers_max']} | {'pass' if r['pass'] else 'FAIL'} |")
        for s in report["skipped"]:
            print(f"skipped: {s}")
        print("RESULT:", "PASS" if report["pass"] else "FAIL")

    json_path = pathlib.Path(args.json) if args.json else pathlib.Path(args.test_dir) / "acceptance.json"
    json_path.write_text(json.dumps(report, indent=1) + "\n")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
