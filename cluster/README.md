# Cluster jobs

Build LAMMPS for mscouple on a SLURM cluster and run the Gate A cluster checks
(`REALLOCATION.md`, Plan) on one GPU node. The defaults are Palmetto 2's
(Clemson): the modules in `env.sh`, the partition and GPU type in the
`#SBATCH` lines. For another site, change those, or override them on the
`sbatch` command line.

| File | Role |
|---|---|
| `env.sh` | Modules (`MSC_MODULES`), the venv (`MSC_VENV`) and the modules its Python may come from (`MSC_PYTHON_MODULES`); every job sources it. |
| `setup_venv.sh` | Makes the venv from a Python >= 3.8 it finds (Palmetto 2: the miniforge3 module's), with mpi4py built against the module MPI; `job_build.slurm` runs it when the venv is missing. |
| `job_build.slurm` | `remake_cluster.sh` on an A100 node: `lammps/build` and `lammps/build_kk_ampere80`, each checked by `check_build.sh`. |
| `check_build.sh` | Opens one build the way mscouple does: shared libraries, styles, the fix's collective stop, GPU start-up. |
| `job_check.slurm` | `check.sh` on every core of one A100 node (64 slots; Palmetto 2 refuses `--exclusive`). |
| `check.sh`, `check_report.py` | The Gate A steps and their PASS/FAIL report, `results/check_<job id>/report.txt`. |

Palmetto 2 rules behind these steps:
- Login nodes are for editing, git, `module`, `sinfo`, `sacctmgr` and `sbatch`.
  Compiling, installing, testing and AI assistants (Claude Code included) run
  inside a job.
- Keep the clone and the venv in `/home` or `/project` (Indigo, mounted on
  every node); `/scratch` purges files after 30 days.
- Transfers above 100 MB go through the data transfer nodes,
  `hpcdtn01.rcd.clemson.edu` or `hpcdtn02.rcd.clemson.edu`.
- When you poll Slurm, leave at least 60 s between commands.

## 1. Get the code

Branch `cluster-gate-a` holds the code; `main` has an older fix and no mscouple.

`<repo>` below is the clone's directory, for example `~/Multiscale_software`
or one under `/project/<group>`. Every script finds its files relative to
itself or to the directory the job was submitted from, so any directory that
every node sees works.

If Palmetto has a GitHub key (`ssh -T git@github.com` greets you):

```bash
git clone --branch cluster-gate-a git@github.com:MuthComp-Group/Multiscale_software.git <repo>
```

Without one, make a bundle on the desktop and copy it through a transfer node:

```bash
git bundle create ~/ms.bundle cluster-gate-a              # desktop, in the repository
scp ~/ms.bundle <user>@hpcdtn01.rcd.clemson.edu:          # desktop
git clone --branch cluster-gate-a ~/ms.bundle <repo>      # Palmetto
```

Either way, check two things:
- `git rev-parse HEAD` prints the desktop's commit.
- `git status --porcelain --untracked-files=no` prints nothing.

Later fixes arrive with `git pull --ff-only`, or with a bundle of the new
commits. Resubmit the build job only when `mscouple/src` or `lammps/` changed.

## 2. Pre-flight on the login node

```bash
cd <repo>
module purge
module load gcc/12.3.0 openmpi/4.1.6 cuda/12.3.0
module list                                                     # all three listed
which g++ mpicxx mpirun nvcc cmake && cmake --version | head -1    # cmake >= 3.16
sinfo -p work1 -N -o '%N %c %G' | grep a100 | head -3           # 64 CPUs per node
sacctmgr -nP show assoc user=$USER format=account | sort -u     # more than one: set --account
sbatch --test-only cluster/job_build.slurm
sbatch --test-only cluster/job_check.slurm
```

If something doesn't match:
- **`module list` drops a module:** use `gcc/12.3.0 cuda/12.3.0 openmpi/5.0.1`.
  Pass it to both jobs as `--export=ALL,MSC_MODULES="..."`.
- **The A100 nodes don't have 64 CPUs:** give the check job
  `--ntasks-per-node=<CPUs>`.
- **Whole A100 nodes are slow to come free** (the check job pends with
  `(Resources)`): a quarter node covers the same Gate A checks, and the
  expected counts follow from the slots (ceiling and start 14, fixed 4 → 2 →
  10 or so). Submit
  `sbatch --ntasks-per-node=16 --mem=32G --time=01:00:00 cluster/job_check.slurm`;
  command-line options override the `#SBATCH` lines.

## 3. Build, then check

```bash
sbatch cluster/job_build.slurm                             # job B
sbatch --dependency=afterok:<B> cluster/job_check.slurm    # job C
squeue -u $USER
```

The first build also makes the venv. Palmetto 2's own `python3` is 3.6, so
`setup_venv.sh` takes the Python of the first module in `MSC_PYTHON_MODULES`
(`cluster/env.sh`) that has one; `build-<B>.out` names it
(`python3 of module ...`). `MSC_PYTHON=<path>` in `--export` overrides the
search.

Once it starts, the build takes up to about an hour and the check about 20-30
minutes. If the build fails, the check never starts: `scancel <C>` and read
`build-<B>.out`.

The venv goes to `~/venvs/mscouple` wherever the clone is. To put it
elsewhere, give both jobs the same `MSC_VENV=<path>` in `--export`.

## 4. Read the result

A good build ends `build-<B>.out` with two `check_build.sh` blocks
(`== lammps/build`, `== lammps/build_kk_ampere80`) followed by `done.`.

`cluster/results/check_<C>/report.txt` has one PASS, FAIL, WARN or SKIP line
per check. A pass on a 64-core A100 node has no FAIL and no SKIP, and its notes
show:
- ceiling 62 and start 62: 64 slots, less the GPU rank and the manager's core;
- the fixed schedule 16 → 8 → 45, where the manager moved 46 to the grid
  candidate 45;
- static at 62;
- auto starting at 62, with the null relaunch passed;
- resume continued from its checkpoint;
- every unit test OK, with LammpsStopTests 3 of 3.

Copy the whole directory back, for the record and the desktop comparison. It
is about 25 MB, under the 100 MB that may go through a login node; use
`hpcdtn01.rcd.clemson.edu` for anything larger.

```bash
scp -r <user>@slogin.palmetto.clemson.edu:<repo>/cluster/results/check_<C> cluster/results/   # desktop
```

If a job ended before writing `report.txt`, run
`python3 cluster/check_report.py cluster/results/check_<C>` on the desktop
copy; it needs only the standard library.
