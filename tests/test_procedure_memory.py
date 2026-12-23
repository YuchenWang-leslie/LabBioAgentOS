from dataclasses import replace
import unittest

from labbioagentos.skills.procedure_memory import Excerpt, Procedure


class ProcedureTests(unittest.TestCase):
    def setUp(self):
        self.s = Procedure("P", "Paint loss", "mix\n  weigh\nstore\n  weigh\n\nsubtract\n")
        self.r = Excerpt(self.s.fingerprint, ((1, 2), (4, 4), (6, 6)))

    def test_exact_text_without_unselected_material(self):
        self.assertIn("2   weigh", self.s.numbered())
        expected = {"record": "P", "context": "Paint loss", "extracts": ["mix\n  weigh", "  weigh", "subtract"]}
        x = self.r.project(self.s, line_budget=4)
        self.assertEqual(x, expected)
        x["extracts"].append("tamper")
        self.assertEqual(self.r.project(self.s, line_budget=4), expected)

    def test_no_learning_requires_an_explicit_empty_decision(self):
        self.assertIsNone(Excerpt(self.s.fingerprint, ()).project(self.s, line_budget=1))
        for spans in (None, [], ((5, 5),), ((1, 3), (3, 6)), ((0, 2),), ((6, 7),),
                      ((3, 1),), ((True, 1),), ((1, 2.0),), ((2, 2), (1, 1))):
            with self.assertRaises(ValueError):
                Excerpt(self.s.fingerprint, spans).project(self.s, line_budget=6)

    def test_binding_includes_unselected_lines_and_history(self):
        for edits in (dict(record="Q"), dict(context="New"), dict(text=self.s.text.replace("store", "wait")),
                      dict(text=self.s.text.rstrip())):
            with self.assertRaises(ValueError):
                self.r.project(replace(self.s, **edits), line_budget=6)

    def test_failure_does_not_truncate_or_create_a_default(self):
        for b in (3, 0, 700, True):
            with self.assertRaises(ValueError):
                self.r.project(self.s, line_budget=b)
        for edits in (dict(text="\r"), dict(text="x\r\ny"), dict(record=2), dict(context="")):
            with self.assertRaises(ValueError):
                replace(self.s, **edits)
