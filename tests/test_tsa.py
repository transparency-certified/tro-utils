"""Tests for requesting timestamps and verifying them with the bundled certificates.

These run openssl on real responses:

- ``freetsa-2025``: the timestamp of ``tro-6939493694a55af77d16a130`` in
  https://doi.org/10.3886/E240721V1 (2025-12-10), signed with the certificate
  FreeTSA replaced on 2026-02-15 and that expired on 2026-03-11. Its payload is
  built from that TRO's declaration and signature.
- ``freetsa-2026``: a response requested for these tests (2026-11-17), signed
  with the current certificate, which it carries.
- ``digicert-2026`` and ``sectigo-2026``: responses requested for these tests
  (2026-12-07), with random payloads.
- ``freetsa-rejected``: FreeTSA refusing a request (2026-12-07), as it refused
  every request that day.
"""

import dataclasses
import datetime
import logging
import pathlib
import subprocess
from unittest.mock import MagicMock, patch

import pytest
import rfc3161ng
from pyasn1.codec.der import encoder

from tro_utils import tsa

TSA_DATA = pathlib.Path(__file__).parent / "data" / "tsa"
UTC = datetime.timezone.utc


def _payload(name):
    return (TSA_DATA / f"{name}.payload").read_bytes()


def _response(name):
    return (TSA_DATA / f"{name}.tsr").read_bytes()


def _rejection():
    """A response in which the TSA refuses the request: no token."""
    status = rfc3161ng.PKIStatusInfo()
    status["status"] = 2  # rejection
    response = rfc3161ng.TimeStampResp()
    response["status"] = status
    return encoder.encode(response)


@pytest.fixture
def old_openssl():
    """Pretend openssl is one whose ts -verify has no -attime."""
    with patch.object(tsa, "_openssl_supports_attime", return_value=False):
        yield


@pytest.mark.parametrize(
    "name, signed_at",
    [
        ("freetsa-2025", datetime.datetime(2025, 12, 10, 10, 19, 42, tzinfo=UTC)),
        ("freetsa-2026", datetime.datetime(2026, 11, 17, 16, 7, 41, tzinfo=UTC)),
        ("digicert-2026", datetime.datetime(2026, 12, 7, 15, 49, 20, tzinfo=UTC)),
        ("sectigo-2026", datetime.datetime(2026, 12, 7, 15, 49, 20, tzinfo=UTC)),
    ],
)
def test_token_time(name, signed_at):
    assert tsa.token_time(_response(name)) == signed_at


@pytest.mark.parametrize(
    "response",
    [
        b"not a timestamp",
        _response("freetsa-2026") + b"\0",  # trailing data
        _rejection(),
        _response("freetsa-rejected"),
    ],
    ids=["other data", "trailing data", "rejection", "real rejection"],
)
def test_token_time_rejects(response):
    with pytest.raises(RuntimeError, match="not an RFC 3161 response"):
        tsa.token_time(response)


@pytest.mark.parametrize(
    "name", ["freetsa-2025", "freetsa-2026", "digicert-2026", "sectigo-2026"]
)
def test_verify(name):
    tsa.verify_token(_payload(name), _response(name), quiet=True)


@pytest.mark.parametrize(
    "name, authority",
    [
        ("freetsa-2026", tsa.FREETSA),
        ("digicert-2026", tsa.DIGICERT),
        ("sectigo-2026", tsa.SECTIGO),
    ],
)
def test_verify_needs_the_authoritys_own_certificates(name, authority):
    tsa.verify_token(
        _payload(name), _response(name), quiet=True, authorities=[authority]
    )
    others = [a for a in tsa.AUTHORITIES if a is not authority]
    with pytest.raises(subprocess.CalledProcessError):
        tsa.verify_token(
            _payload(name), _response(name), quiet=True, authorities=others
        )


def test_verify_after_certificate_expired(old_openssl):
    """A token stays valid after its signing certificate has expired.

    The certificate that signed freetsa-2025 is no longer served by FreeTSA
    and expired on 2026-03-11; it is found among the bundled certificates and
    checked as of the token's time. An openssl that can only check it as of
    now says why it may have failed.
    """
    with pytest.raises(RuntimeError, match="cannot check a timestamp as of the time"):
        tsa.verify_token(_payload("freetsa-2025"), _response("freetsa-2025"))


def test_old_openssl_still_verifies_current_certificate(old_openssl):
    tsa.verify_token(_payload("freetsa-2026"), _response("freetsa-2026"), quiet=True)


def test_this_openssl_supports_attime():
    """The rest of these tests assume an openssl that checks as of a time."""
    tsa._openssl_supports_attime.cache_clear()
    assert tsa._openssl_supports_attime()


def test_detects_openssl_without_attime():
    usage = MagicMock(stdout="", stderr="usage: ts -verify [-untrusted file]\n")
    tsa._openssl_supports_attime.cache_clear()
    try:
        with patch.object(tsa.subprocess, "run", return_value=usage):
            assert not tsa._openssl_supports_attime()
    finally:
        tsa._openssl_supports_attime.cache_clear()


def test_verify_without_bundled_signing_certificates():
    """A token that carries its certificate needs only the root."""
    # openssl refuses an -untrusted file without certificates
    roots_only = [dataclasses.replace(tsa.FREETSA, certificates=tsa.FREETSA.root)]

    tsa.verify_token(
        _payload("freetsa-2026"),
        _response("freetsa-2026"),
        quiet=True,
        authorities=roots_only,
    )
    with pytest.raises(subprocess.CalledProcessError):
        tsa.verify_token(
            _payload("freetsa-2025"),
            _response("freetsa-2025"),
            quiet=True,
            authorities=roots_only,
        )


@pytest.mark.parametrize("name", ["freetsa-2025", "freetsa-2026"])
def test_verify_rejects_other_payload(name):
    with pytest.raises(subprocess.CalledProcessError):
        tsa.verify_token(_payload(name) + b" ", _response(name), quiet=True)


def test_verify_rejects_untrusted_root():
    """The signing certificates alone are not trusted."""
    no_root = [dataclasses.replace(tsa.FREETSA, root=tsa.FREETSA.certificates)]

    with pytest.raises(subprocess.CalledProcessError):
        tsa.verify_token(
            _payload("freetsa-2026"),
            _response("freetsa-2026"),
            quiet=True,
            authorities=no_root,
        )


def test_verify_rejects_rejection():
    with pytest.raises(RuntimeError, match="not an RFC 3161 response"):
        tsa.verify_token(_payload("freetsa-2026"), _rejection(), quiet=True)


def _timestampers(answers):
    """Patch each authority to answer with ``answers[url]``.

    An answer is a response, or an exception to raise as a network failure.
    """

    def timestamper(url, **kwargs):
        answer = answers[url]
        if isinstance(answer, Exception):
            return MagicMock(side_effect=answer)
        return MagicMock(return_value=rfc3161ng.decode_timestamp_response(answer))

    return patch.object(tsa.rfc3161ng, "RemoteTimestamper", side_effect=timestamper)


def _all_answer(response):
    return {authority.url: response for authority in tsa.AUTHORITIES}


def test_request_token():
    answers = _all_answer(_response("freetsa-2026"))
    with _timestampers(answers) as timestamper:
        response = tsa.request_token(_payload("freetsa-2026"))

    assert response == _response("freetsa-2026")
    timestamper.assert_called_once_with(
        "https://freetsa.org/tsr", hashname="sha512", include_tsa_certificate=True
    )


def test_request_token_falls_back_on_refusal(caplog):
    answers = _all_answer(_response("digicert-2026"))
    answers[tsa.FREETSA.url] = _response("freetsa-rejected")
    with caplog.at_level(logging.WARNING, logger=tsa.__name__):
        with _timestampers(answers) as timestamper:
            response = tsa.request_token(_payload("digicert-2026"))

    assert response == _response("digicert-2026")
    assert [c.args[0] for c in timestamper.call_args_list] == [
        tsa.FREETSA.url,
        tsa.DIGICERT.url,
    ]
    # Why FreeTSA was skipped is said in its own words
    assert "refused the request: Error during serial number generation." in caplog.text


def test_request_token_falls_back_on_network_failure():
    answers = _all_answer(_response("sectigo-2026"))
    for authority in (tsa.FREETSA, tsa.DIGICERT):
        answers[authority.url] = rfc3161ng.TimestampingError("Unable to send")
    with _timestampers(answers):
        response = tsa.request_token(_payload("sectigo-2026"))

    assert response == _response("sectigo-2026")


def test_request_token_says_why_each_authority_failed():
    answers = _all_answer(_response("freetsa-rejected"))
    answers[tsa.SECTIGO.url] = rfc3161ng.TimestampingError("Unable to send")
    with _timestampers(answers), pytest.raises(RuntimeError) as err:
        tsa.request_token(_payload("freetsa-2026"))

    message = str(err.value)
    assert "FreeTSA: https://freetsa.org/tsr refused the request" in message
    assert "DigiCert: http://timestamp.digicert.com refused the request" in message
    assert "Sectigo: " in message


def test_request_token_rejects_token_for_other_data():
    with (
        _timestampers(_all_answer(_response("freetsa-2026"))),
        pytest.raises(RuntimeError, match="does not verify"),
    ):
        tsa.request_token(_payload("freetsa-2025"))


def test_refusal_without_text():
    response = rfc3161ng.decode_timestamp_response(_rejection())
    assert tsa._refusal(response) == "status 2"


@pytest.mark.parametrize("authority", tsa.AUTHORITIES, ids=lambda a: a.name)
def test_certificates_are_installed(authority):
    for resource in (authority.root, authority.certificates):
        assert "-----BEGIN CERTIFICATE-----" in resource.read_text()
