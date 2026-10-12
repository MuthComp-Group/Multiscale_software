#!/usr/bin/env python3
"""Plot one paired raw LAMMPS Couette profile block and the ideal line."""

import argparse
from pathlib import Path


def blocks(path):
    lines = [line.split() for line in path.read_text().splitlines() if line and not line.startswith("#")]
    result, index = [], 0
    while index < len(lines):
        step, count = int(lines[index][0]), int(lines[index][1])
        rows = [(float(row[1]), float(row[3])) for row in lines[index + 1:index + 1 + count]]
        result.append((step, rows))
        index += count + 1
    return result


def polyline(data, x, y):
    return " ".join(f"{x(z):.2f},{y(v):.2f}" for z, v in data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="results directory with velocity_md.out and velocity_dpd.out")
    parser.add_argument("--block", type=int, default=-1, help="one-based paired block; latest is the default")
    parser.add_argument("--dpd-length-scale", type=float, default=2.0)
    parser.add_argument("--dpd-velocity-scale", type=float, default=1.0)
    parser.add_argument("--output", type=Path, help="SVG path (default: CASE/couette_velocity_raw.svg)")
    args = parser.parse_args()

    md, dpd = blocks(args.case / "velocity_md.out"), blocks(args.case / "velocity_dpd.out")
    if len(md) != len(dpd) or not md:
        raise SystemExit("raw MD and DPD profiles must contain the same nonzero number of blocks")
    index = args.block - 1 if args.block > 0 else -1
    try:
        md_step, md_data = md[index]
        dpd_step, dpd_data = dpd[index]
    except IndexError:
        raise SystemExit(f"block must be between 1 and {len(md)}")
    dpd_data = [(z * args.dpd_length_scale, vx * args.dpd_velocity_scale) for z, vx in dpd_data]
    output = args.output or args.case / "couette_velocity_raw.svg"

    left, right, top, bottom = 110, 970, 100, 680
    x = lambda z: left + (right - left) * z / 100
    y = lambda v: bottom - (bottom - top) * v
    grid = "\n".join(
        f'<line class="grid" x1="{x(z):.2f}" y1="{top}" x2="{x(z):.2f}" y2="{bottom}"/><text x="{x(z):.2f}" y="710" text-anchor="middle">{z:g}</text>'
        for z in range(0, 101, 20)) + "\n" + "\n".join(
        f'<line class="grid" x1="{left}" y1="{y(v):.2f}" x2="{right}" y2="{y(v):.2f}"/><text x="95" y="{y(v) + 4:.2f}" text-anchor="end">{v:.1f}</text>'
        for v in (0, .2, .4, .6, .8, 1))
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="760" viewBox="0 0 1080 760">
<style>text {{ font:14px sans-serif; fill:#263238 }} .title {{ font-size:22px;font-weight:bold }} .grid {{ stroke:#d9e1e5 }} .axis {{ stroke:#455a64;stroke-width:1.5 }} .ideal {{ fill:none;stroke:#202124;stroke-width:3;stroke-dasharray:8 5 }} .md {{ fill:none;stroke:#1976d2;stroke-width:3 }} .dpd {{ fill:none;stroke:#ef6c00;stroke-width:3 }}</style>
<rect width="100%" height="100%" fill="white"/><text class="title" x="110" y="42">CPU-MD / GPU-DPD Couette velocity profile</text><text x="110" y="66">Raw LAMMPS block {index % len(md) + 1}/{len(md)} · MD step {md_step} · DPD step {dpd_step}</text>
{grid}<rect class="axis" fill="none" x="{left}" y="{top}" width="{right-left}" height="{bottom-top}"/>
<polyline class="ideal" points="{polyline([(2, 0), (98, 1)], x, y)}"/><polyline class="md" points="{polyline(md_data, x, y)}"/><polyline class="dpd" points="{polyline(dpd_data, x, y)}"/>
<text x="540" y="745" text-anchor="middle">shared z</text><text x="25" y="390" transform="rotate(-90 25 390)" text-anchor="middle">raw mean velocity uₓ</text>
<line class="ideal" x1="600" y1="88" x2="640" y2="88"/><text x="648" y="93">ideal line</text><line class="md" x1="740" y1="88" x2="780" y2="88"/><text x="788" y="93">MD</text><line class="dpd" x1="850" y1="88" x2="890" y2="88"/><text x="898" y="93">DPD</text></svg>'''
    output.write_text(svg)
    print(output)


if __name__ == "__main__":
    main()
