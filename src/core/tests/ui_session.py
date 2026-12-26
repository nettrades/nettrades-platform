"""For the tests that run the web interface in a subprocess: sign a person in,
as the sign-in with Keycloak does at its end (deploy/docker/nettrades-ui)."""

import asyncio
import time


def cookie(main, user):
    """The Cookie header of a browser in which user is signed in."""
    now = time.time()
    session = {
        "user": user,
        "access_token": "token-of-" + user["id"],
        "access_ends": now + 300,
        "refresh_token": "r",
        "refresh_ends": now + 1800,
        "id_token": "",
    }
    number = asyncio.run(main.signin.setup.sessions.begin(session))
    return f"{main.COOKIE}={number}"
