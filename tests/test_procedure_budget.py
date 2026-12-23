import unittest

from labbioagentos.skills.procedure_budget import fit_ranked_spans
from labbioagentos.skills.procedure_memory import Procedure, Excerpt


class RankedTests(unittest.TestCase):
    def fit(self, spans, size=6):
        return fit_ranked_spans(spans, line_count=20, line_budget=size)

    def test_preserves_priority_and_skips_whole_secondary_spans(self):
        ranked = ((15, 17), (2, 5), (9, 10), (7, 7))
        self.assertEqual(self.fit(ranked), ((7, 7), (9, 10), (15, 17)))
        self.assertEqual(self.fit(ranked, 7), ((2, 5), (15, 17)))

    def test_first_span_is_required_even_if_something_else_fits(self):
        with self.assertRaises(ValueError):
            self.fit(((1, 9), (10, 10)))
        self.assertEqual(self.fit(()), ())

    def test_invalid_optional_ranges_rejected(self):
        for p in ((1, 4), (0, 0), (7, 21), (7, 6), (True, 7), (7.0, 7), (7,), [7, 7]):
            with self.subTest(p=p), self.assertRaises(ValueError):
                self.fit(((1, 6), p))
        with self.assertRaises(ValueError):
            self.fit(((1, 3), (4, 8), (7, 7)))
        with self.assertRaises(ValueError):
            self.fit(tuple((x, x) for x in range(1, 10)))
        with self.assertRaises(ValueError):
            self.fit([(1, 2)])
        for n in (0, False, 513):
            with self.assertRaises(ValueError):
                self.fit((), n)
        with self.assertRaises(ValueError):
            fit_ranked_spans((), line_count=0, line_budget=4)

    def test_integration_extracts_only_user_selected_source_material(self):
        proc = Procedure("a", "test", "alpha\nbeta\ngamma\ndelta\nepsilon\n")
        keep = fit_ranked_spans(((4, 5), (1, 1), (2, 3)), line_count=len(proc.lines()), line_budget=3)
        item = Excerpt(proc.fingerprint, keep).project(proc, line_budget=3)
        self.assertEqual(item["extracts"], ["alpha", "delta\nepsilon"])
