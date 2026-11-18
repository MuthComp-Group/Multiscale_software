"""Where LAMMPS's per-atom arrays and neighbour pages sit in each rank's memory (E3 diagnostics).

    mpirun ... -np N python cluster/layout_probe.py --layout OUT -- DRIVER_ARGS -- LAMMPS_ARGS

runs mscouple's driver (mscouple/driver.py, imported as a module, otherwise
unchanged) and, when its script has finished, has every rank of the peer
append one JSON line to OUT: the address of each per-atom array and of the
first neighbour list's storage, the mapping it lies in (the heap or an
anonymous mapping of its own), that mapping's transparent huge pages, the
offsets between the arrays modulo 4 KiB, glibc's count of chunks it serves
by mmap, and the process ID (to match cluster/proc_probe.py's counts). cluster/lib_md.py writes the same record with --layout. Against
lib_md.py's runs it asks whether the driver's 2% faster pair time
(REALLOCATION.md, Status 2026-11-17) goes with a different placement of
LAMMPS's arrays. Standard library, mpi4py and the lammps module only.
"""
import sys


def mapping_of(addr):
    """The /proc/self/smaps entry containing addr: lo, hi, name ('anon' for an unnamed mapping) and its AnonHugePages."""
    hit = None
    with open("/proc/self/smaps") as fh:
        for line in fh:
            parts = line.split()
            if parts and "-" in parts[0] and len(parts) >= 5 and ":" in parts[3]:
                lo, hi = (int(v, 16) for v in parts[0].split("-"))
                hit = dict(lo=lo, hi=hi, name=parts[5] if len(parts) > 5 else "anon", huge_kb=None) \
                    if lo <= addr < hi else None
            elif hit is not None and parts and parts[0] == "AnonHugePages:":
                hit["huge_kb"] = int(parts[1])
                return hit
    return hit


def malloc_counts():
    """glibc's mallinfo2 (mallinfo before glibc 2.33): heap bytes, and chunks and bytes served by mmap."""
    import ctypes
    libc = ctypes.CDLL("libc.so.6")
    names = ("arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks", "fsmblks", "uordblks", "fordblks", "keepcost")
    for fn, ctype in (("mallinfo2", ctypes.c_size_t), ("mallinfo", ctypes.c_int)):
        if hasattr(libc, fn):
            info = type("Info", (ctypes.Structure,), {"_fields_": [(n, ctype) for n in names]})
            getattr(libc, fn).restype = info
            got = getattr(libc, fn)()
            return {"fn": fn, **{n: getattr(got, n) for n in ("arena", "hblks", "hblkhd", "uordblks")}}
    return None


def dump(lmp, comm, path):
    """Collective over the peer's communicator: rank 0 appends one JSON line per rank to path."""
    import ctypes
    import json
    import os
    rec = {"rank": comm.Get_rank(), "pid": os.getpid()}
    addrs = {}
    for name in ("x", "v", "f", "type", "mask", "tag", "image", "molecule", "q"):
        try:
            p = lmp.extract_atom(name)
        except Exception:      # noqa: BLE001 - a property this atom style lacks
            p = None
        if not p:
            continue
        addrs[name] = ctypes.cast(p[0] if name in ("x", "v", "f") else p, ctypes.c_void_p).value
    try:
        _, _, neigh = lmp.get_neighlist_element_neighbors(0, 0)
        addrs["neigh"] = ctypes.cast(neigh, ctypes.c_void_p).value
    except Exception:          # noqa: BLE001 - no neighbour list
        pass
    for name, addr in addrs.items():
        if not addr:
            continue
        m = mapping_of(addr)
        rec[name] = dict(addr=addr, mod4k=addr % 4096, mod2m=addr % (2 << 20),
                         where=m["name"] if m else None, map_kb=(m["hi"] - m["lo"]) // 1024 if m else None,
                         huge_kb=m["huge_kb"] if m else None)
    if addrs.get("x"):
        rec["minus_x_mod4k"] = {n: (a - addrs["x"]) % 4096 for n, a in addrs.items() if a and n != "x"}
    rec["nlocal"] = lmp.extract_global("nlocal")
    rec["nghost"] = lmp.extract_global("nghost")
    rec["nmax"] = lmp.extract_global("nmax")
    try:
        rec["malloc"] = malloc_counts()
    except OSError:
        rec["malloc"] = None
    rows = comm.gather(rec, root=0)
    if comm.Get_rank() == 0:
        with open(path, "a") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")


def main(argv):
    if len(argv) < 3 or argv[0] != "--layout" or argv[2] != "--":
        raise SystemExit(__doc__.strip().splitlines()[2].strip())
    out, rest = argv[1], argv[3:]
    import pathlib
    sys.path.insert(1, str(pathlib.Path(__file__).resolve().parents[1] / "mscouple"))
    import driver
    execute = driver.Driver.execute

    def execute_then_dump(self):
        execute(self)
        dump(self.lmp, self.comm, out)

    driver.Driver.execute = execute_then_dump
    return driver.main(rest)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
