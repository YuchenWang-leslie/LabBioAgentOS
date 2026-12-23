"""Independent contract tests using a volume gauge, outside the study domain."""
from dataclasses import asdict
import json
import unittest

from labbioagentos.skills.paired import PairIndex, Reading, Decision
from labbioagentos.skills.comparison_context import OrderQuestion, RelationChoice, RoleNotes
from labbioagentos.skills.scale_assessment import ScaleAssessment


class MeasurementContractTests(unittest.TestCase):
    def setUp(self):
        self.record = Reading("gauge", "plant", ("B", "A"), (3, 7), "Remaining tank capacity")
        self.index = PairIndex("plant", ("A", "B"), (self.record,))
        self.missing = PairIndex("plant", ("A", "C"), (self.record,))

    def test_role_isolation(self):
        desc = "Fluid volume"
        previous = RoleNotes(("old calibration",), ("read goal",))
        current = RoleNotes(("new calibration",), previous.goal)
        scale = OrderQuestion("scale", desc, self.record.description)
        goal = OrderQuestion("goal", desc, "Unused volume")
        self.assertNotEqual(scale.present(previous), scale.present(current))
        self.assertEqual(goal.present(previous), goal.present(current))
        self.assertNotIn("reference", goal.present())
        self.assertEqual(set(goal.present(current)), {"goal", "base", "reference"})
        self.assertNotIn("gauge", json.dumps(scale.present(current)))
        self.assertEqual(scale.present(current)["reference"], ["new calibration"])
        self.assertIsNone(OrderQuestion("scale", desc, None).present()["scale"])
        with self.assertRaises(ValueError):
            OrderQuestion("goal", desc, None)
        with self.assertRaises(ValueError):
            OrderQuestion("goal", "", "Anything")
        with self.assertRaises(ValueError):
            RoleNotes(("bad\nlines",), ())
        with self.assertRaises(ValueError):
            scale.present({"scale": []})

    def test_paired_transfer_and_abstention(self):
        declarations = [
            ("SHARED", "AGAINST", "BASE", 1),
            ("SHARED", "AGAINST", "OPPOSITE", -1),
            ("SHARED", "WITH", "BASE", -1),
            ("SHARED", "WITH", "OPPOSITE", 1),
            ("LOCAL", "WITH", "BASE", None),
            ("LOCAL", "AGAINST", "OPPOSITE", None),
            ("LOCAL", "WITH", "DIAL", -1),
            ("SHARED", "AGAINST", "DIAL", -1),
        ]
        for scope, polarity, role, sign in declarations:
            decision = ScaleAssessment(scope, polarity)
            answer = decision.compare(self.index, "gauge", role)
            self.assertEqual(answer.signed_order, sign)
            self.assertEqual(answer.source, "gauge" if sign else None)
            raw = json.loads(json.dumps(asdict(answer)))
            self.assertEqual(raw["requested_order"], ["A", "B"])
        missing = ScaleAssessment("ABSENT", None)
        self.assertEqual(missing.compare(self.missing, None, "DIAL").operation, "DEFER")
        for idx, source in ((self.index, "gauge"), (self.index, None), (self.missing, "gauge")):
            with self.assertRaises(ValueError):
                missing.compare(idx, source, "BASE")

    def test_invalid_references_do_not_change_a_literal(self):
        original = self.index.evaluate(Decision("DIRECT", "gauge"))
        for relation in ("SHARED", "LOCAL"):
            with self.assertRaises(ValueError):
                ScaleAssessment(relation, "WITH").compare(self.index, "other", "DIAL")
            with self.assertRaises(ValueError):
                ScaleAssessment(relation, "WITH").compare(self.missing, None, "BASE")
        self.assertEqual(self.index.evaluate(Decision("DIRECT", "gauge")), original)
        for pair in (("ABSENT", "WITH"), ("LOCAL", None), ("SHARED", "UP"), ("SAME", None)):
            with self.assertRaises(ValueError):
                ScaleAssessment(*pair)
        for pair in (("COMMON", "UP"), ("ANY", "BASE"), ("DIAL", "DIAL")):
            with self.assertRaises(ValueError):
                RelationChoice(*pair)


if __name__ == "__main__":
    unittest.main()
