import unittest
from itertools import permutations
from labbioagentos.skills.reuse_evidence import PairedFeedback, supported_in_all


class PairedFeedbackTest(unittest.TestCase):
    def test_an_average_can_hide_a_local_loss(self):
        better = PairedFeedback(((False, True),)*3)
        tied = PairedFeedback(((False, True), (True, False), (True, True)))
        worse = PairedFeedback(((True, False),))
        self.assertEqual((better.gains, better.losses), (3, 0))
        self.assertEqual((tied.gains, tied.losses), (1, 1))
        self.assertTrue(supported_in_all((better, tied)))
        self.assertTrue(supported_in_all((tied,)))
        for order in permutations((tied, worse, better)):
            self.assertFalse(supported_in_all(order))

    def test_invalid_support_is_not_a_vote(self):
        for x in [(), None, (None,), [], ((True,),), ((0, 1),), ((False, True, False),)]:
            with self.assertRaises(ValueError):
                PairedFeedback(x)
        for x in [(), None, [], (1,), (PairedFeedback(((False, False),)), None)]:
            with self.assertRaises(ValueError):
                supported_in_all(x)
