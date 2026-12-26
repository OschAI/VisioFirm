"""Passkeys (WebAuthn): sign in with the device's lock screen instead of a password.

``webauthn`` does the verification; this module keeps the credentials and the
challenge between the two halves of each ceremony. The challenge travels in a
signed cookie that expires in five minutes, so no server state is needed
between "give me options" and "here is the signed answer".

Passkeys are discoverable credentials with user verification, so a passkey
sign-in needs neither a username nor a password and counts as both factors.
Browsers allow WebAuthn only over HTTPS or on ``localhost``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import jwt
from fastapi import Request, Response
from sqlalchemy import Row, delete, insert, select, update
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.exceptions import InvalidAuthenticationResponse, InvalidRegistrationResponse
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from visiofirm.config import get_settings, public_url
from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import passkey
from visiofirm.errors import NotFound, ValidationFailed, WrongCredential

RP_NAME = "VisioFirm"
_CHALLENGE_COOKIE = "vf_webauthn"
_CHALLENGE_TTL = timedelta(minutes=5)
Purpose = Literal["register", "authenticate"]


@dataclass(frozen=True, slots=True)
class Passkey:
    id: int
    user_id: int
    name: str
    created_at: datetime
    last_used_at: datetime | None


def _passkey(row: Row[tuple[object, ...]]) -> Passkey:
    return Passkey(row.id, row.user_id, row.name, row.created_at, row.last_used_at)


def _relying_party(request: Request) -> tuple[str, str]:
    """``(rp_id, origin)`` for the address people open the server at."""
    parts = urlsplit(public_url(request))
    return parts.hostname or "localhost", f"{parts.scheme}://{parts.netloc}"


def _secret() -> str:
    return get_settings().resolve_secret_key()


def _remember(response: Response, purpose: Purpose, challenge: bytes, user_id: int | None) -> None:
    claims = {
        "purpose": purpose,
        "challenge": bytes_to_base64url(challenge),
        "sub": str(user_id) if user_id is not None else "",
        "exp": datetime.now(UTC) + _CHALLENGE_TTL,
    }
    response.set_cookie(
        _CHALLENGE_COOKIE,
        jwt.encode(claims, _secret(), algorithm="HS256"),
        max_age=int(_CHALLENGE_TTL.total_seconds()),
        httponly=True,
        samesite="strict",
        secure=get_settings().secure_cookies,
    )


def _recall(request: Request, response: Response, purpose: Purpose, user_id: int | None) -> bytes:
    """The challenge issued for this ceremony; it can be used once."""
    response.delete_cookie(_CHALLENGE_COOKIE, samesite="strict", secure=get_settings().secure_cookies)
    try:
        claims = jwt.decode(request.cookies.get(_CHALLENGE_COOKIE, ""), _secret(), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise ValidationFailed("The passkey request expired; try again") from exc
    if claims.get("purpose") != purpose or claims.get("sub") != (str(user_id) if user_id is not None else ""):
        raise ValidationFailed("The passkey request does not match; try again")
    return base64url_to_bytes(str(claims["challenge"]))


def of_user(user_id: int) -> list[Passkey]:
    with connection() as conn:
        rows = conn.execute(select(passkey).where(passkey.c.user_id == user_id).order_by(passkey.c.id)).all()
    return [_passkey(r) for r in rows]


def registration_options(request: Request, response: Response, user_id: int, username: str) -> str:
    """The JSON options ``navigator.credentials.create`` takes."""
    rp_id, _ = _relying_party(request)
    with connection() as conn:
        known = conn.execute(
            select(passkey.c.credential_id, passkey.c.transports).where(passkey.c.user_id == user_id)
        ).all()
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=RP_NAME,
        user_name=username,
        user_id=str(user_id).encode(),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(
                id=base64url_to_bytes(row.credential_id),
                transports=[AuthenticatorTransport(t) for t in json.loads(row.transports)],
            )
            for row in known
        ],
    )
    _remember(response, "register", options.challenge, user_id)
    return options_to_json(options)


def register(request: Request, response: Response, user_id: int, credential: str, name: str) -> Passkey:
    """Verify the browser's new credential and keep it."""
    rp_id, origin = _relying_party(request)
    challenge = _recall(request, response, "register", user_id)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except InvalidRegistrationResponse as exc:
        raise ValidationFailed("The passkey could not be verified", cause=str(exc)) from exc
    transports = json.loads(credential).get("response", {}).get("transports", [])
    with transaction() as conn:
        passkey_id = conn.execute(
            insert(passkey)
            .values(
                user_id=user_id,
                credential_id=bytes_to_base64url(verified.credential_id),
                public_key=verified.credential_public_key,
                sign_count=verified.sign_count,
                name=name.strip()[:120] or "Passkey",
                transports=json.dumps(
                    [t for t in transports if t in AuthenticatorTransport._value2member_map_]
                ),
            )
            .returning(passkey.c.id)
        ).scalar_one()
    return next(p for p in of_user(user_id) if p.id == passkey_id)


def authentication_options(request: Request, response: Response) -> str:
    """The JSON options ``navigator.credentials.get`` takes: any passkey for this site."""
    rp_id, _ = _relying_party(request)
    options = generate_authentication_options(
        rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED
    )
    _remember(response, "authenticate", options.challenge, None)
    return options_to_json(options)


def authenticate(request: Request, response: Response, credential: str) -> int:
    """Verify a passkey sign-in; returns the account it belongs to."""
    rp_id, origin = _relying_party(request)
    challenge = _recall(request, response, "authenticate", None)
    try:
        credential_id = str(json.loads(credential)["rawId"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValidationFailed("Malformed passkey response") from exc
    with connection() as conn:
        row = conn.execute(select(passkey).where(passkey.c.credential_id == credential_id)).first()
    if row is None:
        raise WrongCredential("This passkey is not registered here")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=row.public_key,
            credential_current_sign_count=row.sign_count,
            require_user_verification=True,
        )
    except InvalidAuthenticationResponse as exc:
        raise WrongCredential("The passkey could not be verified") from exc
    with transaction() as conn:
        conn.execute(
            update(passkey)
            .where(passkey.c.id == row.id)
            .values(sign_count=verified.new_sign_count, last_used_at=datetime.now(UTC))
        )
    return int(row.user_id)


def rename(user_id: int, passkey_id: int, name: str) -> None:
    with transaction() as conn:
        changed = conn.execute(
            update(passkey)
            .where(passkey.c.id == passkey_id, passkey.c.user_id == user_id)
            .values(name=name.strip()[:120] or "Passkey")
        ).rowcount
    if not changed:
        raise NotFound("No such passkey", passkey=passkey_id)


def remove(user_id: int, passkey_id: int) -> None:
    with transaction() as conn:
        removed = conn.execute(
            delete(passkey).where(passkey.c.id == passkey_id, passkey.c.user_id == user_id)
        ).rowcount
    if not removed:
        raise NotFound("No such passkey", passkey=passkey_id)
