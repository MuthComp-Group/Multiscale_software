# Repository Guidelines

## Project Structure & Module Organization

This is a LAMMPS-based DPD and multiscale workspace. `lammps/` is the bundled
upstream distribution; keep local changes narrow. `sim/` holds standalone
benchmarks, `dpd_coupling/` is the legacy example, `md_dpd_coupling/` is the
bulk CPU-MD/GPU-DPD calibration workflow, `md_dpd_couette/` is the
CPU-MD/GPU-DPD Couette workflow, `md_dpd_poiseuille/` is the corresponding
pressure-gradient workflow, and `sph_sph_coupling/` is the fixed
CPU-SPH/CUDA-SPH ideal-line preservation workflow. Coupling code is
`lammps/src/fix_mui_multiscale.{h,cpp}` and its command documentation is
`lammps/doc/src/fix_mui_multiscale.rst`. Each current workflow includes
`run.sh`, `analyze.py`, and retained evidence in its own `results/` directory.

## Build, Test, and Development Commands

- `cmake -S lammps/cmake -B lammps/build -D PKG_MOLECULE=on -D CMAKE_BUILD_TYPE=Release -D CMAKE_CXX_COMPILER=mpicxx`: configure CPU/MPI.
- `cmake --build lammps/build -j "$(nproc)"`: build the CPU executable.
- `cmake --build lammps/build_kk -j "$(nproc)"`: rebuild the configured
  Kokkos/CUDA executable.
- `bash sim/remake.sh`: rebuild both targets; check machine-specific CUDA
  settings first.
- `bash sim/run_benchmark.sh`: run standalone DPD benchmarks.
- `bash dpd_coupling/run.sh`: run legacy DPD-DPD coupling.
- `bash md_dpd_coupling/run.sh`: run the default bulk CPU-MD/GPU-DPD case.
- `DPD_DEVICE=cpu CYCLES=2 OUTPUT_DIR=results/smoke_cpu bash md_dpd_coupling/run.sh`: run and retain a CPU-only smoke test.
- `python md_dpd_coupling/analyze.py md_dpd_coupling/results/CASE --write`:
  regenerate a retained case's `analysis.md` and `analysis.json`.
- `OUTPUT_DIR=results/couette_atom_gpu bash md_dpd_couette/run.sh`: run the
  default lower-quarter CPU-MD/upper-three-quarters GPU-DPD Couette case.
- `DPD_DEVICE=cpu WARMUP_CYCLES=0 CYCLES=5 PROFILE_SAMPLES=1 ANALYZE_CHECK=no OUTPUT_DIR=results/smoke_cpu bash md_dpd_couette/run.sh`:
  run a short CPU-only Couette protocol test.
- `python md_dpd_couette/analyze.py md_dpd_couette/results/CASE --write --check`:
  regenerate and enforce a Couette case's velocity acceptance report.
- `MD_RANKS=4 EQUIL_CYCLES=1000 WARMUP_CYCLES=4000 CYCLES=2000 OUTPUT_DIR=results/poiseuille_wall_profile_gpu_reference bash md_dpd_poiseuille/run.sh`: run the retained Poiseuille protocol.
- `python md_dpd_poiseuille/analyze.py md_dpd_poiseuille/results/CASE --write --check`: regenerate and enforce its parabolic-profile report.
- `bash sph_sph_coupling/build.sh`: build the SPH and CUDA GPU-package executable.
- `bash sph_sph_coupling/run.sh`: run the fixed ideal-line CPU-SPH/GPU-SPH case.
- `python sph_sph_coupling/plot_profile.py sph_sph_coupling/results/ideal_line`:
  regenerate the SVG directly from the paired velocity files.

The bulk launcher defaults to `GEOMETRY=bulk`; `GEOMETRY=wall` is the historical
protocol case. Use `EQUIL_CYCLES` for an uncoupled equilibration stage and set
`OUTPUT_DIR=results/<case>` for any bulk result that must be preserved. The
Couette launcher has no `GEOMETRY` switch; its default shared channel is
documented in `md_dpd_couette/README.md` and uses `WARMUP_CYCLES` for coupled
flow development before the production window. The Poiseuille launcher uses the same
ownership/map geometry and adds a stationary-wall body-force protocol documented
in `md_dpd_poiseuille/README.md`.

The SPH launcher intentionally exposes only `CPU_RANKS`, `GPU_RANKS`,
`LAMMPS_GPU_BIN`, and `OUTPUT_DIR`; physical and coupling settings live in
`in.cpu` and `in.gpu`. As of 2026-07-30, those inputs write two
`fix ave/chunk` blocks to files named `velocity_*.dump`, while `analyze.py`
still requires five analysis frames and four steady frames. The direct plot is
current; do not cite the older `analysis.md` as validation of the two-block run
until that frame-count mismatch is resolved.

## Coding Style & Naming Conventions

Follow nearby style. LAMMPS C++ uses 2-space indentation, no tabs, and a
100-column limit. Name inputs `in.<case>` and logs `log*.lammps`. Use Bash with
`set -euo pipefail` and script-relative paths. Keep the analyzer compatible
with the Python standard library; check it with `python -m py_compile md_dpd_coupling/analyze.py`.
Apply the same standard-library constraint and compile check to
`md_dpd_couette/analyze.py` and `md_dpd_poiseuille/analyze.py`. Check `sph_sph_coupling/analyze.py`, `profile_data.py`, and
`plot_profile.py` with the same standard-library `py_compile` check.

## Multiscale Coupling Rules

Do not extend or modify the scaling branches in the legacy `fix_mui_*` files;
use `fix mui/multiscale`. Keep its public interface compact: one positional
cadence plus grouped `scale`, `offset`, `exchange`, `mode`, `radius`, and
`relax` options. Each solver maps local quantities into a shared MUI frame.
Preserve `x_shared=lscale*x_local+offset`,
`t_shared=tscale*t_local+toffset`, and the derived
`period=every*dt*tscale`. Keep vector components, regions, and derived coupling
periods consistent between peers; field tags use the fixed `mui_ms` prefix.

In `mode mean`, velocity receive applies one uniform shift based on the
MPI-wide receive-region mean. It changes the region COM velocity while
preserving per-particle thermal deviations; do not turn it back into per-atom
relaxation. Received force is a per-particle coupling-period impulse, not
traction or an automatically conservative interface force. Distinguish mapped
per-particle force from matched acceleration when particle masses differ.
`SAMPLE_RADIUS` is effectively degenerate in mean mode because each peer sends
one fixed-point sample.

## SPH Coupling Rules

LAMMPS SPH has no Kokkos implementation in this tree. The upper SPH peer uses
the separate CUDA `GPU` package through `pair_style sph/taitwater/gpu`; pair
force work is accelerated, while `fix sph` integration and
`fix mui/multiscale` execute on the host. Do not describe this as Kokkos or as a
fully device-resident timestep.

The fixed SPH case uses the identity MUI map, shared ownership split `z=25`,
CPU push/GPU receive `[20,24]`, and GPU push/CPU receive `[26,30]`. The
current inputs use `mode atom`, `radius 2.4`, `vrelax=1`, `dt=0.002`, and
`every=10`. Both fluids are initialized to `u_x=(z-2)/96`; the result tests
preservation of an ideal Couette line, not spontaneous flow development from
rest. Keep that distinction explicit.

The files `velocity_cpu.dump` and `velocity_gpu.dump` currently contain
`fix ave/chunk` tables despite their suffix. `plot_profile.py` reads them
directly, accepts true custom dumps too, averages up to five available paired
frames, and does not use `analysis.json` or the derived CSV.

## Testing Guidelines

Build both `lammps/build` and `lammps/build_kk` after C++ changes. Exercise
`mean` and `atom` modes on CPU, including `EQUIL_CYCLES` and `PROFILES=no`.
Run GPU smoke tests with `FIELDS=both`, then force-only tests in both modes;
force receive still needs the Kokkos velocity data mask because the impulse is
applied as a velocity increment.

Inspect the retained `md.log`, `dpd.log`, and `coupling.log` for MUI errors,
lost atoms, NaNs, dangerous builds, correct exchange counts, Kokkos style
selection, and stable thermodynamic output. Confirm GPU runs report
`pair dpd/kk` and a `kokkos_device` neighbor list. The known Kokkos
atomic-style border-communication fallback is independent of MUI and is
documented in the applicable workflow README.

For SPH, inspect `cpu.log`, `gpu.log`, and `coupling.log` for zero dangerous
builds, correct exchange counts, and healthy density. Confirm the GPU log uses
`sph/taitwater/gpu`, while `coupling.log` reports `Using acceleration for
sph_taitwater` and an NVIDIA device. Regenerate `couette_velocity.svg` directly
from the two velocity files and record how many frames it averaged.

For physical calibration, start with `GEOMETRY=bulk`, an uncoupled
equilibration, zero external drive, and velocity exchange without force
feedback. Use `analyze.py` to compare mapped velocity, mass density,
temperature, and pressure across peer slabs. Do not use the historical wall
case or pre-correction mean-mode logs as calibration evidence.

For Couette validation, keep the reported ownership split at shared `z=25`
separate from the computational overlap: MD spans shared `z=[0,40]` and DPD
maps onto `z=[10,100]`. Follow domain authority when defining MUI regions: MD
push `[20,24]` maps to DPD-local receive `[10,12]`, while DPD-local push
`[13,15]` maps to MD receive `[26,30]`. The interface must remain between the
slabs. The default map is `L=2`, `T=2`, and `M=8/3`; `vscale=1`, `fscale=4/3`,
and both cadences map to period 0.05. Use `MODE=atom`, `VRELAX=0.10`, and DPD
`gamma=4.5`. Keep the analytic reservoirs outside reported ownership: MD
shared `z=[25,40]` prevents zhi recirculation, while DPD-local `[5,10]` stops
at its MUI receive boundary. A production reference must pass maximum
directional mean and pointwise checks, smoothed-slope and ownership-stitch
checks, log health, expected exchange count, and the numerical ideal-profile
gates. Evaluate the ideal fluid line between the particle-wall surfaces at
shared `z=2` and `z=98`; passing it validates this configured protocol but is
not independent proof of constitutively identical MD/DPD transport.

For Poiseuille validation, retain the same ownership, overlap, scale map, and
directional slabs. Use `MODE=atom`, `VRELAX=1`, DPD `gamma=4.5`, body force
0.002, and nominal viscosity 0.7155. The lower MD z=[2,3.5] fluid layer needs a
uniform COM relaxation toward its analytic mean because the streaming-biased
Langevin thermostat does not constrain mean tangential slip. Evaluate
`u_x=f(z-2)(98-z)/(2 nu)`, average all completed latter-half production blocks,
and enforce RMSE/max gates 0.10/0.15. Report fitted MD and DPD curvatures; an
ideal-profile pass is not proof of equal constitutive viscosity.

## Results and Performance Profiling

Top-level workflow logs and profiles are overwriteable scratch outputs. The
source of truth is a named directory below `md_dpd_coupling/results/`,
`md_dpd_couette/results/`, `md_dpd_poiseuille/results/`, or
`sph_sph_coupling/results/` containing `run-config.txt`, peer logs, coupling
logs, and, when enabled, profiles and analyzer reports. Preserve only
intentional reference runs.

For timing, use `PROFILES=no`, sparse thermo output, and zero drive so the
launcher omits the otherwise inactive `addforce` fix. Compare the slower peer's
loop time, exchange count, and five cumulative `fix mui/multiscale` phase
timers. Treat barrier imbalance as peer waiting rather than MUI compute time.
Profile output, especially `fix ave/chunk` on large systems, can materially
perturb timings.

## Commit & Pull Request Guidelines

This checkout has broad ignore rules and no tracked-file evidence, so do not
rely on `git status` or `git diff` to discover the implementation state.
Inspect the actual files and retained run configurations and logs. If changes
are exported to a normal Git repository, use concise, imperative messages with
a scope, for example `sim: add DPD Kokkos smoke input`. Pull requests should
describe the changed simulation or code path, list exact build/test commands,
include key log excerpts, and note hardware or scheduler assumptions. Avoid
large generated outputs unless they are intentional reference logs.

## Security & Configuration Tips

Do not hard-code cluster-only module paths, private scratch directories, or
machine-specific CUDA settings without comments. Keep SLURM and MPI settings
adjustable, and document local overrides instead of baking them into shared
scripts.
