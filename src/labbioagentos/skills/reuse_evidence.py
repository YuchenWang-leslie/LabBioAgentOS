"""Compare optional guidance with its absence on authorized development feedback.

The caller specifies what was tested, the strata, and the feedback. This helper
receives neither questions nor notes. It never edits, releases or installs a Skill.
"""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PairedFeedback:
    """One environment of matched baseline and guided binary outcomes."""

    results: tuple[tuple[bool, bool], ...]

    def __post_init__(self) -> None:
        if type(self.results) is not tuple or not self.results:
            raise ValueError("A nonempty feedback set is required")
        for pair in self.results:
            if type(pair) is not tuple or len(pair) != 2 or any(type(x) is not bool for x in pair):
                raise ValueError("A baseline and a guided outcome are required for every comparison")

    @property
    def gains(self) -> int:
        return sum(1 for baseline, guided in self.results if guided and not baseline)

    @property
    def losses(self) -> int:
        return sum(1 for baseline, guided in self.results if baseline and not guided)


def supported_in_all(environments: tuple[PairedFeedback, ...]) -> bool:
    """A conservative observed-score rule. A tie is admissible in each environment.

    This is an empirical selection criterion, not a guarantee of non-inferiority.
    The caller must verify coverage and prevent test data from entering feedback.
    """
    if type(environments) is not tuple or not environments:
        raise ValueError("Evaluation environments are required")
    if not all(type(e) is PairedFeedback for e in environments):
        raise ValueError("Invalid feedback environment")
    return all(e.gains >= e.losses for e in environments)
