"""Snapshot of one E3 run's MD processes while it runs (diagnostics of the 2.9% pair-time gap).

    python cluster/proc_probe.py RUN_DIR [--delay 90] [--seconds 30]

Started in the background before a run (e3.sh, E3_PROBE=1). After DELAY
seconds it finds the processes whose working directory is RUN_DIR and whose
command line runs in.md: the MD peer's ranks, whether the lmp executable or
Python running cluster/lib_md.py or mscouple's driver. Into RUN_DIR/proc/ it
writes each one's /proc/PID/maps and smaps_rollup, which show whether
LAMMPS's per-atom arrays lie in the heap or in mappings of their own (the
lmp executable has no layout probe of its own). Where `perf` is installed and
the kernel lets a user count its own processes' events, it then counts over
SECONDS seconds, per thread: the task clock, user-mode cycles and
instructions, and LD_BLOCKS_PARTIAL.ADDRESS_ALIAS (event 0x07, umask 0x01 on
Intel cores since Skylake): loads held back by an earlier store whose address
matches theirs in its low 12 bits but is not the same, so-called 4K aliasing.
info.json records what was found and done. Standard library only.
"""
import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

LAUNCHERS = {"mpirun", "mpiexec", "prterun", "prte", "prted", "orted", "timeout", "bash", "sh", "env", "srun"}
EVENTS = ("task-clock,cycles:u,instructions:u,cpu/event=0x07,umask=0x01,name=ld_alias/u",
          "task-clock,cycles:u,instructions:u,r0107:u")    # the raw form where perf does not know the named one


def md_processes(run_dir):
    """PIDs of the MD peer's ranks: working directory RUN_DIR, `-in` naming in.md, not a launcher."""
    pids = []
    me = os.getpid()
    for entry in pathlib.Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            if pathlib.Path(os.readlink(entry / "cwd")).resolve() != run_dir:
                continue
            argv = (entry / "cmdline").read_bytes().split(b"\0")
            exe = pathlib.Path(os.readlink(entry / "exe")).name
        except OSError:
            continue
        args = [a.decode(errors="replace") for a in argv if a]
        if not args or pathlib.Path(args[0]).name in LAUNCHERS or exe in LAUNCHERS:
            continue
        if not (exe.startswith("lmp") or exe.startswith("python")):
            continue
        if any(a in ("-in", "-i") and i + 1 < len(args) and pathlib.Path(args[i + 1]).name == "in.md"
               for i, a in enumerate(args)):
            pids.append(int(entry.name))
    return sorted(pids)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("run_dir")
    parser.add_argument("--delay", type=float, default=90.0, help="seconds to wait before the snapshot")
    parser.add_argument("--seconds", type=float, default=30.0, help="seconds perf counts for")
    args = parser.parse_args(argv)
    time.sleep(args.delay)
    run_dir = pathlib.Path(args.run_dir).resolve()
    out = run_dir / "proc"
    out.mkdir(parents=True, exist_ok=True)
    info = {"t_snapshot": time.time(), "delay_s": args.delay}
    pids = md_processes(run_dir)
    info["pids"] = pids
    for pid in pids:
        for name in ("maps", "smaps_rollup"):
            try:
                (out / f"{pid}.{name}").write_text(pathlib.Path(f"/proc/{pid}/{name}").read_text())
            except OSError as exc:
                info.setdefault("errors", []).append(f"{pid}/{name}: {exc}")
    try:
        info["perf_event_paranoid"] = pathlib.Path("/proc/sys/kernel/perf_event_paranoid").read_text().strip()
    except OSError:
        info["perf_event_paranoid"] = None
    perf = shutil.which("perf")
    info["perf"] = perf
    if perf and pids:
        version = subprocess.run([perf, "--version"], capture_output=True, text=True)
        info["perf_version"] = version.stdout.strip() or version.stderr.strip()
        for events in EVENTS:
            cmd = [perf, "stat", "-x", ",", "--per-thread", "-e", events, "-p", ",".join(map(str, pids)),
                   "-o", str(out / "perf.csv"), "--", "sleep", str(args.seconds)]
            info["perf_command"] = cmd
            info["t_perf_start"] = time.time()
            done = subprocess.run(cmd, capture_output=True, text=True)
            info["t_perf_end"] = time.time()
            info["perf_rc"] = done.returncode
            info["perf_stderr"] = done.stderr[-4000:]
            if done.returncode == 0 or "event" not in done.stderr.lower():
                break
    (out / "info.json").write_text(json.dumps(info, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
