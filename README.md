# Multiscale Simulation Software

`mscouple` couples two LAMMPS simulations through MUI, one on CPUs and one on
a GPU, and chooses the CPU application's rank count while the run is in
progress. You write the two input scripts with one `fix mui` each
and launch them with the MPMD line you would give `mpirun`, with
`python -m mscouple` in place of `mpirun` and `-np auto` for the CPU
application. mscouple measures both applications, models how the CPU one
scales, and relaunches it from a checkpoint at a count that shortens the run;
under SLURM it can also grow into idle nodes through extra jobs and give them
back.

## Contents

| Path | What it is |
| --- | --- |
| `mscouple/` | The software: the `fix mui` coupling command (`src/`, documented in `doc/`), the Python runtime, unit tests and a small example. `mscouple/README.md` is the manual. |
| `example_couette/` | A Couette channel: a 51,000-atom MD system with bonded and Coulomb interactions on CPUs, coupled to a 117,208-particle DPD fluid on one GPU, for 10,000 exchanges. `job_mscouple.slurm` runs it under mscouple; `run.sh` and `job_couette.slurm` run it at fixed rank counts. |
| `lammps/` | LAMMPS (stable release of 22 Jul 2025) with the MUI headers in `lammps/src/mui`; the fix's files there link to `mscouple/src`. |

## Requirements

A C++17 MPI compiler, CMake 3.20 or newer, CUDA for the GPU build, and Python
3.8 or newer with `mpi4py` built against the same MPI. Growing into other
nodes under SLURM also needs ssh into the nodes of your own jobs and an MPI
that can start its daemons over ssh, such as Open MPI 5 (`mscouple/README.md`,
"Batch systems").

## Build

From the repository root, the CPU build (the MD application) and one
Kokkos/CUDA build per GPU type (the DPD application; here an A100):

```bash
cmake -S lammps/cmake -B lammps/build -D BUILD_SHARED_LIBS=on -D PKG_MOLECULE=on \
      -D PKG_DPD-BASIC=on -D CMAKE_BUILD_TYPE=Release -D "CMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG" \
      -D CMAKE_CXX_COMPILER=mpicxx
cmake --build lammps/build -j
cmake -S lammps/cmake -B lammps/build_kk_ampere80 -D BUILD_SHARED_LIBS=on \
      -D PKG_MOLECULE=on -D PKG_DPD-BASIC=on -D PKG_KOKKOS=on \
      -D Kokkos_ENABLE_CUDA=on -D Kokkos_ENABLE_OPENMP=on -D Kokkos_ARCH_AMPERE80=on \
      -D CMAKE_BUILD_TYPE=Release -D "CMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG" \
      -D CMAKE_CXX_COMPILER="$PWD/lammps/lib/kokkos/bin/nvcc_wrapper"
cmake --build lammps/build_kk_ampere80 -j
```

For another GPU, change the architecture in both places (`VOLTA70` and
`build_kk_volta70` for a V100, `HOPPER90` and `build_kk_hopper90` for an
H100). Then the Python side, in the Python that will run mscouple:

```bash
pip install ./mscouple                               # mscouple and mpi4py
cmake --build lammps/build --target install-python   # the lammps module
python mscouple/install.py lammps                    # checks the fix links and the imports
```

## Run the example

On a machine with one GPU:

```bash
cd example_couette
python -m mscouple --bind-to core --map-by slot \
    -np auto ../lammps/build/lmp -in in.md : \
    -np 1 ../lammps/build_kk_ampere80/lmp -k on g 1 t 1 -sf kk -pk kokkos newton on neigh half -in in.dpd
```

Under SLURM, set the partition and the site modules in
`example_couette/job_mscouple.slurm`, then run
`cd example_couette && sbatch job_mscouple.slurm`. The job reserves one GPU
node; mscouple starts the MD application on the node's other cores and takes
more nodes only while they shorten the run. The run's records go to
`example_couette/results_mscouple_<job id>/`.

## Tests

```bash
python -m unittest discover -s mscouple/tests
```

They test the controller, the manager, the driver and the SLURM growth,
mostly against fakes; a few driver tests run LAMMPS through `mpirun` and are
skipped when the `lammps` module is missing.

## License

mscouple (`mscouple/`) and the example (`example_couette/`) are released under
the MIT License (`LICENSE`). The bundled LAMMPS (`lammps/`) keeps its own
license, the GNU GPL version 2 (`lammps/LICENSE`), and the MUI headers in
`lammps/src/mui` are dual-licensed under the Apache License 2.0 and the GNU GPL
version 3. The coupling fix in `mscouple/src` is compiled into LAMMPS, so a
LAMMPS executable or library built with it is distributed under LAMMPS's
license.
