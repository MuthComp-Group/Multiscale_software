# Multiscale Simulation Software

This repository contains LAMMPS-based dissipative particle dynamics (DPD),
molecular dynamics (MD), and smoothed particle hydrodynamics (SPH) coupling
workflows. The coupling implementation uses MUI through the local
`fix mui/multiscale` LAMMPS fix.

## Repository layout

- `lammps/` — bundled LAMMPS source tree and local multiscale coupling fix.
- `md_dpd_coupling/` — bulk CPU-MD/GPU-DPD calibration workflow.
- `md_dpd_couette/` — CPU-MD/GPU-DPD Couette-flow workflow.
- `md_dpd_poiseuille/` — CPU-MD/GPU-DPD pressure-gradient workflow.
- `sph_sph_coupling/` — CPU-SPH/GPU-SPH ideal-line preservation workflow.
- `dpd_coupling/` — legacy DPD-DPD coupling example, when present.
- `sim/` — standalone DPD benchmarks, when present.
- `example_couette/` and `md_couette/` — standalone example cases.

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

Check machine-specific CUDA settings before using `sim/remake.sh`,
`remake.sh`, or `remake_cluster.sh`.

## Run workflows

Run a short CPU-only smoke test for the bulk coupling case:

```bash
DPD_DEVICE=cpu CYCLES=2 OUTPUT_DIR=results/smoke_cpu \
  bash md_dpd_coupling/run.sh
```

Run the default Couette case:

```bash
OUTPUT_DIR=results/couette_atom_gpu bash md_dpd_couette/run.sh
```

Run the Poiseuille reference protocol:

```bash
MD_RANKS=4 EQUIL_CYCLES=1000 WARMUP_CYCLES=4000 CYCLES=2000 \
  OUTPUT_DIR=results/poiseuille_reference bash md_dpd_poiseuille/run.sh
```

Run the SPH ideal-line case:

```bash
bash sph_sph_coupling/build.sh
bash sph_sph_coupling/run.sh
```

Each workflow README documents its geometry, ownership split, coupling map,
physical parameters, and acceptance criteria.

## Analyze retained results

Analyzers use only the Python standard library unless noted by a workflow.
Regenerate and check retained reports with commands such as:

```bash
python md_dpd_couette/analyze.py \
  md_dpd_couette/results/CASE --write --check

python md_dpd_poiseuille/analyze.py \
  md_dpd_poiseuille/results/CASE --write --check

python md_dpd_coupling/analyze.py \
  md_dpd_coupling/results/CASE --write
```

For the SPH case, regenerate the direct profile plot with:

```bash
python sph_sph_coupling/plot_profile.py \
  sph_sph_coupling/results/ideal_line
```

Inspect the retained peer logs and coupling log for exchange counts, dangerous
builds, lost atoms, numerical errors, and the expected pair style or GPU
device selection before treating a result as validation evidence.

## Development notes

Keep local changes to the bundled LAMMPS tree narrow. Use
`fix mui/multiscale` for new coupling work and preserve the shared-coordinate
and shared-time mapping conventions documented in `AGENTS.md` and the workflow
READMEs. Do not commit `lammps/build/`, `lammps/build_kk/`, or transient
simulation output.
