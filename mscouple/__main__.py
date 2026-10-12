"""python -m mscouple <mpirun-style line>; see launch.py."""

import pathlib
import sys

if __package__ in (None, ""):
    # `python path/to/mscouple ...` runs this file as a script; import the package instead.
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
    from mscouple.launch import main
else:
    from .launch import main

sys.exit(main())
