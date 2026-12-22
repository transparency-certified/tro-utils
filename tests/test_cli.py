"""Tests for tro_utils CLI module.

Note: These tests focus on CLI command structure and basic functionality.
GPG-based signing/verification tests are excluded due to GPG key_map complexity.
"""

import json
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner
from click.exceptions import BadParameter

from tro_utils.cli import cli, StringOrPath
from tro_utils.models.trs import UNIDENTIFIED_TRS_ID


@pytest.fixture
def runner():
    """Create a CLI test runner."""
    return CliRunner()


@pytest.fixture
def temp_workspace(tmp_path):
    """Create a temporary workspace with sample files."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "data.csv").write_text("id,value\n1,100\n2,200\n")
    (workspace / "readme.txt").write_text("This is a readme file\n")
    (workspace / "config.json").write_text('{"key": "value"}')
    return workspace


@pytest.fixture(scope="session")
def trs_profile(tmp_path_factory):
    """Create a TRS profile file."""
    profile_dir = tmp_path_factory.mktemp("profiles")
    profile_file = profile_dir / "trs.jsonld"
    profile_data = {
        "rdfs:comment": "Test TRS for CLI testing",
        "trov:hasCapability": [
            {
                "@id": "https://trs.example.org/capability/internet-access-recording",
                "@type": "trov:CanRecordInternetAccess",
            },
            {
                "@id": "https://trs.example.org/capability/internet-isolation",
                "@type": "trov:CanProvideInternetIsolation",
            },
        ],
    }
    profile_file.write_text(json.dumps(profile_data, indent=2))
    return str(profile_file)


class TestStringOrPath:
    """Test the StringOrPath custom parameter type."""

    def test_valid_string(self):
        """Test that valid string options are accepted."""
        param_type = StringOrPath(templates={"default": {}, "custom": {}})
        result = param_type.convert("default", None, None)
        assert result == "default"

    def test_valid_file_path(self, tmp_path):
        """Test that valid file paths are accepted."""
        test_file = tmp_path / "test.txt"
        test_file.write_text("content")
        param_type = StringOrPath(templates={"default": {}})
        result = param_type.convert(str(test_file), None, None)
        assert result == str(test_file)

    def test_invalid_option(self):
        """Test that invalid options raise an error."""
        param_type = StringOrPath(templates={"default": {}})
        with pytest.raises(BadParameter):
            param_type.convert("invalid", None, MagicMock())


class TestCLIGroup:
    """Test main CLI group and global options."""

    def test_cli_help(self, runner):
        """Test that CLI help displays correctly."""
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "declaration" in result.output.lower()

    def test_cli_with_no_args(self, runner):
        """Test CLI with no arguments shows help."""
        result = runner.invoke(cli)
        assert "Usage:" in result.output or result.exit_code == 0


class TestArrangementCommands:
    """Test arrangement-related CLI commands."""

    def test_arrangement_add(self, runner, tmp_path, temp_workspace, trs_profile):
        """Test adding an arrangement via CLI."""
        tro_file = tmp_path / "test_tro.jsonld"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "--comment",
                "Initial",
                str(temp_workspace),
            ],
        )
        assert result.exit_code == 0
        assert tro_file.exists()
        with open(tro_file) as f:
            data = json.load(f)
            assert len(data["@graph"][0]["trov:hasArrangement"]) == 1

    def test_arrangement_add_with_ignore_dirs(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test adding an arrangement with ignored directories."""
        (temp_workspace / ".git").mkdir()
        (temp_workspace / ".git" / "config").write_text("git config")
        tro_file = tmp_path / "test_tro.jsonld"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "--ignore_dir",
                ".git",
                str(temp_workspace),
            ],
        )
        assert result.exit_code == 0
        with open(tro_file) as f:
            data = json.load(f)
            locations = [
                loc["trov:path"]
                for loc in data["@graph"][0]["trov:hasArrangement"][0][
                    "trov:hasArtifactLocation"
                ]
            ]
            assert not any(".git" in loc for loc in locations)

    @pytest.mark.parametrize(
        "ignore_args,expect_git",
        [([], False), (["-i", "other"], True)],
        ids=["default", "replaced"],
    )
    def test_arrangement_add_matches_snapshot_ignore_default(
        self, runner, tmp_path, temp_workspace, trs_profile, ignore_args, expect_git
    ):
        """add and snapshot exclude .git by default; any -i replaces it."""
        (temp_workspace / ".git").mkdir()
        (temp_workspace / ".git" / "HEAD").write_text("ref")
        tro_file = tmp_path / "test_tro.jsonld"
        snap_file = tmp_path / "snap.jsonld"
        result = runner.invoke(
            cli,
            ["--declaration", str(tro_file), "--profile", trs_profile]
            + ["arrangement", "add", *ignore_args, str(temp_workspace)],
        )
        assert result.exit_code == 0, result.output
        result = runner.invoke(
            cli,
            ["arrangement", "snapshot", *ignore_args]
            + ["-o", str(snap_file), str(temp_workspace)],
        )
        assert result.exit_code == 0, result.output

        with open(tro_file) as f:
            arrangement = json.load(f)["@graph"][0]["trov:hasArrangement"][0]
        added = {loc["trov:path"] for loc in arrangement["trov:hasArtifactLocation"]}
        with open(snap_file) as f:
            snapped = {
                loc["trov:path"] for loc in json.load(f)["trov:hasArtifactLocation"]
            }
        assert added == snapped
        assert (".git/HEAD" in added) is expect_git

    def test_arrangement_list(self, runner, tmp_path, temp_workspace, trs_profile):
        """Test listing arrangements via CLI."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "--comment",
                "Test",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "arrangement", "list"]
        )
        assert result.exit_code == 0
        assert "arrangement/0" in result.output

    def test_arrangement_list_verbose(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test listing arrangements with verbose flag."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "arrangement", "list", "-v"]
        )
        assert result.exit_code == 0
        assert "Composition:" in result.output


class TestCompositionCommands:
    """Test composition-related CLI commands."""

    def test_composition_info(self, runner, tmp_path, temp_workspace, trs_profile):
        """Test getting composition info via CLI."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "composition", "info"]
        )
        assert result.exit_code == 0
        assert "composition/1/artifact/" in result.output

    def test_composition_info_verbose(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test composition info with verbose flag."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "composition", "info", "-v"]
        )
        assert result.exit_code == 0
        assert "Arrangements:" in result.output


class TestVerifyCommands:
    """Test verification-related CLI commands."""

    def test_verify_package_success(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test successful package verification."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli, ["verify-package", str(tro_file), str(temp_workspace)]
        )
        assert result.exit_code == 0
        assert "✓" in result.output

    def test_verify_package_with_arrangement_id(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test package verification with specific arrangement ID."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli,
            [
                "verify-package",
                str(tro_file),
                str(temp_workspace),
                "--arrangement-id",
                "arrangement/0",
            ],
        )
        assert result.exit_code == 0
        assert "arrangement/0" in result.output

    def test_verify_package_failure(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test package verification failure."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        (temp_workspace / "data.csv").write_text("modified")
        result = runner.invoke(
            cli, ["verify-package", str(tro_file), str(temp_workspace)]
        )
        assert result.exit_code == 1
        assert "✗" in result.output

    def test_verify_package_exit_code_follows_arrangement(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Without -a one matching arrangement suffices; with -a it must match."""
        tro_file = tmp_path / "test_tro.jsonld"
        add = ["--declaration", str(tro_file), "--profile", trs_profile]
        add += ["arrangement", "add", str(temp_workspace)]
        runner.invoke(cli, add)
        (temp_workspace / "data.csv").write_text("modified")
        runner.invoke(cli, add)
        verify = ["verify-package", str(tro_file), str(temp_workspace)]
        assert runner.invoke(cli, verify).exit_code == 0
        assert runner.invoke(cli, verify + ["-a", "arrangement/1"]).exit_code == 0
        assert runner.invoke(cli, verify + ["-a", "arrangement/0"]).exit_code == 1

    def test_verify_package_zip_with_directory_entries(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """A ``zip -r`` archive of a matching directory passes (#56)."""
        import zipfile

        (temp_workspace / "sub").mkdir()
        (temp_workspace / "sub" / "input.csv").write_text("x,y\n")
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            ["--declaration", str(tro_file), "--profile", trs_profile]
            + ["arrangement", "add", str(temp_workspace)],
        )
        zip_path = tmp_path / "package.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for path in sorted(temp_workspace.rglob("*")):
                arcname = path.relative_to(temp_workspace).as_posix()
                zf.write(path, arcname + "/" if path.is_dir() else arcname)
        assert "sub/" in zipfile.ZipFile(zip_path).namelist()

        result = runner.invoke(
            cli,
            ["verify-package", str(tro_file), str(zip_path)]
            + ["-a", "arrangement/0", "--verbose"],
        )
        assert result.exit_code == 0, result.output
        assert "✓" in result.output
        assert "sub/" not in result.output

    def test_verify_package_verbose(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test package verification with verbose output showing details."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        # Modify a file and add a new one to trigger verbose output
        (temp_workspace / "data.csv").write_text("modified content")
        (temp_workspace / "extra.txt").write_text("extra file")
        result = runner.invoke(
            cli,
            [
                "verify-package",
                str(tro_file),
                str(temp_workspace),
                "--verbose",
            ],
        )
        assert result.exit_code == 1
        # Verify verbose output includes file details
        # The Rich library output includes file names when there are mismatches
        assert "data.csv" in result.output or "extra.txt" in result.output

    def test_verify_package_verbose_tables(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Each file is listed under the table that describes it."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            ["--declaration", str(tro_file), "--profile", trs_profile]
            + ["arrangement", "add", str(temp_workspace)],
        )
        (temp_workspace / "readme.txt").unlink()
        (temp_workspace / "extra.txt").write_text("extra file")
        (temp_workspace / "data.csv").write_text("tampered")
        result = runner.invoke(
            cli, ["verify-package", str(tro_file), str(temp_workspace), "--verbose"]
        )
        output = result.output
        extra_at = output.index("Extra Files")
        mismatched_at = output.index("Mismatched Files")
        missing_at = output.index("Missing Files")
        assert extra_at < output.index("extra.txt") < mismatched_at
        # An extra file has no expected hash, so it is not also a mismatch (#56)
        assert "extra.txt" not in output[mismatched_at:]
        assert mismatched_at < output.index("data.csv") < missing_at
        assert missing_at < output.index("readme.txt")
        assert "readme.txt" not in output[:missing_at]


class TestVerifyDeclarationForms:
    """verify-* take the declaration as an argument or as --declaration (#15)."""

    @pytest.fixture
    def tro_file(self, runner, tmp_path, temp_workspace, trs_profile):
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        return tro_file

    def test_verify_package_global_declaration(self, runner, tro_file, temp_workspace):
        result = runner.invoke(
            cli,
            ["--declaration", str(tro_file), "verify-package", str(temp_workspace)],
        )
        assert result.exit_code == 0, result.output
        assert "✓" in result.output

    def test_verify_package_same_declaration_twice(
        self, runner, tro_file, temp_workspace, monkeypatch
    ):
        """The same file given both ways is fine, however it is spelled."""
        monkeypatch.chdir(tro_file.parent)
        result = runner.invoke(
            cli,
            [
                "--declaration",
                tro_file.name,
                "verify-package",
                str(tro_file),
                str(temp_workspace),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "✓" in result.output

    @pytest.mark.parametrize(
        "command", ["verify-timestamp", "verify-signature", "verify-package"]
    )
    def test_conflicting_declarations(self, runner, tro_file, temp_workspace, command):
        other = tro_file.with_name("other.jsonld")
        other.write_text(tro_file.read_text())
        args = ["--declaration", str(other), command, str(tro_file)]
        if command == "verify-package":
            args.append(str(temp_workspace))
        result = runner.invoke(cli, args)
        assert result.exit_code != 0
        assert "two different declarations" in result.output

    @pytest.mark.parametrize(
        "command", ["verify-timestamp", "verify-signature", "verify-package"]
    )
    def test_missing_declaration(self, runner, temp_workspace, command):
        args = [command]
        if command == "verify-package":
            args.append(str(temp_workspace))
        result = runner.invoke(cli, args)
        assert result.exit_code != 0
        assert "Missing the declaration" in result.output
        assert f"tro-utils --declaration FILE {command}" in result.output

    @pytest.mark.parametrize(
        "command", ["verify-timestamp", "verify-signature", "verify-package"]
    )
    def test_global_declaration_must_exist(
        self, runner, tmp_path, temp_workspace, command
    ):
        args = ["--declaration", str(tmp_path / "nope.jsonld"), command]
        if command == "verify-package":
            args.append(str(temp_workspace))
        result = runner.invoke(cli, args)
        assert result.exit_code != 0
        assert "does not exist" in result.output

    def test_verify_package_requires_package(self, runner, tro_file):
        result = runner.invoke(cli, ["--declaration", str(tro_file), "verify-package"])
        assert result.exit_code != 0
        assert "Missing argument 'PACKAGE'" in result.output

    def test_verify_timestamp_global_declaration(self, runner, tro_file):
        """--declaration reaches verify-timestamp (the TRO here is unsigned)."""
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "verify-timestamp"]
        )
        assert "Missing the declaration" not in result.output
        assert "Signature file does not exist" in result.output


class TestReportCommand:
    """Test report generation CLI command."""

    def test_generate_report_with_template(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test generating a report with a custom template."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        template_file = tmp_path / "template.jinja2"
        template_file.write_text("TRO: {{ tro['schema:name'] }}")
        report_file = tmp_path / "report.html"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "report",
                "--template",
                str(template_file),
                "--output",
                str(report_file),
            ],
        )
        assert result.exit_code == 0
        assert report_file.exists()

    def test_generate_report_with_default_template(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Test generating a report with the default template."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        report_file = tmp_path / "report.html"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "report",
                "--template",
                "default",
                "--output",
                str(report_file),
            ],
        )
        assert result.exit_code == 0
        assert report_file.exists()


class TestErrorHandling:
    """Test error handling in CLI commands."""

    def test_missing_declaration_file(self, runner):
        """Test error when declaration file doesn't exist."""
        result = runner.invoke(cli, ["verify-timestamp", "/nonexistent/file.jsonld"])
        assert result.exit_code == 2

    def test_missing_directory_for_arrangement(self, runner, tmp_path, trs_profile):
        """Test error when directory doesn't exist."""
        tro_file = tmp_path / "test_tro.jsonld"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "/nonexistent/directory",
            ],
        )
        assert result.exit_code != 0

    def test_invalid_template(self, runner, tmp_path, temp_workspace, trs_profile):
        """Test error with invalid template option."""
        tro_file = tmp_path / "test_tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        report_file = tmp_path / "report.html"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "report",
                "--template",
                "nonexistent",
                "--output",
                str(report_file),
            ],
        )
        assert result.exit_code != 0


class TestCLIPerformance:
    """Test performance-related CLI commands including ID:PATH syntax."""

    def _setup_tro_with_arrangements(
        self, runner, tro_file, trs_profile, temp_workspace, extra_files=None
    ):
        """Helper: build a TRO file with two arrangements via CLI."""
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "--comment",
                "A",
                str(temp_workspace),
            ],
        )
        if extra_files:
            for name, content in extra_files.items():
                (temp_workspace / name).write_text(content)
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "--comment",
                "B",
                str(temp_workspace),
            ],
        )

    def test_performance_add_plain_ids(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Plain arrangement IDs are accepted by the performance add command."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(
            runner,
            tro_file,
            trs_profile,
            temp_workspace,
            extra_files={"out.txt": "x"},
        )
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "performance",
                "add",
                "--comment",
                "plain",
                "--start",
                "2024-01-01T10:00:00",
                "--end",
                "2024-01-01T11:00:00",
                "-A",
                "arrangement/0",
                "-M",
                "arrangement/1",
            ],
        )
        assert result.exit_code == 0, result.output
        with open(tro_file) as f:
            data = json.load(f)
        perf = data["@graph"][0]["trov:hasPerformance"][0]
        assert (
            perf["trov:accessedArrangement"]["trov:arrangement"]["@id"]
            == "arrangement/0"
        )
        assert (
            perf["trov:contributedToArrangement"]["trov:arrangement"]["@id"]
            == "arrangement/1"
        )

    def test_performance_add_id_with_path(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """ARRANGEMENT_ID:PATH syntax is parsed and serialised as trov:boundTo."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(
            runner,
            tro_file,
            trs_profile,
            temp_workspace,
            extra_files={"out.txt": "x"},
        )
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "performance",
                "add",
                "--start",
                "2024-01-01T10:00:00",
                "--end",
                "2024-01-01T11:00:00",
                "-A",
                "arrangement/0:/mnt/input",
                "-M",
                "arrangement/1:/mnt/output",
            ],
        )
        assert result.exit_code == 0, result.output
        with open(tro_file) as f:
            data = json.load(f)
        perf = data["@graph"][0]["trov:hasPerformance"][0]
        accessed = perf["trov:accessedArrangement"]
        assert accessed["trov:arrangement"]["@id"] == "arrangement/0"
        assert accessed["trov:boundTo"] == "/mnt/input"
        contributed = perf["trov:contributedToArrangement"]
        assert contributed["trov:arrangement"]["@id"] == "arrangement/1"
        assert contributed["trov:boundTo"] == "/mnt/output"

    def test_performance_add_multiple_accessed_with_paths(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Multiple -A flags mixing plain IDs and ID:PATH both persist correctly."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(
            runner,
            tro_file,
            trs_profile,
            temp_workspace,
            extra_files={"out.txt": "x"},
        )
        (temp_workspace / "out2.txt").write_text("y")
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "arrangement",
                "add",
                "--comment",
                "C",
                str(temp_workspace),
            ],
        )
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "performance",
                "add",
                "--start",
                "2024-01-01T10:00:00",
                "--end",
                "2024-01-01T11:00:00",
                "-A",
                "arrangement/0:/mnt/a",
                "-A",
                "arrangement/1",
                "-M",
                "arrangement/2",
            ],
        )
        assert result.exit_code == 0, result.output
        with open(tro_file) as f:
            data = json.load(f)
        perf = data["@graph"][0]["trov:hasPerformance"][0]
        accessed = perf["trov:accessedArrangement"]
        assert isinstance(accessed, list)
        assert len(accessed) == 2
        by_id = {r["trov:arrangement"]["@id"]: r for r in accessed}
        assert by_id["arrangement/0"]["trov:boundTo"] == "/mnt/a"
        assert "trov:boundTo" not in by_id["arrangement/1"]

    def _add_performance(self, runner, tro_file, comment, *extra):
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "performance",
                "add",
                "--comment",
                comment,
                "--start",
                "2024-01-01T10:00:00+00:00",
                "--end",
                "2024-01-01T11:00:00+00:00",
                *extra,
            ],
        )
        assert result.exit_code == 0, result.output

    def test_performance_list(self, runner, tmp_path, temp_workspace, trs_profile):
        """performance list prints one line per performance, in order."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(runner, tro_file, trs_profile, temp_workspace)
        self._add_performance(
            runner, tro_file, "First run", "-A", "arrangement/0", "-M", "arrangement/1"
        )
        self._add_performance(runner, tro_file, "Second run", "-A", "arrangement/1")
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "performance", "list"]
        )
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert lines == [
            "Performance(id=trp/0): First run",
            "Performance(id=trp/1): Second run",
        ]

    def test_performance_list_verbose(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """performance list -v shows times, bound arrangements and attributes."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(runner, tro_file, trs_profile, temp_workspace)
        self._add_performance(
            runner,
            tro_file,
            "Run",
            "-a",
            "trov:InternetIsolation",
            "-A",
            "arrangement/0:/mnt/input",
            "-M",
            "arrangement/1",
        )
        # A second run that only reads: no contributed or attribute sections.
        self._add_performance(runner, tro_file, "Read-only", "-A", "arrangement/1")
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "performance", "list", "-v"]
        )
        assert result.exit_code == 0, result.output
        out, read_only = result.output.split("Performance(id=trp/1): Read-only\n")
        assert "Contributed to:" not in read_only
        assert "Attributes:" not in read_only
        assert "    - arrangement/1\n" in read_only
        assert "Performance(id=trp/0): Run" in out
        assert "Started: 2024-01-01T10:00:00+00:00" in out
        assert "Ended: 2024-01-01T11:00:00+00:00" in out
        assert "Accessed:" in out
        assert "    - arrangement/0 (bound to /mnt/input)" in out
        assert "Contributed to:" in out
        assert "    - arrangement/1\n" in out
        assert "Attributes:" in out
        assert "    - trov:InternetIsolation" in out

    def test_performance_list_empty(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """performance list on a TRO without performances prints nothing."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(runner, tro_file, trs_profile, temp_workspace)
        result = runner.invoke(
            cli, ["--declaration", str(tro_file), "performance", "list"]
        )
        assert result.exit_code == 0, result.output
        assert result.output == ""

    def test_performance_list_declaration_without_extension(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """--declaration resolves to <stem>.jsonld, as for every other command."""
        tro_file = tmp_path / "test_tro.jsonld"
        self._setup_tro_with_arrangements(runner, tro_file, trs_profile, temp_workspace)
        self._add_performance(runner, tro_file, "Run")
        result = runner.invoke(
            cli, ["--declaration", str(tmp_path / "test_tro"), "performance", "list"]
        )
        assert result.exit_code == 0, result.output
        assert result.output == "Performance(id=trp/0): Run\n"


#: Commands that only make sense on an existing declaration.
_NEEDS_DECLARATION = [
    ["performance", "list"],
    ["arrangement", "list"],
    ["composition", "info"],
    ["report", "-t", "default", "-o", "report.md"],
    ["sign"],
]


@pytest.mark.parametrize("command", _NEEDS_DECLARATION, ids=" ".join)
def test_missing_declaration(runner, tmp_path, monkeypatch, command):
    """Fail instead of acting on an empty, freshly created TRO (#30)."""
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "typo.jsonl"
    result = runner.invoke(cli, ["--declaration", str(missing), *command])
    assert result.exit_code != 0
    assert "does not exist" in result.output
    assert not missing.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("command", _NEEDS_DECLARATION, ids=" ".join)
def test_without_declaration(runner, tmp_path, monkeypatch, command):
    """--declaration is required, and the error says where it goes (#30)."""
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli, command)
    assert result.exit_code != 0
    assert "--declaration is required" in result.output
    assert "tro-utils --declaration FILE COMMAND" in result.output
    assert list(tmp_path.iterdir()) == []


class TestExtraContextCLI:
    """Tests for --extra-context CLI option."""

    def test_extra_context_prefix_mapping(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """--extra-context PREFIX=URI adds a prefix mapping dict to @context."""
        tro_file = tmp_path / "tro.jsonld"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "--extra-context",
                "ex=http://example.org/",
                "arrangement",
                "add",
                "--comment",
                "test",
                str(temp_workspace),
            ],
        )
        assert result.exit_code == 0, result.output
        with open(tro_file) as f:
            data = json.load(f)
        assert data["@context"]["ex"] == "http://example.org/"

    def test_extra_context_multiple(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """Multiple --extra-context PREFIX=URI flags all appear in @context."""
        tro_file = tmp_path / "tro.jsonld"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "--extra-context",
                "ex=http://example.org/",
                "--extra-context",
                "foaf=http://xmlns.com/foaf/0.1/",
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        assert result.exit_code == 0, result.output
        with open(tro_file) as f:
            data = json.load(f)
        assert data["@context"]["ex"] == "http://example.org/"
        assert data["@context"]["foaf"] == "http://xmlns.com/foaf/0.1/"

    def test_extra_context_invalid_format(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """--extra-context value that is not PREFIX=URI produces an error."""
        tro_file = tmp_path / "tro.jsonld"
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "--extra-context",
                "https://example.org/vocab.jsonld",
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        assert result.exit_code != 0

    def test_extra_context_base_context_preserved(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        """The standard base @context entry is always present even with extra context."""
        tro_file = tmp_path / "tro.jsonld"
        runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                "--extra-context",
                "ex=http://example.org/",
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        with open(tro_file) as f:
            data = json.load(f)
        base = data["@context"]
        assert "trov" in base

    def test_cli_help_shows_extra_context(self, runner):
        """--extra-context option is visible in CLI help output."""
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "extra-context" in result.output


class TestCreatorType:
    """--tro-creator / --tro-creator-type produce a typed agent node."""

    def _add_arrangement(self, runner, tro_file, temp_workspace, trs_profile, *extra):
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--profile",
                trs_profile,
                *extra,
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        assert result.exit_code == 0, result.output
        with open(tro_file) as f:
            return json.load(f)["@graph"][0]["schema:creator"]

    def test_creator_defaults_to_organization(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        creator = self._add_arrangement(
            runner,
            tmp_path / "t.jsonld",
            temp_workspace,
            trs_profile,
            "--tro-creator",
            "Alice",
        )
        assert creator == {"@type": "schema:Organization", "schema:name": "Alice"}

    def test_creator_type_person(self, runner, tmp_path, temp_workspace, trs_profile):
        creator = self._add_arrangement(
            runner,
            tmp_path / "t.jsonld",
            temp_workspace,
            trs_profile,
            "--tro-creator",
            "Alice",
            "--tro-creator-type",
            "person",
        )
        assert creator == {"@type": "schema:Person", "schema:name": "Alice"}

    def test_creator_omitted_mirrors_trs(
        self, runner, tmp_path, temp_workspace, trs_profile
    ):
        creator = self._add_arrangement(
            runner, tmp_path / "t.jsonld", temp_workspace, trs_profile
        )
        # trov:wasAssembledBy already defines the TRS, so the creator only
        # references it.  This fixture profile states neither @id nor a URL.
        assert creator == {"@id": UNIDENTIFIED_TRS_ID}

    def test_trs_id_from_profile_url(self, runner, tmp_path, temp_workspace):
        """A profile's schema:url identifies the TRS when it states no @id."""
        profile = tmp_path / "trs.jsonld"
        profile.write_text(
            json.dumps(
                {"schema:url": "https://wholetale.org/", "trov:hasCapability": []}
            )
        )
        tro_file = tmp_path / "t.jsonld"
        self._add_arrangement(runner, tro_file, temp_workspace, str(profile))
        with open(tro_file) as f:
            graph = json.load(f)["@graph"][0]
        assert graph["trov:wasAssembledBy"]["@id"] == "https://wholetale.org/"

    def test_trs_id_from_profile_id(self, runner, tmp_path, temp_workspace):
        """An explicit profile @id wins over schema:url."""
        profile = tmp_path / "trs.jsonld"
        profile.write_text(
            json.dumps(
                {
                    "@id": "ex:trs",
                    "schema:url": "https://wholetale.org/",
                    "trov:hasCapability": [],
                }
            )
        )
        tro_file = tmp_path / "t.jsonld"
        self._add_arrangement(runner, tro_file, temp_workspace, str(profile))
        with open(tro_file) as f:
            graph = json.load(f)["@graph"][0]
        assert graph["trov:wasAssembledBy"]["@id"] == "ex:trs"

    def test_nonconforming_profile_id_rejected(self, runner, tmp_path, temp_workspace):
        """A bare profile @id is reported rather than silently replaced."""
        profile = tmp_path / "trs.jsonld"
        profile.write_text(json.dumps({"@id": "trs", "trov:hasCapability": []}))
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tmp_path / "t.jsonld"),
                "--profile",
                str(profile),
                "arrangement",
                "add",
                str(temp_workspace),
            ],
        )
        # An error message, not a traceback.
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "Error: TRS profile @id must be an absolute IRI" in result.output

    def test_invalid_creator_type_rejected(self, runner, tmp_path, trs_profile):
        result = runner.invoke(
            cli,
            [
                "--declaration",
                str(tmp_path / "t.jsonld"),
                "--tro-creator-type",
                "robot",
                "arrangement",
                "list",
            ],
        )
        assert result.exit_code != 0

    def test_cli_help_shows_creator_type(self, runner):
        result = runner.invoke(cli, ["--help"])
        assert "--tro-creator-type" in result.output


def test_report_help_mentions_markdown(runner):
    """The report output format should be stated in --help (#40)."""
    result = runner.invoke(cli, ["report", "--help"])
    assert result.exit_code == 0
    assert "Output file in Markdown" in result.output


@pytest.mark.parametrize("flag", ["--version", "-v"])
def test_cli_version(runner, flag):
    """``--version`` / ``-v`` should print the package version and exit."""
    from tro_utils import __version__

    result = runner.invoke(cli, [flag])
    assert result.exit_code == 0
    assert result.output.strip() == f"tro-utils, version {__version__}"


@pytest.mark.parametrize(
    "args, option, command",
    [
        (
            ["verify-package", "--hmac-key-file", "k", "t", "p"],
            "--hmac-key-file",
            "verify-package",
        ),
        (
            ["arrangement", "add", "--hmac-key-id=k1", "d"],
            "--hmac-key-id",
            "arrangement add",
        ),
        (["sign", "--declaration", "t"], "--declaration", "sign"),
    ],
)
def test_global_option_after_command(runner, args, option, command):
    """A global option given after the command says where it belongs."""
    result = runner.invoke(cli, args, prog_name="tro-utils")
    assert result.exit_code == 2
    assert f"{option} is a global option and goes before the command" in result.output
    assert f"tro-utils {option} ... {command} ..." in result.output


@pytest.mark.parametrize("args", [["sign", "-v"], ["verify-package", "--bogus"]])
def test_unknown_option_after_command(runner, args):
    """Options that are not global (or are eager, like -v) get Click's usual error."""
    result = runner.invoke(cli, args, prog_name="tro-utils")
    assert result.exit_code == 2
    # Click's wording differs between versions ("No such option: -v" vs
    # "No such option '-v'."), so check only that it is Click's error.
    assert "No such option" in result.output
    assert args[1] in result.output
    assert "global option" not in result.output


@pytest.mark.parametrize(
    "args, usage",
    [
        (
            ["verify-package"],
            "Usage: tro-utils [GLOBAL OPTIONS] verify-package [OPTIONS]",
        ),
        (
            ["arrangement", "add"],
            "Usage: tro-utils [GLOBAL OPTIONS] arrangement add [OPTIONS]",
        ),
        ([], "Usage: tro-utils [OPTIONS] COMMAND"),
    ],
)
def test_usage_shows_global_options(runner, args, usage):
    """Subcommand usage lines show where the global options go."""
    result = runner.invoke(cli, args + ["--help"], prog_name="tro-utils")
    assert result.exit_code == 0
    assert usage in result.output
