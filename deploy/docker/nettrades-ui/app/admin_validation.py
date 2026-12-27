"""Input validation for the admin API (pure functions, unit-tested).

What a request names is checked before it becomes an argument of a command.
"""

import re

ALLOWED_ACTIONS = frozenset({"start", "stop", "restart"})

_SERVICE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")


def validate_action(action):
    if action not in ALLOWED_ACTIONS:
        raise ValueError("Invalid action")
    return action


def validate_service(service):
    if not isinstance(service, str) or not _SERVICE.match(service):
        raise ValueError("Invalid service name")
    return service
