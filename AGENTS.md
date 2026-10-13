# Repository Guidelines

## Project Structure & Module Organization

This is a LAMMPS-based DPD and multiscale workspace. `lammps/` is the bundled
upstream distribution; keep local changes narrow. `md_dpd_couette/` is the
CPU-MD/GPU-DPD Couette workflow and the reference implementation of the
closed-loop CPU-rank reallocation (segmented launcher, acceptance test,
controller hooks); `md_dpd_poiseuille/` is the corresponding pressure-gradient
workflow; `sph_sph_coupling/` is the fixed CPU-SPH/CUDA-SPH ideal-line
preservation workflow; `example_couette/` is an additional MD/DPD input set
with a cluster launcher. `mscouple/` is the software, a self-contained
directory that sits next to LAMMPS like MUI: the coupling fix
(`mscouple/src/fix_mui_multiscale.{h,cpp}`, doc
`mscouple/doc/fix_mui_multiscale.rst`, symlinked into `lammps/src` and
`lammps/doc/src` by `mscouple/install.py`) and the Python runtime
(`launch.py` command line, `manager.py`, `driver.py`, `controller.py`,
`monitor.py`, `allocation.py`, `elastic.py` for growing into idle SLURM
nodes through satellite jobs, tests in `mscouple/tests/`). Edit the fix in `mscouple/src`.
Top-level `autotune.py` is the offline probing baseline;
`REALLOCATION.md` is the plan and status. Each current
workflow includes `run.sh`, direct raw velocity plotters, and retained
evidence in `results/`. Plot one paired `fix ave/chunk` block, latest by
default. Preserve its bin averages without additional temporal averaging,
smoothing, fits, or scores.

## Build, Test, and Development Commands

- `cmake -S lammps/cmake -B lammps/build -D PKG_MOLECULE=on -D BUILD_SHARED_LIBS=on -D CMAKE_BUILD_TYPE=Release -D CMAKE_CXX_COMPILER=mpicxx`: configure CPU/MPI as a shared library plus executable.
- `cmake --build lammps/build -j "$(nproc)"`: build the CPU executable and `liblammps.so`.
- `SKIP_CPU=1 bash remake_cluster.sh`: configure and build the Kokkos/CUDA
  executable and library for this GPU, `lammps/build_kk_<arch>` (here
  `lammps/build_kk_ada89`, also `BUILD_SHARED_LIBS=on`), with
  `CMAKE_CXX_FLAGS_RELEASE` pinned to `-O3 -DNDEBUG`. The older
  `lammps/build_kk` has that cache entry empty, so nvcc_wrapper compiled its
  host code (MUI, the coupling fix, host fixes) at -O0; its GPU-peer timings
  are not representative, and it stays only to reproduce older desktop runs.
- `python mscouple/install.py lammps`: link the fix sources into a LAMMPS tree.
- `cmake --build lammps/build --target install-python`: install the `lammps`
  Python module; the runtime also needs `mpi4py` in the same Python (here
  `~/wenv/bin/python`). Each peer loads the `liblammps.so` beside the
  executable on its command line, so the GPU build needs no symlink.
- From `mscouple/examples/couette`: `~/wenv/bin/python -m mscouple --bind-to core --map-by slot -np auto ../../../lammps/build/lmp -in in.md : -np 1 ../../../lammps/build_kk_ada89/lmp -k on g 1 t 1 -sf kk -pk kokkos newton on neigh half -in in.dpd`:
  the automatic closed loop exactly as a user runs it (with `python ../..` in
  place of `-m mscouple` when the package is not installed).
- Adding `--run-dir DIR --boundaries 10 --ranks-at 10=2 --window 5` before the
  first `-np` (developer test options) and `-var production_steps 200` to
  both peers gives the mechanism smoke test (rank-change relaunch).
- `bash remake_cluster.sh`: cluster rebuild of both targets; check
  machine-specific CUDA settings first. On SLURM it runs inside
  `cluster/job_build.slurm`, followed by `cluster/job_check.slurm` (the Gate A
  cluster checks); the order is in `cluster/README.md`, and the site values
  (Palmetto 2 by default) are in `cluster/env.sh` and the `#SBATCH` lines.
- `OUTPUT_DIR=results/couette_atom_gpu bash md_dpd_couette/run.sh`: run the
  default lower-quarter CPU-MD/upper-three-quarters GPU-DPD Couette case.
- `DPD_DEVICE=cpu WARMUP_CYCLES=0 CYCLES=5 PROFILE_SAMPLES=1 OUTPUT_DIR=results/smoke_cpu bash md_dpd_couette/run.sh`:
  run a short CPU-only Couette protocol test.
- `DPD_DEVICE=cpu WARMUP_CYCLES=0 CYCLES=20 SEGMENT_CYCLES=10,10 PROFILE_SAMPLES=5 MD_RANKS=2 OUTPUT_DIR=results/smoke_segments_cpu bash md_dpd_couette/run.sh`:
  run a two-segment checkpoint/relaunch smoke test.
- `python -m unittest discover -s mscouple/tests` and
  `python -m unittest md_dpd_couette/test_acceptance.py`: unit tests of the
  controller on synthetic telemetry, the command line, the driver's parsers
  and replay rule against a fake LAMMPS object, and the acceptance test.
- `python md_dpd_couette/figures.py && python md_dpd_couette/report_page.py`:
  regenerate the SVG figures and the HTML results page from retained runs.
- `MD_RANKS=4 EQUIL_CYCLES=1000 WARMUP_CYCLES=4000 CYCLES=2000 OUTPUT_DIR=results/poiseuille_wall_profile_gpu_reference bash md_dpd_poiseuille/run.sh`: run the retained Poiseuille protocol.
- `bash sph_sph_coupling/build.sh`: build the SPH and CUDA GPU-package executable.
- `bash sph_sph_coupling/run.sh`: run the fixed ideal-line CPU-SPH/GPU-SPH case.
- `python md_dpd_couette/plot.py md_dpd_couette/results/CASE`: plot raw velocities.
- `python md_dpd_poiseuille/plot_profile.py md_dpd_poiseuille/results/CASE`: plot raw velocities.
- `python sph_sph_coupling/plot_profile.py sph_sph_coupling/results/ideal_line`:
  regenerate the SVG directly from the paired velocity files.

Use `EQUIL_CYCLES` for an uncoupled equilibration stage and set
`OUTPUT_DIR=results/<case>` for any result that must be preserved. The
Couette launcher's default shared channel is documented in
`md_dpd_couette/README.md`; it uses `WARMUP_CYCLES` for coupled flow
development before the production window, `SEGMENT_CYCLES` and
`SEGMENT_MD_RANKS` for checkpoint/relaunch segments, `SEED` for independent
realizations, and `SEGMENT_DECIDER`, `SEGMENT_ACCEPT`, `SEGMENT_RETRIES`,
`DECIDER_MAX_MD_RANKS` for the closed loop. The Poiseuille launcher uses the
same ownership/map geometry and adds a stationary-wall body-force protocol
documented in `md_dpd_poiseuille/README.md`; it has no segment path yet.

The SPH launcher intentionally exposes only `CPU_RANKS`, `GPU_RANKS`,
`LAMMPS_GPU_BIN`, and `OUTPUT_DIR`; physical and coupling settings live in
`in.cpu` and `in.gpu`. Those inputs write `fix ave/chunk` blocks to files named
`velocity_*.dump`. Each block already contains the configured bin and sampling
averages. Select one block directly using the plotter.

## Coding Style & Naming Conventions

Follow nearby style. LAMMPS C++ uses 2-space indentation, no tabs, and a
100-column limit. Name inputs `in.<case>` and logs `log*.lammps`. Use Bash with
`set -euo pipefail` and script-relative paths. Keep plotting tools compatible
with the Python standard library. Check
`md_dpd_couette/plot.py`, `md_dpd_poiseuille/plot_profile.py`,
`sph_sph_coupling/profile_data.py`, and `sph_sph_coupling/plot_profile.py`
with `python -m py_compile`.

## Multiscale Coupling Rules

Do not extend or modify the scaling branches in the legacy `fix_mui_*` files;
use `fix mui/multiscale`. Keep its public interface compact: one positional
cadence plus grouped `scale`, `offset`, `exchange`, `mode`, `radius`,
`relax`, `monitor`, `window`, `manifest`, and `resume` options. Each solver maps local quantities into a shared MUI frame.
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
directly, preserving the written bin centers and velocities. Select one paired
block, latest by default. For true custom dumps, bin particles within the
selected frame only.

## Testing Guidelines

Build both `lammps/build` and `lammps/build_kk_ada89` after C++ changes. Exercise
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
from the two velocity files and record the selected block and peer timesteps.

For physical calibration, start with `GEOMETRY=bulk`, an uncoupled
equilibration, zero external drive, and velocity exchange without force
feedback. Use raw velocity profiles and thermodynamic logs to inspect mapped
velocity, mass density, temperature, and pressure across peer slabs. Do not use
the historical wall case or pre-correction mean-mode logs as calibration evidence.

For Couette validation, keep the reported ownership split at shared `z=25`
separate from the computational overlap: MD spans shared `z=[0,40]` and DPD
maps onto `z=[10,100]`. Follow domain authority when defining MUI regions: MD
push `[20,24]` maps to DPD-local receive `[10,12]`, while DPD-local push
`[13,15]` maps to MD receive `[26,30]`. The interface must remain between the
slabs. The default map is `L=2`, `T=2`, and `M=8/3`; `vscale=1`, `fscale=4/3`,
and both cadences map to period 0.05. Use `MODE=atom`, `VRELAX=0.10`, and DPD
`gamma=4.5`. Keep the analytic reservoirs outside reported ownership: MD
shared `z=[25,40]` prevents zhi recirculation, while DPD-local `[5,10]` stops
at its MUI receive boundary. Inspect log health and exchange counts, and plot
the raw paired bin values.
Draw the ideal fluid line between the particle-wall surfaces at shared z=2
and z=98 separately. Agreement is not independent proof of
constitutively identical MD/DPD transport.

For Poiseuille validation, retain the same ownership, overlap, scale map, and
directional slabs. Use `MODE=atom`, `VRELAX=1`, DPD `gamma=4.5`, body force
0.002, and nominal viscosity 0.7155. The lower MD z=[2,3.5] fluid layer needs a
uniform COM relaxation toward its analytic mean because the streaming-biased
Langevin thermostat does not constrain mean tangential slip. Evaluate
`u_x=f(z-2)(98-z)/(2 nu)` as a separate reference against one raw paired
block. Do not fit or smooth the measured profile. Agreement with the nominal
parabola is not proof of equal constitutive viscosity.

## Results and Performance Profiling

Top-level workflow logs and profiles are overwriteable scratch outputs. The
source of truth is a named directory below
`md_dpd_couette/results/`, `md_dpd_poiseuille/results/`, or
`sph_sph_coupling/results/` containing `run-config.txt`, peer logs, coupling
logs, and, when enabled, raw profiles and direct plots. Preserve only
intentional reference runs.

For timing, use `PROFILES=no`, sparse thermo output, and zero drive so the
launcher omits the otherwise inactive `addforce` fix. Compare the slower peer's
loop time, exchange count, and five cumulative `fix mui/multiscale` phase
timers. Treat barrier imbalance as peer waiting rather than MUI compute time.
Profile output, especially `fix ave/chunk` on large systems, can materially
perturb timings.

## CPU Rank Selection and Reallocation

`autotune.py` launches separate fixed-rank probes and recommends an allocation
for a subsequent run; it is the offline comparison baseline only. The
controller fits its CPU active-service floor online once a run has observed
two rank counts; `--b-ms` is an optional prior for the first decision, default
zero. The product is `mscouple/`: the user writes two LAMMPS scripts with one
coupling fix each and runs them with their ordinary MPMD mpirun line, with
`python -m mscouple` in place of `mpirun` and `-np auto` for the CPU peer.
No launcher script, spec file or environment parameters; all algorithms live
in the package's Python or C++. Ceiling, starting count, window and
boundaries are derived, and a null relaunch precedes any rank change. Do not
add user-facing tuning parameters; derive them. `md_dpd_couette/run.sh`
(segments, `SEGMENT_DECIDER`, `SEGMENT_ACCEPT`) with `mscouple/controller.py`
and `md_dpd_couette/acceptance.py` is the experiment harness; keep its
solver-specific parts inside the workflow directory and the decision logic
solver-agnostic. The driver's replay rule is a command classifier; a new
state-creating LAMMPS command belongs in its lists, and `jump` loops are
refused. See `REALLOCATION.md` for status and open items. Do not
claim novelty for rank sweeps, scaling fits, monitoring, or online
convergence alone. Keep performance timing tools independent of raw plotting.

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
