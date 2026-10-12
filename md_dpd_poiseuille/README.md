# CPU-MD / GPU-DPD Poiseuille Flow

This case models planar Poiseuille flow in a shared channel of nominal height
100, reusing the Couette case's validated geometry and dimensional scale map
(`md_dpd_couette/`). Both walls are stationary and no-slip; the flow is driven
by a uniform shared body force `BODY_FORCE` applied to every fluid particle,
instead of Couette's moving-wall boundary condition. Because the solid
particle layers occupy shared z=[0,2] and z=[98,100], the ideal single-fluid
reference used for sampled fluid bins is the steady planar Poiseuille solution

~~~text
u_x(z) = coeff * (z - 2) * (98 - z),  2 <= z <= 98
coeff  = BODY_FORCE / (2 * FLUID_VISCOSITY)
~~~

Unlike Couette's linear profile, this shape genuinely depends on viscosity.
`FLUID_VISCOSITY` is a documented **nominal** reservoir estimate (a plausible
LJ value near this liquid state point), not an independently calibrated
constitutive input: it only sizes the initial condition and the analytic
reservoirs described below, not the coupled dynamics itself.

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
default because Poiseuille flow requires a spatially resolved velocity field;
`MODE=mean` matches only a regional average. The default `VRELAX=1.0` follows
the Couette protocol.

The lower wall has a fixed core plus thermally mobile, tethered atoms. A thin
z=[2,3.5] Langevin layer regulates adjacent-fluid temperature with a
streaming-biased compute. Because that bias intentionally excludes mean flow
from the Langevin drag, a uniform layer force separately relaxes the layer COM
velocity toward the analytic bin mean. This supplies no-slip without damping
per-particle thermal deviations. The upper DPD wall is a one-local-unit
stationary particle layer held at rest.

The non-authoritative overlaps are explicit reservoirs, not reported
solution. MD z=[25,40] is relaxed toward the analytic parabola to prevent its
reflecting zhi boundary from recirculating false shear through the receive
slab. The DPD outer overlap z_shared=[10,20] is treated the same way and
stops at the DPD MUI receive boundary. The launcher validates both reservoir
placements and damping constants. These controls do not modify
`fix mui/multiscale` or any legacy MUI scaling branch.

## Scale map

The default DPD map is identical to the Couette case's validated map:

| Quantity | MD | DPD local | DPD-to-shared map |
| --- | ---: | ---: | ---: |
| Length scale | 1 | 2 | `x_shared=2*x_dpd` |
| Time scale | 1 | 2 | `t_shared=2*t_dpd` |
| Mass scale | 1 | 8/3 | `m_shared=(8/3)*m_dpd` |
| Velocity scale | 1 | 1 | `vscale=L/T` |
| Force scale | 1 | 4/3 | `fscale=M*L/T^2` |
| Timestep | 0.005 | 0.0025 | 0.005 vs 0.005 shared |
| Exchange cadence | 10 | 10 | both give period 0.05 shared |
| Temperature | 1 | 0.375 | `T_shared=M*vscale^2*T_dpd=1` |
| Number density | 1 | 3 | `rho_shared=M*n_dpd/L^3=1` |

`BODY_FORCE` is the shared acceleration (and MD force because m_MD=1). A DPD
particle represents shared mass `M=dpd_mass_scale`, so the DPD-local drive is
`F_local=(M*BODY_FORCE)/force_scale`. The launcher derives DPD temperature,
density, particle count, and the reservoir parabola coefficient from the
selected scales. It rejects unequal shared periods, mismatched cross sections
or directional slab pairs, invalid interface ordering, invalid wall layers,
and invalid analytic reservoirs before MPI starts.

## Run

The launcher defaults to 16,000 MD atoms and 13,500 DPD particles, 2,000
uncoupled equilibration cycles, 10,000 coupled flow-development cycles, and
4,000 production cycles (`EQUIL_CYCLES`, `WARMUP_CYCLES`, `CYCLES`). The
retained reference below instead used a shorter schedule that was still
sufficient for the parabola to develop and stabilize:

~~~bash
MD_RANKS=4 EQUIL_CYCLES=1000 WARMUP_CYCLES=4000 CYCLES=2000 \
  OUTPUT_DIR=results/poiseuille_wall_profile_gpu_reference \
  bash md_dpd_poiseuille/run.sh
~~~

A short CPU protocol test is:

~~~bash
DPD_DEVICE=cpu WARMUP_CYCLES=0 EQUIL_CYCLES=0 CYCLES=2 PROFILE_SAMPLES=1 \
  OUTPUT_DIR=results/smoke_cpu_test \
  bash md_dpd_poiseuille/run.sh
~~~

For production-geometry performance probes, COUPLING=no omits
fix mui/multiscale and its timing references. PEERS=md or PEERS=dpd launches
one solver in isolation; PEERS=both co-launches both solvers without MUI.
Coupled execution still requires PEERS=both. With BODY_FORCE=0 the launcher
also omits the inactive uniform drive fix:

~~~bash
COUPLING=no PEERS=both BODY_FORCE=0 PROFILES=no \
  EQUIL_CYCLES=200 WARMUP_CYCLES=100 CYCLES=300 \
  OUTPUT_DIR=results/capacity_probe bash md_dpd_poiseuille/run.sh
~~~

The tuner runs separate coupled simulations at fixed CPU rank counts. Use
`python autotune.py --case md_dpd_poiseuille --verify` for repeated confirmation
or add `--model` for fitted-model probes. Neither mode changes running ranks.
See `../REALLOCATION.md` and `python ../autotune.py --help`.

Useful controls include:

- `BODY_FORCE` and `FLUID_VISCOSITY` for the physical drive and the nominal
  reservoir/initial-condition target;
- `SHARED_HEIGHT` and `INTERFACE_Z` for the geometry;
- `MD_NUMBER_DENSITY` and `DPD_NUMBER_DENSITY` for counts (particle counts are
  derived from density times box volume; there is no exact-count override);
- `DPD_LENGTH_SCALE`, `DPD_TIME_SCALE`, and `DPD_MASS_SCALE` for the map;
- `MD_TIMESTEP`, `DPD_TIMESTEP`, `MD_EVERY`, and `DPD_EVERY` for cadence;
- `MODE`, `SAMPLE_RADIUS`, and `VRELAX` for velocity transfer;
- `MD_PUSH_*`, `MD_RECEIVE_*`, and the corresponding `DPD_*` slab bounds;
- `MD_WALL_*`, `MD_BUFFER_*`, and `DPD_BUFFER_*` for boundary treatment;
- `EQUIL_CYCLES`, `WARMUP_CYCLES`, `CYCLES`, and `PROFILE_SAMPLES`;
- `DPD_DEVICE=cpu|gpu`, `MD_RANKS`, and `DPD_RANKS`; and
- `OUTPUT_DIR` for retained raw profiles and logs.

If a scale or directional bound changes, update its peer so DPD push still
maps to MD receive and MD push still maps to DPD receive.

## Run evidence and interpretation

The retained `results/poiseuille_wall_profile_gpu_reference/` contains raw
profiles and logs for `FLUID_VISCOSITY=0.7155`, `EQUIL_CYCLES=1000`,
`WARMUP_CYCLES=4000`, `CYCLES=2000`, and `MD_RANKS=4`. Inspect peer logs
for exchange counts, errors, lost atoms, NaNs, dangerous builds, and GPU
style selection (`pair dpd/kk` and a `kokkos_device` neighbor list).

The parabola depends on nominal viscosity and analytic reservoirs. Visual
agreement does not independently establish equal MD/DPD constitutive viscosity.
The MD wall-layer COM relaxation supplies the missing mean no-slip control
alongside the streaming-biased thermostat.

## Plot raw velocity blocks

`plot_profile.py` reads `velocity_md.out` and `velocity_dpd.out` directly.
`fix ave/chunk` already writes the configured bin and sampling averages;
the plotter uses one block as written, with no additional averaging or fits.
It overlays
the analytic parabola using defaults z=[2,98], body force 0.002, and viscosity
0.7155. Use `--lower-surface`, `--upper-surface`, `--body-force`, and
`--fluid-viscosity` when plotting a non-default case. List the raw profile
blocks, then select a block or an exact raw peer timestep:

~~~bash
python md_dpd_poiseuille/plot_profile.py \
  md_dpd_poiseuille/results/poiseuille_wall_profile_gpu_reference --list-blocks

python md_dpd_poiseuille/plot_profile.py \
  md_dpd_poiseuille/results/poiseuille_wall_profile_gpu_reference --block 1
~~~

`--block` is one-based. `--md-step` and `--dpd-step` select the corresponding
block in the other file by raw output order; the two files must contain the
same number of blocks. With no selector, the latest paired block is plotted.
The default output is `poiseuille_velocity_blockNNN.svg`.

Because coordinate and velocity conversion factors are not stored in the raw
profile files, they are explicit options: `--dpd-length-scale` defaults to 2
and `--dpd-velocity-scale` defaults to 1 for this setup. Set both to 1 to
display entirely local, unscaled values. No cross-block averaging or additional smoothing is applied; the analytic
overlay is computed directly from the explicit plot options.

This workflow uses only `fix mui/multiscale`. It does not modify or call the
legacy `fix_mui_meso`, `fix_mui_micro`, or `fix_mui_micro_multi` scaling code.
