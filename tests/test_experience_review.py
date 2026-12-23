"""Generic evidence contracts. No study names, prompts, outcomes or network."""
from dataclasses import replace
import unittest

from labbioagentos.skills.experience_review import Advice, AdviceDecision, AdviceReview
from labbioagentos.skills.experience_verdict import Assessment
from labbioagentos.skills.claim_check import compare_alternatives, AgreementCounts
from labbioagentos.skills.review_policy import ReviewPolicy


class EvidenceReviewTests(unittest.TestCase):
    def setUp(self):
        self.note = Advice("a", "Meter / 8", "The needle tracks speed.", False,
                           (("one", "Appearance only"), ("two", "New calibration")))
        self.old = replace(self.note, key="b", context="Meter / 9", retained=True)

    def decide(self, item, verdict):
        return Assessment(item.fingerprint, verdict, ("one", "two")).bind(item)

    def test_provenance_is_separate_from_the_verdict(self):
        for value, new, old in (("SUPPORT", "LEARN", "REUSE"), ("REFUTE", "REJECT", "REJECT"),
                                ("UNRESOLVED", "HOLD", "HOLD")):
            a, b = self.decide(self.note, value), self.decide(self.old, value)
            self.assertEqual((a.disposition, b.disposition), (new, old))
        for item, wrong in [(self.note, "REUSE"), (self.old, "LEARN")]:
            with self.assertRaises(ValueError):
                AdviceDecision(item.fingerprint, wrong, ("two",)).check(item)
        for invalid in ["hold", "?", ["SUPPORT"], True]:
            with self.assertRaises(ValueError):
                self.decide(self.note, invalid)

    def test_transfer_without_history_or_source_records(self):
        learned = (self.note, self.decide(self.note, "SUPPORT"))
        for verdict in ("REFUTE", "UNRESOLVED"):
            rejected = (self.old, self.decide(self.old, verdict))
            view = AdviceReview((learned, rejected))
            self.assertEqual(view.present(), [self.note.note()])
            self.assertEqual(set(view.present()[0]), {"key", "claim", "context"})
            view.present()[0]["claim"] = "tamper"
            self.assertEqual(view.present()[0]["claim"], self.note.claim)
            self.assertEqual(AdviceReview((rejected,)).active(), ())
            self.assertEqual(self.old.evidence, self.note.evidence)
        self.assertEqual(AdviceReview((learned,(self.old,self.decide(self.old,"SUPPORT")))).active(),
                         (self.note,self.old))

    def test_cannot_relabel_rebind_or_drop_a_vote(self):
        v = self.decide(self.note, "SUPPORT")
        for edits in [dict(key="x"),dict(claim="Other"),dict(evidence=self.note.evidence[::-1]),
                      dict(context="Meter / 9"),dict(retained=True),dict(evidence=())]:
            with self.assertRaises(ValueError):
                v.check(replace(self.note, **edits))
        for rows in [(), [self.note], ((self.note,None),), ((self.note,v),)*2,
                     ((self.note,replace(v,citations=("foreign",))),)]:
            with self.assertRaises(ValueError):
                AdviceReview(rows)
        for bad in [("one","one"),("a",),(),["one"],(" ",)]:
            with self.assertRaises(ValueError):
                Assessment(self.note.fingerprint, "SUPPORT", bad).bind(self.note)
        self.assertEqual(Assessment(self.note.fingerprint, "UNRESOLVED", ()).bind(self.note).disposition,"HOLD")

    def test_malformed_and_unbound_evidence(self):
        for values in [dict(retained="yes"),dict(claim="\n"),dict(context=["x"]),dict(evidence=[("x","y")]),
                       dict(evidence=(("a","x"),("a","z"))), dict(evidence=((True,"q"),)),dict(key="z"*100)]:
            with self.assertRaises(ValueError):
                replace(self.note, **values)
        with self.assertRaises(ValueError):
            AdviceDecision("x", "LEARN", ("one",))
        with self.assertRaises(ValueError):
            replace(self.decide(self.note, "SUPPORT"),disposition="SAVE")

    def test_counting_does_not_select_or_rank_a_policy(self):
        a=("red","north","soft")
        b=("blue","north","soft")
        c=("red","north","loud")
        self.assertEqual(compare_alternatives(a,(a,a)),AgreementCounts(1,0))
        self.assertEqual(compare_alternatives(c,(a,a,b)),AgreementCounts(0,2))
        self.assertEqual(compare_alternatives(a,(b,c,a)),AgreementCounts(1,2))
        self.assertEqual(compare_alternatives(a,(b,a)),compare_alternatives(a[::-1],(a[::-1],b[::-1])))
        for bad in [(),((),), (("a",),), (("z","w",True),), [a,b], (a,)*4097]:
            with self.assertRaises(ValueError):
                compare_alternatives(a,bad)

    def test_policy_is_supplied_by_the_caller(self):
        cautious = ReviewPolicy("UNRESOLVED", "REFUTE", "UNRESOLVED")
        permissive = ReviewPolicy("SUPPORT", "REFUTE", "SUPPORT")
        for counts in (AgreementCounts(4, 0), AgreementCounts(3, 1)):
            self.assertEqual(cautious.choose(counts), "UNRESOLVED")
            self.assertEqual(permissive.choose(counts), "SUPPORT")
        for policy in (cautious, permissive):
            self.assertEqual(policy.choose(AgreementCounts(0, 2)), "REFUTE")
        verdict = permissive.apply(self.note, self.note.fingerprint, AgreementCounts(2, 0), ("two",))
        self.assertEqual(verdict.disposition, "LEARN")
        with self.assertRaises(ValueError):
            cautious.apply(self.old, self.note.fingerprint, AgreementCounts(4, 0), ("two",))
        for x in (AgreementCounts(0, 0), AgreementCounts(1, -2), AgreementCounts(True, 0), None):
            with self.assertRaises(ValueError):
                permissive.choose(x)
        with self.assertRaises(ValueError):
            replace(cautious, mixed="IGNORE")


if __name__ == "__main__":
    unittest.main()
