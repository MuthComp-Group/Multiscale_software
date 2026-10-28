#!/usr/bin/env python3
"""Unit tests for grid.py, the processor-grid-aware candidate counts (P0.6b).

The replica of LAMMPS's default grid choice is checked against grids
LAMMPS itself reported (the retained example_couette logs, and the
well-known 1x1x2 and 1x2x2 grids of a cubic box), and the candidate filter
against the review's example box (M8): 96 and 126 kept; 97, 127 and 191
rejected. Standard library only:

    python -m unittest discover -s mscouple/tests
"""

import math
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from mscouple import grid  # noqa: E402

# example_couette/cellnew.data as LAMMPS reports it ("orthogonal box =
# (-0.505302 -0.0158457 -1) to (100.051 100.54 50)"), boundary p p f,
# pair cutoff 10 plus neighbor skin 2
EXAMPLE_BOX = {"lo": [-0.505302, -0.0158457, -1.0], "hi": [100.051, 100.54, 50.0]}
EXAMPLE_PERIODIC = (True, True, False)
# the review's rounded lengths (digest_efficiency.md, M8)
REVIEW_BOX = (100.56, 100.56, 51.0)
CUTOFF = 12.0


class ProcmapTests(unittest.TestCase):
    def test_grids_lammps_reported_on_the_example_box(self):
        # retained logs: "7 by 1 by 1 MPI processor grid" (results_mscouple seg00)
        # and "5 by 2 by 1 MPI processor grid" (example_couette/md.log); Lx exceeds
        # Ly by 0.0005, which decides the x/y tie
        self.assertEqual(grid.procmap(7, grid.box_lengths(EXAMPLE_BOX)), (7, 1, 1))
        self.assertEqual(grid.procmap(10, EXAMPLE_BOX), (5, 2, 1))
        self.assertEqual(grid.procmap(1, EXAMPLE_BOX), (1, 1, 1))

    def test_cubic_box_ties_go_to_the_first_factorization(self):
        # LAMMPS's familiar grids on a cube: equal surfaces, the first in factor order wins
        cube = (10.0, 10.0, 10.0)
        self.assertEqual(grid.procmap(2, cube), (1, 1, 2))
        self.assertEqual(grid.procmap(4, cube), (1, 2, 2))
        self.assertEqual(grid.procmap(8, cube), (2, 2, 2))

    def test_pinned_factors_are_honoured_with_lammps_cull_order(self):
        cube = (10.0, 10.0, 10.0)
        # cull_user replaces a rejected entry by the last one, which reorders the
        # ties: processors * * 2 with 4 ranks gives 2x1x2, not 1x2x2
        self.assertEqual(grid.procmap(4, cube, (None, None, 2)), (2, 1, 2))
        self.assertEqual(grid.procmap(12, REVIEW_BOX, (2, None, None))[0], 2)
        self.assertEqual(grid.procmap(12, REVIEW_BOX, (0, 3, 0))[1], 3)
        self.assertIsNone(grid.procmap(7, REVIEW_BOX, (2, None, None)))
        self.assertIsNone(grid.procmap(6, REVIEW_BOX, (2, 2, 2)))

    def test_two_dimensional_grids_have_one_layer(self):
        for n in (2, 6, 12, 30):
            self.assertEqual(grid.procmap(n, (50.0, 20.0, 1.0), dimension=2)[2], 1)

    def test_review_box_grids(self):
        # the review's table: balanced grids at 63, 96 and 126, slabs at the primes;
        # with Lx == Ly the x/y order of a tie follows the floating-point surface sums
        self.assertEqual(sorted(grid.procmap(63, REVIEW_BOX)), [3, 3, 7])
        g96, g126 = grid.procmap(96, REVIEW_BOX), grid.procmap(126, REVIEW_BOX)
        self.assertEqual((sorted(g96), g96[2]), ([4, 4, 6], 4))
        self.assertEqual((sorted(g126), g126[2]), ([3, 6, 7], 3))
        for prime in (97, 127, 191):
            self.assertEqual(sorted(grid.procmap(prime, REVIEW_BOX)), [1, 1, prime])

    def test_swaps_follow_comm_brick_maxneed(self):
        # the review's table of ghost-exchange swaps (the larger per direction)
        for n, expected in ((94, 6), (95, 3), (96, 1), (97, 12), (126, 1)):
            self.assertEqual(max(grid.describe(n, REVIEW_BOX, CUTOFF)["swaps"]), expected, n)
        # a sub-domain exactly one cutoff thick needs two swaps, as in LAMMPS
        self.assertEqual(grid.swaps((2, 1, 1), (24.0, 30.0, 30.0), 12.0), (2, 1, 1))
        # a non-periodic dimension never needs more than p - 1
        self.assertEqual(grid.swaps((1, 1, 1), (5.0, 5.0, 5.0), 12.0, (True, True, False)), (3, 3, 0))

    def test_ghost_ratio_matches_the_review(self):
        # 62 = 31x2x1 is a poor start count, 60 = 5x4x3 a good one (P0.3)
        self.assertAlmostEqual(grid.ghost_ratio(62, REVIEW_BOX, CUTOFF), 17.2, delta=0.05)
        self.assertAlmostEqual(grid.ghost_ratio(60, REVIEW_BOX, CUTOFF), 9.3, delta=0.05)
        self.assertEqual(grid.ghost_ratio(7, REVIEW_BOX, CUTOFF, (2, None, None)), math.inf)
        # a non-periodic edge only removes ghosts
        self.assertLess(grid.ghost_ratio(7, EXAMPLE_BOX, CUTOFF, periodic=EXAMPLE_PERIODIC),
                        grid.ghost_ratio(7, EXAMPLE_BOX, CUTOFF))


class CandidateTests(unittest.TestCase):
    def test_review_counts_kept_and_rejected(self):
        for box, periodic in ((REVIEW_BOX, None), (EXAMPLE_BOX, None), (EXAMPLE_BOX, EXAMPLE_PERIODIC)):
            counts = grid.candidates(255, box, CUTOFF, periodic=periodic)
            for kept in (63, 96, 126, 128):
                self.assertIn(kept, counts, (box, kept))
            for rejected in (62, 94, 97, 127, 191, 254):
                self.assertNotIn(rejected, counts, (box, rejected))
            self.assertEqual(counts, sorted(counts))

    def test_desktop_counts_are_all_candidates(self):
        # every count up to the desktop ceiling needs one swap: nothing changes there
        self.assertEqual(grid.candidates(7, EXAMPLE_BOX, CUTOFF), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(grid.candidates(7, EXAMPLE_BOX, CUTOFF, node_slots=8), [1, 2, 3, 4, 5, 6, 7])

    def test_whole_node_steps_above_the_slots_held(self):
        # 64-slot nodes, the first node's share 62: every good count up to 62, then
        # the largest good count of each further node
        counts = grid.candidates(254, REVIEW_BOX, CUTOFF, node_slots=64)
        self.assertEqual(counts[-3:], [126, 189, 252])
        self.assertEqual(max(c for c in counts if c <= 62), 60)
        self.assertTrue(all(c <= 62 for c in counts[:-3]))
        # slots held explicitly: every good count up to them
        held = grid.candidates(254, REVIEW_BOX, CUTOFF, node_slots=64, held_ranks=126)
        self.assertIn(96, held)
        self.assertEqual([c for c in held if c > 126], [189, 252])

    def test_pinned_factors_restrict_and_fall_back(self):
        even = grid.candidates(40, REVIEW_BOX, CUTOFF, pinned=(2, None, None))
        self.assertTrue(even and all(c % 2 == 0 for c in even))
        # no count up to 20 can have px = 7 and pz = 3: the unpinned set, which
        # the driver's '*' substitution then serves
        self.assertEqual(grid.candidates(20, REVIEW_BOX, CUTOFF, pinned=(7, None, 3)),
                         grid.candidates(20, REVIEW_BOX, CUTOFF))

    def test_never_empty(self):
        self.assertEqual(grid.candidates(3, REVIEW_BOX, CUTOFF, min_ranks=5), [5])
        self.assertEqual(grid.candidates(1, REVIEW_BOX, CUTOFF), [1])
        # a box thinner than the cutoff everywhere still yields its best counts
        self.assertTrue(grid.candidates(50, (5.0, 5.0, 5.0), CUTOFF))
        self.assertTrue(all(c >= 4 for c in grid.candidates(50, REVIEW_BOX, CUTOFF, min_ranks=4)))

    def test_large_counts_keep_balanced_grids(self):
        counts = grid.candidates(2000, REVIEW_BOX, CUTOFF)
        primes = [p for p in (1009, 1511, 1999) if all(p % d for d in range(2, 40))]
        self.assertFalse(set(primes) & set(counts))
        # enough granularity for the controller: a candidate in every 1/8 interval
        for n in range(64, 2000, 50):
            self.assertTrue(any(n <= c <= n * 9 // 8 for c in counts), n)


class SnapTests(unittest.TestCase):
    def test_directions(self):
        counts = [1, 2, 4, 8, 16]
        self.assertEqual(grid.snap(5, counts), 4)
        self.assertEqual(grid.snap(5, counts, "up"), 8)
        self.assertEqual(grid.snap(6, counts, "nearest"), 4)
        self.assertEqual(grid.snap(7, counts, "nearest"), 8)
        self.assertEqual(grid.snap(8, counts, "down"), 8)
        # nothing in the asked direction: the nearest end
        self.assertEqual(grid.snap(0, counts), 1)
        self.assertEqual(grid.snap(40, counts, "up"), 16)
        with self.assertRaises(ValueError):
            grid.snap(3, counts, "sideways")

    def test_box_from_driver_status(self):
        self.assertEqual(grid.box_lengths({"lo": [0, 0, 0], "hi": [1, 2, 3], "periodic": [1, 1, 0]}),
                         (1.0, 2.0, 3.0))
        with self.assertRaises(ValueError):
            grid.box_lengths((1.0, 2.0))


if __name__ == "__main__":
    unittest.main()
