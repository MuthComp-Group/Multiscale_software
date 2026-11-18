"""One peer of an E3 diagnostic arm: a LAMMPS input script run through LAMMPS's Python module.

    mpirun ... -np N python cluster/lib_md.py --lib LIB -- LAMMPS_ARGS -in SCRIPT

The communicator is split by MPI_APPNUM, as mscouple's driver and MUI's
mpi_split_by_app split an MPMD launch, and LIB (the liblammps.so.0 beside the
executable) is opened as the driver opens it, through mpi4py with its default
thread level. The script then runs in one `file` call: no driver, so no
chunks, no telemetry and no replay of its commands. Against the ordinary
launch (the `lmp` executable) it isolates what running LAMMPS as a library in
a Python process changes (cluster/e3.sh, runs lib and lib_both; REALLOCATION.md,
Status 2026-11-16).

Diagnostics of 2026-11-17 (runs lib_import and lib_lines), after job 20905470
left the 2% faster pair time to mscouple's driver itself: --import-driver
imports the driver module (mscouple/driver.py and the standard modules it
loads) before MPI and LAMMPS start, as a driver process has them, and
--lines issues the script's logical lines one at a time through `command`,
as the driver replays them, in place of one `file` call. --layout OUT has
each rank record where LAMMPS's arrays lie once the script has finished
(cluster/layout_probe.py).
"""
import argparse
import pathlib
import sys


def logical_lines(path):
    """The script's commands: comments dropped (outside quotes), lines ending in & joined, blanks skipped."""
    lines, pending = [], ""
    for raw in pathlib.Path(path).read_text().splitlines():
        quote, cut = None, len(raw)
        for i, ch in enumerate(raw):
            if quote:
                quote = None if ch == quote else quote
            elif ch in "\"'":
                quote = ch
            elif ch == "#":
                cut = i
                break
        text = raw[:cut].strip()
        text = f"{pending.rstrip()} {text}" if pending else text
        if text.endswith("&"):
            pending = text[:-1]
            continue
        pending = ""
        if text.strip():
            lines.append(text.strip())
    if pending.strip():
        lines.append(pending.strip())
    return lines


def main(argv):
    if "--" not in argv:
        raise SystemExit(__doc__.strip().splitlines()[2].strip())
    split = argv.index("--")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lib", required=True, help="path of the liblammps shared library to open")
    parser.add_argument("--import-driver", action="store_true", help="import mscouple's driver module first")
    parser.add_argument("--lines", action="store_true", help="issue the script line by line through command")
    parser.add_argument("--layout", help="file each rank's array placement is appended to after the script")
    args = parser.parse_args(argv[:split])
    if args.import_driver:
        sys.path.insert(1, str(pathlib.Path(__file__).resolve().parents[1] / "mscouple"))
        import driver  # noqa: F401
    lammps_args = argv[split + 1:]
    if "-in" not in lammps_args:
        raise SystemExit("lib_md.py: the LAMMPS arguments must contain -in SCRIPT")
    i = lammps_args.index("-in")
    script, cmdargs = lammps_args[i + 1], lammps_args[:i] + lammps_args[i + 2:]

    from mpi4py import MPI
    world = MPI.COMM_WORLD
    appnum = world.Get_attr(MPI.APPNUM)
    comm = world.Split(appnum if appnum is not None else 0, world.Get_rank())

    import lammps.core as core
    path = str(pathlib.Path(args.lib).resolve())
    original = core.CDLL

    def cdll(name, *a, **k):
        return original(path if pathlib.Path(str(name)).name.startswith("liblammps") else name, *a, **k)

    core.CDLL = cdll
    try:
        lmp = core.lammps(cmdargs=cmdargs, comm=comm)
    finally:
        core.CDLL = original
    if args.lines:
        for line in logical_lines(script):
            lmp.command(line)
    else:
        lmp.file(script)
    if args.layout:
        import layout_probe
        layout_probe.dump(lmp, comm, args.layout)
    lib = lmp.lib
    lmp.close()
    try:                        # as mscouple's driver closes: Kokkos before mpi4py finalizes MPI
        lib.lammps_kokkos_finalize()
    except (AttributeError, OSError):
        pass


if __name__ == "__main__":
    main(sys.argv[1:])
