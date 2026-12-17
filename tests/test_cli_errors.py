"""A profile or declaration tro-utils cannot use is reported as an error
message, never a traceback, whichever command meets it."""

import json

import pytest
from click.testing import CliRunner

from tro_utils.cli import cli

#: A TROV 0.1 declaration, which this release refuses to read.
TROV_0_1_DECLARATION = {
    "@context": {"trov": "https://w3id.org/trace/trov/0.1#"},
    "@graph": [{"@id": "tro", "trov:vocabularyVersion": "0.1"}],
}

# Each command, with the arguments it takes after its name.
COMMANDS = [
    ["arrangement", "add", "{workspace}"],
    ["arrangement", "list"],
    ["composition", "info"],
    ["performance", "add", "-m", "Run"],
    ["performance", "list", "-v"],
    ["attribute", "add", "trov:CodeIncludedInTROPackage"],
    ["attribute", "list"],
    ["report", "-t", "default", "-o", "{tmp}/report.md"],
    ["sign"],
    ["verify-timestamp"],
    ["verify-package", "{workspace}"],
]


def _invoke(tmp_path, workspace, *args):
    args = [a.format(workspace=workspace, tmp=tmp_path) for a in args]
    return CliRunner().invoke(cli, args)


def _assert_error(result, message):
    assert result.exit_code == 1, result.output
    # click turns a ClickException into SystemExit(1); a traceback would
    # leave the original exception here.
    assert isinstance(result.exception, SystemExit), result.exception
    assert f"Error: {message}" in result.output


@pytest.fixture
def workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("a")
    return ws


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: " ".join(c[:2]))
def test_unreadable_declaration(tmp_path, workspace, command):
    declaration = tmp_path / "tro.jsonld"
    declaration.write_text(json.dumps(TROV_0_1_DECLARATION))

    result = _invoke(tmp_path, workspace, "--declaration", str(declaration), *command)

    _assert_error(result, "Your TRO was created with an older version")


@pytest.mark.parametrize(
    "profile, message",
    [
        ({"@id": "trs"}, "TRS profile @id must be an absolute IRI"),
        ({"trov:limitation": "No GPU"}, "TRS profile trov:limitation must be"),
        ({"trov:hasCapability": [{"@type": "trov:CanFly"}]}, "'trov:CanFly' is not"),
        (
            {"trov:hasOperatingProcedure": [{"@id": "run"}]},
            "operating procedure 'run': operating procedure @id must be",
        ),
        ([], "A TRS profile is a JSON object"),
        ({"trov:hasCapability": "x"}, "A TRS profile capability is a node"),
        ({"trov:hasCapability": ["x"]}, "A TRS profile capability is a node"),
    ],
)
@pytest.mark.parametrize(
    "command",
    [["arrangement", "add", "{workspace}"], ["performance", "add", "-m", "Run"]],
    ids=lambda c: " ".join(c[:2]),
)
def test_bad_profile(tmp_path, workspace, command, profile, message):
    path = tmp_path / "trs.jsonld"
    path.write_text(json.dumps(profile))
    declaration = tmp_path / "tro.jsonld"

    result = _invoke(
        tmp_path,
        workspace,
        "--declaration",
        str(declaration),
        "--profile",
        str(path),
        *command,
    )

    _assert_error(result, message)
    assert not declaration.exists()


def test_unparseable_profile(tmp_path, workspace):
    path = tmp_path / "trs.jsonld"
    path.write_text("{not json")

    result = _invoke(
        tmp_path,
        workspace,
        "--declaration",
        str(tmp_path / "tro.jsonld"),
        "--profile",
        str(path),
        "arrangement",
        "add",
        "{workspace}",
    )

    _assert_error(result, "Expecting property name")


def test_profile_that_is_a_directory(tmp_path, workspace):
    result = _invoke(
        tmp_path,
        workspace,
        "--declaration",
        str(tmp_path / "tro.jsonld"),
        "--profile",
        str(workspace),
        "arrangement",
        "add",
        "{workspace}",
    )

    _assert_error(result, "[Errno 21] Is a directory")


@pytest.mark.parametrize("data", [{}, [], {"@graph": []}, {"@graph": ["tro"]}])
@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: " ".join(c[:2]))
def test_declaration_without_a_tro(tmp_path, workspace, command, data):
    declaration = tmp_path / "tro.jsonld"
    declaration.write_text(json.dumps(data))

    result = _invoke(tmp_path, workspace, "--declaration", str(declaration), *command)

    _assert_error(result, "Your TRO is not a TRO declaration")


def test_verify_signature_unreadable_declaration(tmp_path):
    declaration = tmp_path / "tro.jsonld"
    declaration.write_text(json.dumps(TROV_0_1_DECLARATION))
    (tmp_path / "tro.sig").write_text("")

    result = CliRunner().invoke(cli, ["verify-signature", str(declaration)])

    _assert_error(result, "Your TRO was created with an older version")


@pytest.mark.parametrize(
    "command",
    [["arrangement", "add", "{workspace}"], ["performance", "add", "-m", "Run"]],
    ids=lambda c: " ".join(c[:2]),
)
def test_declaration_that_cannot_be_saved(tmp_path, workspace, command):
    declaration = tmp_path / "tro.jsonld"
    assert (
        _invoke(
            tmp_path, workspace, "--declaration", str(declaration), *COMMANDS[0]
        ).exit_code
        == 0
    )
    data = json.loads(declaration.read_text())
    data["@graph"][0]["trov:wasAssembledBy"]["trov:limitation"] = "No GPU"
    declaration.write_text(json.dumps(data))
    before = declaration.read_text()

    result = _invoke(tmp_path, workspace, "--declaration", str(declaration), *command)

    _assert_error(result, "TRS trov:limitation must be")
    assert declaration.read_text() == before
