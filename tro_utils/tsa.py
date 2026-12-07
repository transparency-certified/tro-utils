"""Requesting and verifying RFC 3161 timestamps.

A timestamp is requested from each of :data:`AUTHORITIES` in turn until one
grants it, so that a TRO can still be signed while one of them is down: FreeTSA
rejected every request for at least a day in December 2026.

The authorities' certificates ship with tro-utils rather than being downloaded
when a token is verified. FreeTSA only offers its current signing certificate,
so a token signed by an earlier one could no longer be verified once FreeTSA
replaced it.
"""

from __future__ import annotations

import dataclasses
import datetime
import functools
import importlib.resources
import logging
import subprocess
import tempfile
from collections.abc import Sequence
from typing import TYPE_CHECKING

import rfc3161ng
from pyasn1.codec.der import encoder
from pyasn1.error import PyAsn1Error

if TYPE_CHECKING:
    # importlib.resources.abc is new in Python 3.11
    from importlib.resources.abc import Traversable

logger = logging.getLogger(__name__)

_CERTS = importlib.resources.files(__package__) / "certs"


@dataclasses.dataclass(frozen=True)
class Authority:
    """A timestamp authority and the certificates that verify its tokens."""

    name: str
    url: str
    #: The one certificate trusted for this authority's timestamps.
    root: Traversable
    #: Its intermediate and signing certificates; untrusted unless they chain
    #: to :attr:`root`.
    certificates: Traversable


def _bundled(name: str, url: str, stem: str) -> Authority:
    return Authority(name, url, _CERTS / f"{stem}-root.pem", _CERTS / f"{stem}-tsa.pem")


FREETSA = _bundled("FreeTSA", "https://freetsa.org/tsr", "freetsa")
DIGICERT = _bundled("DigiCert", "http://timestamp.digicert.com", "digicert")
SECTIGO = _bundled("Sectigo", "http://timestamp.sectigo.com", "sectigo")

#: Asked in this order. A token from any of them verifies, so removing one
#: from this list would break every TRO it has timestamped.
AUTHORITIES: tuple[Authority, ...] = (FREETSA, DIGICERT, SECTIGO)


def request_token(
    payload: bytes, authorities: Sequence[Authority] = AUTHORITIES
) -> bytes:
    """Timestamp *payload* and return the DER-encoded response.

    Each authority is asked in turn until one returns a token that verifies.
    The response carries the authority's signing certificate, so that it can be
    verified without the authority, or tro-utils, having to provide it later.
    It is verified before it is returned, so that a token for other data is
    caught now rather than when the TRO is checked.

    Raises:
        RuntimeError: If no authority timestamps *payload*.
    """
    failures = []
    for authority in authorities:
        try:
            return _request_from(authority, payload, authorities)
        except (RuntimeError, ValueError, PyAsn1Error) as err:
            logger.warning("No timestamp from %s: %s", authority.name, err)
            failures.append(f"{authority.name}: {err}")
    raise RuntimeError(
        "No timestamp authority timestamped the TRO:\n  " + "\n  ".join(failures)
    )


def _request_from(
    authority: Authority, payload: bytes, authorities: Sequence[Authority]
) -> bytes:
    timestamper = rfc3161ng.RemoteTimestamper(
        authority.url, hashname="sha512", include_tsa_certificate=True
    )
    # A network failure raises rfc3161ng.TimestampingError, a RuntimeError
    response = timestamper(data=payload, return_tsr=True)
    refusal = _refusal(response)
    if refusal:
        raise RuntimeError(f"{authority.url} refused the request: {refusal}")
    response = encoder.encode(response)
    try:
        verify_token(payload, response, quiet=True, authorities=authorities)
    except (subprocess.CalledProcessError, RuntimeError) as err:
        raise RuntimeError(
            f"The timestamp returned by {authority.url} does not verify: {err}"
        ) from err
    return response


def _refusal(response: rfc3161ng.TimeStampResp) -> str | None:
    """Say why the authority refused, or return None if it granted the request.

    A refusal carries no token, so without this it would be reported only as a
    response that is not a timestamp.
    """
    status = response["status"]
    # 0 is granted, 1 granted with modifications
    if int(status["status"]) in (0, 1):
        return None
    if status["statusString"].isValue:
        return " ".join(str(text) for text in status["statusString"])
    return f"status {int(status['status'])}"


def token_time(response: bytes) -> datetime.datetime:
    """Return the time in a timestamp *response*, without verifying it."""
    try:
        decoded = rfc3161ng.decode_timestamp_response(response)
        return rfc3161ng.get_timestamp(decoded.time_stamp_token, naive=False)
    except (PyAsn1Error, ValueError) as err:
        raise RuntimeError(
            "The timestamp file is not an RFC 3161 response with a token"
        ) from err


@functools.cache
def _openssl_supports_attime() -> bool:
    """Whether ``openssl ts -verify`` takes ``-attime``.

    LibreSSL, which macOS ships as openssl, and old OpenSSL releases do not.
    """
    result = subprocess.run(
        ["openssl", "ts", "-help"], capture_output=True, text=True, check=False
    )
    return "-attime" in result.stdout + result.stderr


def _openssl_version() -> str:
    result = subprocess.run(
        ["openssl", "version"], capture_output=True, text=True, check=False
    )
    return result.stdout.strip() or "this openssl"


def verify_token(
    payload: bytes,
    response: bytes,
    quiet: bool = False,
    authorities: Sequence[Authority] = AUTHORITIES,
) -> None:
    """Check that the timestamp *response* timestamps *payload*.

    A token verifies if it chains to the root of any of *authorities*, so a
    TRO need not record which of them timestamped it. openssl accepts only a
    signing certificate marked for timestamping alone, so trusting a root that
    also issues other certificates does not make those valid here.

    The certificates are checked as of the time in the token, not now: a
    signing certificate that was valid when the token was made keeps the token
    valid after the certificate expires. That time is part of what the TSA
    signed, so it cannot be changed without failing the check, but it is the
    TSA's word: anyone who obtained a key a TSA has retired could make tokens
    dated while its certificate was valid, and they would verify. Nothing
    checks revocation either.

    Args:
        payload: The timestamped data.
        response: The DER-encoded timestamp response.
        quiet: Don't pass on what openssl prints.
        authorities: Whose certificates to trust.

    Raises:
        subprocess.CalledProcessError: If the token does not verify.
        RuntimeError: If *response* holds no timestamp token, or if it fails
            to verify with an openssl that cannot check it as of its own time.
    """
    signed_at = token_time(response)
    attime = _openssl_supports_attime()
    with (
        tempfile.NamedTemporaryFile() as data_f,
        tempfile.NamedTemporaryFile() as tsr_f,
        tempfile.NamedTemporaryFile("w") as roots_f,
        tempfile.NamedTemporaryFile("w") as untrusted_f,
    ):
        data_f.write(payload)
        data_f.flush()
        tsr_f.write(response)
        tsr_f.flush()
        for authority in authorities:
            # A PEM file need not end in a newline, and openssl cannot read
            # two certificates run together on one line.
            roots_f.write(authority.root.read_text() + "\n")
            untrusted_f.write(authority.certificates.read_text() + "\n")
        roots_f.flush()
        untrusted_f.flush()
        args = [
            "openssl",
            "ts",
            "-verify",
            "-data",
            data_f.name,
            "-in",
            tsr_f.name,
            "-CAfile",
            roots_f.name,
            "-untrusted",
            untrusted_f.name,
        ]
        if attime:
            args += ["-attime", str(int(signed_at.timestamp()))]
        try:
            if quiet:
                subprocess.check_call(
                    args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            else:
                subprocess.check_call(args)
        except subprocess.CalledProcessError as err:
            if attime:
                raise
            # Checked as of now, a token whose certificate has since expired
            # fails as if it had been tampered with.
            raise RuntimeError(
                f"Timestamp verification failed, possibly only because "
                f"{_openssl_version()} cannot check a timestamp as of the time "
                "it was made. Verify with OpenSSL 1.1.1 or later."
            ) from err
