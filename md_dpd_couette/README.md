# CPU-MD / GPU-DPD Couette Flow

This case models planar Couette flow in a shared channel of nominal height 100.
The lower wall is stationary and the upper wall moves at shared velocity 1.
Because the solid particle layers occupy shared z=[0,2] and z=[98,100], the
ideal single-fluid reference used for sampled fluid bins is

~~~text
u_x(z) = (z - 2) / 96,  2 <= z <= 98.
~~~

The reported composite uses atomistic MD on the CPU for z<=25 and DPD on the
GPU for z>25. The computational domains overlap beyond that ownership split:

| Solver | Computational domain (shared z) | Reported ownership |
| --- | ---: | ---: |
| MD | [0,40] | [0,25] |
| DPD | [10,100] | (25,100] |

MUI uses complementary directional slabs:

| Transfer | Shared region | Local push | Local receive |
| --- | ---: | --- | --- |
| MD -> DPD | [20,24] | MD [20,24] | DPD [10,12] |
| DPD -> MD | [26,30] | DPD [13,15] | MD [26,30] |

The ownership interface at z=25 lies between the slabs. `MODE=atom` is the
default because Couette flow requires a spatially resolved velocity field;
`MODE=mean` matches only a regional average. The default `VRELAX=0.10` follows
the stable MD/DPD protocol.

The lower wall has a fixed core plus thermally mobile, tethered atoms. A thin
z=[2,4] Langevin layer supplies no-slip friction to the adjacent MD fluid. The
upper DPD wall is a one-local-unit particle layer moving at constant tangential
speed. A flow-biased Langevin thermostat controls MD thermal motion, while the
DPD pair thermostat controls the coarse fluid.

The non-authoritative overlaps are explicit reservoirs, not reported solution.
MD z=[25,40] is relaxed toward the analytic stream to prevent its reflecting
zhi boundary from recirculating false shear through the receive slab. The DPD
outer overlap z_shared=[10,20] is treated the same way and stops at the DPD MUI
receive boundary. The launcher validates both reservoir placements and damping
constants. These controls do not modify `fix mui/multiscale` or any legacy MUI
scaling branch.

## Scale map

The default DPD map is thermally and dimensionally consistent with the bulk
calibration:

| Quantity | MD | DPD local | DPD-to-shared map |
| --- | ---: | ---: | ---: |
| Length scale | 1 | 2 | `x_shared=2*x_dpd` |
| Time scale | 1 | 2 | `t_shared=2*t_dpd` |
| Mass scale | 1 | 8/3 | `m_shared=(8/3)*m_dpd` |
| Velocity scale | 1 | 1 | `vscale=L/T` |
| Force scale | 1 | 4/3 | `fscale=M*L/T^2` |
| Timestep | 0.005 | 0.005 | 0.005 vs 0.010 shared |
| Exchange cadence | 10 | 5 | both give period 0.05 shared |
| Temperature | 1 | 0.375 | `T_shared=M*vscale^2*T_dpd=1` |
| Number density | 1 | 3 | `rho_shared=M*n_dpd/L^3=1` |

The launcher derives DPD wall velocity, temperature, density, and particle
count from the selected scales. It rejects unequal shared periods, mismatched
cross sections or directional slab pairs, invalid interface ordering, invalid
wall layers, and invalid analytic reservoirs before MPI starts.

## Run

The default GPU case uses 16,000 MD atoms and 13,500 DPD particles. It performs
2,000 uncoupled equilibration cycles, 10,000 coupled flow-development cycles,
and 4,000 production cycles. Profiles use two-shared-unit bins and 200 coupling
samples per output block:

~~~bash
MD_RANKS=4 OUTPUT_DIR=results/couette_atom_gpu \
  bash md_dpd_couette/run.sh
~~~

The retained long physical reference, `results/couette_long` (2026-07-31),
is this case with `CYCLES=10000 PROFILE_SAMPLES=1000` on one MD rank.

The 2x-area case uses 32,000 MD atoms and 27,000 DPD particles while
preserving the mapped cross-section and all wall-normal geometry. It expands
MD x from 20 to 40 and DPD-local x from 10 to 20 (the former `run_large.sh`
wrapper is no longer in the tree; these are its two overrides):

~~~bash
MD_XHI=40 DPD_XHI=20 MD_RANKS=4 OUTPUT_DIR=results/couette_large_2x \
  bash md_dpd_couette/run.sh
~~~

All other launcher controls remain available as environment overrides.

Particle number can also be changed through number density. For example, this
runs the 2x-area case at the periodic-safe MD density 1.157625; the mapped DPD
density is then 3.472875:

~~~bash
MD_XHI=40 DPD_XHI=20 MD_NUMBER_DENSITY=1.157625 \
  OUTPUT_DIR=results/couette_large_dense bash md_dpd_couette/run.sh
~~~

`MD_NUMBER_DENSITY` sets the simple-cubic MD lattice density, so the MD atom
count is density times box volume. Because x and y are periodic, the launcher
requires the resulting lattice spacing to divide every MD box length exactly;
this prevents near-overlapping atoms across a periodic face. With the default
geometry, density 1.157625 means spacing 20/21 and creates 18,522 MD atoms,
or 37,044 in the 2x-area case.

`DPD_NUMBER_DENSITY` sets the DPD count (rounded to the nearest integer after
multiplying by the DPD box volume), while `DPD_PARTICLES` remains an exact-count
override. If only the MD density is set, the launcher derives the DPD density
as `MD_NUMBER_DENSITY * DPD_LENGTH_SCALE^3 / DPD_MASS_SCALE`, preserving the
mapped mass density. Override both density variables to choose them
independently. Density changes alter the fluid properties, so re-equilibrate
and validate the velocity profile for each new case.

A short CPU protocol test is:

~~~bash
DPD_DEVICE=cpu WARMUP_CYCLES=0 CYCLES=5 PROFILE_SAMPLES=1 \
  OUTPUT_DIR=results/smoke_cpu \
  bash md_dpd_couette/run.sh
~~~

For production-geometry performance probes, COUPLING=no omits
fix mui/multiscale and its timing references. PEERS=md or PEERS=dpd launches
one solver in isolation; PEERS=both co-launches both solvers without MUI.
Coupled execution still requires PEERS=both. Probe runs should disable profile
output and normally set zero wall drive:

~~~bash
COUPLING=no PEERS=both WALL_VELOCITY=0 PROFILES=no \
  EQUIL_CYCLES=200 WARMUP_CYCLES=100 CYCLES=300 \
  OUTPUT_DIR=results/capacity_probe bash md_dpd_couette/run.sh
~~~

The repository tuner measures complete coupled probes at fixed rank counts.
It does not reallocate ranks during a simulation. See the offline rank tuning
section below.

### Segmented checkpoint/relaunch

`SEGMENT_CYCLES` splits the production cycles into segments that run as
separate MPI launches of one continuing physical simulation; this is the
execution mechanism for CPU-rank reallocation described in
`REALLOCATION.md`, Step 1. `SEGMENT_MD_RANKS` optionally gives each segment
its own MD rank count; the DPD peer count stays fixed.

~~~bash
MD_RANKS=4 EQUIL_CYCLES=200 WARMUP_CYCLES=200 CYCLES=600 PROFILE_SAMPLES=200 \
  SEGMENT_CYCLES=200,200,200 SEGMENT_MD_RANKS=4,4,4 MONITOR=yes MONITOR_WINDOW=20 \
  OUTPUT_DIR=results/segments_null_segmented bash md_dpd_couette/run.sh
python md_dpd_couette/segments_report.py \
  md_dpd_couette/results/segments_null_segmented \
  --baseline md_dpd_couette/results/segments_null_continuous
~~~

Segment 0 creates the system (`init_md.in`, `init_dpd.in`) and runs
equilibration and warmup. Every segment except the last stops on an exchange
step and writes `md.restart`, `dpd.restart`, and one manifest per peer
(`md.manifest.json`, `dpd.manifest.json`, from the fix's `manifest`
keyword). The launcher checks that both peers stopped at the same shared
cycle with equal exchange counts and coupling periods and that both restarts
exist before it launches the next segment, which reads the restarts, skips
equilibration and the initial ramp, re-declares the dynamic reservoir
groups, and passes the cycle to the fix's `resume` keyword so the fix can
assert it and continue at cycle C+1. Outputs live in `segNN/` with the usual
file names, so `plot.py` works on each segment directory; `segments.jsonl`
at the top level records wall time, rank counts, end cycle, exchange counts,
and restart sizes per segment. With a single segment (the default) the flat
layout is unchanged apart from the two manifests and `segments.jsonl`.

Boundaries must fall on profile blocks: `WARMUP_CYCLES` plus the cumulative
segment cycles must be a multiple of `PROFILE_SAMPLES`, because
`fix ave/chunk` writes blocks at absolute multiples of the block length and
a boundary inside a block would drop that block. `SEGMENT_CYCLES` must sum
to `CYCLES`, and segmented runs require `COUPLING=yes`. Continuity across a
boundary is statistical, not bitwise: the Langevin thermostats and DPD
reseed their generators on restart. With the DPD peer on the CPU, segment 0
reproduces the single-launch run bit for bit up to the boundary.

### Closed loop: acceptance test and rank controller

`SEED=N` offsets every random seed in both inputs, so independent
realizations of the same case can be generated for statistical bands:

~~~bash
for s in 1 2 3 4 5 6 7 8; do
  SEED=$s MD_RANKS=4 EQUIL_CYCLES=200 WARMUP_CYCLES=200 CYCLES=600 PROFILE_SAMPLES=200 \
    MONITOR=yes MONITOR_WINDOW=20 OUTPUT_DIR=results/ens_seed$s bash md_dpd_couette/run.sh
done
~~~

The eight-seed ensemble on which `acceptance.py`'s default thresholds were
set has been deleted; run the loop above before using `acceptance.py`. The `acceptance.json` files kept in
`results/segments_null_*` and `results/negative_wall08` were written against
it and can be read but not re-evaluated.

`acceptance.py` (REALLOCATION.md, Step 2) tests one run or segment
directory against such an ensemble at matching timesteps: the bin-averaged
offset of each profile against the ensemble of reference offsets, and the
profile shape per bin about that offset, for vx, number density, and
temperature on both peers. It exits 0 on pass and 1 on fail and writes
`acceptance.json` beside the tested velocity files.

~~~bash
python md_dpd_couette/acceptance.py md_dpd_couette/results/segments_null_segmented/seg01 \
  --reference md_dpd_couette/results/ens_seed{1..8}
~~~

Three launcher hooks close the loop. `SEGMENT_ACCEPT` is a command run
after every segment with the segment directory appended; a non-zero exit
rejects the segment, which is moved to `segNN.rejectedK` and rerun from the
previous checkpoint with a revised rank count, at most `SEGMENT_RETRIES`
(default 1) times. `SEGMENT_DECIDER` is a command run after every accepted
segment that prints the MD rank count for the next one; `SEGMENT_MD_RANKS`
then only seeds the first segment. `DECIDER_MAX_MD_RANKS` (default 8) is the
site bound on MD ranks that can share the node with the accelerator host
rank. Both commands run from `md_dpd_couette/`, so relative paths and globs
resolve there. `../mscouple/controller.py` (Step 3) is the reference decider;
its decisions are appended to `decisions.jsonl` in the output directory.
It needs no offline input: `--b-ms` is only a prior for the CPU serial
floor used at the first decision (default 0), and the floor is fitted from
the run's own segments as soon as two rank counts have been observed. The
example passes the offline fit's value as the prior.

~~~bash
SEGMENT_CYCLES=200,200,200 MD_RANKS=2 MONITOR=yes MONITOR_WINDOW=20 \
  EQUIL_CYCLES=200 WARMUP_CYCLES=200 CYCLES=600 PROFILE_SAMPLES=200 \
  DECIDER_MAX_MD_RANKS=7 \
  SEGMENT_DECIDER="python3 ../mscouple/controller.py --b-ms 5.0" \
  SEGMENT_ACCEPT="python3 acceptance.py --quiet --reference 'results/ens_seed*'" \
  OUTPUT_DIR=results/loop_from2 bash md_dpd_couette/run.sh
~~~

Hook strings follow shell quoting, so a quoted glob reaches the hook intact.
The closed-loop runs this recipe produced in September 2026
(`converge_*`, `revert_demo`, `rollback_test`) used the since-deleted
`autotune_controller.py` and are no longer retained: some were deleted, the
rest moved to `../../demo_archive/md_dpd_couette_results_2026-09-25/` with the
other out-of-date runs (its `README.txt` says how to restore them). Re-run
the recipe with the current controller, after regenerating the ensemble,
before citing a closed-loop result from the harness.

### Template-free scripts and the software path

`plain/in.md` and `plain/in.dpd` are the same physics as `in.md` and
`in.dpd` without the launcher's template: no resume branch, no include, no
checkpoint, and the coupling fix inline as one line. Their defaults are the
enlarged standalone channel. The same scripts with the reference channel's
values written in are `../mscouple/examples/couette/`, which is how the
software is meant to be used: no launcher and no environment parameters, just
the mpirun line with `python -m mscouple` in front of it and `-np auto` for
the CPU peer. See `../mscouple/README.md`.

`LAUNCHER=driver DRIVER_PYTHON=~/wenv/bin/python bash run.sh ...` runs the
launcher's own template inputs through `../mscouple/driver.py` instead of the
executables, with identical arguments; this is the comparison path for
verifying the driver against the executables.

### Figures and results page

`figures.py` writes SVG figures of the retained runs to `results/figures/`,
and `report_page.py` inlines them with the result tables into
`results/figures/report.html`:

| Figure | Retained runs it reads |
| --- | --- |
| `testbed_scaling.svg`: coupled cycle and each peer's active service against MD ranks | `autotune_verify_20260805` |
| `loop_convergence.svg`: cycle time and active service per monitor window of every automatic product-path run, with its applied rank changes and controller proposals | manager runs with a `decisions.jsonl` (`gateA_auto_gpu`) |
| `transitions.svg`: phases of every product-path relaunch from its host stamps | manager runs (`gateA_*`) |
| `relaunch_profiles.svg`: raw velocity blocks, continuous against relaunched against the negative control, and the long runs | `segments_null_*`, `negative_wall08`, `couette_long`, `gateA_auto_gpu` |
| `acceptance_recorded.svg`: the four acceptance criteria (shape, offset, slope, outlier bins) as recorded against the deleted ensemble | `acceptance.json` in `segments_null_*` and `negative_wall08` |

The page adds tables of the product-path runs and transitions, the harness
segments (`segments_det_*`, `segments_null_*`), a block-by-block comparison of
continuous and segmented runs, and the recorded acceptance verdicts. Manager
runs are found by their segment records, so new `mscouple` runs copied into
`results/` appear without code changes: each automatic run gets its own
figure panel, caption sentence, table row and summary tile, labelled with the
run name. A rank change is counted where consecutive records in
`segments.jsonl` differ. A record in `decisions.jsonl` is a controller
proposal, which the manager may decline (too few cycles left, no slots
granted, no fresh stop cycle) and then consult again, so proposals are
reported separately and only those written after the null relaunch are
counted. A run whose decision records carry no `action` key is labelled as
predating Gate B; per-run counts are never summed across decision rules.
Both scripts read only the retained run directories and use the Python
standard library; cycle times are medians over the monitor windows after each
launch's first, and profiles are raw `fix ave/chunk` blocks with no smoothing
or fits. A figure or page section whose runs are missing is skipped with a
printed note, and a stale copy of a skipped figure is removed. `figures.py`
exits 0 when figures are only skipped, so the command below still rebuilds
the page without them. It exits 1 when a figure fails on a record it cannot
handle; it prints the traceback, removes that figure's stale copy and still
writes the others. The acceptance tile and figure name how many of the
recorded reference runs are still retained.

~~~bash
python md_dpd_couette/figures.py && python md_dpd_couette/report_page.py
~~~

Useful controls include:

- `WALL_VELOCITY`, `SHARED_HEIGHT`, and `INTERFACE_Z` for the physical case;
- `MD_NUMBER_DENSITY`, `DPD_NUMBER_DENSITY`, and `DPD_PARTICLES` for counts;
- `DPD_LENGTH_SCALE`, `DPD_TIME_SCALE`, and `DPD_MASS_SCALE` for the map;
- `MD_TIMESTEP`, `DPD_TIMESTEP`, `MD_EVERY`, and `DPD_EVERY` for cadence;
- `MODE`, `SAMPLE_RADIUS`, and `VRELAX` for velocity transfer;
- `MD_PUSH_*`, `MD_RECEIVE_*`, and the corresponding `DPD_*` slab bounds;
- `MD_WALL_*`, `MD_BUFFER_*`, and `DPD_BUFFER_*` for boundary treatment;
- `EQUIL_CYCLES`, `WARMUP_CYCLES`, `CYCLES`, and `PROFILE_SAMPLES`;
- `DPD_DEVICE=cpu|gpu`, `MD_RANKS`, and `DPD_RANKS`;
- `SEGMENT_CYCLES` and `SEGMENT_MD_RANKS` for checkpoint/relaunch segments;
- `SEED` for independent realizations, and `SEGMENT_DECIDER`,
  `SEGMENT_ACCEPT`, `SEGMENT_RETRIES`, `DECIDER_MAX_MD_RANKS` for the closed loop; and
- `OUTPUT_DIR` for retained raw profiles and logs.

The exchange-lag control `LAG` and the fix keyword `lag` were removed on
2026-09-22, together with their runs and figures, after the measurement
recorded in `../REALLOCATION.md` Step 4 showed no cycle-time change.

If a scale or directional bound changes, update its peer so DPD push still maps
to MD receive and MD push still maps to DPD receive.

## Plot raw velocity blocks

`plot.py` reads `velocity_md.out` and `velocity_dpd.out` directly.
`fix ave/chunk` already writes bin averages using the sampling schedule in
the input. The plot selects one paired block, applies the explicit DPD unit
map, and draws the ideal line separately. It adds no temporal averaging,
spatial smoothing, fitted profile, or acceptance score.

~~~bash
python md_dpd_couette/plot.py md_dpd_couette/results/couette_long
python md_dpd_couette/plot.py md_dpd_couette/results/couette_long --block 1
~~~

`--block` is one-based; the default is the latest paired block. The two files
must contain the same nonzero number of blocks. The default output is
`couette_velocity_raw.svg`; `--output` selects another path. The figure
identifies the selected block and both raw timesteps.

`--dpd-length-scale` defaults to 2 and `--dpd-velocity-scale` to 1.
Use the scales appropriate to the run, or set both to 1 for local values.
The ideal reference uses the default surfaces z=2 and z=98 and wall speed 1.
The plot shows both peer profiles, including their overlaps; reported physical
ownership still changes at shared z=25.

## Run evidence and interpretation

Keep raw velocity blocks, `run-config.txt`, `md.log`, `dpd.log`, and
`coupling.log` in each retained directory. Check exchange counts, errors,
lost atoms, NaNs, and dangerous builds. For GPU runs confirm `pair dpd/kk`
and a `kokkos_device` neighbor list. The known Kokkos atomic-style host
sorting/border fallback is independent of MUI.

The wall and analytic reservoirs form part of the configured physical
protocol. Agreement with the ideal line does not independently establish
equal MD/DPD transport coefficients.

## Offline rank tuning

The tuner runs separate simulations with fixed CPU rank counts:

~~~bash
python autotune.py --case md_dpd_couette --verify
python autotune.py --case md_dpd_couette --model
~~~

It recommends an allocation for a later run and is the offline baseline the
closed loop above is compared against; its fitted active-service floor is
the controller's `--b-ms`. `python ../autotune.py --help` documents the
options; `../REALLOCATION.md` holds the plan and the verified results.
