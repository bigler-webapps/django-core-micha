"""The app's side of the shop module in tests: records every reaction and fails the ones it is told to."""
from django_core_micha.shop.config import REACTION_NAMES


class Reactions:
    def __init__(self):
        self.reset()

    def reset(self):
        self.calls, self.failing, self.effect = [], set(), None

    def names(self):
        return [call[0] for call in self.calls]

    def _react(self, name, payment, *extra):
        if self.effect:
            self.effect(name, payment)
        if name in self.failing:
            raise RuntimeError("reaction fails")
        self.calls.append((name, payment.order_key, *extra))


def _reaction(name):
    def react(self, payment, *extra):
        self._react(name, payment, *extra)
    return react


for _name in REACTION_NAMES:
    setattr(Reactions, _name, _reaction(_name))

reactions = Reactions()
