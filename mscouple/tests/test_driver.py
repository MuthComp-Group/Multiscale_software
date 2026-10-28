#!/usr/bin/env python3
"""Unit tests for driver.py, manager.py and launch.py.

The driver is exercised against a fake LAMMPS object that records the commands
it receives, so the replay rule can be checked without LAMMPS or MPI:

    python -m unittest discover mscouple/tests
"""

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import types
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from mscouple import allocation  # noqa: E402
from mscouple import driver as drv  # noqa: E402
from mscouple import launch  # noqa: E402
from mscouple import manager as coupled_manager  # noqa: E402


class ParserTests(unittest.TestCase):
    def test_tokenize_honors_quotes(self):
        toks = drv.tokenize('if "${a} == 1" then "run 10" \'print x\' """multi word"""')
        self.assertEqual([t for t, _ in toks], ["if", "${a} == 1", "then", "run 10", "print x", "multi word"])
        self.assertEqual([q for _, q in toks], [False, True, False, True, True, True])

    def test_strip_comment_outside_quotes_only(self):
        self.assertEqual(drv.strip_comment('run 100 # tail'), 'run 100 ')
        self.assertEqual(drv.strip_comment('print "a # b" # c'), 'print "a # b" ')

    def test_logical_lines_join_continuations(self):
        with tempfile.NamedTemporaryFile("w", suffix=".in", delete=False) as f:
            f.write("units lj # c\nfix a all langevin 1 1 &\n    1.0 12 zero yes\n\nrun 10\n")
        self.assertEqual(list(drv.logical_lines(f.name)),
                         ["units lj", "fix a all langevin 1 1 1.0 12 zero yes", "run 10"])

    def test_parse_if_branches(self):
        br = drv.parse_if('if "${r} == 0" then "run ${n}" "reset_timestep 0" elif "${x} > 1" "print hi" else "print no"')
        self.assertEqual(br, [("${r} == 0", ["run ${n}", "reset_timestep 0"]), ("${x} > 1", ["print hi"]), (None, ["print no"])])

    def test_parse_run(self):
        self.assertEqual(drv.parse_run("run ${n} start 0 stop 5000 post no"),
                         ("${n}", {"upto": False, "start": "0", "stop": "5000", "pre": None, "post": "no"}))
        with self.assertRaises(ValueError):
            drv.parse_run('run 100 every 10 "print x"')


class FakeLammps:
    """Records commands; evaluates ${name} and plain numbers for the driver's helpers.

    After every run it writes the coupling manifest the real fix would write,
    with the cycle taken as step // 10 (the test script's cadence). The
    collective stop is emulated like the fix: `fix_modify ID stop S` sets the
    request, and at every exchange c of a run the other peer's request is
    `peer_stop(c, request)` (by default it asks for the same stop); the stop
    is agreed when both are S at c <= S. This copies the fix's rule so the
    driver's side can be tested; the rule itself is checked against the real
    fix in LammpsStopTests. Fixes are tracked by ID: a new coupling fix starts
    without a request, `unfix` removes it, and fix_modify of an unknown ID
    fails as in Modify::modify_fix. `info communication out overwrite FILE`
    writes the cutoff line Info::command prints (`cutoff` None writes none);
    the box and grid are fixed attributes.
    """

    lib = None                       # no Kokkos to finalize

    def __init__(self, variables, step=0, manifest_path=None):
        self.commands = []
        self.variables = dict(variables)
        self.step = step
        self.manifest_path = manifest_path
        self.coupled = False
        self.cutoff = 2.8
        self.globals = {"boxlo": [0.0, 0.0, 0.0], "boxhi": [10.0, 10.0, 10.0], "periodicity": [1, 1, 0],
                        "triclinic": 0, "procgrid": [1, 1, 1]}
        self.stop_request = self.stop_peer = self.stop_agreed = 0
        self.peer_stop = lambda cycle, request: request
        self.stop_supported = True
        self.fixes = set()

    def command(self, line):
        self.commands.append(line)
        word = line.split()[0]
        if word == "variable":
            _, name, style, *rest = line.split()
            expr = " ".join(rest)
            for k, v in self.variables.items():
                expr = expr.replace("${" + k + "}", str(v))
            self.variables[name] = float(expr) if style == "equal" else expr
        elif word == "run":
            before = self.step // 10
            self.step += int(line.split()[1])
            if self.coupled and self.manifest_path:
                cycle = self.step // 10
                for c in range(before + 1, cycle + 1):
                    self.stop_peer = self.peer_stop(c, self.stop_request)
                    if self.stop_request and self.stop_peer == self.stop_request and c <= self.stop_request:
                        self.stop_agreed = self.stop_request
                self.manifest_path.write_text(json.dumps({
                    "cycle": cycle, "last_exchange_cycle": cycle, "exchanges": cycle, "nevery": 10,
                    "stop_request": self.stop_request, "stop_peer": self.stop_peer,
                    "stop_agreed": self.stop_agreed}))
        elif word == "fix_modify":
            _, fix_id, key, value = line.split()
            if not self.stop_supported:
                raise Exception(f"ERROR: Fix couple mui/multiscale does not support fix_modify {key} command")
            if fix_id not in self.fixes:
                raise Exception(f"ERROR: Could not find fix_modify ID {fix_id}")
            self.stop_request = int(value)
        elif word == "fix":
            self.fixes.add(line.split()[1])
            if "mui/multiscale" in line:
                self.coupled = True
                self.stop_request = self.stop_peer = self.stop_agreed = 0
        elif word == "unfix":
            self.fixes.discard(line.split()[1])
            if line.split()[1] == "couple":
                self.coupled = False
        elif word == "read_restart":
            self.step = self.restart_step
        elif word == "reset_timestep":
            self.step = int(line.split()[1])
        elif word == "info":
            words = [t for t, _ in drv.tokenize(line)]
            assert words[1:4] == ["communication", "out", "overwrite"], line
            cutoff = f"Communication cutoff = {self.cutoff}\n" if self.cutoff is not None else ""
            pathlib.Path(words[4]).write_text("Communication information:\nCommunication mode = single\n" + cutoff)

    def extract_variable(self, name):
        return self.variables[name]

    def extract_global(self, name):
        return self.globals.get(name)

    def extract_setting(self, name):
        assert name == "dimension"
        return 3

    def get_thermo(self, what):
        assert what == "step"
        return float(self.step)

    def version(self):
        return 0

    def close(self):
        pass


class FakeComm:
    def __init__(self, size=1):
        self.size = size

    def Get_rank(self):
        return 0

    def Get_size(self):
        return self.size

    def bcast(self, obj, root=0):
        return obj

    def gather(self, obj, root=0):
        return [obj] * self.size

    def Barrier(self):
        pass


SCRIPT = """
variable n index 200
units lj
atom_style atomic
region box block 0 10 0 10 0 10
create_box 1 box
create_atoms 1 box
mass 1 1.0
group fluid region box
velocity fluid create 1.0 1 dist gaussian
fix nve fluid nve
run 2000
reset_timestep 0
velocity fluid ramp vx 0 1 z 0 10
fix couple fluid mui/multiscale mpi://md/interface box box 10 scale 1 1 1
group outer dynamic fluid region box every 10
run ${n}
"""


def make_driver(tmp, resume=None, every_known=True, script_text=SCRIPT, ranks=1):
    script = tmp / "in.test"
    script.write_text(script_text)
    args = types.SimpleNamespace(run_dir=str(tmp), segment=1 if resume else 0, peer="md", control=None,
                                 resume=None, window=5, uncoupled_chunk=0, workdir=None, lib="")
    if resume:
        ck = tmp / "seg00" / "md.checkpoint.json"
        ck.parent.mkdir(parents=True, exist_ok=True)
        ck.write_text(json.dumps(resume))
        args.resume = str(ck)
    d = drv.Driver(args, ["-log", "none", "-in", str(script)], FakeComm(ranks))
    fake = FakeLammps({"n": 200}, manifest_path=d.seg_dir / "md.manifest.json")
    fake.restart_step = resume["timestep"] if resume else None
    d.opened_with = []

    def open_lammps(lib, cmdargs, comm):
        d.opened_with.append((lib, cmdargs, comm))
        return fake
    # open() as in a launch: phase stamps, host map, LAMMPS instance
    with mock.patch.object(drv, "import_lammps", lambda: None), \
            mock.patch.object(drv, "open_lammps", open_lammps), \
            contextlib.redirect_stdout(io.StringIO()):
        d.open()
    d.log.close()
    d.log = None
    d.said = []
    d.say = d.said.append
    return d


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fresh_run_chunks_and_augments_fix(self):
        d = make_driver(self.root)
        d.execute()
        cmds = d.lmp.commands
        fix = [c for c in cmds if c.startswith("fix couple")][0]
        self.assertIn(" monitor ", fix)
        self.assertIn(" manifest ", fix)
        self.assertNotIn(" resume ", fix)
        self.assertEqual(d.every, 10)
        runs = [c for c in cmds if c.startswith("run ")]
        # equilibration is one uncoupled run; production of 200 steps is chunked in 5-cycle windows
        self.assertEqual(runs[0], "run 2000")
        self.assertEqual(runs[1:], ["run 50 post no"] + ["run 50 pre no post no"] * 2 + ["run 50 pre no"])
        self.assertEqual(d.steps_total, 2200)

    def test_replay_restores_and_skips(self):
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        d = make_driver(self.root, resume=ck)
        d.execute()
        cmds = d.lmp.commands
        words = [c.split()[0] for c in cmds]
        self.assertNotIn("units", words)
        self.assertNotIn("create_box", words)
        self.assertNotIn("create_atoms", words)
        self.assertNotIn("velocity", words)
        self.assertNotIn("reset_timestep", words)
        self.assertIn("read_restart /x/md.restart", cmds)
        self.assertEqual([c for c in cmds if c.startswith("group")], ["group outer dynamic fluid region box every 10"])
        fix = [c for c in cmds if c.startswith("fix couple")][0]
        self.assertTrue(fix.endswith(" resume 10"), fix)
        runs = [c for c in cmds if c.startswith("run ")]
        # equilibration skipped entirely; production resumed with 100 of 200 steps
        self.assertEqual(runs, ["run 50 post no", "run 50 pre no"])
        self.assertEqual(d.steps_total, 2200)
        self.assertEqual(d.lmp.step, 200)

    def test_stop_request_checkpoints_at_the_cycle(self):
        d = make_driver(self.root)
        (self.root / "control.json").write_text(json.dumps({"stop_at_cycle": 15}))
        d.execute()
        cmds = d.lmp.commands
        self.assertTrue(d.stopped)
        self.assertTrue(any(c.startswith("write_restart") for c in cmds))
        self.assertEqual(d.lmp.step, 150)
        ck = json.loads((d.seg_dir / "md.checkpoint.json").read_text())
        self.assertEqual((ck["timestep"], ck["cycle"], ck["steps_total"]), (150, 15, 2150))

    def test_scheduled_stop_bounds_the_first_chunk_of_a_resumed_segment(self):
        # a fixed schedule writes the stop before launch; resumed at cycle 10 with a
        # 30-cycle window, the first live chunk must end at the stop, not at 20
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        d = make_driver(self.root, resume=ck)
        d.window_cycles = 30
        (self.root / "control.json").write_text(json.dumps({"stop_at_cycle": 15}))
        d.execute()
        runs = [c for c in d.lmp.commands if c.startswith("run ")]
        self.assertEqual(runs, ["run 50 post no"])
        self.assertTrue(d.stopped)
        ck = json.loads((d.seg_dir / "md.checkpoint.json").read_text())
        self.assertEqual((ck["timestep"], ck["cycle"], ck["steps_total"]), (150, 15, 2150))

    def test_resumed_cycle_counts_from_the_checkpoint_before_a_manifest(self):
        # a shared time offset makes timestep / every differ from the fix's cycle
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 40, "peer": "md"}
        d = make_driver(self.root, resume=ck)
        d.every = 10
        d.lmp.step = 130
        self.assertEqual(d.cycle_before_chunk(None), 43)
        self.assertEqual(d.cycle_before_chunk({"cycle": 7}), 7)

    def test_if_branch_commands_are_dispatched(self):
        d = make_driver(self.root)

        def command(line, _orig=d.lmp.command):
            if line.startswith("if "):
                d.lmp.commands.append(line)      # stands in for LAMMPS choosing branch 1
                d.lmp.variables["__drv_branch"] = 1.0
                return
            _orig(line)
        d.lmp.command = command
        d.dispatch('if "1 == 1" then "run 20" else "print no"')
        self.assertIn("run 20", d.lmp.commands)
        self.assertNotIn("print no", d.lmp.commands)

    def test_only_file_readers_get_paths_resolved(self):
        d = make_driver(self.root)
        (d.script_dir / "cell.data").write_text("x")
        (d.script_dir / "old.lammpstrj").write_text("x")
        d.script_dir = d.script_dir.resolve()
        cwd = pathlib.Path.cwd().resolve()
        try:
            import os
            os.chdir(self.root / "seg00")
            self.assertEqual(d.resolve_inputs("read_data cell.data"), f"read_data {d.script_dir / 'cell.data'}")
            self.assertEqual(d.resolve_inputs("dump d all atom 100 old.lammpstrj"), "dump d all atom 100 old.lammpstrj")
            self.assertEqual(d.resolve_inputs("fix o all ave/chunk 10 1 10 c vx file old.lammpstrj"),
                             "fix o all ave/chunk 10 1 10 c vx file old.lammpstrj")
        finally:
            os.chdir(cwd)

    def test_unsupported_commands_are_refused(self):
        d = make_driver(self.root)
        with self.assertRaises(ValueError):
            d.dispatch("jump SELF loop")

    def test_minimize_is_not_repeated_on_replay(self):
        fresh = make_driver(self.root)
        fresh.dispatch("minimize 0 0 200 200")
        self.assertIn("minimize 0 0 200 200", fresh.lmp.commands)
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        d = make_driver(self.root, resume=ck)
        d.restored = True
        d.dispatch("minimize 0 0 200 200")
        self.assertNotIn("minimize 0 0 200 200", d.lmp.commands)


class ProcessorsTests(unittest.TestCase):
    """The user's processors command on replay at a different rank count."""

    def fit(self, line, nprocs, **kwargs):
        return drv.fit_processors(line, nprocs, **kwargs)[0]

    def test_compatible_grids_pass_unchanged(self):
        for line, n in [("processors * * *", 7), ("processors * * 1", 7), ("processors 2 2 *", 8),
                        ("processors 2 2 2", 8), ("processors 0 0 1", 4), ("processors 1 1 1", 1)]:
            self.assertEqual(drv.fit_processors(line, n), (line, []), line)

    def test_incompatible_factors_become_free(self):
        self.assertEqual(self.fit("processors 4 * *", 6), "processors * * *")
        # a factor that divides alone but not together with the ones before it
        self.assertEqual(self.fit("processors 2 2 2", 6), "processors 2 * *")
        self.assertEqual(self.fit("processors 4 2 *", 4), "processors 4 * *")
        line, notes = drv.fit_processors("processors 2 2 2", 4)
        self.assertEqual((line, notes), ("processors 2 2 *", ["Pz 2 -> *"]))

    def test_all_pinned_with_the_wrong_product(self):
        self.assertEqual(self.fit("processors 2 2 2", 16), "processors 2 2 *")
        self.assertEqual(self.fit("processors 2 4 1", 16), "processors 2 * 1")   # Pz = 1 kept (2d)
        self.assertEqual(self.fit("processors 1 1 1", 4), "processors * 1 1")

    def test_keywords_are_kept(self):
        line, notes = drv.fit_processors("processors 3 * 2 map xyz grid twolevel 4 * * 1 file grid.txt", 8)
        self.assertEqual(line, "processors * * 2 map xyz grid twolevel 4 * * 1 file grid.txt")
        self.assertEqual(notes, ["Px 3 -> *"])
        self.assertEqual(self.fit("processors 3 * * file 'my grid.txt'", 4), "processors * * * file 'my grid.txt'")
        # without a host map the NUMA grid cannot be judged and is left to LAMMPS
        self.assertEqual(self.fit("processors * * * grid numa numa_nodes 2", 5),
                         "processors * * * grid numa numa_nodes 2")

    def test_twolevel_at_a_count_that_is_not_a_multiple_is_dropped(self):
        # procmap.cpp: "Processors twogrid requires proc count be a multiple of core count"
        line, notes = drv.fit_processors("processors * * * grid twolevel 16 * * *", 23)
        self.assertEqual(line, "processors * * *")
        self.assertEqual(notes, ["'grid twolevel 16 * * *' dropped (23 ranks are not a multiple of 16)"])
        self.assertEqual(self.fit("processors * * * map xyz grid twolevel 4 * * 1", 6), "processors * * * map xyz")
        self.assertEqual(drv.fit_processors("processors * * * grid twolevel 16 * * *", 32),
                         ("processors * * * grid twolevel 16 * * *", []))

    def test_twolevel_structure_frees_pins_it_cannot_form(self):
        # 8 = 2 nodes x (4 1 1) cores: Px is 4 or 8, so Px = 2 goes although 2 divides 8
        self.assertEqual(self.fit("processors 2 * * grid twolevel 4 4 1 1", 8),
                         "processors * * * grid twolevel 4 4 1 1")
        self.assertEqual(self.fit("processors 4 * * grid twolevel 4 4 1 1", 8),
                         "processors 4 * * grid twolevel 4 4 1 1")

    def test_custom_grid_for_another_count_is_dropped(self):
        grid = lambda path: (2, 2, 2) if path == "g.txt" else None   # noqa: E731
        self.assertEqual(drv.fit_processors("processors * * * grid custom g.txt", 8, custom_grid=grid),
                         ("processors * * * grid custom g.txt", []))
        line, notes = drv.fit_processors("processors * * * grid custom g.txt map xyz", 12, custom_grid=grid)
        self.assertEqual(line, "processors * * * map xyz")
        self.assertEqual(notes, ["'grid custom g.txt' dropped (its 2x2x2 grid is not 12 ranks)"])
        # pins that match the dropped file are fitted like any other
        self.assertEqual(self.fit("processors 2 2 2 grid custom g.txt", 12, custom_grid=grid), "processors 2 2 *")
        # a file the driver cannot read is left for LAMMPS to report
        self.assertEqual(self.fit("processors * * * grid custom other.txt", 12, custom_grid=grid),
                         "processors * * * grid custom other.txt")

    def test_custom_grid_file_is_read_like_lammps(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "grid.txt"
            path.write_text("# LAMMPS custom grid\n\n  2 3 1   # Px Py Pz\n0 0 0 0\n")
            self.assertEqual(drv.read_custom_grid(path), (2, 3, 1))
            self.assertIsNone(drv.read_custom_grid(pathlib.Path(tmp) / "missing.txt"))
            self.assertEqual(self.fit(f"processors * * * grid custom {path}", 6), f"processors * * * grid custom {path}")
            self.assertEqual(self.fit(f"processors * * * grid custom {path}", 8), "processors * * *")

    def test_numa_grid_follows_the_host_map(self):
        # LAMMPS: ranks per NUMA domain = ranks of the first host by name // numa_nodes
        self.assertEqual(drv.procs_per_numa({"b": 4, "a": 6}, 2), 3)
        self.assertEqual(drv.procs_per_numa({"a": 1}, 2), 1)
        self.assertIsNone(drv.procs_per_numa(None, 2))
        self.assertEqual(self.fit("processors * * * grid numa", 5, hosts={"n1": 5}), "processors * * *")
        self.assertEqual(self.fit("processors * * * grid numa", 4, hosts={"n1": 4}), "processors * * * grid numa")
        self.assertEqual(self.fit("processors * * * grid numa numa_nodes 1", 5, hosts={"n1": 5}),
                         "processors * * * grid numa numa_nodes 1")
        self.assertEqual(self.fit("processors * * * grid numa", 10, hosts={"a": 6, "b": 4}), "processors * * *")

    def test_2d_boxes_keep_pz_at_one(self):
        # in 2d Pz must be 1, so pinned Px Py must multiply to the count
        line, notes = drv.fit_processors("processors 2 3 *", 12, dimension=2)
        self.assertEqual((line, notes), ("processors 2 * *", ["Py 3 -> *"]))
        self.assertEqual(self.fit("processors 2 3 *", 12), "processors 2 3 *")
        self.assertEqual(self.fit("processors 2 3 *", 6, dimension=2), "processors 2 3 *")
        self.assertEqual(self.fit("processors * * *", 7, dimension=2), "processors * * *")
        self.assertEqual(self.fit("processors 1 1 1", 4, dimension=2), "processors * 1 1")
        self.assertEqual(self.fit("processors * * * grid twolevel 4 2 2 1", 12, dimension=2),
                         "processors * * * grid twolevel 4 2 2 1")

    def test_feasibility_matches_procmap(self):
        self.assertEqual(len(drv.factor_triples(12)), 18)
        self.assertTrue(drv.grid_feasible([2, None, None], 6))
        self.assertFalse(drv.grid_feasible([2, 2, None], 6))
        self.assertFalse(drv.grid_feasible([2, 2, 2], 16))     # "Specified processors != physical processors"
        self.assertFalse(drv.grid_feasible([2, 3, None], 12, dimension=2))
        self.assertFalse(drv.grid_feasible([None] * 3, 6, style=("twolevel", 4, [None] * 3)))
        self.assertFalse(drv.grid_feasible([2, None, None], 4, style=("numa", 2)))   # numa refuses pins > 1
        self.assertTrue(drv.grid_feasible([1, None, None], 4, style=("numa", 2)))
        self.assertFalse(drv.grid_feasible([None] * 3, 8, dimension=2, style=("custom", (2, 2, 2))))

    def test_variable_factors_are_expanded(self):
        expand = {"${px}": "3"}.get
        self.assertEqual(self.fit("processors ${px} * *", 6, expand=expand), "processors ${px} * *")
        self.assertEqual(self.fit("processors ${px} * *", 4, expand=expand), "processors * * *")
        # not an integer after expansion: left for LAMMPS to judge
        self.assertEqual(self.fit("processors ${px} * *", 4, expand=lambda t: "v_x"), "processors ${px} * *")

    def replay(self, root, ranks, grid="2 2 2 map xyz"):
        script = SCRIPT.replace("atom_style atomic\n", f"atom_style atomic\nprocessors {grid}\n")
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        d = make_driver(root, resume=ck, script_text=script, ranks=ranks)
        d.execute()
        return d

    def test_replay_reissues_processors_before_read_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self.replay(pathlib.Path(tmp), ranks=4)
            cmds = d.lmp.commands
            self.assertNotIn("processors 2 2 2 map xyz", cmds)
            self.assertLess(cmds.index("processors 2 2 * map xyz"), cmds.index("read_restart /x/md.restart"))
            self.assertTrue(any("issued 'processors 2 2 * map xyz' for 4 ranks in place of "
                                "'processors 2 2 2 map xyz' (Pz 2 -> *)" in m for m in d.said), d.said)
        with tempfile.TemporaryDirectory() as tmp:
            cmds = self.replay(pathlib.Path(tmp), ranks=8).lmp.commands
            self.assertLess(cmds.index("processors 2 2 2 map xyz"), cmds.index("read_restart /x/md.restart"))

    def test_replay_drops_a_twolevel_grid_the_new_count_cannot_form(self):
        # passes the null relaunch at 32 ranks; the controller then picks 23
        with tempfile.TemporaryDirectory() as tmp:
            d = self.replay(pathlib.Path(tmp), ranks=23, grid="* * * grid twolevel 16 * * *")
            cmds = d.lmp.commands
            self.assertLess(cmds.index("processors * * *"), cmds.index("read_restart /x/md.restart"))
            self.assertTrue(any("dropped (23 ranks are not a multiple of 16)" in m for m in d.said), d.said)
        with tempfile.TemporaryDirectory() as tmp:
            cmds = self.replay(pathlib.Path(tmp), ranks=32, grid="* * * grid twolevel 16 * * *").lmp.commands
            self.assertIn("processors * * * grid twolevel 16 * * *", cmds)

    def test_replay_custom_grid_file_next_to_the_script(self):
        # LAMMPS reads the file from the segment directory; the driver resolves it
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "mscouple_test_grid8.txt").write_text("2 2 2\n")
            d = self.replay(root, ranks=8, grid="* * * grid custom mscouple_test_grid8.txt")
            issued = [c for c in d.lmp.commands if c.startswith("processors")]
            self.assertEqual(issued, [f"processors * * * grid custom {root.resolve() / 'mscouple_test_grid8.txt'}"])
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "mscouple_test_grid8.txt").write_text("2 2 2\n")
            d = self.replay(root, ranks=12, grid="* * * grid custom mscouple_test_grid8.txt")
            self.assertIn("processors * * *", d.lmp.commands)

    def test_2d_dimension_after_processors_is_used(self):
        # `dimension` is skipped on replay (it is in the restart) but still fixes Pz = 1
        script = SCRIPT.replace("units lj\n", "processors 2 3 *\nunits lj\ndimension 2\n")
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        with tempfile.TemporaryDirectory() as tmp:
            d = make_driver(pathlib.Path(tmp), resume=ck, script_text=script, ranks=12)
            d.execute()
            cmds = d.lmp.commands
            self.assertEqual(d.dimension, 2)
            self.assertNotIn("dimension 2", cmds)
            self.assertLess(cmds.index("processors 2 * *"), cmds.index("read_restart /x/md.restart"))
        with tempfile.TemporaryDirectory() as tmp:
            d = make_driver(pathlib.Path(tmp), resume=ck, script_text=script.replace("dimension 2", "dimension 3"),
                            ranks=12)
            d.execute()
            self.assertIn("processors 2 3 *", d.lmp.commands)

    def test_first_launch_fits_processors_before_the_box(self):
        # an `-np auto` start count need not fit a grid written for another count
        script = SCRIPT.replace("atom_style atomic\n", "processors 2 2 2 map xyz\natom_style atomic\n")
        with tempfile.TemporaryDirectory() as tmp:
            d = make_driver(pathlib.Path(tmp), script_text=script, ranks=6)
            d.execute()
            cmds = d.lmp.commands
            self.assertNotIn("processors 2 2 2 map xyz", cmds)
            self.assertEqual(cmds.index("processors 2 * * map xyz") + 1, cmds.index("create_box 1 box"))
            self.assertLess(cmds.index("atom_style atomic"), cmds.index("processors 2 * * map xyz"))
        with tempfile.TemporaryDirectory() as tmp:
            d = make_driver(pathlib.Path(tmp), script_text=script, ranks=8)
            d.execute()
            self.assertIn("processors 2 2 2 map xyz", d.lmp.commands)
            self.assertIn("issued 'processors 2 2 2 map xyz' for 8 ranks", d.said)

    def test_pinned_factors_are_the_written_ones(self):
        self.assertEqual(drv.pinned_factors("processors 2 * 0 map xyz"), [2, None, None])
        self.assertEqual(drv.pinned_factors("processors ${px} 1 *", expand={"${px}": "3"}.get), [3, 1, None])
        # not an integer after expansion: free, LAMMPS judges it
        self.assertEqual(drv.pinned_factors("processors ${px} * 2", expand=lambda t: "v_x"), [None, None, 2])
        # an unknown keyword does not hide the factors
        self.assertEqual(drv.pinned_factors("processors 2 2 * bogus 1"), [2, 2, None])
        self.assertEqual(drv.pinned_factors("processors * * * grid twolevel 16 * * *"), [None] * 3)
        # a custom grid file pins its whole grid; the last grid keyword counts
        grid = lambda path: (2, 3, 1) if path == "g.txt" else None   # noqa: E731
        self.assertEqual(drv.pinned_factors("processors * * * grid custom g.txt", custom_grid=grid), [2, 3, 1])
        self.assertEqual(drv.pinned_factors("processors * * * grid custom g.txt grid onelevel", custom_grid=grid),
                         [None] * 3)
        self.assertEqual(drv.pinned_factors("processors * * * grid custom other.txt", custom_grid=grid), [None] * 3)

    def statuses(self, root, script, ranks, resume=None):
        d = make_driver(root, resume=resume, script_text=script, ranks=ranks)
        (root / "control.json").write_text(json.dumps({"stop_at_cycle": 15}))
        d.execute()
        return d, json.loads((d.seg_dir / "md.status.json").read_text())

    def test_first_launch_fit_is_reported_in_the_status(self):
        # owner decision (2): the manager copies every substitution into manager.log
        script = SCRIPT.replace("atom_style atomic\n", "processors 2 2 2 map xyz\natom_style atomic\n")
        with tempfile.TemporaryDirectory() as tmp:
            d, st = self.statuses(pathlib.Path(tmp), script, ranks=6)
            self.assertEqual(st["processors_pinned"], [2, 2, 2])
            self.assertEqual(st["processors_notice"],
                             "issued 'processors 2 * * map xyz' for 6 ranks in place of "
                             "'processors 2 2 2 map xyz' (Py 2 -> *; Pz 2 -> *)")
            self.assertIn(st["processors_notice"], d.said)
        with tempfile.TemporaryDirectory() as tmp:
            _, st = self.statuses(pathlib.Path(tmp), script, ranks=8)
            self.assertEqual((st["processors_pinned"], st["processors_notice"]), ([2, 2, 2], None))
        with tempfile.TemporaryDirectory() as tmp:
            _, st = self.statuses(pathlib.Path(tmp), SCRIPT, ranks=6)
            self.assertEqual((st["processors_pinned"], st["processors_notice"]), (None, None))

    def test_replay_fit_is_reported_and_every_command_counts(self):
        # each processors command resets the pins in LAMMPS: the last one's are reported,
        # and every change is in the notice
        script = SCRIPT.replace("atom_style atomic\n",
                                "processors 4 * *\nprocessors * * * grid twolevel 16 * * *\natom_style atomic\n")
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        with tempfile.TemporaryDirectory() as tmp:
            _, st = self.statuses(pathlib.Path(tmp), script, ranks=6, resume=ck)
            self.assertEqual(st["processors_pinned"], [None] * 3)
            first, second = st["processors_notice"].split(" | ")
            self.assertIn("(Px 4 -> *)", first)
            self.assertIn("dropped (6 ranks are not a multiple of 16)", second)


class ScriptProcessorsTests(unittest.TestCase):
    """The processors command read from the script text before launch (P0.6b), without LAMMPS."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))

    def scan(self, text, variables=None, environ=None, **files):
        for name, body in files.items():
            (self.dir / name.replace("_", ".")).write_text(body)
        script = self.dir / "in.md"
        script.write_text(text)
        return drv.script_processors(script, variables, workdir=self.dir, environ=environ or {})

    def test_literal_factors_before_the_system_is_created(self):
        out = self.scan("units lj\nprocessors 2 * *  # pinned\nregion box block 0 1 0 1 0 1\ncreate_box 1 box\n"
                        "processors 4 * *\n")
        self.assertEqual((out["line"], out["pins"], out["dimension"], out["unknown"]),
                         ("processors 2 * *", [2, None, None], 3, None))
        self.assertIsNone(self.scan("units lj\nread_data x.data\n")["line"])        # no processors command
        last = self.scan("processors 2 * *\nprocessors * * 1\nread_data x.data\n")  # the last one takes effect
        self.assertEqual(last["pins"], [None, None, 1])

    def test_variables_the_text_gives(self):
        text = "processors ${px} * $z\ncreate_box 1 box\n"
        self.assertEqual(self.scan(text, {"px": "2", "z": "1"})["pins"], [2, None, 1])
        out = self.scan("variable px index 3 4\nvariable z string 1\n" + text)
        self.assertEqual((out["pins"], out["unknown"]), ([3, None, 1], None))
        # a -var value is not redefined by the script's index variable, as in LAMMPS
        self.assertEqual(self.scan("variable px index 3\nvariable z index 1\n" + text, {"px": "2"})["pins"],
                         [2, None, 1])
        out = self.scan("variable px getenv MSC_PX\nvariable z index 1\n" + text, environ={"MSC_PX": "5"})
        self.assertEqual(out["pins"], [5, None, 1])
        out = self.scan("dimension ${d}\nprocessors 2 * *\nread_data x.data\n", {"d": "2"})
        self.assertEqual((out["dimension"], out["pins"]), (2, [2, None, None]))

    def test_factors_the_text_cannot_tell_are_unknown(self):
        cases = {
            "variable px equal 2\nprocessors ${px} * *\nread_data x.data\n": "variable the text does not give",
            "processors $(2*1) * *\nread_data x.data\n": "variable the text does not give",
            "if \"${a} > 1\" then \"processors 2 * *\"\nread_data x.data\n": "inside an if branch",
            "if \"${a} > 1\" then \"variable px index 2\"\nprocessors ${px} * *\nread_data x.data\n":
                "variable the text does not give",
            "include missing.in\nread_data x.data\n": "cannot be followed",
            "processors * * * grid custom nofile.txt\nread_data x.data\n": "cannot be read",
            "dimension ${d}\nread_data x.data\n": "not given by the text",
        }
        for text, why in cases.items():
            self.assertIn(why, self.scan(text)["unknown"] or "", text)
        # an if branch that sets nothing the command needs leaves the text readable
        out = self.scan("if \"${a} > 1\" then \"print hi\"\nprocessors 2 * *\nread_data x.data\n")
        self.assertEqual((out["pins"], out["unknown"]), ([2, None, None], None))

    def test_include_files_and_custom_grids(self):
        out = self.scan("include setup.in\nread_data x.data\n", setup_in="variable px index 2\nprocessors ${px} 3 *\n")
        self.assertEqual((out["pins"], out["unknown"]), ([2, 3, None], None))
        out = self.scan("processors * * * grid custom grid.txt\nread_data x.data\n", grid_txt="# grid\n2 3 4\n")
        self.assertEqual(out["pins"], [2, 3, 4])
        # an include that includes itself cannot be followed to its end
        self.assertIn("nest too deep", self.scan("include loop.in\n", loop_in="include loop.in\n")["unknown"])
        # the same file included twice is read twice
        out = self.scan("include a.in\ninclude a.in\nprocessors 2 * *\nread_data x.data\n", a_in="units lj\n")
        self.assertEqual((out["pins"], out["unknown"]), ([2, None, None], None))


class GeometryTests(unittest.TestCase):
    """Contract G3: the box, grid and ghost cutoff the manager builds candidates from."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_comm_cutoff_is_parsed_from_info(self):
        self.assertEqual(drv.parse_comm_cutoff("Communication mode = single\nCommunication cutoff = 3.3000000000000003\n"),
                         3.3000000000000003)
        multi = ("Communication mode = multi\nCommunication cutoff for collection 1 = 2.5\n"
                 "Communication cutoff for collection 2 = 4.25\n")
        self.assertEqual(drv.parse_comm_cutoff(multi), 4.25)
        # comm_modify mode multi/old prints one cutoff per atom type (info.cpp, comm->mode == 2)
        multi_old = ("Communication mode = multi/old\nCommunication cutoff for type 1 = 2.8\n"
                     "Communication cutoff for type 2 = 3.1000000\n")
        self.assertEqual(drv.parse_comm_cutoff(multi_old), 3.1)
        self.assertIsNone(drv.parse_comm_cutoff("Comm style = brick,  Comm layout = uniform\n"))

    def test_a_missing_cutoff_is_logged_once(self):
        d = make_driver(self.root)
        d.lmp.cutoff = None
        d.execute()
        missing = [m for m in d.said if m.startswith("no communication cutoff")]
        self.assertEqual(len(missing), 1, d.said)
        self.assertIsNone(json.loads((d.seg_dir / "md.status.json").read_text())["ghost_cutoff"])

    def test_status_carries_box_grid_and_cutoff(self):
        d = make_driver(self.root)
        d.lmp.globals["procgrid"] = [1, 1, 2]
        statuses = []
        write_status = d.write_status

        def capture(**fields):
            write_status(**fields)
            statuses.append(json.loads((d.seg_dir / "md.status.json").read_text()))
        d.write_status = capture
        runs = {"n": 0}
        command = d.lmp.command

        def cutoff_per_run(line):
            # the production run's pair style has a longer cutoff than equilibration
            if line.startswith("run ") and "pre no" not in line:
                runs["n"] += 1
                d.lmp.cutoff = 2.8 if runs["n"] == 1 else 3.3
            command(line)
        d.lmp.command = cutoff_per_run
        d.execute()
        for st in statuses:
            self.assertEqual(st["box"], {"lo": [0.0, 0.0, 0.0], "hi": [10.0, 10.0, 10.0],
                                         "periodic": [True, True, False]})
            self.assertEqual((st["dimension"], st["procgrid"]), (3, [1, 1, 2]))
        # read once after each run's first chunk: equilibration, then production
        self.assertEqual([st["ghost_cutoff"] for st in statuses], [2.8] + [3.3] * (len(statuses) - 1))
        infos = [c for c in d.lmp.commands if c.startswith("info ")]
        self.assertEqual(len(infos), 2)
        self.assertEqual(list(d.seg_dir.glob("*.comm_info.txt")), [])

    def test_triclinic_box_reports_tilt_and_missing_reads_are_tolerated(self):
        d = make_driver(self.root)
        d.lmp.globals.update(triclinic=1, xy=0.5, xz=0.0, yz=-0.25)
        self.assertEqual(d.geometry()["box"]["tilt"], [0.5, 0.0, -0.25])
        d.lmp.globals.pop("periodicity")
        self.assertEqual(d.geometry(), {"box": None, "dimension": 3, "procgrid": None})
        # an info command that wrote no file reads as None (run_steps keeps the last value)
        d.lmp.command = lambda line: d.lmp.commands.append(line)
        self.assertIsNone(d.read_ghost_cutoff())


class PhaseTests(unittest.TestCase):
    """Contract A: launch phases and hosts in the status, stop stamps in the checkpoint."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def stopped_driver(self, ranks=1):
        d = make_driver(self.root, ranks=ranks)
        statuses = []
        write_status = d.write_status

        def capture(**fields):
            write_status(**fields)
            statuses.append(json.loads((d.seg_dir / "md.status.json").read_text()))
        d.write_status = capture
        (self.root / "control.json").write_text(json.dumps({"stop_at_cycle": 15}))
        d.execute()
        self.assertTrue(d.stopped)
        return d, statuses

    def test_open_stamps_imports_lammps_and_hosts(self):
        before = time.time()
        d = make_driver(self.root, ranks=2)
        ph = d.phases
        self.assertLessEqual(ph["t_start"], before)
        self.assertLessEqual(before, ph["t_imports"])
        self.assertLessEqual(ph["t_imports"], ph["t_lammps_open"])
        self.assertEqual(d.opened_with, [("", ["-log", "none"], d.comm)])
        d.write_status(cycle=None)     # the first status write already has the host map
        st = json.loads((d.seg_dir / "md.status.json").read_text())
        self.assertEqual(st["hosts"], {drv.processor_name(): 2})
        self.assertEqual((st["phases"]["t_imports"], st["phases"]["t_lammps_open"]),
                         (ph["t_imports"], ph["t_lammps_open"]))

    def test_status_carries_phases_and_hosts(self):
        d, statuses = self.stopped_driver(ranks=3)
        self.assertEqual(set(statuses[0]["phases"]),
                         {"t_start", "t_imports", "t_lammps_open", "t_replay_done", "t_first_exchange"})
        first = statuses[0]["phases"]
        self.assertLessEqual(first["t_start"], first["t_imports"])
        self.assertLessEqual(first["t_imports"], first["t_lammps_open"])
        self.assertLessEqual(first["t_lammps_open"], first["t_replay_done"])
        for st in statuses:
            self.assertEqual(st["hosts"], {drv.processor_name(): 3})
        # the uncoupled equilibration chunk exchanged nothing
        self.assertIsNone(statuses[0]["cycle"])
        self.assertIsNone(statuses[0]["phases"]["t_first_exchange"])
        last = statuses[-1]["phases"]
        self.assertIsNotNone(last["t_first_exchange"])
        self.assertLessEqual(last["t_start"], last["t_replay_done"])
        self.assertLessEqual(last["t_replay_done"], last["t_first_exchange"])
        # the first chunk with an exchange is stamped once, not moved later
        firsts = {st["phases"]["t_first_exchange"] for st in statuses if st["phases"]["t_first_exchange"]}
        self.assertEqual(len(firsts), 1)

    def test_checkpoint_stamps_stop_restart_and_exit(self):
        d, statuses = self.stopped_driver()
        path = d.seg_dir / "md.checkpoint.json"
        ck = json.loads(path.read_text())
        self.assertLessEqual(statuses[-1]["phases"]["t_first_exchange"], ck["t_stop_reached"])
        self.assertLessEqual(ck["t_stop_reached"], ck["t_restart_written"])
        self.assertNotIn("t_exit", ck)
        d.close(record_exit=True)
        after = json.loads(path.read_text())
        self.assertGreaterEqual(after["t_exit"], after["t_restart_written"])
        self.assertEqual({k: v for k, v in after.items() if k != "t_exit"}, ck)
        self.assertEqual([p.name for p in d.seg_dir.glob("*.tmp")], [])

    def test_failed_driver_does_not_stamp_an_exit(self):
        d, _ = self.stopped_driver()
        d.close(record_exit=False)
        self.assertNotIn("t_exit", json.loads((d.seg_dir / "md.checkpoint.json").read_text()))

    def test_phases_passed_in_are_kept(self):
        args = types.SimpleNamespace(run_dir=str(self.root), segment=0, peer="md", control=None,
                                     resume=None, window=5, uncoupled_chunk=0, workdir=None, lib="")
        script = self.root / "in.test"
        script.write_text(SCRIPT)
        d = drv.Driver(args, ["-in", str(script)], FakeComm(), phases={"t_imports": 5.0})
        self.assertEqual(d.phases["t_imports"], 5.0)
        self.assertEqual(d.phases["t_start"], drv.T_START)


class StopTests(unittest.TestCase):
    """Contract G4: the two peers stop at S only when both fixes requested S in time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def control(self, stop):
        (self.root / "control.json").write_text(json.dumps({"stop_at_cycle": stop}))

    def run_driver(self, peer_stop=None, on_status=None, resume=None):
        """Execute SCRIPT (production: cycles 0-20, 5-cycle chunks); returns (driver, statuses)."""
        d = make_driver(self.root, resume=resume)
        if peer_stop:
            d.lmp.peer_stop = peer_stop
        statuses = []
        write_status = d.write_status

        def capture(**fields):
            write_status(**fields)
            statuses.append(json.loads((d.seg_dir / "md.status.json").read_text()))
            if on_status:
                on_status(statuses[-1])
        d.write_status = capture
        d.execute()
        return d, statuses

    @staticmethod
    def runs(d):
        return [c for c in d.lmp.commands if c.startswith("run ") and c != "run 2000"]

    def test_stop_block_states(self):
        self.assertEqual(drv.stop_block(None, None, 0), {"requested": None, "state": "none", "cycle": None})
        self.assertEqual(drv.stop_block(15, None, 0)["state"], "pending")      # before the fix exchanged
        self.assertEqual(drv.stop_block(15, 10, 0)["state"], "pending")
        self.assertEqual(drv.stop_block(15, 15, 0)["state"], "declined")
        self.assertEqual(drv.stop_block(15, 16, 0)["state"], "declined")
        self.assertEqual(drv.stop_block(15, 15, 15), {"requested": 15, "state": "agreed", "cycle": 15})
        # an agreed stop is the one reported, whatever the control file asks for now
        self.assertEqual(drv.stop_block(30, 10, 15), {"requested": 15, "state": "agreed", "cycle": 10})
        self.assertEqual(drv.stop_block(None, 10, 15)["state"], "agreed")
        self.assertEqual((drv.control_stop(None), drv.control_stop({}), drv.control_stop({"stop_at_cycle": "7"})),
                         (None, None, 7))
        self.assertEqual((drv.agreed_stop(None), drv.agreed_stop({"cycle": 3}), drv.agreed_stop({"stop_agreed": 9})),
                         (0, 0, 9))

    def test_agreed_stop_ends_the_peer_at_the_cycle(self):
        self.control(15)
        d, statuses = self.run_driver()
        self.assertTrue(d.stopped)
        self.assertEqual(d.lmp.step, 150)
        # handed to the fix once, before the first coupled chunk
        modifies = [c for c in d.lmp.commands if c.startswith("fix_modify")]
        self.assertEqual(modifies, ["fix_modify couple stop 15"])
        first_run = d.lmp.commands.index("run 50 post no")
        self.assertLess(d.lmp.commands.index("fix_modify couple stop 15"), first_run)
        self.assertEqual(self.runs(d), ["run 50 post no", "run 50 pre no post no", "run 50 pre no post no"])
        # agreed at the first exchange, reported from the first coupled chunk on
        self.assertEqual([st["stop"]["state"] for st in statuses], ["pending"] + ["agreed"] * 4)
        self.assertEqual(statuses[-1]["stop"], {"requested": 15, "state": "agreed", "cycle": 15})
        self.assertTrue(statuses[-1]["checkpoint"])
        ck = json.loads((d.seg_dir / "md.checkpoint.json").read_text())
        self.assertEqual((ck["cycle"], ck["manifest"]["stop_agreed"]), (15, 15))

    def test_stop_the_peer_never_requested_is_declined_and_the_run_goes_on(self):
        # the other driver never saw the control file: neither peer stops, nobody waits
        self.control(15)
        d, statuses = self.run_driver(peer_stop=lambda cycle, request: 0)
        self.assertFalse(d.stopped)
        self.assertEqual(d.lmp.step, 200)
        self.assertFalse(any(c.startswith("write_restart") for c in d.lmp.commands))
        self.assertFalse((d.seg_dir / "md.checkpoint.json").exists())
        # the chunk still ends at the stop; afterwards the request is taken back
        self.assertEqual(self.runs(d), ["run 50 post no"] + ["run 50 pre no post no"] * 2 + ["run 50 pre no"])
        self.assertEqual([c for c in d.lmp.commands if c.startswith("fix_modify")],
                         ["fix_modify couple stop 15", "fix_modify couple stop 0"])
        by_cycle = {st["cycle"]: st["stop"] for st in statuses if st["cycle"] is not None and not st.get("finished")}
        self.assertEqual(by_cycle[10]["state"], "pending")
        self.assertEqual(by_cycle[15], {"requested": 15, "state": "declined", "cycle": 15})
        self.assertEqual(by_cycle[20]["state"], "declined")
        self.assertTrue(statuses[-1]["finished"])
        self.assertIn("stop at cycle 15 was not agreed with the peer in time; running on at cycle 15", d.said)

    def test_a_declined_stop_is_replaced_by_a_fresh_one(self):
        # the manager re-issues after a "declined" status; the peer agrees to the fresh stop
        self.control(15)

        def manager(status):
            if status["stop"]["state"] == "declined" and status["stop"]["requested"] == 15:
                self.control(18)
        d, statuses = self.run_driver(peer_stop=lambda cycle, request: request if request == 18 else 0,
                                      on_status=manager)
        self.assertTrue(d.stopped)
        self.assertEqual(d.lmp.step, 180)
        self.assertEqual(self.runs(d)[-1], "run 30 pre no post no")
        self.assertEqual([c for c in d.lmp.commands if c.startswith("fix_modify")],
                         ["fix_modify couple stop 15", "fix_modify couple stop 18"])
        self.assertEqual(statuses[-1]["stop"], {"requested": 18, "state": "agreed", "cycle": 18})

    def test_the_driver_stops_only_on_the_agreement_the_manifest_reports(self):
        # The fake applies the fix's verdict (agreed when both requests are S at an exchange
        # c <= S); here only the driver's side is checked: it stops at S iff the manifest
        # reports stop_agreed == S at that chunk end. LammpsStopTests checks the rule itself.
        for first_push, stops in ((15, True), (16, False)):
            with self.subTest(first_push=first_push), tempfile.TemporaryDirectory() as tmp:
                self.root = pathlib.Path(tmp)
                self.control(15)
                d, _ = self.run_driver(peer_stop=lambda cycle, request: request if cycle >= first_push else 0)
                self.assertEqual((d.stopped, d.lmp.step), (stops, 150 if stops else 200))

    def test_an_agreed_stop_is_kept_when_the_control_changes(self):
        self.control(15)

        def manager(status):
            if status["cycle"] == 5:
                self.control(30)          # a later rewrite cannot move a stop the peer agreed to
        d, statuses = self.run_driver(on_status=manager)
        self.assertTrue(d.stopped)
        self.assertEqual(d.lmp.step, 150)
        self.assertEqual([c for c in d.lmp.commands if c.startswith("fix_modify")], ["fix_modify couple stop 15"])
        self.assertEqual(statuses[-1]["stop"], {"requested": 15, "state": "agreed", "cycle": 15})
        self.assertIn("control asks for a stop at 30; keeping the stop at cycle 15 agreed with the peer", d.said)

    def test_a_scheduled_stop_one_cycle_after_the_resume_is_agreed(self):
        # consecutive fixed-schedule boundaries: resumed at 10, stop at 11
        ck = {"restart": "/x/md.restart", "timestep": 100, "steps_total": 2100, "cycle": 10, "peer": "md"}
        self.control(11)
        d, statuses = self.run_driver(resume=ck)
        self.assertTrue(d.stopped)
        self.assertEqual(self.runs(d), ["run 10 post no"])
        self.assertEqual(statuses[-1]["stop"], {"requested": 11, "state": "agreed", "cycle": 11})

    def test_running_past_an_agreed_stop_is_an_error(self):
        d = make_driver(self.root)
        d.fix_id = "couple"
        (d.seg_dir / "md.manifest.json").write_text(json.dumps({"cycle": 15, "stop_agreed": 12, "exchanges": 15}))
        with self.assertRaisesRegex(RuntimeError, "ran past the stop at cycle 12 agreed with the peer: at 15"):
            d.after_chunk()

    def test_a_build_without_the_collective_stop_is_reported(self):
        self.control(15)
        d = make_driver(self.root)
        d.lmp.stop_supported = False
        with self.assertRaisesRegex(RuntimeError, "predates the collective stop"):
            d.execute()

    def test_a_stop_handed_to_a_removed_fix_is_reported_as_such(self):
        d = make_driver(self.root)
        d.fix_id, d.every = "couple", 10          # the driver missed an unfix
        with self.assertRaisesRegex(RuntimeError, "coupling fix couple no longer exists"):
            d.hand_stop(15, 0, 0)

    def test_a_control_file_removed_mid_segment_withdraws_the_stop(self):
        # the manager drops a boundary the peers declined by deleting control.json
        self.control(15)

        def manager(status):
            if status["cycle"] == 15 and status["stop"]["state"] == "declined":
                (self.root / "control.json").unlink()
        d, statuses = self.run_driver(peer_stop=lambda cycle, request: 0, on_status=manager)
        self.assertFalse(d.stopped)
        self.assertEqual([c for c in d.lmp.commands if c.startswith("fix_modify")],
                         ["fix_modify couple stop 15", "fix_modify couple stop 0"])
        self.assertEqual(statuses[-1]["stop"]["state"], "none")
        self.assertTrue(statuses[-1]["finished"])

    def test_a_control_file_that_vanishes_while_read_is_no_control(self):
        d = make_driver(self.root)
        self.assertIsNone(d.read_control())                      # absent
        self.control(15)
        with mock.patch.object(pathlib.Path, "read_text", side_effect=FileNotFoundError("gone")):
            self.assertIsNone(d.read_control())                  # unlinked between listing and reading
        (self.root / "control.json").write_text('{"stop_at')
        self.assertIsNone(d.read_control())                      # not JSON
        (self.root / "control.json").unlink()
        (self.root / "control.json").mkdir()
        self.assertIsNone(d.read_control())                      # unreadable

    def test_an_error_on_rank_0_is_raised_on_every_rank(self):
        d = make_driver(self.root)
        sent = []
        d.comm.bcast = lambda obj, root=0: sent.append(obj) or obj
        with self.assertRaises(FileNotFoundError):              # rank 0 keeps the original error
            d.on_rank0(lambda: (self.root / "missing").read_text())
        self.assertEqual(sent[0][0], "error")
        d.rank = 1                                               # another rank receives it and fails too
        d.comm.bcast = lambda obj, root=0: sent[0]
        with self.assertRaisesRegex(RuntimeError, "rank 0 of peer md failed: FileNotFoundError"):
            d.on_rank0(lambda: self.fail("only rank 0 evaluates"))
        d.rank = 0
        d.comm.bcast = lambda obj, root=0: obj
        self.assertEqual(d.on_rank0(lambda: 7), 7)

    def test_unfix_ends_the_coupled_phase(self):
        # a stop beyond the coupled run, withdrawn by the manager during an uncoupled tail
        self.control(25)

        def manager(status):
            if status["cycle"] == 20 and (self.root / "control.json").exists():
                (self.root / "control.json").unlink()
        d = make_driver(self.root, script_text=SCRIPT + "unfix couple\nrun 100\n")
        statuses = []
        write_status = d.write_status

        def capture(**fields):
            write_status(**fields)
            statuses.append(json.loads((d.seg_dir / "md.status.json").read_text()))
            manager(statuses[-1])
        d.write_status = capture
        d.execute()
        self.assertFalse(d.stopped)
        cmds = d.lmp.commands
        tail = cmds[cmds.index("unfix couple") + 1:]
        # one uncoupled chunk, nothing handed to the removed fix
        self.assertEqual([c for c in tail if c.startswith(("run ", "fix_modify"))], ["run 100"])
        self.assertEqual([c for c in cmds if c.startswith("fix_modify")], ["fix_modify couple stop 25"])
        self.assertIsNone(d.fix_id)
        self.assertIn("coupling fix couple removed; later runs are chunked as uncoupled", d.said)
        self.assertEqual((statuses[-1]["cycle"], statuses[-1]["every"]), (20, None))
        self.assertNotEqual(statuses[-1]["stop"]["state"], "agreed")
        self.assertTrue(statuses[-1]["finished"])

    def test_a_redefined_coupling_fix_is_handed_the_stop_again(self):
        # the fresh fix starts without a request; the stale manifest of the removed one is ignored
        script = SCRIPT.replace("run ${n}", "run 100\nunfix couple\n"
                                "fix couple fluid mui/multiscale mpi://md/interface box box 10\nrun 100")
        self.control(15)
        d = make_driver(self.root, script_text=script)
        d.execute()
        self.assertTrue(d.stopped)
        self.assertEqual(d.lmp.step, 150)
        self.assertEqual([c for c in d.lmp.commands if c.startswith("fix_modify")],
                         ["fix_modify couple stop 15", "fix_modify couple stop 15"])
        ck = json.loads((d.seg_dir / "md.checkpoint.json").read_text())
        self.assertEqual((ck["cycle"], ck["manifest"]["stop_agreed"]), (15, 15))


REPO = pathlib.Path(__file__).resolve().parents[2]
LAMMPS_CPU = REPO / "lammps" / "build"


def lammps_unavailable():
    """Why the two-peer LAMMPS checks cannot run here, or None when they can."""
    if not (LAMMPS_CPU / "lmp").is_file() or not (LAMMPS_CPU / "liblammps.so").is_file():
        return f"no CPU LAMMPS build with liblammps.so in {LAMMPS_CPU}"
    if not shutil.which("mpirun"):
        return "no mpirun on PATH"
    for module in ("lammps", "mpi4py"):
        if importlib.util.find_spec(module) is None:
            return f"module {module} is not importable by {sys.executable}"
    return None


# One small LJ box per peer (125 atoms, one rank) with the coupling fix at a
# 10-step cadence and an identity map; the two peers differ only in name and seed.
PEER_INPUT = """
variable name string {name}
units          lj
atom_style     atomic
lattice        sc 0.8
region         box block 0 5 0 5 0 5
create_box     1 box
create_atoms   1 box
mass           1 1.0
velocity       all create 1.0 {seed} mom yes rot no
pair_style     lj/cut 2.5
pair_coeff     1 1 1.0 1.0 2.5
neighbor       0.3 bin
region         push block INF INF INF INF 1 3 units box
region         recv block INF INF INF INF 3 5 units box
fix            nve all nve
fix            couple all mui/multiscale mpi://${{name}}/stoptest push recv 10 mode {mode} &
               exchange velocity velocity x relax 0.1 0{extra}
thermo         50
"""


@unittest.skipIf(lammps_unavailable(), lammps_unavailable())
class LammpsStopTests(unittest.TestCase):
    """Contract G4 against the real fix: two single-rank CPU peers in one MPMD launch.

    The fake above copies the agreement rule; these runs check it in the C++
    fix (the S versus S+1 edge, a one-sided request) and, through the driver,
    that a control that reaches one peer late ends with neither peer stopped
    and no hang, while one handed over at S-1 stops both at S.
    """

    TIMEOUT_S = 120      # a few seconds when healthy; a hang fails instead of blocking the suite

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def mpirun(self, apps):
        """Run `mpirun app : app` in the temporary directory; fails the test on an error or a hang."""
        version = subprocess.run(["mpirun", "--version"], capture_output=True, text=True).stdout
        cmd = ["mpirun"] + (["--oversubscribe"] if "Open MPI" in version else [])
        for k, app in enumerate(apps):
            cmd += ([":"] if k else []) + ["-np", "1"] + app
        try:
            proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=self.TIMEOUT_S,
                                  env=dict(os.environ, OMP_NUM_THREADS="1"))
        except subprocess.TimeoutExpired as exc:
            self.fail(f"the coupled launch did not finish in {self.TIMEOUT_S} s (hang): {exc.stdout}")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def json(self, name):
        return json.loads((self.root / name).read_text())

    def test_the_fix_agrees_only_when_both_request_s_by_exchange_s(self):
        tail = """
run            100
shell          cp {name}.manifest.json {name}.onesided.json
fix_modify     couple stop 10
run            100
shell          cp {name}.manifest.json {name}.late.json
fix_modify     couple stop 21
run            100
"""
        apps = []
        for name, seed, first in (("a", 1, "fix_modify     couple stop 5\n"), ("b", 2, "")):
            text = PEER_INPUT.format(name=name, seed=seed, mode="atom", extra=f" manifest {name}.manifest.json")
            (self.root / f"{name}.in").write_text(text + first + tail.format(name=name))
            apps.append([str(LAMMPS_CPU / "lmp"), "-log", f"{name}.log", "-screen", "none", "-in", f"{name}.in"])
        self.mpirun(apps)
        keys = ("cycle", "stop_request", "stop_peer", "stop_agreed")
        pick = lambda rec: tuple(rec[k] for k in keys)      # noqa: E731
        # cycles 1-10: only a asks (for 5), so nothing is agreed
        self.assertEqual(pick(self.json("a.onesided.json")), (10, 5, 0, 0))
        self.assertEqual(pick(self.json("b.onesided.json")), (10, 0, 5, 0))
        # both hand 10 over at cycle 10 (= S): first pushed at exchange 11 = S+1, not agreed
        for name in "ab":
            self.assertEqual(pick(self.json(f"{name}.late.json")), (20, 10, 10, 0))
        # both hand 21 over at cycle 20 (= S-1): first pushed at exchange 21 = S, agreed
        for name in "ab":
            self.assertEqual(pick(self.json(f"{name}.manifest.json")), (30, 21, 21, 21))

    def driver_run(self, b_hands_at):
        """Both peers under the driver; a's control holds a stop at 10 from the start and b's
        own script writes b's control after its run reaches cycle `b_hands_at`."""
        apps = []
        for name, seed, runs in (("a", 1, "run 200\n"),
                                 ("b", 2, f"run {10 * b_hands_at}\n"
                                          f"print '{{\"stop_at_cycle\": 10}}' file {self.root}/control_b.json"
                                          f" screen no\nrun {200 - 10 * b_hands_at}\n")):
            text = PEER_INPUT.format(name=name, seed=seed, mode="mean", extra="")
            (self.root / f"{name}.in").write_text(text + runs)
            apps.append([sys.executable, str(pathlib.Path(drv.__file__).resolve()), "--peer", name,
                         "--run-dir", str(self.root / "run"), "--window", "5",
                         "--lib", str(LAMMPS_CPU / "liblammps.so"),
                         "--control", str(self.root / f"control_{name}.json"),
                         "--", "-log", f"{name}.log", "-screen", "none", "-in", f"{name}.in"])
        (self.root / "control_a.json").write_text(json.dumps({"stop_at_cycle": 10}))
        out = self.mpirun(apps)
        statuses = {name: self.json(f"run/{name}.status.json") for name in "ab"}
        manifests = {name: self.json(f"run/{name}.manifest.json") for name in "ab"}
        return out, statuses, manifests

    def test_a_control_that_reaches_one_peer_late_stops_neither(self):
        # b sees its control only at cycle 10 = S, too late to request S: both run on and finish
        out, statuses, manifests = self.driver_run(b_hands_at=10)
        for name in "ab":
            st = statuses[name]
            self.assertTrue(st.get("finished"), st)
            self.assertEqual(st["stop"], {"requested": 10, "state": "declined", "cycle": 20})
            self.assertEqual(manifests[name]["stop_agreed"], 0)
            self.assertFalse((self.root / "run" / f"{name}.checkpoint.json").exists())
        said = {name: [line for line in out.splitlines() if line.startswith(f"[driver {name} ")] for name in "ab"}
        # a asked from the start and took its request back once the stop was declined; b never asked
        self.assertTrue(any("stop at cycle 10 requested from the peer at cycle 0" in m for m in said["a"]), out)
        self.assertTrue(any("stop request at cycle 10 withdrawn at cycle 10" in m for m in said["a"]), out)
        self.assertFalse(any("requested from the peer" in m for m in said["b"]), out)

    def test_a_control_handed_over_at_s_minus_1_stops_both_at_s(self):
        out, statuses, manifests = self.driver_run(b_hands_at=9)
        self.assertTrue(any(line.startswith("[driver b ") and "stop at cycle 10 requested from the peer at cycle 9"
                            in line for line in out.splitlines()), out)
        for name in "ab":
            st = statuses[name]
            self.assertEqual(st["stop"], {"requested": 10, "state": "agreed", "cycle": 10})
            self.assertTrue(st.get("checkpoint"))
            ck = self.json(f"run/{name}.checkpoint.json")
            self.assertEqual((ck["cycle"], ck["timestep"], ck["manifest"]["stop_agreed"]), (10, 100, 10))
            self.assertEqual((manifests[name]["cycle"], manifests[name]["last_exchange_cycle"]), (10, 10))


class ManagerTests(unittest.TestCase):
    def test_derive_window_targets_one_second(self):
        self.assertEqual(coupled_manager.derive_window(42.6), 23)
        self.assertEqual(coupled_manager.derive_window(2.0), 200)
        self.assertEqual(coupled_manager.derive_window(500.0), 10)
        self.assertEqual(coupled_manager.derive_window(None), 20)

    def test_topology_ceiling_is_positive(self):
        self.assertGreaterEqual(allocation.smt_core_ceiling(), 1)

    def test_virial_columns_may_differ_but_state_may_not(self):
        cols = ["Temp", "E_pair", "Press"]
        self.assertEqual(coupled_manager.compare_thermo(cols, ["1.0", "-5", "3"], ["1.0", "-5", "4"]),
                         ([], ["Press 3 vs 4"]))
        state, _ = coupled_manager.compare_thermo(cols, ["1.0", "-5", "3"], ["1.1", "-5", "3"])
        self.assertEqual(state, ["Temp 1.0 vs 1.1"])

    def test_slurm_allocation(self):
        self.assertEqual(allocation.expand_slurm_counts("64(x2),32"), [64, 64, 32])
        env = {"SLURM_JOB_ID": "1", "SLURM_TASKS_PER_NODE": "64(x4)"}
        self.assertEqual(allocation.detect(env), dict(source="slurm", total=256, first_node=64, nodes=4))
        env = {"SLURM_JOB_ID": "1", "SLURM_JOB_CPUS_PER_NODE": "32,16", "SLURM_CPUS_PER_TASK": "2"}
        self.assertEqual(allocation.detect(env)["total"], 24)

    def test_pbs_allocation(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("n1\nn1\nn2\nn1\n")
        self.assertEqual(allocation.detect({"PBS_NODEFILE": f.name}),
                         dict(source="pbs", total=4, first_node=3, nodes=2))

    def test_without_a_batch_system_the_node_topology_is_used(self):
        self.assertEqual(allocation.detect({})["source"], "node topology")

    def test_thermo_rows_first_and_last_occurrence(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("   Step Temp\n      0 1.0\n   1000 1.1\nLoop time of 1\n   Step Temp\n      0 1.2\n   1000 1.3\nLoop time of 1\n")
        first = coupled_manager.thermo_rows(f.name)
        last = coupled_manager.thermo_rows(f.name, last=True)
        self.assertEqual(first[1000], ["1.1"])
        self.assertEqual(last[1000], ["1.3"])


class LaunchTests(unittest.TestCase):
    """The mpirun-style command line of `python -m mscouple`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.cpu_lmp = root / "build" / "lmp"
        self.gpu_lmp = root / "build_kk" / "lmp"
        for exe in (self.cpu_lmp, self.gpu_lmp):
            exe.parent.mkdir()
            exe.write_text("#!/bin/sh\n")
            exe.chmod(0o755)
            (exe.parent / "liblammps.so").write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def test_auto_peer_is_malleable_and_libraries_follow_executables(self):
        opts, mpirun, peers = launch.parse(
            ["--bind-to", "core", "-np", "auto", str(self.cpu_lmp), "-in", "in.md", ":",
             "-np", "1", str(self.gpu_lmp), "-k", "on", "g", "1", "-sf", "kk", "-in", "in.dpd"])
        self.assertEqual(mpirun, ["--bind-to", "core"])
        md, dpd = peers
        self.assertEqual((md["name"], md["malleable"], md["ranks"]), ("md", True, None))
        self.assertEqual((dpd["name"], dpd["malleable"], dpd["ranks"], dpd["gpu"]), ("dpd", False, 1, True))
        self.assertEqual(md["lib"], str((self.cpu_lmp.parent / "liblammps.so").resolve()))
        self.assertEqual(dpd["lib"], str((self.gpu_lmp.parent / "liblammps.so").resolve()))
        self.assertEqual(dpd["args"], ["-k", "on", "g", "1", "-sf", "kk", "-in", "in.dpd"])
        self.assertIsNone(opts["run_dir"])

    def test_without_auto_the_cpu_peer_is_malleable_from_its_count(self):
        _, _, peers = launch.parse(
            ["-np", "1", str(self.gpu_lmp), "-sf", "gpu", "-in", "in.gpu", ":",
             "-np", "4", str(self.cpu_lmp), "-in", "in.cpu"])
        self.assertEqual([(p["name"], p["malleable"], p["ranks"]) for p in peers],
                         [("gpu", False, 1), ("cpu", True, 4)])

    def test_ambiguous_or_malformed_lines_are_refused(self):
        with self.assertRaises(SystemExit):   # two GPU peers, no auto
            launch.parse(["-np", "1", str(self.gpu_lmp), "-sf", "gpu", "-in", "a.in", ":",
                          "-np", "1", str(self.gpu_lmp), "-sf", "gpu", "-in", "b.in"])
        with self.assertRaises(SystemExit):   # two auto peers
            launch.parse(["-np", "auto", str(self.cpu_lmp), "-in", "a.in", ":", "-np", "auto", str(self.cpu_lmp), "-in", "b.in"])
        with self.assertRaises(SystemExit):   # no script
            launch.parse(["-np", "auto", str(self.cpu_lmp), ":", "-np", "1", str(self.gpu_lmp), "-in", "b.in"])
        with self.assertRaises(SystemExit):   # one app context
            launch.parse(["-np", "auto", str(self.cpu_lmp), "-in", "a.in"])

    def test_two_cpu_peers_make_the_first_malleable(self):
        _, _, peers = launch.parse(["-np", "4", str(self.cpu_lmp), "-in", "in.md", ":",
                                    "-np", "1", str(self.cpu_lmp), "-in", "in.dpd"])
        self.assertEqual([p["malleable"] for p in peers], [True, False])

    def test_peer_names_are_unique(self):
        taken = set()
        names = []
        for script in ("in.md", "md.in", "dir/case.lmp"):
            names.append(launch.peer_name(script, taken))
            taken.add(names[-1])
        self.assertEqual(names, ["md", "md2", "case"])


if __name__ == "__main__":
    unittest.main()
