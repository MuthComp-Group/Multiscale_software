#!/usr/bin/env python3
"""Plot raw MD/DPD velocity blocks against an analytic Poiseuille parabola."""

from __future__ import annotations

import argparse
import html
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Callable


@dataclass(frozen=True)
class ProfileRow:
  z: float
  count: float
  velocity: float


@dataclass(frozen=True)
class ProfileBlock:
  step: int
  rows: list[ProfileRow]


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(
      description=(
          "Plot paired blocks directly from velocity_md.out and velocity_dpd.out "
          "using the bin averages written by LAMMPS and the Python standard library."
      )
  )
  parser.add_argument(
      "result_dir",
      type=Path,
      help="Directory containing velocity_md.out and velocity_dpd.out",
  )
  selection = parser.add_mutually_exclusive_group()
  selection.add_argument(
      "--block",
      type=int,
      help="One-based raw output-block number (default: latest paired block)",
  )
  selection.add_argument("--md-step", type=int, help="Exact raw MD timestep")
  selection.add_argument("--dpd-step", type=int, help="Exact raw DPD timestep")
  parser.add_argument(
      "--list-blocks",
      action="store_true",
      help="List paired block numbers and raw peer timesteps, then exit",
  )
  parser.add_argument(
      "--dpd-length-scale",
      type=float,
      default=2.0,
      help="Multiply DPD z coordinates by this value for display (default: 2)",
  )
  parser.add_argument(
      "--dpd-velocity-scale",
      type=float,
      default=1.0,
      help="Multiply DPD x velocity by this value for display (default: 1)",
  )
  parser.add_argument(
      "--lower-surface",
      type=float,
      default=2.0,
      help="Fluid-facing lower wall for the ideal parabola (default: 2)",
  )
  parser.add_argument(
      "--upper-surface",
      type=float,
      default=98.0,
      help="Fluid-facing upper wall for the ideal parabola (default: 98)",
  )
  parser.add_argument(
      "--body-force",
      type=float,
      default=0.002,
      help="Shared acceleration in the ideal parabola (default: 0.002)",
  )
  parser.add_argument(
      "--fluid-viscosity",
      type=float,
      default=0.7155,
      help="Nominal viscosity in the ideal parabola (default: 0.7155)",
  )
  parser.add_argument(
      "--output",
      type=Path,
      help="Output SVG (default: RESULT_DIR/poiseuille_velocity_blockNNN.svg)",
  )
  parser.add_argument("--title", help="Figure title (default: result directory name)")
  return parser.parse_args()


def finite(value: str, field: str, path: Path) -> float:
  try:
    number = float(value)
  except ValueError as exc:
    raise ValueError(f"Invalid {field} value in {path}: {value!r}") from exc
  if not math.isfinite(number):
    raise ValueError(f"Non-finite {field} value in {path}: {value!r}")
  return number


def read_raw_profiles(path: Path) -> list[ProfileBlock]:
  if not path.is_file():
    raise ValueError(f"Raw profile does not exist: {path}")
  lines = path.read_text(encoding="utf-8").splitlines()
  blocks: list[ProfileBlock] = []
  seen_steps: set[int] = set()
  index = 0
  while index < len(lines):
    line = lines[index].strip()
    index += 1
    if not line or line.startswith("#"):
      continue
    header = line.split()
    if len(header) != 3:
      raise ValueError(f"Malformed profile block header in {path}: {line}")
    try:
      step = int(header[0])
      chunk_count = int(header[1])
    except ValueError as exc:
      raise ValueError(f"Malformed profile block header in {path}: {line}") from exc
    finite(header[2], "total count", path)
    if chunk_count <= 0:
      raise ValueError(f"Non-positive chunk count in {path}: {line}")
    if step in seen_steps:
      raise ValueError(f"Duplicate timestep {step} in {path}")

    rows: list[ProfileRow] = []
    for _ in range(chunk_count):
      if index >= len(lines):
        raise ValueError(f"Truncated profile block at timestep {step} in {path}")
      fields = lines[index].split()
      index += 1
      if len(fields) != 6:
        raise ValueError(f"Malformed profile row in {path}: {' '.join(fields)}")
      coordinate = finite(fields[1], "coordinate", path)
      count = finite(fields[2], "count", path)
      velocity = finite(fields[3], "velocity", path)
      if count < 0.0:
        raise ValueError(f"Negative profile count in {path}: {' '.join(fields)}")
      rows.append(ProfileRow(coordinate, count, velocity))
    blocks.append(ProfileBlock(step, rows))
    seen_steps.add(step)

  if not blocks:
    raise ValueError(f"No raw profile blocks in {path}")
  return blocks


def validate_pairing(
    md_blocks: list[ProfileBlock], dpd_blocks: list[ProfileBlock]
) -> None:
  if len(md_blocks) != len(dpd_blocks):
    raise ValueError(
        "Raw files contain different numbers of profile blocks "
        f"(MD={len(md_blocks)}, DPD={len(dpd_blocks)}); block-order pairing is ambiguous"
    )


def select_block(
    md_blocks: list[ProfileBlock],
    dpd_blocks: list[ProfileBlock],
    block_number: int | None,
    md_step: int | None,
    dpd_step: int | None,
) -> int:
  validate_pairing(md_blocks, dpd_blocks)
  if block_number is not None:
    if not 1 <= block_number <= len(md_blocks):
      raise ValueError(
          f"--block must be between 1 and {len(md_blocks)}, got {block_number}"
      )
    return block_number - 1
  if md_step is not None:
    for index, block in enumerate(md_blocks):
      if block.step == md_step:
        return index
    raise ValueError(f"MD timestep {md_step} is not present; use --list-blocks")
  if dpd_step is not None:
    for index, block in enumerate(dpd_blocks):
      if block.step == dpd_step:
        return index
    raise ValueError(f"DPD timestep {dpd_step} is not present; use --list-blocks")
  return len(md_blocks) - 1


def fmt(value: float) -> str:
  return f"{value:.6g}"


def svg_text(
    x: float,
    y: float,
    value: str,
    *,
    anchor: str = "start",
    css: str = "",
    transform: str = "",
) -> str:
  attributes = f' x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}"'
  if css:
    attributes += f' class="{css}"'
  if transform:
    attributes += f' transform="{transform}"'
  return f"<text{attributes}>{html.escape(value)}</text>"


def polyline(
    rows: list[ProfileRow],
    x_map: Callable[[float], float],
    y_map: Callable[[float], float],
    css: str,
) -> str:
  points = " ".join(
      f"{x_map(row.velocity):.2f},{y_map(row.z):.2f}" for row in rows
  )
  return f'<polyline class="{css}" points="{points}" />'


def coordinate_extent(rows: list[ProfileRow]) -> tuple[float, float]:
  coordinates = sorted({row.z for row in rows})
  if len(coordinates) < 2:
    raise ValueError("A raw profile needs at least two distinct coordinates")
  spacing = median(
      right - left
      for left, right in zip(coordinates, coordinates[1:])
      if right > left
  )
  return coordinates[0] - 0.5 * spacing, coordinates[-1] + 0.5 * spacing


def render(
    result_dir: Path,
    output: Path,
    title: str | None,
    md_block: ProfileBlock,
    dpd_block: ProfileBlock,
    block_index: int,
    block_count: int,
    dpd_length_scale: float,
    dpd_velocity_scale: float,
    lower_surface: float,
    upper_surface: float,
    body_force: float,
    fluid_viscosity: float,
) -> None:
  if not math.isfinite(dpd_length_scale) or dpd_length_scale <= 0.0:
    raise ValueError("--dpd-length-scale must be finite and positive")
  if not math.isfinite(dpd_velocity_scale) or dpd_velocity_scale == 0.0:
    raise ValueError("--dpd-velocity-scale must be finite and nonzero")
  if not all(
      math.isfinite(value)
      for value in (lower_surface, upper_surface, body_force, fluid_viscosity)
  ):
    raise ValueError("Ideal-profile parameters must be finite")
  if upper_surface <= lower_surface:
    raise ValueError("--upper-surface must be greater than --lower-surface")
  if fluid_viscosity <= 0.0:
    raise ValueError("--fluid-viscosity must be positive")

  md_rows = sorted(
      (row for row in md_block.rows if row.count > 0.0),
      key=lambda row: row.z,
  )
  dpd_rows = sorted(
      (
          ProfileRow(
              z=row.z * dpd_length_scale,
              count=row.count,
              velocity=row.velocity * dpd_velocity_scale,
          )
          for row in dpd_block.rows
          if row.count > 0.0
      ),
      key=lambda row: row.z,
  )
  if len(md_rows) < 2 or len(dpd_rows) < 2:
    raise ValueError("Selected raw block needs at least two populated bins per solver")

  md_zlo, md_zhi = coordinate_extent(md_rows)
  dpd_zlo, dpd_zhi = coordinate_extent(dpd_rows)
  z_min = min(md_zlo, dpd_zlo)
  z_max = max(md_zhi, dpd_zhi)
  if z_max <= z_min:
    raise ValueError("Raw profile coordinate range is empty")

  ideal_zlo = max(z_min, lower_surface)
  ideal_zhi = min(z_max, upper_surface)
  if ideal_zhi <= ideal_zlo:
    raise ValueError("Ideal wall interval does not overlap the raw profile")
  parabola_coeff = body_force / (2.0 * fluid_viscosity)
  ideal_rows = []
  for index in range(193):
    z_value = ideal_zlo + (ideal_zhi - ideal_zlo) * index / 192.0
    ideal_rows.append(
        ProfileRow(
            z=z_value,
            count=1.0,
            velocity=(
                parabola_coeff
                * (z_value - lower_surface)
                * (upper_surface - z_value)
            ),
        )
    )

  velocities = [row.velocity for row in md_rows + dpd_rows + ideal_rows]
  data_min = min(velocities)
  data_max = max(velocities)
  span = max(data_max - data_min, max(map(abs, velocities)), 1.0e-6)
  velocity_min = min(0.0, data_min) - 0.08 * span
  velocity_max = max(0.0, data_max) + 0.08 * span

  width, height = 1120, 820
  plot_x, plot_y, plot_w, plot_h = 105.0, 145.0, 905.0, 575.0

  def x_map(value: float) -> float:
    return plot_x + plot_w * (value - velocity_min) / (velocity_max - velocity_min)

  def y_map(value: float) -> float:
    return plot_y + plot_h * (z_max - value) / (z_max - z_min)

  display_title = title or result_dir.name
  parts = [
      f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
      f'viewBox="0 0 {width} {height}" role="img">',
      f"<title>{html.escape(display_title)}</title>",
      """<style>
text { font-family: DejaVu Sans, Arial, sans-serif; fill: #243142; font-size: 13px; }
.title { font-size: 23px; font-weight: 700; }
.subtitle { font-size: 13px; fill: #607086; }
.axis-label { font-size: 15px; font-weight: 600; }
.tick { font-size: 11px; fill: #64748b; }
.small { font-size: 11px; fill: #526174; }
.grid { stroke: #dce3eb; stroke-width: 1; }
.frame { fill: none; stroke: #6b7889; stroke-width: 1.2; }
.raw-md { fill: none; stroke: #1976b9; stroke-width: 2.1; stroke-linejoin: round; }
.raw-dpd { fill: none; stroke: #e67e22; stroke-width: 2.1; stroke-linejoin: round; }
.ideal { fill: none; stroke: #263238; stroke-width: 2.0; stroke-dasharray: 8 6; }
.legend { font-size: 12px; }
      </style>""",
      '<rect width="100%" height="100%" fill="#fbfcfe" />',
      svg_text(55, 42, display_title, css="title"),
      svg_text(
          55,
          68,
          (
              f"Raw block {block_index + 1}/{block_count} · "
              f"MD step {md_block.step} · DPD step {dpd_block.step}"
          ),
          css="subtitle",
      ),
      svg_text(
          55,
          88,
          "Raw velocity files with analytic Poiseuille overlay; no smoothing",
          css="subtitle",
      ),
  ]

  for index in range(11):
    z_value = z_min + (z_max - z_min) * index / 10.0
    y_value = y_map(z_value)
    parts += [
        f'<line class="grid" x1="{plot_x}" y1="{y_value:.2f}" '
        f'x2="{plot_x + plot_w}" y2="{y_value:.2f}" />',
        svg_text(plot_x - 12, y_value + 4, fmt(z_value), anchor="end", css="tick"),
    ]
  for index in range(7):
    velocity = velocity_min + (velocity_max - velocity_min) * index / 6.0
    x_value = x_map(velocity)
    parts += [
        f'<line class="grid" x1="{x_value:.2f}" y1="{plot_y}" '
        f'x2="{x_value:.2f}" y2="{plot_y + plot_h}" />',
        svg_text(x_value, plot_y + plot_h + 22, fmt(velocity), anchor="middle", css="tick"),
    ]

  parts += [
      "<g>",
      polyline(ideal_rows, x_map, y_map, "ideal"),
      polyline(md_rows, x_map, y_map, "raw-md"),
      polyline(dpd_rows, x_map, y_map, "raw-dpd"),
  ]
  for row in md_rows:
    parts.append(
        f'<circle cx="{x_map(row.velocity):.2f}" cy="{y_map(row.z):.2f}" '
        'r="3.0" fill="#1976b9" />'
    )
  for row in dpd_rows:
    parts.append(
        f'<rect x="{x_map(row.velocity) - 2.7:.2f}" y="{y_map(row.z) - 2.7:.2f}" '
        'width="5.4" height="5.4" fill="#e67e22" />'
    )
  parts += [
      "</g>",
      f'<rect class="frame" x="{plot_x}" y="{plot_y}" width="{plot_w}" '
      f'height="{plot_h}" />',
      svg_text(
          plot_x + plot_w / 2.0,
          765,
          "x velocity, uₓ",
          anchor="middle",
          css="axis-label",
      ),
      svg_text(
          31,
          plot_y + plot_h / 2.0,
          "z coordinate",
          anchor="middle",
          css="axis-label",
          transform=f"rotate(-90 31 {plot_y + plot_h / 2.0:.2f})",
      ),
  ]

  legend_y = 118.0
  legend = [
      (plot_x, "#1976b9", "MD raw bins"),
      (plot_x + 175, "#e67e22", "DPD raw bins"),
      (plot_x + 350, "#263238", f"Ideal parabola (nu={fmt(fluid_viscosity)})"),
  ]
  for x_value, color, label in legend:
    parts += [
        f'<line x1="{x_value}" y1="{legend_y - 4}" x2="{x_value + 25}" '
        f'y2="{legend_y - 4}" stroke="{color}" stroke-width="2.5" />',
        svg_text(x_value + 31, legend_y, label, css="legend"),
    ]

  parts += [
      svg_text(
          plot_x,
          798,
          (
              f"Display transform applied to raw DPD values: "
              f"z × {fmt(dpd_length_scale)}, uₓ × {fmt(dpd_velocity_scale)}"
          ),
          css="small",
      ),
      "</svg>",
  ]
  output.parent.mkdir(parents=True, exist_ok=True)
  output.write_text("\n".join(parts) + "\n", encoding="utf-8")


def main() -> int:
  args = parse_args()
  result_dir = args.result_dir.resolve()
  try:
    md_blocks = read_raw_profiles(result_dir / "velocity_md.out")
    dpd_blocks = read_raw_profiles(result_dir / "velocity_dpd.out")
    validate_pairing(md_blocks, dpd_blocks)
    if args.list_blocks:
      print("block md_step dpd_step")
      for index, (md_block, dpd_block) in enumerate(zip(md_blocks, dpd_blocks), 1):
        print(f"{index} {md_block.step} {dpd_block.step}")
      return 0

    selected = select_block(
        md_blocks,
        dpd_blocks,
        args.block,
        args.md_step,
        args.dpd_step,
    )
    md_block = md_blocks[selected]
    dpd_block = dpd_blocks[selected]
    output = (
        args.output.resolve()
        if args.output
        else result_dir / f"poiseuille_velocity_block{selected + 1:03d}.svg"
    )
    render(
        result_dir,
        output,
        args.title,
        md_block,
        dpd_block,
        selected,
        len(md_blocks),
        args.dpd_length_scale,
        args.dpd_velocity_scale,
        args.lower_surface,
        args.upper_surface,
        args.body_force,
        args.fluid_viscosity,
    )
  except (OSError, ValueError) as exc:
    raise SystemExit(f"error: {exc}") from exc
  print(output)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
