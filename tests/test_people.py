import unittest

from aoe_review import people


class Corrected(unittest.TestCase):
    def fix(self, shown, born=None, pop=None, window=10, slack=0):
        n = len(shown)
        return [a for a, _ in people.corrected_civilians(shown, born or [0] * n, pop or [99] * n, window, slack)]

    def test_returning_workers_are_filled_in(self):
        self.assertEqual(self.fix([10, 7, 7, 10]), [10, 10, 10, 10])

    def test_only_as_many_as_returned(self):
        self.assertEqual(self.fix([10, 6, 6, 8]), [10, 8, 8, 8])

    def test_dead_workers_are_not_filled_in(self):
        self.assertEqual(self.fix([10, 7, 7, 7]), [10, 7, 7, 7])

    def test_newborn_is_not_mistaken_for_a_return(self):
        self.assertEqual(self.fix([10, 7, 7, 8], born=[0, 0, 0, 1]), [10, 7, 7, 7 + 1])

    def test_same_return_is_not_counted_twice(self):
        self.assertEqual(self.fix([10, 8, 6, 8, 10]), [10, 10, 10, 10, 10])

    def test_never_exceeds_population(self):
        self.assertEqual(self.fix([10, 6, 10], pop=[10, 8, 10]), [10, 8, 10])

    def test_missing_stays_missing(self):
        self.assertEqual(self.fix([5, None, 5]), [5, None, 5])

    def test_return_after_window_is_ignored(self):
        self.assertEqual(self.fix([5, 3, 3, 3, 5], window=2), [5, 3, 5, 5, 5])


class Small(unittest.TestCase):
    def test_gap_is_filled_but_values_are_kept(self):
        self.assertEqual(people.fill_gaps([3, None, 3, 4, 3]), ([3, 3, 3, 4, 3], [1]))
        self.assertEqual(people.fill_gaps([3, None, 5])[0], [3, None, 5])
        self.assertEqual(people.fill_gaps([None, None, 3])[0], [None, None, 3])

    def test_drops(self):
        s = list(zip(range(0, 100, 10), [20, 20, 18, 14, 13, 13, 13, 13, 13, 12]))
        self.assertEqual(people.drops(s, 30, 4), [(10, 40, 7)])
        self.assertEqual(people.drops(s, 30, 10), [])


if __name__ == "__main__":
    unittest.main()
