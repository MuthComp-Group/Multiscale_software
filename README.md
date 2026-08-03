# Multiscale Simulation Software

This repository contains LAMMPS-based dissipative particle dynamics (DPD),
molecular dynamics (MD), and smoothed particle hydrodynamics (SPH) coupling
workflows. The coupling implementation uses MUI through the local
`fix mui/multiscale` LAMMPS fix.

## Repository layout

- `lammps/` — bundled LAMMPS source tree and local multiscale coupling fix.
- `example_couette/` — CPU-MD/GPU-DPD Couette-flow workflow.
- `sph_sph_coupling/` — CPU-SPH/GPU-SPH ideal-line preservation workflow.

- `example_couette/` — CPU-MD/GPU-DPD Couette-flow workflow.

Build directories and generated logs, profiles, and analysis outputs are local
artifacts and are not intended to be committed.

## Requirements

The workflows require a C++ compiler, CMake, MPI, Python 3, and a working
LAMMPS build. GPU workflows additionally require a CUDA-capable toolchain and
the appropriate LAMMPS GPU or Kokkos configuration for the machine.

## Build LAMMPS

Configure and build the CPU executable:

```bash
cmake -S lammps/cmake -B lammps/build \
  -D PKG_MOLECULE=on \
  -D CMAKE_BUILD_TYPE=Release \
  -D CMAKE_CXX_COMPILER=mpicxx
cmake --build lammps/build -j "$(nproc)"
```

If a Kokkos/CUDA build has already been configured, rebuild it with:

```bash
cmake --build lammps/build_kk -j "$(nproc)"
```

Check machine-specific CUDA settings before using `build.sh`.

## Run workflows

Run the SPH ideal-line case:

```bash
bash sph_sph_coupling/build.sh
bash sph_sph_coupling/run.sh
```

Each workflow README documents its geometry, ownership split, coupling map,
physical parameters, and acceptance criteria.

## Development notes

Keep local changes to the bundled LAMMPS tree narrow. Use
`fix mui/multiscale` for new coupling work and preserve the shared-coordinate
and shared-time mapping conventions documented in `AGENTS.md` and the workflow
READMEs. Do not commit `lammps/build/`, `lammps/build_kk/`, or transient
simulation output.
