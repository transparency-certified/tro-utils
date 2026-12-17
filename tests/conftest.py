"""Shared fixtures for tro_utils tests."""

import json

import gnupg
import pytest

from tro_utils.tro_utils import _kill_gpg_agent

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def temp_workspace(tmp_path):
    """Create a temporary workspace with sample files."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    # Create sample CSV file with mock data
    csv_file = workspace / "input_data.csv"
    csv_file.write_text("name,value,category\nitem1,100,A\nitem2,200,B\nitem3,150,A\n")

    # Create a text file with some initial content
    txt_file = workspace / "notes.txt"
    txt_file.write_text("Initial notes\n")

    # Create a config file
    config_file = workspace / "config.json"
    config_file.write_text('{"threshold": 150, "mode": "filter"}')

    return workspace


@pytest.fixture(scope="session")
def gpg_setup(tmp_path_factory):
    """Set up a temporary GPG environment for testing (once per session)."""
    gpg_home = tmp_path_factory.mktemp("gnupg")
    gpg_home.chmod(0o700)

    # Create GPG instance
    gpg = gnupg.GPG(gnupghome=str(gpg_home))

    # Generate a test key (this is slow, so we only do it once)
    input_data = gpg.gen_key_input(
        key_type="RSA",
        key_length=2048,
        name_real="Test User",
        name_email="test@example.com",
        passphrase="test_passphrase",
    )
    key = gpg.gen_key(input_data)

    # Get the key fingerprint and keyid
    # Note: gnupg library doesn't populate key_map on initial generation
    # We need to use the key result directly
    keys = gpg.list_keys()
    fingerprint = str(key)  # The gen_key returns the fingerprint

    # Find the keyid from the keys list
    keyid = None
    for k in keys:
        if k["fingerprint"] == fingerprint:
            keyid = k["keyid"]
            break

    yield {
        "gpg_home": str(gpg_home),
        "gpg": gpg,
        "fingerprint": fingerprint,
        "keyid": keyid,
        "passphrase": "test_passphrase",
    }
    _kill_gpg_agent(str(gpg_home))


@pytest.fixture(scope="session")
def trs_profile(tmp_path_factory):
    """Create a TRS profile file (once per session)."""
    profile_dir = tmp_path_factory.mktemp("profiles")
    profile_file = profile_dir / "trs.jsonld"
    profile_data = {
        "rdfs:comment": "Test TRS for testing purposes",
        "trov:hasCapability": [
            {
                "@id": "http://localhost/capability/internet-access-recording",
                "@type": "trov:CanRecordInternetAccess",
            },
            {
                "@id": "http://localhost/capability/internet-isolation",
                "@type": "trov:CanProvideInternetIsolation",
            },
        ],
        # The TRS is a schema:Organization, so schema.org properties describe
        # it; trov:owner/contact/url/name were never TROV terms.
        "schema:owner": {
            "@id": "https://orcid.org/0000-0002-1825-0097",
            "@type": "schema:Person",
            "schema:name": "Test User",
        },
        "schema:description": "Test TRS",
        "schema:email": "test@example.com",
        "schema:url": "http://localhost/",
        "schema:name": "test-trs",
    }
    profile_file.write_text(json.dumps(profile_data, indent=2))
    return str(profile_file)


@pytest.fixture
def tro_declaration(tmp_path):
    """Return path for TRO declaration file."""
    return str(tmp_path / "test_tro.jsonld")
