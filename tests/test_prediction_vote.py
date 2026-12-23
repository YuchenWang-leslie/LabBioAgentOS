import unittest
from dataclasses import replace
from labbioagentos.skills.prediction_vote import Prediction, majority, review_prediction
from labbioagentos.skills.experience_review import Advice, AdviceReview
from labbioagentos.skills.review_policy import ReviewPolicy


class VoteTests(unittest.TestCase):
    def setUp(self):
        self.p = Prediction(("larger", "same", "same"), ("x", "y"))
        self.q = replace(self.p, citations=("y", "x"))
        self.r = replace(self.p, values=("same", "larger", "same"))
        self.s = replace(self.p, values=("same", "same", "larger"))
        self.keys = ("a","b","c")

    def test_no_splicing_or_dropping(self):
        self.assertIsNone(majority(self.keys,(self.p,self.r,self.s)))
        self.assertIsNone(majority(self.keys,(self.p,None,None)))
        self.assertIsNone(majority(self.keys,(self.p,replace(self.p,citations=("x",)),None)))
        self.assertIs(self.q, majority(self.keys,(self.q,None,self.p)))
        self.assertIs(self.p, majority(self.keys,(self.p,self.q,self.s)))

    def test_malformed_or_duplicate_receipts_rejected(self):
        for keys, votes in [(("k","k"), (self.p,self.q)), ((),()), (self.keys, (self.p,)),
                 (("rev",), (False,)), (self.keys,(self.p,self.q,"yes")), (("",),(None,))]:
            with self.assertRaises(ValueError):
                majority(keys,votes)
        for values in [("","x"),(),("ok",1), ("x",)*65]:
            with self.assertRaises(ValueError):
                Prediction(values,("x",))
        with self.assertRaises(ValueError):
            Prediction(self.p.values,("a","a"))

    def test_end_to_end_in_memory(self):
        item = Advice("slot", "V4", "The gauge tracks speed.", False, (("x","Record A"),("y","Record B")))
        policy = ReviewPolicy("SUPPORT", "REFUTE", "UNRESOLVED")
        prediction = majority(self.keys,(self.p,self.q,None))
        for choices, expected in [((self.p.values,), "LEARN"), ((self.r.values, self.s.values),"REJECT"),
                                  ((self.p.values,self.r.values), "HOLD")]:
            decision = review_prediction(item,item.fingerprint,prediction,choices,policy)
            self.assertEqual(decision.disposition,expected)
            review = AdviceReview(((item, decision),))
            self.assertEqual(review.present(),[item.note()] if expected == "LEARN" else [])
        prior = replace(item,retained=True)
        with self.assertRaises(ValueError):
            review_prediction(prior,item.fingerprint,prediction,(self.p.values,),policy)
        self.assertEqual(review_prediction(prior,prior.fingerprint,prediction,
                         (self.p.values,),policy).disposition,"REUSE")
        with self.assertRaises(ValueError):
            review_prediction(prior,prior.fingerprint,None,(self.p.values,),policy)
        with self.assertRaises(ValueError):
            review_prediction(prior,prior.fingerprint,prediction,(),policy)


if __name__ == "__main__":
    unittest.main()
