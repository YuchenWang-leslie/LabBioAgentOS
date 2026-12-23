"""Pure order composition, independent of the optional agent profile."""
from itertools import product
import unittest

from labbioagentos.skills.order_relation import relative_order


class OrderRelationTests(unittest.TestCase):
    def test_composition(self):
        for measurement, target in product(("RISE", "FALL"), repeat=2):
            for a, b in ((-2, 4), (2, -8), (3, 3)):
                def sign(n):
                    return (n > 0) - (n < 0)

                def affine(relation, value):
                    return 10 + (2 if relation == "RISE" else -3) * value

                expected = sign(affine(target, b) - affine(target, a))
                reported = sign(affine(measurement, b) - affine(measurement, a))
                action = relative_order(measurement, target)
                self.assertEqual({"INVERSE": -reported, "DIRECT": reported}[action], expected)

    def test_literal_and_free(self):
        for measurement in ("RISE", "FALL", "FREE"):
            self.assertEqual(relative_order(measurement, "DISPLAY"), "DIRECT")
        for target in ("RISE", "FALL"):
            self.assertEqual(relative_order("FREE", target), "DEFER")

    def test_bad_or_incomplete_assertion(self):
        for pair in (("", "FALL"), ("RISE", None), (True, "RISE"), ("FREE", "FREE"),
                     ("DISPLAY", "FREE"), ("rise", "fall"), ("UNKNOWN", "DISPLAY")):
            with self.assertRaises(ValueError):
                relative_order(*pair)


if __name__ == "__main__":
    unittest.main()
