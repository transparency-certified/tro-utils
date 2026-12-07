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

#: Seconds to wait for each authority, so that one that hangs delays signing
#: by this much rather than by rfc3161ng's default of 10.
TIMEOUT = 5


@dataclasses.dataclass(frozen=True)
class Authority:
    """A timestamp authority and the certificates that verify its tokens."""

    name: str
    url: str
    #: The one certificate trusted for this authority's timestamps: the most
    #: specific CA its tokens chain to, so that trusting it does not also
    #: trust other timestamping services under a general public root.
    anchor: Traversable
    #: Its other CA and signing certificates; untrusted unless they chain to
    #: :attr:`anchor`.
    certificates: Traversable
    #: Whether :attr:`anchor` is not self-signed, so that only an openssl that
    #: takes ``-partial_chain`` can verify this authority's tokens.
    needs_partial_chain: bool = False


FREETSA = Authority(
    "FreeTSA",
    "https://freetsa.org/tsr",
    _CERTS / "freetsa-root.pem",
    _CERTS / "freetsa-tsa.pem",
)
# Anchored on DigiCert's timestamping CA rather than on DigiCert Trusted Root
# G4, which also certifies other organisations' timestamping services. The CA
# is dated (2025 CA1); once DigiCert signs from a newer one, its tokens stop
# verifying until that CA is bundled here. TRO_UTILS_LIVE_TSA=1 pytest checks.
DIGICERT = Authority(
    "DigiCert",
    "http://timestamp.digicert.com",
    _CERTS / "digicert-anchor.pem",
    _CERTS / "digicert-tsa.pem",
    needs_partial_chain=True,
)
# Anchored on Sectigo's timestamping root rather than on the USERTrust root
# above it, which certifies far more than timestamping. It is the copy of that
# root cross-signed by USERTrust, not the self-signed one: Sectigo's tokens
# name each certificate of their chain by hash, the cross-signed one among
# them, and openssl rejects a chain through a certificate the token does not
# name.
SECTIGO = Authority(
    "Sectigo",
    "http://timestamp.sectigo.com",
    _CERTS / "sectigo-anchor.pem",
    _CERTS / "sectigo-tsa.pem",
    needs_partial_chain=True,
)

#: Asked in this order. A token from any of them verifies, so removing one
#: from this list would break every TRO it has timestamped.
AUTHORITIES: tuple[Authority, ...] = (FREETSA, DIGICERT, SECTIGO)

# The names tro-utils 0.5.4 exported, when FreeTSA was the only authority.
TSA_URL = FREETSA.url
ROOT_CERTIFICATE = FREETSA.anchor
TSA_CERTIFICATES = FREETSA.certificates


def request_token(
    payload: bytes, authorities: Sequence[Authority] = AUTHORITIES
) -> bytes:
    """Timestamp *payload* and return the DER-encoded response.

    Each authority is asked in turn until one returns a token that verifies.
    The response carries the authority's signing certificate, so that it can be
    verified without the authority, or tro-utils, having to provide it later.
    It is verified before it is returned, so that a token for other data is
    caught now rather than when the TRO is checked.

    When an authority other than the first one timestamps it, why the ones
    before it did not is logged as a warning.

    Raises:
        RuntimeError: If no authority timestamps *payload*.
    """
    failures = []
    for authority in authorities:
        if authority.needs_partial_chain and not _openssl_supports_partial_chain():
            # Its token could only be thrown away, after up to TIMEOUT
            failures.append(
                f"{authority.name}: not asked, as {_openssl_version()} cannot "
                "verify its timestamps (no -partial_chain)"
            )
            continue
        try:
            response = _request_from(authority, payload)
        except (RuntimeError, ValueError, PyAsn1Error) as err:
            failures.append(f"{authority.name}: {_reason(err)}")
            continue
        if failures:
            logger.warning(
                "Timestamped by %s instead. %s", authority.name, "; ".join(failures)
            )
        return response
    raise RuntimeError(
        "No timestamp authority timestamped the TRO:\n  " + "\n  ".join(failures)
    )


def _request_from(authority: Authority, payload: bytes) -> bytes:
    timestamper = rfc3161ng.RemoteTimestamper(
        authority.url,
        hashname="sha512",
        include_tsa_certificate=True,
        timeout=TIMEOUT,
    )
    # A network failure raises rfc3161ng.TimestampingError, a RuntimeError
    response = timestamper(data=payload, return_tsr=True)
    refusal = _refusal(response)
    if refusal is not None:
        raise RuntimeError(f"{authority.url} refused the request: {refusal}")
    response = encoder.encode(response)
    # Only the authority that was asked: DigiCert and Sectigo are reached over
    # plain http, so whatever answers may not be them.
    try:
        verify_token(payload, response, quiet=True, authorities=[authority])
    except subprocess.CalledProcessError as err:
        raise RuntimeError(
            f"The timestamp returned by {authority.url} does not verify with "
            f"the certificates tro-utils bundles for {authority.name}. Either "
            "it does not timestamp this TRO, or the authority now signs from "
            "a CA that this tro-utils does not know."
        ) from err
    except RuntimeError as err:
        raise RuntimeError(
            f"The timestamp returned by {authority.url} does not verify: {err}"
        ) from err
    return response


def _reason(err: Exception) -> str:
    """Say why a request failed, in one line."""
    # rfc3161ng raises TimestampingError(message, cause), whose str() is the
    # repr of that tuple.
    if isinstance(err, rfc3161ng.TimestampingError) and len(err.args) == 2:
        return f"{err.args[0]}: {err.args[1]}"
    return str(err)


def _refusal(response: rfc3161ng.TimeStampResp) -> str | None:
    """Say why the authority refused, or return None if it granted the request.

    A refusal carries no token, so without this it would be reported only as a
    response that is not a timestamp.
    """
    status = response["status"]
    # 0 is granted, 1 granted with modifications
    if int(status["status"]) in (0, 1):
        return None
    text = ""
    if status["statusString"].isValue:
        text = " ".join(str(s) for s in status["statusString"]).strip()
    # Never empty, which a caller could mistake for no refusal
    return text or f"status {int(status['status'])}"


def token_time(response: bytes) -> datetime.datetime:
    """Return the time in a timestamp *response*, without verifying it."""
    try:
        decoded = rfc3161ng.decode_timestamp_response(response)
        return rfc3161ng.get_timestamp(decoded.time_stamp_token, naive=False)
    except (PyAsn1Error, ValueError) as err:
        raise RuntimeError(
            "The timestamp file is not an RFC 3161 response with a token"
        ) from err


def _openssl_ts_help() -> str:
    result = subprocess.run(
        ["openssl", "ts", "-help"], capture_output=True, text=True, check=False
    )
    return result.stdout + result.stderr


@functools.cache
def _openssl_supports_attime() -> bool:
    """Whether ``openssl ts -verify`` takes ``-attime``.

    LibreSSL, which macOS ships as openssl, and old OpenSSL releases do not.
    """
    return "-attime" in _openssl_ts_help()


@functools.cache
def _openssl_supports_partial_chain() -> bool:
    """Whether ``openssl ts -verify`` takes ``-partial_chain``.

    Without it only a self-signed certificate can be trusted, so DigiCert's and
    Sectigo's tokens cannot verify.
    """
    return "-partial_chain" in _openssl_ts_help()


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

    A token verifies if it chains to the anchor of any of *authorities*, so a
    TRO need not record which of them timestamped it. Each anchor is trusted
    for whatever timestamping certificates it issues, and only for those:
    openssl accepts only a signing certificate marked for timestamping alone.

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
            to verify with an openssl that cannot check every token.
    """
    signed_at = token_time(response)
    attime = _openssl_supports_attime()
    partial_chain = _openssl_supports_partial_chain()
    with (
        tempfile.NamedTemporaryFile() as data_f,
        tempfile.NamedTemporaryFile() as tsr_f,
        tempfile.NamedTemporaryFile("w") as anchors_f,
        tempfile.NamedTemporaryFile("w") as untrusted_f,
    ):
        data_f.write(payload)
        data_f.flush()
        tsr_f.write(response)
        tsr_f.flush()
        for authority in authorities:
            # A PEM file need not end in a newline, and openssl cannot read
            # two certificates run together on one line.
            anchors_f.write(authority.anchor.read_text() + "\n")
            untrusted_f.write(authority.certificates.read_text() + "\n")
        anchors_f.flush()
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
            anchors_f.name,
            "-untrusted",
            untrusted_f.name,
        ]
        if attime:
            args += ["-attime", str(int(signed_at.timestamp()))]
        if partial_chain:
            # Every certificate in the -CAfile is an anchor, not only a
            # self-signed one; it holds nothing but the anchors.
            args.append("-partial_chain")
        try:
            if quiet:
                subprocess.check_call(
                    args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            else:
                subprocess.check_call(args)
        except subprocess.CalledProcessError as err:
            cannot = []
            if not attime:
                # Checked as of now, a token whose certificate has since
                # expired fails as if it had been tampered with.
                cannot.append("check a timestamp as of the time it was made")
            if not partial_chain:
                cannot.append("check a timestamp from DigiCert or Sectigo")
            if not cannot:
                raise
            raise RuntimeError(
                f"Timestamp verification failed, possibly only because "
                f"{_openssl_version()} cannot {' or '.join(cannot)}. "
                "Verify with OpenSSL 1.1.1 or later."
            ) from err
