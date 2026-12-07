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
import os
import pathlib
import re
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


@pytest.mark.parametrize("name", ["digicert-2026", "sectigo-2026"])
def test_verify_without_partial_chain(name):
    """Without -partial_chain only FreeTSA's self-signed root can be trusted."""
    with patch.object(tsa, "_openssl_supports_partial_chain", return_value=False):
        tsa.verify_token(
            _payload("freetsa-2026"), _response("freetsa-2026"), quiet=True
        )
        with pytest.raises(RuntimeError, match="from DigiCert or Sectigo"):
            tsa.verify_token(_payload(name), _response(name), quiet=True)


@pytest.mark.parametrize(
    "authority, anchor",
    [
        (tsa.DIGICERT, "DigiCert Trusted G4 TimeStamping RSA4096 SHA256 2025 CA1"),
        (tsa.SECTIGO, "Sectigo Public Time Stamping Root R46"),
    ],
    ids=["DigiCert", "Sectigo"],
)
def test_anchor_is_the_timestamping_ca(authority, anchor):
    """Not a general public root, under which others' timestamps would verify."""
    subject = subprocess.run(
        ["openssl", "x509", "-noout", "-subject"],
        input=authority.anchor.read_text(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # OpenSSL 3.0 prints "CN = name", later releases "CN=name"
    assert re.search(r"CN ?= ?([^,]*)$", subject.rstrip()).group(1) == anchor


def test_this_openssl_supports_attime():
    """The rest of these tests assume an openssl that checks as of a time."""
    tsa._openssl_supports_attime.cache_clear()
    assert tsa._openssl_supports_attime()


def test_this_openssl_supports_partial_chain():
    """The rest of these tests assume an openssl that takes -partial_chain."""
    tsa._openssl_supports_partial_chain.cache_clear()
    assert tsa._openssl_supports_partial_chain()


def test_detects_openssl_without_attime():
    usage = MagicMock(stdout="", stderr="usage: ts -verify [-untrusted file]\n")
    tsa._openssl_supports_attime.cache_clear()
    tsa._openssl_supports_partial_chain.cache_clear()
    try:
        with patch.object(tsa.subprocess, "run", return_value=usage):
            assert not tsa._openssl_supports_attime()
            assert not tsa._openssl_supports_partial_chain()
    finally:
        tsa._openssl_supports_attime.cache_clear()
        tsa._openssl_supports_partial_chain.cache_clear()


def test_verify_without_bundled_signing_certificates():
    """A token that carries its certificate needs only the root."""
    # openssl refuses an -untrusted file without certificates
    roots_only = [dataclasses.replace(tsa.FREETSA, certificates=tsa.FREETSA.anchor)]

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
    """The signing certificates are not trusted without their own anchor.

    Whatever is an anchor is trusted, by -partial_chain even if it is not
    self-signed, so the anchor here is another authority's.
    """
    no_root = [dataclasses.replace(tsa.FREETSA, anchor=tsa.DIGICERT.anchor)]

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
        "https://freetsa.org/tsr",
        hashname="sha512",
        include_tsa_certificate=True,
        timeout=tsa.TIMEOUT,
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
    # Why FreeTSA was skipped is said once, in its own words
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        "Timestamped by DigiCert instead. FreeTSA: https://freetsa.org/tsr "
        "refused the request: Error during serial number generation."
    )


def test_request_token_checks_only_the_authority_asked():
    """A token from another authority is not accepted from this one's URL.

    DigiCert and Sectigo are reached over plain http, so whatever answers at
    one's address could hand back a token signed under another's anchor.
    """
    answers = _all_answer(_response("digicert-2026"))
    with _timestampers(answers) as timestamper:
        response = tsa.request_token(_payload("digicert-2026"))

    assert response == _response("digicert-2026")
    # FreeTSA "answered" with a DigiCert token, which was refused
    assert [c.args[0] for c in timestamper.call_args_list] == [
        tsa.FREETSA.url,
        tsa.DIGICERT.url,
    ]


def test_request_token_falls_back_on_network_failure():
    answers = _all_answer(_response("sectigo-2026"))
    for authority in (tsa.FREETSA, tsa.DIGICERT):
        answers[authority.url] = rfc3161ng.TimestampingError("Unable to send")
    with _timestampers(answers):
        response = tsa.request_token(_payload("sectigo-2026"))

    assert response == _response("sectigo-2026")


def test_request_token_says_why_each_authority_failed(caplog):
    answers = _all_answer(_response("freetsa-rejected"))
    # As rfc3161ng raises it: a message and the exception that caused it
    answers[tsa.SECTIGO.url] = rfc3161ng.TimestampingError(
        "Unable to send the request to 'http://timestamp.sectigo.com'",
        ConnectionError("Connection refused"),
    )
    with (
        caplog.at_level(logging.WARNING, logger=tsa.__name__),
        _timestampers(answers),
        pytest.raises(RuntimeError) as err,
    ):
        tsa.request_token(_payload("freetsa-2026"))

    assert str(err.value) == (
        "No timestamp authority timestamped the TRO:\n"
        "  FreeTSA: https://freetsa.org/tsr refused the request: "
        "Error during serial number generation.\n"
        "  DigiCert: http://timestamp.digicert.com refused the request: "
        "Error during serial number generation.\n"
        "  Sectigo: Unable to send the request to 'http://timestamp.sectigo.com': "
        "Connection refused"
    )
    # Said once, by the error, rather than also as warnings
    assert not caplog.records


def test_request_token_rejects_token_for_other_data():
    with (
        _timestampers(_all_answer(_response("freetsa-2026"))),
        pytest.raises(RuntimeError, match="does not verify"),
    ):
        tsa.request_token(_payload("freetsa-2025"))


def test_refusal_without_text():
    response = rfc3161ng.decode_timestamp_response(_rejection())
    assert tsa._refusal(response) == "status 2"


def test_refusal_with_empty_text():
    """An empty reason is still a refusal, not a granted request."""
    status = rfc3161ng.PKIStatusInfo()
    status["status"] = 2
    status.setComponentByName("statusString")
    status["statusString"].append("")
    response = rfc3161ng.TimeStampResp()
    response["status"] = status
    decoded = rfc3161ng.decode_timestamp_response(encoder.encode(response))

    assert tsa._refusal(decoded) == "status 2"
    with (
        _timestampers(_all_answer(encoder.encode(response))),
        pytest.raises(RuntimeError) as err,
    ):
        tsa.request_token(_payload("freetsa-2026"))
    assert "FreeTSA: https://freetsa.org/tsr refused the request: status 2" in str(
        err.value
    )


def test_request_token_skips_what_openssl_cannot_verify():
    """Without -partial_chain, DigiCert and Sectigo are not even asked."""
    answers = _all_answer(_response("freetsa-rejected"))
    with (
        patch.object(tsa, "_openssl_supports_partial_chain", return_value=False),
        _timestampers(answers) as timestamper,
        pytest.raises(RuntimeError) as err,
    ):
        tsa.request_token(_payload("freetsa-2026"))

    assert [c.args[0] for c in timestamper.call_args_list] == [tsa.FREETSA.url]
    message = str(err.value)
    for name in ("DigiCert", "Sectigo"):
        assert f"{name}: not asked, as " in message
        assert "cannot verify its timestamps (no -partial_chain)" in message


def test_request_token_says_when_a_token_does_not_verify():
    """A token the bundled certificates reject names both likely causes."""
    answers = {tsa.DIGICERT.url: _response("sectigo-2026")}
    with _timestampers(answers), pytest.raises(RuntimeError) as err:
        tsa.request_token(_payload("sectigo-2026"), authorities=[tsa.DIGICERT])

    assert "does not verify with the certificates tro-utils bundles for DigiCert" in (
        str(err.value)
    )
    assert "now signs from a CA that this tro-utils does not know" in str(err.value)


@pytest.mark.skipif(
    not os.environ.get("TRO_UTILS_LIVE_TSA"),
    reason="contacts the authorities; set TRO_UTILS_LIVE_TSA=1 to run",
)
@pytest.mark.parametrize("authority", tsa.AUTHORITIES, ids=lambda a: a.name)
def test_live(authority):
    """Each authority grants a timestamp that its bundled certificates verify.

    Fails once an authority signs from a CA tro-utils does not bundle, which
    nothing else notices while an earlier authority in the list is working.
    """
    tsa.request_token(b"tro-utils live check\n", authorities=[authority])


@pytest.mark.parametrize("authority", tsa.AUTHORITIES, ids=lambda a: a.name)
def test_certificates_are_installed(authority):
    for resource in (authority.anchor, authority.certificates):
        assert "-----BEGIN CERTIFICATE-----" in resource.read_text()


def test_names_from_0_5_4():
    """The constants tro-utils 0.5.4 exported still name FreeTSA's."""
    assert tsa.TSA_URL == "https://freetsa.org/tsr"
    assert tsa.ROOT_CERTIFICATE.read_text() == tsa.FREETSA.anchor.read_text()
    assert tsa.TSA_CERTIFICATES.read_text() == tsa.FREETSA.certificates.read_text()
