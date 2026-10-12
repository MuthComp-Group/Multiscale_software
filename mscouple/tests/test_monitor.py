#!/usr/bin/env python3
"""Unit tests for monitor.py's reader of fix mui/multiscale telemetry.

Covers the optional calibration keys newer fix builds append to each
window record: old records parse unchanged, present keys pass through
analyze_window as cpu_<key>/gpu_<key>, null is kept as None, an unusable
value is dropped without failing the record, and records carrying only
some of the keys (no recv_*/bytes_sent for a non-MPI URI, no timer_*
below timer level normal) parse. Standard library only:

    python -m unittest discover -s mscouple/tests
"""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from mscouple import monitor  # noqa: E402

MONITOR = pathlib.Path(monitor.__file__).resolve()

TIMER_KEYS = tuple(k for k in monitor.CALIBRATION_KEYS if k.startswith("timer_"))
MPI_KEYS = ("recv_ms_max", "recv_ms_mean", "bytes_sent", "recv_mpi_ms_max", "recv_mpi_ms_mean")


def base_record(peer="md", ranks=4, cycle_start=1, cycles=5, active=20.0, barrier=5.0):
    """A window record with only the original keys, as older builds wrote it."""
    return {
        "interface": f"mpi://{peer}/interface", "window": (cycle_start - 1) // cycles,
        "cycle_start": cycle_start, "cycle_end": cycle_start + cycles - 1, "cycles": cycles,
        "ranks": ranks, "solver_ms_max": active, "solver_ms_mean": active,
        "solver_ms_min": active, "mui_work_ms_max": 0.5, "mui_work_ms_mean": 0.4,
        "barrier_ms_max": barrier, "barrier_ms_mean": barrier,
        "cycle_ms_max": active + barrier + 0.5, "cycle_ms_mean": active + barrier + 0.4,
        "rank_imbalance": 1.0, "atoms_total": 14800, "atoms_rank_max": 3800,
        "atoms_rank_min": 3600, "monitor_overhead_ms": 0.2,
    }


def calibration(value_of=lambda key, i: 1.0 + i):
    """Every calibration key, in the order the fix writes them."""
    return {key: value_of(key, i) for i, key in enumerate(monitor.CALIBRATION_KEYS)}


def write_jsonl(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def write_raw(path, lines):
    path.write_text("".join(line + "\n" for line in lines))
    return path


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def read(self, records, name="md.jsonl"):
        return monitor.read_monitor_records(write_jsonl(self.tmp / name, records))

    def test_old_format_parses_unchanged(self):
        old = [base_record(cycle_start=1), base_record(cycle_start=6)]
        records = self.read(old)
        self.assertEqual(sorted(records), [1, 6])
        self.assertEqual(records[1], old[0])
        row = monitor.analyze_window(records[1], self.read([base_record(peer="dpd", ranks=1)],
                                                           "dpd.jsonl")[1], b_ms=0.0)
        for key in monitor.CALIBRATION_KEYS:
            self.assertNotIn(f"cpu_{key}", row)
            self.assertNotIn(f"gpu_{key}", row)

    def test_all_keys_pass_through(self):
        cpu = self.read([{**base_record(), **calibration()}])[1]
        gpu = self.read([{**base_record(peer="dpd", ranks=1),
                          **calibration(lambda key, i: 100.0 + i)}], "dpd.jsonl")[1]
        row = monitor.analyze_window(cpu, gpu, b_ms=0.0)
        for i, key in enumerate(monitor.CALIBRATION_KEYS):
            self.assertEqual(row[f"cpu_{key}"], 1.0 + i)
            self.assertEqual(row[f"gpu_{key}"], 100.0 + i)
        # The decision signals ignore the calibration keys.
        plain = monitor.analyze_window(self.read([base_record()], "a.jsonl")[1],
                                       self.read([base_record(peer="dpd", ranks=1)],
                                                 "b.jsonl")[1], b_ms=0.0)
        for key in plain:
            self.assertEqual(row[key], plain[key])

    def test_null_is_kept_as_none(self):
        record = {**base_record(), **calibration()}
        for key in TIMER_KEYS:
            record[key] = None
        read = self.read([record])[1]
        for key in TIMER_KEYS:
            self.assertIn(key, read)
            self.assertIsNone(read[key])
        row = monitor.analyze_window(read, read, b_ms=0.0)
        self.assertIsNone(row["cpu_timer_modify_ms_mean"])

    def test_unusable_values_are_dropped(self):
        line = json.dumps({**base_record(), **calibration()})
        # json.dumps cannot write NaN/Infinity through a dict value we then
        # edit, so substitute raw tokens: a string, a bool, a list, NaN and
        # Infinity. None of them may raise; each key is dropped.
        bad = {
            "barrier_ms_min": '"fast"', "cycle_ms_min": "true", "mui_work_ms_min": "[1, 2]",
            "recv_ms_max": "NaN", "bytes_sent": "Infinity",
        }
        for key, token in bad.items():
            value = json.dumps(calibration()[key])
            old = f'"{key}": {value}'
            self.assertIn(old, line)
            line = line.replace(old, f'"{key}": {token}')
        read = monitor.read_monitor_records(write_raw(self.tmp / "bad.jsonl", [line]))[1]
        for key in bad:
            self.assertNotIn(key, read)
        self.assertEqual(read["recv_ms_mean"], calibration()["recv_ms_mean"])
        self.assertEqual(read["solver_ms_mean"], 20.0)

    def test_partial_key_sets_parse(self):
        no_mpi = {k: v for k, v in calibration().items() if k not in MPI_KEYS}
        no_timer = {k: v for k, v in calibration().items() if k not in TIMER_KEYS}
        cpu = self.read([{**base_record(), **no_mpi}])[1]
        gpu = self.read([{**base_record(peer="dpd", ranks=1), **no_timer}], "dpd.jsonl")[1]
        row = monitor.analyze_window(cpu, gpu, b_ms=0.0)
        for key in MPI_KEYS:
            self.assertNotIn(f"cpu_{key}", row)
            self.assertIn(f"gpu_{key}", row)
        for key in TIMER_KEYS:
            self.assertIn(f"cpu_{key}", row)
            self.assertNotIn(f"gpu_{key}", row)
        self.assertIn("cpu_peers_committed", row)

    def test_fix_output_line_parses(self):
        # One record in the exact format the fix writes (printf %.6g, key order).
        line = (
            '{"interface":"mpi://md/interface","window":1,"cycle_start":6,"cycle_end":10,'
            '"cycles":5,"ranks":4,"solver_ms_max":23.3052,"solver_ms_mean":22.9366,'
            '"solver_ms_min":22.0411,"mui_work_ms_max":1.33576,"mui_work_ms_mean":0.352278,'
            '"barrier_ms_max":9.61904,"barrier_ms_mean":9.55382,"cycle_ms_max":32.8487,'
            '"cycle_ms_mean":32.8427,"rank_imbalance":1.01607,"atoms_total":14800,'
            '"atoms_rank_max":4002,"atoms_rank_min":2976,"monitor_overhead_ms":1.25814,'
            '"barrier_ms_min":9.5,"cycle_ms_min":32.83,"mui_work_ms_min":0.017828,'
            '"recv_ms_max":0.0329902,"recv_ms_mean":0.029918,"peers_committed":1,'
            '"bytes_sent":99769.6,"timer_pair_ms_max":null,"timer_pair_ms_mean":null,'
            '"timer_neigh_ms_max":4.87644,"timer_neigh_ms_mean":4.51765,'
            '"timer_comm_ms_max":2.41292,"timer_comm_ms_mean":1.47651,'
            '"timer_modify_ms_max":13.0068,"timer_modify_ms_mean":11.7062,'
            '"recv_mpi_ms_max":0.012,"recv_mpi_ms_mean":0.011}'
        )
        read = monitor.read_monitor_records(write_raw(self.tmp / "fix.jsonl", [line]))[6]
        for key in monitor.CALIBRATION_KEYS:
            self.assertIn(key, read)
        self.assertIsNone(read["timer_pair_ms_max"])
        self.assertEqual(read["recv_mpi_ms_mean"], 0.011)

    def test_command_line_with_calibration_keys(self):
        cpu = write_jsonl(self.tmp / "md.jsonl", [
            {**base_record(cycle_start=1 + 5 * w), **calibration()} for w in range(3)])
        gpu = write_jsonl(self.tmp / "dpd.jsonl", [
            {**base_record(peer="dpd", ranks=1, cycle_start=1 + 5 * w),
             **{k: None for k in monitor.CALIBRATION_KEYS}} for w in range(3)])
        for extra in ([], ["--json"]):
            result = subprocess.run(
                [sys.executable, str(MONITOR), "--cpu", str(cpu), "--gpu", str(gpu), *extra],
                capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["cpu_recv_mpi_ms_max"], calibration()["recv_mpi_ms_max"])
        self.assertIsNone(rows[0]["gpu_timer_pair_ms_mean"])


if __name__ == "__main__":
    unittest.main()
