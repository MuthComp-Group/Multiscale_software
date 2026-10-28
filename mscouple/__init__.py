"""mscouple: MUI-coupled LAMMPS peers with automatic CPU-rank allocation.

Contents:
  src/        fix mui/multiscale, installed into lammps/src by install.py
  launch.py   `python -m mscouple` command line (an mpirun line with -np auto)
  manager.py  segments, boundaries, relaunch and verification
  driver.py   runs one peer's unmodified script through the LAMMPS library
  controller.py, monitor.py  rank decision from the run's own telemetry
"""

__version__ = "0.1.0"
