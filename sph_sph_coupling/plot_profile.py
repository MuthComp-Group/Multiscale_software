#!/usr/bin/env python3
"""Render the SPH Couette profile directly from LAMMPS velocity files."""

from __future__ import annotations

import argparse
import html

from profile_data import (
    INTERFACE,
    LOWER_SURFACE,
    UPPER_SURFACE,
    WALL_VELOCITY,
    compose_profile,
    read_profiles,
)
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("case_dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--block", type=int, help="One-based paired block (default: latest)")
    parser.add_argument("--list-blocks", action="store_true")
    return parser.parse_args()


def text(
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
    rows: list[dict[str, float | str]],
    x_map,
    y_map,
    css: str,
) -> str:
    points = " ".join(
        f"{x_map(float(row['velocity'])):.2f},{y_map(float(row['z'])):.2f}"
        for row in rows
    )
    return f'<polyline class="{css}" points="{points}" />'


def render(case_dir: Path, output: Path, title: str | None, block: int | None = None,
           list_blocks: bool = False) -> None:
    cpu_frames = read_profiles(case_dir / "velocity_cpu.dump")
    gpu_frames = read_profiles(case_dir / "velocity_gpu.dump")
    if len(cpu_frames) != len(gpu_frames):
        raise ValueError("CPU and GPU files must contain the same number of blocks")
    for cpu, gpu in zip(cpu_frames, gpu_frames):
        if cpu[0] != gpu[0]:
            raise ValueError("CPU and GPU timesteps must match for the identity time map")
    if list_blocks:
        print("block cpu_step gpu_step")
        for index, (cpu, gpu) in enumerate(zip(cpu_frames, gpu_frames), 1):
            print(index, cpu[0], gpu[0])
        return
    selected = len(cpu_frames) if block is None else block
    if not 1 <= selected <= len(cpu_frames):
        raise ValueError(f"block must be between 1 and {len(cpu_frames)}")
    cpu_step, cpu_profile = cpu_frames[selected - 1]
    gpu_step, gpu_profile = gpu_frames[selected - 1]
    profile = compose_profile(cpu_profile, gpu_profile)
    lower_surface = LOWER_SURFACE
    upper_surface = UPPER_SURFACE
    wall_velocity = WALL_VELOCITY
    interface = INTERFACE
    channel_lo = 0.0
    channel_hi = 100.0

    cpu_rows = [row for row in profile if row["source"] == "CPU"]
    gpu_rows = [row for row in profile if row["source"] == "GPU"]

    velocities = [float(row["velocity"]) for row in profile] + [0.0, wall_velocity]
    data_span = max(max(velocities) - min(velocities), abs(wall_velocity), 1.0e-6)
    x_min = min(velocities) - 0.10 * data_span
    x_max = max(velocities) + 0.10 * data_span
    width, height = 1080, 800
    plot_x, plot_y, plot_w, plot_h = 105.0, 150.0, 850.0, 540.0

    def x_map(value: float) -> float:
        return plot_x + plot_w * (value - x_min) / (x_max - x_min)

    def y_map(value: float) -> float:
        return plot_y + plot_h * (channel_hi - value) / (channel_hi - channel_lo)

    display_title = title or f"CPU-SPH/GPU-SPH Couette: {case_dir.name}"
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}">'
        ),
        """<style>
text { font-family: Inter, DejaVu Sans, sans-serif; fill: #172033; }
.title { font-size: 23px; font-weight: 700; }
.subtitle { font-size: 13px; fill: #4b5563; }
.tick { font-size: 12px; fill: #4b5563; }
.axis-label { font-size: 15px; font-weight: 600; }
.grid { stroke: #d8dee8; stroke-width: 1; }
.frame { fill: none; stroke: #758195; stroke-width: 1.3; }
.cpu { fill: none; stroke: #1769aa; stroke-width: 3; }
.gpu { fill: none; stroke: #e06b22; stroke-width: 3; }
.ideal { fill: none; stroke: #394150; stroke-width: 2; stroke-dasharray: 9 7; }
.interface { stroke: #7c3aed; stroke-width: 1.5; stroke-dasharray: 4 5; }
.wall { fill: #d6d9df; opacity: 0.65; }
.legend { font-size: 13px; }
</style>""",
        f'<rect width="{width}" height="{height}" fill="#ffffff" />',
        text(width / 2, 42, display_title, anchor="middle", css="title"),
        text(
            width / 2,
            70,
            (
                f"Raw LAMMPS block {selected}/{len(cpu_frames)}; "
                f"CPU step {cpu_step}; GPU step {gpu_step}"
            ),
            anchor="middle",
            css="subtitle",
        ),
        (
            f'<rect class="wall" x="{plot_x}" y="{y_map(lower_surface):.2f}" '
            f'width="{plot_w}" height="{y_map(channel_lo)-y_map(lower_surface):.2f}" />'
        ),
        (
            f'<rect class="wall" x="{plot_x}" y="{y_map(channel_hi):.2f}" '
            f'width="{plot_w}" height="{y_map(upper_surface)-y_map(channel_hi):.2f}" />'
        ),
    ]

    for index in range(6):
        z_value = channel_lo + index * (channel_hi - channel_lo) / 5
        y_value = y_map(z_value)
        lines.extend(
            [
                f'<line class="grid" x1="{plot_x}" y1="{y_value:.2f}" '
                f'x2="{plot_x + plot_w}" y2="{y_value:.2f}" />',
                text(plot_x - 12, y_value + 4, f"{z_value:g}", anchor="end", css="tick"),
            ]
        )
    for index in range(6):
        velocity = x_min + index * (x_max - x_min) / 5
        x_value = x_map(velocity)
        lines.extend(
            [
                f'<line class="grid" x1="{x_value:.2f}" y1="{plot_y}" '
                f'x2="{x_value:.2f}" y2="{plot_y + plot_h}" />',
                text(x_value, plot_y + plot_h + 22, f"{velocity:.3g}", anchor="middle", css="tick"),
            ]
        )

    ideal_rows = [
        {"z": lower_surface, "velocity": 0.0},
        {"z": upper_surface, "velocity": wall_velocity},
    ]
    lines.extend(
        [
            '<g clip-path="url(#clip)">',
            polyline(ideal_rows, x_map, y_map, "ideal"),
            polyline(cpu_rows, x_map, y_map, "cpu"),
            polyline(gpu_rows, x_map, y_map, "gpu"),
            "</g>",
        ]
    )
    interface_y = y_map(interface)
    lines.extend(
        [
            '<defs><clipPath id="clip">'
            f'<rect x="{plot_x}" y="{plot_y}" width="{plot_w}" height="{plot_h}" />'
            "</clipPath></defs>",
            f'<line class="interface" x1="{plot_x}" y1="{interface_y:.2f}" '
            f'x2="{plot_x + plot_w}" y2="{interface_y:.2f}" />',
            text(plot_x + plot_w - 8, interface_y - 7, f"ownership z={interface:g}", anchor="end", css="tick"),
            f'<rect class="frame" x="{plot_x}" y="{plot_y}" width="{plot_w}" height="{plot_h}" />',
            text(plot_x + plot_w / 2, height - 50, "streamwise velocity uₓ", anchor="middle", css="axis-label"),
            text(30, plot_y + plot_h / 2, "shared z", anchor="middle", css="axis-label", transform=f"rotate(-90 30 {plot_y + plot_h / 2:.2f})"),
        ]
    )

    legend_y = 125
    legend = [
        (plot_x, "#1769aa", "CPU SPH ownership", False),
        (plot_x + 220, "#e06b22", "GPU SPH ownership", False),
        (plot_x + 440, "#394150", "ideal Couette line", True),
    ]
    for x_value, color, label, dashed in legend:
        dash = ' stroke-dasharray="8 6"' if dashed else ""
        lines.append(
            f'<line x1="{x_value}" y1="{legend_y}" x2="{x_value + 34}" '
            f'y2="{legend_y}" stroke="{color}" stroke-width="3"{dash} />'
        )
        lines.append(text(x_value + 42, legend_y + 5, label, css="legend"))
    lines.append("</svg>")
    output.write_text("\n".join(lines) + "\n")


def main() -> int:
    args = parse_args()
    case_dir = args.case_dir.resolve()
    output = args.output or case_dir / "couette_velocity.svg"
    try:
        render(case_dir, output, args.title, args.block, args.list_blocks)
    except (OSError, ValueError, StopIteration) as exc:
        raise SystemExit(f"Cannot plot raw profile: {exc}") from exc
    if not args.list_blocks:
        print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
