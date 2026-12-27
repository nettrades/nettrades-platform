# -*- coding: utf-8 -*-
# FILE: src/core/routes/sign_in.py
"""Where people sign in, for a program that knows only this Coordinator's
address, such as the Launcher (#377): OAuth 2.0 Protected Resource Metadata
(RFC 9728).

  GET /.well-known/oauth-protected-resource   (behind the gateway below /api)

Anybody may read it, as they may the sign-in page itself: it holds the two
public addresses and nothing else. 404 while sign-in isn't set up."""

import os

from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["identity"])


@router.get("/.well-known/oauth-protected-resource")
async def protected_resource():
    issuer = os.environ.get("NETTRADES_OIDC_ISSUER", "").strip()
    web = os.environ.get("NETTRADES_WEB_URL", "").strip().rstrip("/")
    if not issuer or not web:
        raise HTTPException(status_code=404, detail="sign-in is not set up here")
    return {
        "resource": f"{web}/api",
        "authorization_servers": [issuer],
        "bearer_methods_supported": ["header"],
        "resource_name": "NETTRADES Coordinator",
    }
