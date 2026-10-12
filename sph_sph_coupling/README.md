# CPU-SPH/GPU-SPH ideal Couette coupling

This fixed case couples `sph/taitwater` on the CPU to CUDA
`sph/taitwater/gpu` through `fix mui/multiscale`. The GPU package accelerates
pair forces; `fix sph` integration and MUI run on the host.

The shared map is identity. CPU ownership ends at z=25 and GPU ownership
begins above it. CPU push/GPU receive is [20,24]; GPU push/CPU receive is
[26,30]. The stationary and moving fluid-facing walls are z=2 and z=98,
with velocities 0 and 1. Both fluids start at `u_x=(z-2)/96`: this tests
preservation of the initialized ideal line, not development from rest.

## Build and run

```bash
bash sph_sph_coupling/build.sh
OUTPUT_DIR=results/ideal_line bash sph_sph_coupling/run.sh
```

The launcher exposes `CPU_RANKS`, `GPU_RANKS`, `LAMMPS_GPU_BIN`, and
`OUTPUT_DIR`. Physical settings are in `in.cpu` and `in.gpu`: atom mode,
radius 2.4, vrelax=1, dt=0.002, every=10, 1,000 warmup steps, and 2,000
production steps. Choose a new output directory to preserve an existing run.

## Plot the raw bin averages

`velocity_cpu.dump` and `velocity_gpu.dump` contain `fix ave/chunk` tables,
despite their suffix. Each block already contains averaged velocity per bin.
`plot_profile.py` selects the latest paired block by default and preserves
its bin centers and velocities. It applies the reported ownership split and
draws the ideal line separately; it adds no averaging across blocks,
smoothing, fitted metrics, acceptance labels, or artificial wall data points.

```bash
python sph_sph_coupling/plot_profile.py sph_sph_coupling/results/ideal_line --list-blocks
python sph_sph_coupling/plot_profile.py sph_sph_coupling/results/ideal_line
python sph_sph_coupling/plot_profile.py sph_sph_coupling/results/ideal_line --block 1 --output /tmp/sph_block1.svg
```

The default output is `couette_velocity.svg`. `--block` is one-based; the
paired files must have matching block counts and timesteps. The current
retained case has two blocks, either of which can be plotted on its own.
Older true custom dumps are supported by binning particles within the
selected frame at width 2. Chunk tables are never re-binned.

Inspect `cpu.log`, `gpu.log`, and `coupling.log` for exchange counts,
density, errors, and dangerous builds. GPU evidence should include
`sph/taitwater/gpu`, `Using acceleration for sph_taitwater`, and the NVIDIA
device. A raw profile plot is a visualization, not a physical validation claim.
