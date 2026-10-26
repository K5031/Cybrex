"""A frontend-independent toggle rendered by a frontend that supports controls."""

from kayden.protocols.conversation import Controls
from kayden_runtime import ApplicationError, Contribution, Offer


class Module:
    def __init__(self):
        self.enabled = False

    def offers(self):
        return (Offer(Controls, {}),)

    def contributions(self):
        return (Contribution(
            Controls, "controls", "starter.example.toggle",
            {"id": "starter.example.toggle", "label": "Example toggle",
             "kind": "toggle", "value": self.enabled, "enabled": True,
             "icon": None, "placement": "composer", "options": []},
            {"invoke": self.invoke},
        ),)

    def invoke(self, *, value=None):
        if not isinstance(value, bool):
            raise ApplicationError("toggle value must be boolean")
        self.enabled = value
