"""Identity must be explicit. Ballots have no access to labels or outcomes."""
import unittest
from uuid import uuid4

from labbioagentos.skills.paired import Reading, PairIndex
from labbioagentos.skills.comparison_reuse import agreement, BoundField, LiteralRead


class ReuseGuardTests(unittest.TestCase):
    def test_agreement_is_symmetric_and_has_no_tie_break(self):
        for a, b in [("open", "closed"), ("closed", "open")]:
            self.assertEqual(agreement(a, a), a)
            self.assertIsNone(agreement(a, b))
            self.assertIsNone(agreement(a, b, "other"))
            self.assertEqual(agreement(a, b, b), b)
            self.assertEqual(agreement(a, b, a), a)
            with self.assertRaises(ValueError):
                agreement(a, a, b)
        for x in ("", None, [], 1):
            with self.assertRaises(ValueError):
                agreement(x, "one")

    def test_exact_binding_only(self):
        key = BoundField(uuid4(), uuid4())
        other = BoundField(key.revision, uuid4())
        later = BoundField(uuid4(), key.field)
        a = Reading("alpha", "w", ("a", "b"), (3, 1), "Total")
        b = Reading("beta", "w", ("a", "b"), (2, 7), "Total")
        view = PairIndex("w", ("b", "a"), (a, b))
        first = LiteralRead(key, view, "alpha")
        self.assertEqual(first.read(key).signed_order, 1)
        self.assertEqual(LiteralRead(other, view, "beta").read(other).signed_order, -1)
        with self.assertRaises(ValueError):
            LiteralRead(key, view, "gamma")
        with self.assertRaises(ValueError):
            BoundField(str(key.revision), key.field)
        for wrong in (other, later, key.field, None):
            with self.assertRaises(ValueError):
                first.read(wrong)


if __name__ == "__main__":
    unittest.main()
