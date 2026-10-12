#!/usr/bin/env python3
"""Unit tests for acceptance.py on synthetic fix ave/chunk blocks: a
same-distribution pass and a shifted-profile fail; and for figures.py's
loop summary, which counts the manager's own records apart from the
controller's proposals. Standard library only:

    python -m unittest md_dpd_couette/test_acceptance.py
"""

import json
import pathlib
import random
import subprocess
import sys
import tempfile
import unittest

ACCEPTANCE = pathlib.Path(__file__).resolve().parent / "acceptance.py"


def write_velocity(path, steps, slope, offset, rng, nbins=20, width=2.0, ncount=750,
                   vx_noise=0.01, dens_noise=0.005, temp_noise=0.004):
    lines = ["# Chunk-averaged data", "# Timestep Number-of-chunks Total-count",
             "# Chunk Coord1 Ncount vx density/number temp"]
    for step in steps:
        lines.append(f"{step} {nbins} {nbins * ncount}")
        for b in range(nbins):
            z = (b + 0.5) * width
            count = 0 if b == 0 else ncount
            vx = offset + slope * z + rng.gauss(0, vx_noise)
            dens = 1.0 + rng.gauss(0, dens_noise)
            temp = 1.0 + rng.gauss(0, temp_noise)
            lines.append(f"{b + 1} {z} {count} {vx:.6f} {dens:.6f} {temp:.6f}")
    pathlib.Path(path).write_text("\n".join(lines) + "\n")


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.steps = (4000, 6000)
        # Fixed seeds; a Monte Carlo over 40 test seeds against these
        # references rejected 1 run (2.5%), which is the intended budget.
        for seed in range(1, 9):
            ref = self.root / f"ref{seed}"
            ref.mkdir()
            rng = random.Random(1000 + seed)
            write_velocity(ref / "velocity_md.out", self.steps, 0.0104, 0.0, rng)
            write_velocity(ref / "velocity_dpd.out", self.steps, 0.0104, 0.0, rng)

    def tearDown(self):
        self.tmp.cleanup()

    def run_acceptance(self, test_dir):
        cmd = [sys.executable, str(ACCEPTANCE), str(test_dir), "--quiet",
               "--reference", str(self.root / "ref*")]
        return subprocess.run(cmd, capture_output=True, text=True).returncode

    def test_same_distribution_passes(self):
        test = self.root / "test_same"
        test.mkdir()
        rng = random.Random(5000)
        write_velocity(test / "velocity_md.out", self.steps, 0.0104, 0.0, rng)
        write_velocity(test / "velocity_dpd.out", self.steps, 0.0104, 0.0, rng)
        self.assertEqual(self.run_acceptance(test), 0)

    def test_shifted_slope_fails(self):
        test = self.root / "test_shifted"
        test.mkdir()
        rng = random.Random(5001)
        write_velocity(test / "velocity_md.out", self.steps, 0.0104 * 0.8, 0.0, rng)
        write_velocity(test / "velocity_dpd.out", self.steps, 0.0104 * 0.8, 0.0, rng)
        self.assertEqual(self.run_acceptance(test), 1)
        report = json.loads((test / "acceptance.json").read_text())
        self.assertTrue(any(abs(b["z_slope"]) > b["z_shift_max"] for b in report["blocks"]))

    def test_tested_directory_is_excluded_from_references(self):
        # ref1 tested against a pattern that also matches itself must not
        # compare against its own data.
        cmd = [sys.executable, str(ACCEPTANCE), str(self.root / "ref1"), "--quiet",
               "--reference", str(self.root / "ref*")]
        subprocess.run(cmd, capture_output=True, text=True)
        report = json.loads((self.root / "ref1" / "acceptance.json").read_text())
        self.assertEqual(len(report["references"]), 7)



class LoopSummaryTests(unittest.TestCase):
    """figures.loop_summary: the manager's records (source "manager": the start snap, the probe) are
    neither consults nor controller proposals; they are counted apart."""

    def test_manager_records_are_no_controller_proposals(self):
        sys.path.insert(0, str(ACCEPTANCE.parent))
        import figures
        rows = lambda records: "".join(json.dumps(r) + "\n" for r in records)
        with tempfile.TemporaryDirectory() as tmp:
            run = pathlib.Path(tmp)
            (run / "segments.jsonl").write_text(rows([
                dict(segment=0, ranks={"md": 7, "dpd": 1}), dict(event="null_relaunch", segment=1, passed=True),
                dict(segment=1, ranks={"md": 7, "dpd": 1}), dict(segment=2, ranks={"md": 5, "dpd": 1})]))
            (run / "decisions.jsonl").write_text(rows([
                dict(segment=1, current_ranks=7, choice=7, action="hold", reason="hold", consults=3),
                dict(segment=1, current_ranks=7, choice=5, action="release", reason="probe", source="manager",
                     probe=True),
                dict(segment=2, current_ranks=5, choice=5, action="hold", reason="hold")]))
            summary = figures.loop_summary(run)
        self.assertEqual((summary["proposals"], summary["manager_moves"], summary["probes"]), (0, 1, 1))
        self.assertEqual(summary["consults"], 4)


if __name__ == "__main__":
    unittest.main()
