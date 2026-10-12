#!/usr/bin/env python3
"""Plot one raw paired velocity block of the coupled MD/DPD Couette example.

    python plot_coupled.py RUN_DIR [--block N] [--output FILE.svg]

RUN_DIR is a `python -m mscouple` run directory (segNN/ subdirectories) or a
directory holding v_md.out and v_dpd.out directly. The latest block of each
file (or block N, 1-based, of the MD file) is paired by shared time and drawn
as written by `fix ave/chunk`: no temporal averaging, smoothing or fit.

The DPD bins are mapped into the MD frame (Angstrom, Angstrom/fs) with the
scripts' own `fix mui/multiscale` scale: z = 9.64 z_dpd, t = 5000 t_dpd,
v = (9.64/5000) v_dpd. The ideal Couette line is drawn separately between the
fixed MD solid surface (z = 10 A) and the moving DPD wall surface (z = 160 A,
u = 1.0 DPD units). Standard library only.
"""

import argparse
import html
import pathlib
import sys

LSCALE, TSCALE = 9.64, 5000.0
MD_DT, DPD_DT = 0.1, 1.0 / TSCALE          # from in.md and in.dpd
Z_WALL_LO, Z_WALL_HI = 10.0, 160.0          # solid top (MD), moving wall bottom (DPD, shared frame)
U_WALL = 1.0 * LSCALE / TSCALE


def read_blocks(path):
    """[(timestep, [(z, count, vx)])] from a fix ave/chunk file."""
    blocks, rows, need = [], None, 0
    for line in pathlib.Path(path).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        f = line.split()
        if need == 0:
            rows = []
            blocks.append((int(f[0]), rows))
            need = int(f[1])
            continue
        rows.append((float(f[1]), float(f[2]), float(f[3])))
        need -= 1
    if need:
        blocks.pop()          # partially written last block
    return blocks


def gather(run_dir, name):
    """Blocks of one output file over all segments, later segments winning on equal steps."""
    run_dir = pathlib.Path(run_dir)
    files = sorted(run_dir.glob(f"seg*/{name}")) or [run_dir / name]
    merged = {}
    for f in files:
        if f.exists():
            for step, rows in read_blocks(f):
                merged[step] = rows
    return sorted(merged.items())


def render(md_rows, dpd_rows, title, subtitle):
    W, H, L, R, T, B = 760, 500, 80, 200, 60, 60
    pts_md = [(z, v) for z, n, v in md_rows if n > 0]
    pts_dpd = [(z * LSCALE, v * LSCALE / TSCALE) for z, n, v in dpd_rows if n > 0]
    zs = [p[0] for p in pts_md + pts_dpd] + [0.0, Z_WALL_HI + 10]
    vs = [p[1] for p in pts_md + pts_dpd] + [0.0, U_WALL]
    zmin, zmax = min(zs), max(zs)
    vmin, vmax = min(vs), max(vs)
    pad = 0.08 * (vmax - vmin or 1)
    vmin, vmax = vmin - pad, vmax + pad

    def x(v):
        return L + (v - vmin) / (vmax - vmin) * (W - L - R)

    def y(z):
        return H - B - (z - zmin) / (zmax - zmin) * (H - T - B)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="sans-serif" font-size="12">',
           '<rect width="100%" height="100%" fill="white"/>',
           f'<text x="{L}" y="24" font-size="15" font-weight="bold">{html.escape(title)}</text>',
           f'<text x="{L}" y="42" fill="#555">{html.escape(subtitle)}</text>',
           f'<rect x="{L}" y="{T}" width="{W - L - R}" height="{H - T - B}" fill="none" stroke="#999"/>']
    for k in range(6):
        v = vmin + k * (vmax - vmin) / 5
        out.append(f'<text x="{x(v):.1f}" y="{H - B + 16}" text-anchor="middle">{v:.4f}</text>')
    step = 20 if zmax - zmin > 100 else 10
    z = step * int(zmin // step)
    while z <= zmax:
        if z >= zmin:
            out.append(f'<text x="{L - 6}" y="{y(z) + 4:.1f}" text-anchor="end">{z:g}</text>')
            out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(z):.1f}" y2="{y(z):.1f}" stroke="#eee"/>')
        z += step
    out.append(f'<text x="{(L + W - R) / 2}" y="{H - 18}" text-anchor="middle">u_x (Angstrom/fs)</text>')
    out.append(f'<text transform="translate(22 {(T + H - B) / 2}) rotate(-90)" text-anchor="middle">z (Angstrom)</text>')
    for zw, label in ((Z_WALL_LO, "MD solid surface"), (Z_WALL_HI, "DPD moving wall")):
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(zw):.1f}" y2="{y(zw):.1f}" stroke="#bbb" stroke-dasharray="2 3"/>')
        out.append(f'<text x="{W - R - 4}" y="{y(zw) - 4:.1f}" text-anchor="end" fill="#888">{label}</text>')
    out.append(f'<line x1="{x(0):.1f}" y1="{y(Z_WALL_LO):.1f}" x2="{x(U_WALL):.1f}" y2="{y(Z_WALL_HI):.1f}" '
               f'stroke="#444" stroke-dasharray="6 4"/>')
    for pts, color in ((pts_dpd, "#d95f02"), (pts_md, "#1b6ec2")):
        if pts:
            path = " ".join(f"{x(v):.1f},{y(z):.1f}" for z, v in pts)
            out.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="1.5"/>')
            out += [f'<circle cx="{x(v):.1f}" cy="{y(z):.1f}" r="3.2" fill="{color}"/>' for z, v in pts]
    lx = W - R + 16
    for k, (color, label, dash) in enumerate((("#1b6ec2", "MD (CPU)", ""), ("#d95f02", "DPD (GPU), mapped", ""),
                                              ("#444", "ideal Couette line", "6 4"))):
        yy = T + 14 + 20 * k
        out.append(f'<line x1="{lx}" x2="{lx + 22}" y1="{yy}" y2="{yy}" stroke="{color}" stroke-width="2" '
                   f'stroke-dasharray="{dash}"/>')
        out.append(f'<text x="{lx + 28}" y="{yy + 4}">{label}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("run_dir")
    ap.add_argument("--block", type=int, help="1-based MD block (default: latest paired)")
    ap.add_argument("--output")
    a = ap.parse_args(argv)
    md, dpd = gather(a.run_dir, "v_md.out"), gather(a.run_dir, "v_dpd.out")
    if not md or not dpd:
        raise SystemExit("no velocity blocks found")
    dpd_by_time = {round(s * DPD_DT * TSCALE, 6): (s, r) for s, r in dpd}
    candidates = [(s, r) for s, r in md if round(s * MD_DT, 6) in dpd_by_time]
    if not candidates:
        raise SystemExit("no MD and DPD blocks at the same shared time")
    md_step, md_rows = candidates[a.block - 1] if a.block else candidates[-1]
    t = round(md_step * MD_DT, 6)
    dpd_step, dpd_rows = dpd_by_time[t]
    title = "Coupled MD/DPD Couette flow (example_couette)"
    subtitle = f"raw fix ave/chunk block at shared t = {t:g} fs: MD step {md_step}, DPD step {dpd_step}"
    target = pathlib.Path(a.output) if a.output else pathlib.Path(a.run_dir) / "couette_velocity.svg"
    target.write_text(render(md_rows, dpd_rows, title, subtitle))
    print(f"{target}: MD step {md_step}, DPD step {dpd_step}, shared t {t:g} fs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
