"""Tests for the ReplicationPackage class using the model API."""

import zipfile

import pytest

from tro_utils.models import ArtifactArrangement, ArtifactComposition
from tro_utils.replication_package import ReplicationPackage, VerificationResult


class TestReplicationPackageModel:
    """Tests for the ReplicationPackage class using the model API."""

    def test_verify_directory_matches(self, tmp_path):
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "file.txt").write_text("hello")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        result = ReplicationPackage.verify(arr, comp, workdir)
        assert result.is_valid
        assert not result.files_missing_in_arrangement
        assert not result.mismatched_hashes
        assert not result.files_missing_in_package

    def test_verify_missing_file_in_package(self, tmp_path):
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "file.txt").write_text("hello")
        (workdir / "extra.txt").write_text("world")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        # Remove one file from package before verifying
        (workdir / "extra.txt").unlink()

        result = ReplicationPackage.verify(arr, comp, workdir)
        assert not result.is_valid
        assert "extra.txt" in result.files_missing_in_package

    def test_verify_extra_file_in_package(self, tmp_path):
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "file.txt").write_text("hello")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        # Add a new file not in the arrangement
        (workdir / "unexpected.txt").write_text("surprise")

        result = ReplicationPackage.verify(arr, comp, workdir)
        assert not result.is_valid
        assert "unexpected.txt" in result.files_missing_in_arrangement

    def test_verify_zip_matches(self, tmp_path):
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "data.csv").write_text("a,b\n1,2\n")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        # Package into a zip
        zip_path = tmp_path / "package.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.write(workdir / "data.csv", "data.csv")

        result = ReplicationPackage.verify(arr, comp, zip_path)
        assert result.is_valid

    def test_verify_zip_with_subpath(self, tmp_path):
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "data.csv").write_text("a,b\n1,2\n")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        # Package into zip with a prefix subpath
        zip_path = tmp_path / "package.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.write(workdir / "data.csv", "subdir/data.csv")

        result = ReplicationPackage.verify(arr, comp, zip_path, subpath="subdir")
        assert result.is_valid

    def test_verify_zip_with_directory_entries(self, tmp_path):
        """``zip -r`` stores an entry per directory; those are not files (#56)."""
        workdir = tmp_path / "workdir"
        (workdir / "data").mkdir(parents=True)
        (workdir / "data" / "input.csv").write_text("x,y\n")
        (workdir / "run.py").write_text("print(1)\n")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        zip_path = tmp_path / "package.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.write(workdir / "data", "data/")
            zf.write(workdir / "data" / "input.csv", "data/input.csv")
            zf.write(workdir / "run.py", "run.py")
        assert zipfile.ZipFile(zip_path).namelist()[0] == "data/"

        result = ReplicationPackage.verify(arr, comp, zip_path)
        assert result.is_valid
        assert not result.files_missing_in_arrangement
        assert not result.mismatched_hashes

    def test_verify_zip_with_directory_entries_and_subpath(self, tmp_path):
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "data.csv").write_text("a,b\n1,2\n")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        # "subdir/" itself would otherwise be checked as "."
        zip_path = tmp_path / "package.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.write(workdir, "subdir/")
            zf.write(workdir / "data.csv", "subdir/data.csv")

        result = ReplicationPackage.verify(arr, comp, zip_path, subpath="subdir")
        assert result.is_valid

    def test_verify_extra_file_is_not_a_mismatch(self, tmp_path):
        """A file outside the arrangement is extra, not mismatched (#56)."""
        workdir = tmp_path / "workdir"
        workdir.mkdir()
        (workdir / "file.txt").write_text("hello")
        (workdir / "gone.txt").write_text("bye")

        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(workdir, comp, "arrangement/0")

        (workdir / "gone.txt").unlink()
        (workdir / "file.txt").write_text("tampered")
        (workdir / "extra.txt").write_text("extra")

        result = ReplicationPackage.verify(arr, comp, workdir)
        assert result.files_missing_in_arrangement == ["extra.txt"]
        assert [m[0] for m in result.mismatched_hashes] == ["file.txt"]
        assert result.files_missing_in_package == ["gone.txt"]

    def test_verification_result_is_valid_property(self):
        ok = VerificationResult()
        assert ok.is_valid

        bad = VerificationResult(files_missing_in_arrangement=["x"])
        assert not bad.is_valid
