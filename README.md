# Multiscale CPU/GPU Simulation

This workspace couples LAMMPS molecular dynamics (MD), dissipative particle
dynamics (DPD), and smoothed particle hydrodynamics (SPH) solvers through MUI.
The local `fix mui/multiscale` exchanges fields between overlapping domains
and maps solver coordinates, time, and physical units into a shared frame.

## Workflows

| Directory | Purpose |
| --- | --- |
| `mscouple/` | The software: `fix mui/multiscale` (C++, linked into `lammps/src`) and the Python runtime that runs two coupled scripts and chooses the CPU ranks. |
| `lammps/` | Bundled LAMMPS source, MUI headers, and local builds. |
| `md_dpd_couette/` | CPU-MD/GPU-DPD moving-wall channel flow. |
| `md_dpd_poiseuille/` | CPU-MD/GPU-DPD body-force-driven channel flow. |
| `sph_sph_coupling/` | CPU-SPH/GPU-SPH preservation of an initialized Couette line. |
| `example_couette/` | Additional MD/DPD example and cluster launcher. |

DPD uses Kokkos/CUDA. SPH uses the separate CUDA GPU package for pair forces;
SPH integration and MUI coupling remain on the host.

## Raw velocity plots

`fix ave/chunk` already writes the spatial bin averages and the configured
sampling average. Plot one output block directly. The default is the latest
paired block; `--block 1` selects the first. Plotting adds no temporal average,
spatial smoothing, fitted profile, or acceptance score. Unit conversion and
the separately drawn ideal reference are explicit plotting conventions.

```bash
python md_dpd_couette/plot.py md_dpd_couette/results/couette_atom_gpu_smooth_reference
python md_dpd_poiseuille/plot_profile.py md_dpd_poiseuille/results/poiseuille_wall_profile_gpu_reference
python sph_sph_coupling/plot_profile.py sph_sph_coupling/results/ideal_line
```

Keep the original velocity files, peer logs, coupling log, and run configuration
in named `results/` directories. See each workflow README for launch commands
and the physical interpretation of its ideal reference.

## Running two coupled scripts

Bring two LAMMPS scripts, each with one `fix mui/multiscale` line, and launch
them with the usual MPMD mpirun line, putting `python -m mscouple` in place of
`mpirun` and writing `-np auto` for the CPU peer:

```bash
cd mscouple/examples/couette
~/wenv/bin/python -m mscouple --bind-to core --map-by slot \
  -np auto ../../../lammps/build/lmp -in in.md : \
  -np 1 ../../../lammps/build_kk/lmp -k on g 1 t 1 -sf kk -pk kokkos newton on neigh half -in in.dpd
```

There is no launcher script, spec file or tuning parameter. The runtime
derives the rank ceiling, starting count, telemetry window and segment
boundaries from the machine and the run. It relaunches once at the same
count to verify checkpoint and replay, then changes the CPU rank count only
when the predicted saving repays the measured transition cost. Each rank
loads the `liblammps.so` beside the executable named on the line.
[mscouple/README.md](mscouple/README.md) covers installation into another
LAMMPS tree (`python mscouple/install.py lammps`), the command line and the
output layout.

## CPU rank selection and closed-loop reallocation

The goal is a framework feature: a MUI-coupled CPU/GPU run starts at a
default CPU allocation, converges to the balance point at the first segment
boundary using the production run itself as the probe, holds there, and has
every transition verified against the physics. [REALLOCATION.md](REALLOCATION.md)
holds the plan, the prior-art boundary, the solver-adapter contract, and the
verified results; `md_dpd_couette/README.md` documents the experiment
launcher's controls. The pieces, all standard-library Python plus the
coupling fix:

| File | Role |
| --- | --- |
| `mscouple/launch.py`, `driver.py`, `manager.py` | The software path: mpirun-style command line; unmodified user scripts with cycle-chunked runs, stop/checkpoint at a coupling cycle, script replay on relaunch; topology-derived ceiling, derived window, boundaries placed from telemetry, null relaunch check. |
| `md_dpd_couette/run.sh` | Experiment launcher: `SEGMENT_CYCLES` splits one run into checkpoint/relaunch segments; `SEGMENT_DECIDER` and `SEGMENT_ACCEPT` hooks close the loop with rollback; `LAUNCHER=driver` runs its template inputs through the driver. |
| `mscouple/src/fix_mui_multiscale.*` | Windowed telemetry (`monitor`), per-run coupling manifest (`manifest`), and resume verification (`resume`). |
| `mscouple/controller.py` | Picks the next MD rank count from the run's telemetry; fits the cost-model floor online once two well-separated rank counts have been observed; changes only when the predicted saving repays the measured transition cost; releases one rank per boundary; reverts and bans changes that underperform. |
| `mscouple/monitor.py` | Per-window inversion of the active-service model, shared by the controller. |
| `md_dpd_couette/acceptance.py` | Statistical acceptance of a segment's raw velocity blocks against a `SEED` ensemble. |
| `md_dpd_couette/segments_report.py` | Transition-cost table from a segmented run and a single-launch baseline. |
| `autotune.py`, `autotune_cases.json` | Offline fixed-rank probing and the fitted timing model: the baseline the loop is compared against and the source of the controller's `--b-ms` floor. `python autotune.py --help` documents it. |
| `mscouple/tests/`, `md_dpd_couette/test_acceptance.py` | Unit tests of the controller on synthetic telemetry, of the command line, and of the driver's parsers and replay rule against a fake LAMMPS object; the acceptance test on synthetic profiles. |
| `md_dpd_couette/figures.py`, `report_page.py` | SVG figures and the HTML results page built from the retained runs. |

```bash
python autotune.py --case md_dpd_couette --dry-run      # offline baseline
python autotune.py --case md_dpd_couette --verify
```

Online convergence instead of offline probes is an automation result. The
research claim rests on the working system across solver types, the
statistical acceptance test for stochastic peers, the cost model with
allocation-dependent coupling service, and the fixed accelerator peer; see
REALLOCATION.md for what is and is not established.

## Development checks

```bash
bash -n md_dpd_couette/run.sh md_dpd_poiseuille/run.sh sph_sph_coupling/run.sh
python -m py_compile md_dpd_couette/plot.py md_dpd_couette/acceptance.py \
  md_dpd_couette/segments_report.py md_dpd_couette/figures.py \
  md_dpd_couette/report_page.py autotune.py mscouple/*.py \
  md_dpd_poiseuille/plot_profile.py \
  sph_sph_coupling/profile_data.py sph_sph_coupling/plot_profile.py
python -m unittest discover -s mscouple/tests
python -m unittest md_dpd_couette/test_acceptance.py
DPD_DEVICE=cpu WARMUP_CYCLES=0 CYCLES=20 SEGMENT_CYCLES=10,10 PROFILE_SAMPLES=5 \
  MD_RANKS=2 OUTPUT_DIR=results/smoke_segments_cpu bash md_dpd_couette/run.sh
(cd mscouple/examples/couette && ~/wenv/bin/python -m mscouple --run-dir /tmp/smoke_mscouple \
  --boundaries 10 --ranks-at 10=2 --window 5 \
  -np 4 ../../../lammps/build/lmp -var production_steps 200 -in in.md : \
  -np 1 ../../../lammps/build/lmp -var production_steps 200 -in in.dpd)
```

These are development commands, not evidence of a production run. After
C++ edits rebuild both `lammps/build` and `lammps/build_kk`. Inspect peer and
coupling logs for MUI errors, lost atoms, NaNs, dangerous builds, exchange
counts, and accelerator selection. Keep raw velocity blocks and logs of
physical runs in named `results/` directories; top-level workflow logs are
scratch. Use `PROFILES=no` for performance measurements.

## Build

Requires C++, CMake, MPI, Python 3, and a suitable LAMMPS build. GPU runs also
need CUDA and the relevant LAMMPS accelerator package.

```bash
cmake -S lammps/cmake -B lammps/build -D PKG_MOLECULE=on -D BUILD_SHARED_LIBS=on \
  -D CMAKE_BUILD_TYPE=Release -D CMAKE_CXX_COMPILER=mpicxx
cmake --build lammps/build -j "$(nproc)"
cmake --build lammps/build_kk -j "$(nproc)"  # previously configured CUDA build, also shared
python mscouple/install.py lammps   # link fix mui/multiscale into lammps/src (done here)
cmake --build lammps/build --target install-python   # lammps Python module for the runtime
pip install mpi4py
```

`BUILD_SHARED_LIBS=on` still produces the `lmp` executables. Under
`python -m mscouple` each peer loads the `liblammps.so` beside the executable
named on its command line, so no library symlink is needed; the experiment
harness's `LAUNCHER=driver` path still selects the Kokkos library by suffix
(`--lib kk`, a `liblammps_kk.so` beside the Python module).

For SPH use `bash sph_sph_coupling/build.sh`. Check machine-specific settings
before using `build.sh` or `remake_cluster.sh`. On a SLURM cluster,
`cluster/README.md` builds both targets in a batch job and runs the cluster
checks (Palmetto 2 defaults).
