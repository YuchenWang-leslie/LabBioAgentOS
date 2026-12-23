"""Study API over released synthetic examples. No access to storage or profiles."""
from dataclasses import asdict, replace
import json
import unittest

from labbioagentos.skills.paired import ComparisonTask, Decision, PairIndex, Reading


class PairComparisonTests(unittest.TestCase):
    def setUp(self):
        self.obs = Reading("q", "station", ("Wed", "Mon"), (21, 13), "Outdoor reading")
        self.current = PairIndex("station", ("Mon", "Wed"), (self.obs,))
        self.other = Reading("r", "station", ("Mon", "Wed"), (0, 3), "Indoor reading")
        self.extra = PairIndex("station", ("Mon", "Wed"), (self.other,))
        self.task = ComparisonTask(self.current, "q", (("inside", "Office", self.extra),))

    def test_alignment_invariance_and_sign(self):
        for values in ((1, 3), (0, 0), (-2, -5), (1.4, 1.3), (2**63, 2**63 + 1)):
            for reverse in (False, True):
                for swap in (False, True):
                    order = ("t1", "t2")[:: -1 if reverse else 1]
                    a = replace(self.obs, keys=order, values=values[::-1] if reverse else values)
                    index = PairIndex("station", ("t2", "t1") if swap else ("t1", "t2"), (a,))
                    expected = (values[1] > values[0]) - (values[1] < values[0])
                    if swap:
                        expected = -expected
                    for op, sign in (("DIRECT", 1), ("INVERSE", -1)):
                        answer = index.evaluate(Decision(op, "q"))
                        self.assertEqual(answer.signed_order, sign * expected)
                        self.assertEqual(answer.input_order, order)

    def test_no_interpretation_without_a_source(self):
        missing = replace(self.extra, records=(replace(self.other, scope="other"),))
        self.assertEqual(missing.describe(), [])
        self.assertIsNone(missing.evaluate(Decision("DEFER", None)).signed_order)
        with self.assertRaises(ValueError):
            missing.evaluate(Decision("DIRECT", "r"))
        with self.assertRaises(ValueError):
            replace(self.task, source="r")
        for op, key in (("DIRECT", None), ("DEFER", "q"), ("SKIP", "q"), ("INVERSE", " ")):
            with self.assertRaises(ValueError):
                Decision(op, key)

    def test_choice_and_provenance(self):
        extra = replace(self.extra, records=(self.obs, self.other, replace(self.obs, source="s", keys=("Sun", "Wed"))))
        task = replace(self.task, questions=(("inside", "Office", extra),))
        view = task.present()["inside"]["available"]
        self.assertEqual([x["source"] for x in view], ["q", "r"])
        self.assertEqual(set(view[0]), {"source", "measurement"})
        self.assertNotIn("21", json.dumps(view))
        self.assertEqual(task.read().signed_order, 1)
        for op, key, expected in (("DIRECT", "q", 1), ("INVERSE", "r", -1), ("DEFER", None, None)):
            proposal = json.loads(json.dumps({"inside": asdict(Decision(op, key))}))
            result = task.extend({n: Decision(**d) for n, d in proposal.items()})["inside"]
            self.assertEqual((result.source, result.signed_order), (key, expected))
        with self.assertRaises(ValueError):
            task.extend({"inside": Decision("DIRECT", "s")})
        self.assertEqual(task.read().signed_order, 1)
        for bad in ({}, {"else": Decision("DEFER", None)}, {"inside": "foo"}):
            with self.assertRaises(ValueError):
                task.extend(bad)
        self.assertEqual(replace(task, questions=()).extend({}), {})

    def test_reject_malformed_bindings(self):
        for v in ((1, False), ("0", 1), (float("nan"), 1), (1, float("inf")), (None, 2),
                  (1,), [0, 2], (1, 1 << 200)):
            with self.assertRaises(ValueError):
                replace(self.obs, values=v)
        for k in (("a", "a"), ("", "a"), ("a", "a\n"), ("a",), ["a", "b"]):
            with self.assertRaises(ValueError):
                replace(self.obs, keys=k)
        with self.assertRaises(ValueError):
            replace(self.current, records=(self.obs, self.obs))
        with self.assertRaises(ValueError):
            replace(self.task, questions=self.task.questions * 2)
        with self.assertRaises(ValueError):
            replace(self.task, questions=(("inside", "Office", replace(self.extra, scope="other")),))


if __name__ == "__main__":
    unittest.main()
