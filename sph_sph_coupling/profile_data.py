"""Read and bin LAMMPS SPH velocity output for the SPH Couette case."""

from __future__ import annotations

import math
from pathlib import Path


BIN_WIDTH = 2.0
LOWER_SURFACE = 2.0
UPPER_SURFACE = 98.0
INTERFACE = 25.0
WALL_VELOCITY = 1.0

DumpRow = tuple[float, float, float, float]
DumpFrame = tuple[int, list[DumpRow]]


def read_dump(path: Path) -> list[DumpFrame]:
    """Read z, vx, density, and weight from a LAMMPS velocity file."""
    text = path.read_text()
    if text.startswith("# Chunk-averaged data"):
        return read_chunk_profile(path, text)

    lines = iter(text.splitlines())
    frames: list[DumpFrame] = []
    while True:
        try:
            marker = next(lines)
        except StopIteration:
            break
        if marker != "ITEM: TIMESTEP":
            raise ValueError(f"expected TIMESTEP marker in {path}, got {marker!r}")
        step = int(next(lines))
        if next(lines) != "ITEM: NUMBER OF ATOMS":
            raise ValueError(f"missing atom-count marker in {path}")
        atom_count = int(next(lines))
        bounds_header = next(lines)
        if not bounds_header.startswith("ITEM: BOX BOUNDS"):
            raise ValueError(f"missing box bounds in {path}")
        for _ in range(3):
            next(lines)
        atom_header = next(lines).split()
        if atom_header[:2] != ["ITEM:", "ATOMS"]:
            raise ValueError(f"missing atom header in {path}")
        columns = atom_header[2:]
        try:
            z_index = columns.index("z")
            vx_index = columns.index("vx")
            rho_index = columns.index("c_rho_atom")
        except ValueError as exc:
            raise ValueError(f"{path} must contain z, vx, and c_rho_atom") from exc
        rows: list[DumpRow] = []
        for _ in range(atom_count):
            fields = next(lines).split()
            values = (
                float(fields[z_index]),
                float(fields[vx_index]),
                float(fields[rho_index]),
                1.0,
            )
            if not all(math.isfinite(value) for value in values):
                raise ValueError(f"non-finite particle value in {path}")
            rows.append(values)
        frames.append((step, rows))
    if not frames:
        raise ValueError(f"no dump frames in {path}")
    return frames


def read_chunk_profile(path: Path, text: str) -> list[DumpFrame]:
    """Read the direct output of ``fix ave/chunk``."""
    lines = iter(text.splitlines())
    frames: list[DumpFrame] = []
    for line in lines:
        if not line or line.startswith("#"):
            continue
        header = line.split()
        if len(header) != 3:
            raise ValueError(f"malformed profile header in {path}: {line}")
        step, chunk_count = int(header[0]), int(header[1])
        rows: list[DumpRow] = []
        for _ in range(chunk_count):
            fields = next(lines).split()
            if len(fields) != 5:
                raise ValueError(f"malformed profile row in {path}")
            z, weight, velocity, density = map(float, fields[1:])
            values = (z, velocity, density, weight)
            if not all(math.isfinite(value) for value in values):
                raise ValueError(f"non-finite profile value in {path}")
            if weight > 0.0:
                rows.append(values)
        frames.append((step, rows))
    if not frames:
        raise ValueError(f"no profile frames in {path}")
    return frames


def bin_frame(frame: DumpFrame) -> list[dict[str, float]]:
    """Bin particles from one custom dump frame; never re-bin chunk output."""
    sums: dict[int, list[float]] = {}
    for z, velocity, density, weight in frame[1]:
        index = math.floor(z / BIN_WIDTH)
        values = sums.setdefault(index, [0.0, 0.0, 0.0])
        values[0] += weight * velocity
        values[1] += weight * density
        values[2] += weight
    return [
        {
            "z": (index + 0.5) * BIN_WIDTH,
            "velocity": values[0] / values[2],
            "density": values[1] / values[2],
            "weight": values[2],
        }
        for index, values in sorted(sums.items())
        if values[2] > 0.0
    ]


def read_profiles(path: Path) -> list[tuple[int, list[dict[str, float]]]]:
    """Keep chunk centers and bin averages exactly as written by LAMMPS."""
    with path.open() as stream:
        is_chunk = stream.readline().startswith("# Chunk-averaged data")
    frames = read_dump(path)
    if is_chunk:
        return [
            (step, [
                {"z": z, "velocity": velocity, "density": density, "weight": weight}
                for z, velocity, density, weight in rows
            ])
            for step, rows in frames
        ]
    return [(frame[0], bin_frame(frame)) for frame in frames]


def compose_profile(
    cpu: list[dict[str, float]], gpu: list[dict[str, float]]
) -> list[dict[str, float | str]]:
    profile: list[dict[str, float | str]] = []
    profile.extend(
        {**row, "source": "CPU"}
        for row in cpu
        if LOWER_SURFACE <= row["z"] <= INTERFACE
    )
    profile.extend(
        {**row, "source": "GPU"}
        for row in gpu
        if INTERFACE < row["z"] <= UPPER_SURFACE
    )
    profile.sort(key=lambda row: float(row["z"]))
    if len(profile) < 3:
        raise ValueError("stitched dump profile has too few populated bins")
    return profile

