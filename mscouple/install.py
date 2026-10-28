#!/usr/bin/env python3
"""Install mscouple into a LAMMPS source tree.

    python mscouple/install.py /path/to/lammps [--copy]

Links (or with --copy, copies) the `fix mui/multiscale` sources into
`lammps/src` and its documentation into `lammps/doc/src`, the same way the
MUI headers sit in `lammps/src/mui`. Rebuild LAMMPS afterwards as a shared
library (`-D BUILD_SHARED_LIBS=on`) so the runtime can drive it through the
Python library interface. The script then checks that the Python used for
`python -m mscouple` can import `lammps` and `mpi4py`. Standard library only.
"""

import argparse
import importlib.util
import os
import pathlib
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
FILES = {"src": ["fix_mui_multiscale.h", "fix_mui_multiscale.cpp"],
         "doc/src": ["fix_mui_multiscale.rst"]}
SOURCE_DIR = {"src": HERE / "src", "doc/src": HERE / "doc"}


def place(source, target, copy):
    if target.is_symlink() or target.exists():
        if target.is_symlink() and target.resolve() == source.resolve() and not copy:
            return "already linked"
        target.unlink()
    if copy:
        shutil.copy2(source, target)
        return "copied"
    target.symlink_to(os.path.relpath(source, target.parent))
    return "linked"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("lammps", help="LAMMPS source tree (the directory holding src/ and cmake/)")
    parser.add_argument("--copy", action="store_true", help="copy instead of symlinking")
    args = parser.parse_args(argv)
    root = pathlib.Path(args.lammps).resolve()
    if not (root / "src" / "lammps.h").is_file():
        raise SystemExit(f"{root} is not a LAMMPS source tree (no src/lammps.h)")
    if not (root / "src" / "mui" / "mui.h").is_file():
        raise SystemExit(f"MUI headers not found at {root / 'src' / 'mui'}; "
                         f"put the MUI source directory there first")
    for sub, names in FILES.items():
        dest = root / sub
        if not dest.is_dir():
            print(f"skip {sub}: {dest} does not exist")
            continue
        for name in names:
            print(f"{place(SOURCE_DIR[sub] / name, dest / name, args.copy):>15}  {dest / name}")
    missing = [m for m in ("lammps", "mpi4py") if importlib.util.find_spec(m) is None]
    if missing:
        print(f"\nnote: {sys.executable} cannot import {', '.join(missing)}; the runtime needs both "
              f"(`cmake --build BUILD --target install-python` and `pip install mpi4py`)")
    print("\nRebuild LAMMPS as a shared library, e.g.\n"
          f"  cmake -S {root}/cmake -B {root}/build -D BUILD_SHARED_LIBS=on -D PKG_MOLECULE=on\n"
          f"  cmake --build {root}/build -j\n"
          "then run coupled scripts with `python -m mscouple` in place of `mpirun`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
