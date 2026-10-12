#!/usr/bin/env python3
"""Plot the vx(z) velocity profile from a pure-MD Couette run.

Reads ``run-config.txt`` and ``velocity_profile.out`` from a result
directory (as written by ``run.sh``) and renders a dependency-free SVG
with the time-averaged simulation profile against the ideal linear
Couette line. Standard library only.
"""

from __future__ import annotations

import argparse
import html
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProfileRow:
  z: float
  count: float
  velocity: float


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument(
      "result_dir", type=Path, help="Directory with run-config.txt and velocity_profile.out"
  )
  parser.add_argument("--output", type=Path, help="Output SVG (default: RESULT_DIR/couette_velocity.svg)")
  parser.add_argument("--title", help="Figure title (default: result directory name)")
  return parser.parse_args()


def read_config(path: Path) -> dict[str, str]:
  if not path.is_file():
    raise ValueError(f"Configuration does not exist: {path}")
  config: dict[str, str] = {}
  for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
    text = line.strip()
    if not text or text.startswith("#"):
      continue
    if "=" not in text:
      raise ValueError(f"Malformed configuration line {line_number} in {path}")
    key, value = text.split("=", 1)
    config[key.strip()] = value.strip()
  return config


def config_number(config: dict[str, str], key: str, default: float) -> float:
  value = config.get(key)
  if value is None:
    return default
  number = float(value)
  if not math.isfinite(number):
    raise ValueError(f"Non-finite {key} in run-config.txt: {value!r}")
  return number


def finite(value: str, field: str, path: Path) -> float:
  try:
    number = float(value)
  except ValueError as exc:
    raise ValueError(f"Invalid {field} value in {path}: {value!r}") from exc
  if not math.isfinite(number):
    raise ValueError(f"Non-finite {field} value in {path}: {value!r}")
  return number


def read_blocks(path: Path) -> list[tuple[int, list[ProfileRow]]]:
  if not path.is_file():
    raise ValueError(f"Profile file does not exist: {path}")
  lines = path.read_text(encoding="utf-8").splitlines()
  blocks: list[tuple[int, list[ProfileRow]]] = []
  index = 0
  while index < len(lines):
    line = lines[index].strip()
    index += 1
    if not line or line.startswith("#"):
      continue
    header = line.split()
    if len(header) != 3:
      raise ValueError(f"Malformed profile block header in {path}: {line}")
    step = int(header[0])
    chunk_count = int(header[1])
    finite(header[2], "total count", path)
    if chunk_count <= 0:
      raise ValueError(f"Non-positive chunk count in {path}: {line}")

    rows: list[ProfileRow] = []
    for _ in range(chunk_count):
      if index >= len(lines):
        raise ValueError(f"Truncated profile block at timestep {step} in {path}")
      fields = lines[index].split()
      index += 1
      if len(fields) < 4:
        raise ValueError(f"Malformed profile row in {path}: {' '.join(fields)}")
      coordinate = finite(fields[1], "coordinate", path)
      count = finite(fields[2], "count", path)
      velocity = finite(fields[3], "velocity", path)
      if count < 0.0:
        raise ValueError(f"Negative profile count in {path}: {' '.join(fields)}")
      rows.append(ProfileRow(coordinate, count, velocity))
    blocks.append((step, rows))

  if not blocks:
    raise ValueError(f"No profile blocks in {path}")
  return blocks


def average_blocks(blocks: list[tuple[int, list[ProfileRow]]]) -> list[ProfileRow]:
  """Count-weighted average of vx over every recorded block.

  ``fix profile`` (in.couette) is only defined after warmup ends, so every
  block already written to velocity_profile.out is a production-phase sample;
  none need to be discarded as a leftover transient.
  """
  totals: dict[float, list[float]] = {}
  for _, rows in blocks:
    for row in rows:
      weighted_count, weighted_velocity = totals.setdefault(row.z, [0.0, 0.0])
      totals[row.z][0] = weighted_count + row.count
      totals[row.z][1] = weighted_velocity + row.count * row.velocity

  averaged = [
      ProfileRow(z, count, (velocity / count) if count > 0.0 else 0.0)
      for z, (count, velocity) in totals.items()
  ]
  return sorted(averaged, key=lambda row: row.z)


def fmt(value: float) -> str:
  return f"{value:.6g}"


def svg_text(x: float, y: float, value: str, *, anchor: str = "start", css: str = "", transform: str = "") -> str:
  attributes = f' x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}"'
  if css:
    attributes += f' class="{css}"'
  if transform:
    attributes += f' transform="{transform}"'
  return f"<text{attributes}>{html.escape(value)}</text>"


def render(
    result_dir: Path,
    output: Path,
    title: str | None,
    config: dict[str, str],
    rows: list[ProfileRow],
) -> None:
  zlo = config_number(config, "zlo", 0.0)
  zhi = config_number(config, "zhi", 30.0)
  lower_surface = config_number(config, "lower_surface", zlo + 2.0)
  upper_surface = config_number(config, "upper_surface", zhi - 2.0)
  wall_velocity = config_number(config, "wall_velocity", 1.0)

  if zhi <= zlo:
    raise ValueError("zhi must exceed zlo")
  if upper_surface <= lower_surface:
    raise ValueError("Wall layers leave no fluid region")

  populated = [row for row in rows if row.count > 0.0]
  if len(populated) < 2:
    raise ValueError("Averaged profile must contain at least two populated bins")

  velocities = [row.velocity for row in populated] + [0.0, wall_velocity]
  data_min, data_max = min(velocities), max(velocities)
  span = max(data_max - data_min, abs(wall_velocity), 1.0e-6)
  velocity_min = data_min - 0.08 * span
  velocity_max = data_max + 0.08 * span

  width, height = 860, 700
  plot_x, plot_y, plot_w, plot_h = 95.0, 100.0, 700.0, 500.0

  def x_map(value: float) -> float:
    return plot_x + plot_w * (value - velocity_min) / (velocity_max - velocity_min)

  def y_map(value: float) -> float:
    return plot_y + plot_h * (zhi - value) / (zhi - zlo)

  display_title = title or result_dir.name

  parts = [
      f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
      f'viewBox="0 0 {width} {height}" role="img">',
      f"<title>{html.escape(display_title)}</title>",
      """<style>
text { font-family: DejaVu Sans, Arial, sans-serif; fill: #243142; font-size: 13px; }
.title { font-size: 21px; font-weight: 700; }
.subtitle { font-size: 12px; fill: #607086; }
.axis-label { font-size: 14px; font-weight: 600; }
.tick { font-size: 11px; fill: #64748b; }
.grid { stroke: #dce3eb; stroke-width: 1; }
.frame { fill: none; stroke: #6b7889; stroke-width: 1.2; }
.raw { fill: none; stroke: #1976b9; stroke-width: 2.1; stroke-linejoin: round; }
.ideal { fill: none; stroke: #4b5563; stroke-width: 1.8; stroke-dasharray: 8 6; }
.legend { font-size: 12px; }
      </style>""",
      '<rect width="100%" height="100%" fill="#fbfcfe" />',
      svg_text(45, 36, display_title, css="title"),
      svg_text(45, 58, "Pure MD Couette flow, time-averaged over the full production run", css="subtitle"),
  ]

  # Wall shading.
  parts += [
      f'<rect x="{plot_x}" y="{y_map(zhi):.2f}" width="{plot_w}" '
      f'height="{y_map(upper_surface) - y_map(zhi):.2f}" fill="#cdd2d7" />',
      f'<rect x="{plot_x}" y="{y_map(lower_surface):.2f}" width="{plot_w}" '
      f'height="{y_map(zlo) - y_map(lower_surface):.2f}" fill="#cdd2d7" />',
  ]

  for index in range(11):
    z_value = zlo + (zhi - zlo) * index / 10.0
    y_value = y_map(z_value)
    parts += [
        f'<line class="grid" x1="{plot_x}" y1="{y_value:.2f}" x2="{plot_x + plot_w}" y2="{y_value:.2f}" />',
        svg_text(plot_x - 10, y_value + 4, fmt(z_value), anchor="end", css="tick"),
    ]
  for index in range(7):
    velocity = velocity_min + (velocity_max - velocity_min) * index / 6.0
    x_value = x_map(velocity)
    parts += [
        f'<line class="grid" x1="{x_value:.2f}" y1="{plot_y}" x2="{x_value:.2f}" y2="{plot_y + plot_h}" />',
        svg_text(x_value, plot_y + plot_h + 20, fmt(velocity), anchor="middle", css="tick"),
    ]

  ideal_rows = [ProfileRow(lower_surface, 1.0, 0.0), ProfileRow(upper_surface, 1.0, wall_velocity)]
  points = " ".join(f"{x_map(row.velocity):.2f},{y_map(row.z):.2f}" for row in ideal_rows)
  parts.append(f'<polyline class="ideal" points="{points}" />')

  points = " ".join(f"{x_map(row.velocity):.2f},{y_map(row.z):.2f}" for row in populated)
  parts.append(f'<polyline class="raw" points="{points}" />')
  for row in populated:
    parts.append(f'<circle cx="{x_map(row.velocity):.2f}" cy="{y_map(row.z):.2f}" r="3.2" fill="#1976b9" />')

  parts += [
      f'<rect class="frame" x="{plot_x}" y="{plot_y}" width="{plot_w}" height="{plot_h}" />',
      svg_text(plot_x + plot_w / 2.0, 668, "x velocity, u_x", anchor="middle", css="axis-label"),
      svg_text(
          25,
          plot_y + plot_h / 2.0,
          "z",
          anchor="middle",
          css="axis-label",
          transform=f"rotate(-90 25 {plot_y + plot_h / 2.0:.2f})",
      ),
  ]

  legend_y = 84.0
  legend = [(plot_x, "#1976b9", "MD chunk average", "solid"), (plot_x + 210, "#4b5563", "ideal linear profile", "dash")]
  for x_value, color, label, style in legend:
    dash = ' stroke-dasharray="7 5"' if style == "dash" else ""
    parts += [
        f'<line x1="{x_value}" y1="{legend_y - 4}" x2="{x_value + 25}" y2="{legend_y - 4}" '
        f'stroke="{color}" stroke-width="2.5"{dash} />',
        svg_text(x_value + 31, legend_y, label, css="legend"),
    ]

  parts.append("</svg>")
  output.parent.mkdir(parents=True, exist_ok=True)
  output.write_text("\n".join(parts) + "\n", encoding="utf-8")


def main() -> int:
  args = parse_args()
  result_dir = args.result_dir.resolve()
  try:
    config = read_config(result_dir / "run-config.txt")
    blocks = read_blocks(result_dir / "velocity_profile.out")
    rows = average_blocks(blocks)
    output = args.output.resolve() if args.output else result_dir / "couette_velocity.svg"
    render(result_dir, output, args.title, config, rows)
  except (OSError, ValueError) as exc:
    raise SystemExit(f"error: {exc}") from exc
  print(output)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
