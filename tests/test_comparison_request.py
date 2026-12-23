"""Replay with unrelated labels and objects. No application routing or model needed."""
import json
from dataclasses import replace
import unittest

from labbioagentos.skills.paired import PairIndex, Reading
from labbioagentos.skills.comparison_request import ComparisonRequest, ReviewNotes


class ExplicitRequestTests(unittest.TestCase):
    def setUp(self):
        self.row = Reading("device", "store", ("first", "last"), (3.8, 0.1), "Fixed capacity minus fill")
        self.index = PairIndex("store", ("last", "first"), (self.row,))
        self.req = ComparisonRequest(self.index, "device", "Liquid in tank", "Water volume")

    def test_changes_are_local(self):
        v = self.req.views()
        self.assertEqual(set(v), {"scope", "goal", "polarity"})
        self.assertEqual(v["scope"], v["polarity"])
        for secret in ("3.8", "first", "store", "device", "Water volume", "reference"):
            self.assertNotIn(secret, json.dumps(v["scope"]))
        self.assertNotIn(self.row.description, json.dumps(v["goal"]))
        guide = ReviewNotes(("shared unit",), ("direction",), ("target",))
        for k in v:
            a, b = self.req.views(guide), self.req.views(replace(guide, **{k: ("new",)}))
            self.assertEqual([name for name in a if a[name] != b[name]], [k])
            a[k]["reference"].append("external change")
            self.assertNotIn("external change", json.dumps(self.req.views(guide)))
        self.assertEqual(v, replace(self.req, index=replace(self.index, requested=self.row.keys)).views())
        with self.assertRaises(ValueError):
            ReviewNotes(("bad\ntext",))
        with self.assertRaises(ValueError):
            self.req.views({})

    def test_signed_comparison_and_display(self):
        kwargs = dict(scope=("LOCAL", "SHARED", "SHARED"), polarity=("AGAINST", "AGAINST"))
        self.assertEqual(self.req.resolve(goal="BASE", **kwargs).signed_order, -1)
        self.assertEqual(self.req.resolve(goal="OPPOSITE", **kwargs).signed_order, 1)
        kwargs["scope"] = ("LOCAL", "LOCAL")
        self.assertEqual(self.req.resolve(goal="DIAL", **kwargs).signed_order, 1)
        self.assertIsNone(self.req.resolve(goal="BASE", **kwargs).signed_order)
        self.assertEqual(self.req.index, self.index)

    def test_no_selection_or_silent_abstention(self):
        other = replace(self.row, source="second", values=(2.4, 4))
        table = replace(self.index, records=(self.row, other))
        with self.assertRaises(ValueError):
            replace(self.req, index=table, source=None)
        with self.assertRaises(ValueError):
            replace(self.req, index=table, source="other")
        next_request = replace(self.req, index=table, source=other.source)
        self.assertEqual(next_request.resolve(goal="DIAL", scope=("SHARED",)*2, polarity=("WITH",)*2).source,
                         "second")
        absent = replace(self.req, source=None, index=replace(self.index, scope="another"))
        self.assertEqual(set(absent.views()), {"goal", "scope"})
        self.assertNotIn(self.row.description, json.dumps(absent.views()))
        self.assertEqual(absent.resolve(goal="DIAL", scope=("ABSENT",)*2).operation, "DEFER")
        for ticket in [dict(goal="DIAL", scope=("SHARED",)*2),
                       dict(goal="DIAL", scope=("ABSENT",)*2, polarity=("WITH",)*2),
                       dict(goal="?", scope=("ABSENT",)*2)]:
            with self.assertRaises(ValueError):
                absent.resolve(**ticket)
        for votes in [(), ("SHARED",), ("SHARED", "LOCAL"), ("SHARED", "LOCAL", "ABSENT"),
                      ("SHARED",)*3, ("bad", "SHARED", "SHARED"), ("ABSENT",)*2]:
            with self.assertRaises(ValueError):
                self.req.resolve(goal="BASE", scope=votes, polarity=("WITH",)*2)


if __name__ == "__main__":
    unittest.main()
