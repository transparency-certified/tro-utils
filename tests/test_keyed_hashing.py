"""Tests for hashing arrangements with several algorithms, hmac-sha256 among them.

The intended use: every arrangement is hashed with hmac-sha256 so files can be
compared across arrangements without revealing restricted content, and the
final, publishable arrangement is additionally hashed with sha256 so anyone can
verify it.
"""

import hashlib
import hmac
import json
import zipfile

import pytest
from click.testing import CliRunner

from tro_utils.cli import cli
from tro_utils.models import (
    ArtifactArrangement,
    ArtifactComposition,
    ArtifactLocation,
    CompositionFingerprint,
    HashValue,
    ResearchArtifact,
    TransparentResearchObject,
)
from tro_utils.models.artifact import HashConflictError
from tro_utils.models.hashing import Hasher
from tro_utils.replication_package import ReplicationPackage

KEY = b"organization secret"
KEY_ID = "org-key-1"


def _hmac(data: bytes, key: bytes = KEY) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def hmac_only():
    return Hasher(algorithms=("hmac-sha256",), hmac_key=KEY, key_id=KEY_ID)


@pytest.fixture
def hmac_and_sha256():
    return Hasher(algorithms=("hmac-sha256", "sha256"), hmac_key=KEY, key_id=KEY_ID)


@pytest.fixture
def workflow(tmp_path, hmac_only, hmac_and_sha256):
    """A TRO whose first arrangement holds restricted data, removed before the last."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "code.py").write_bytes(b"print(1)\n")
    (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
    tro = TransparentResearchObject()
    tro.add_arrangement(ws, comment="before", hasher=hmac_only)
    (ws / "restricted.csv").unlink()
    (ws / "result.txt").write_bytes(b"42\n")
    tro.add_arrangement(ws, comment="final", hasher=hmac_and_sha256)
    return tro, ws


class TestHasher:
    def test_default_is_sha256(self, tmp_path):
        f = tmp_path / "f"
        f.write_bytes(b"abc")
        assert Hasher().hash_file(f) == [HashValue("sha256", _sha256(b"abc"))]

    def test_hmac_and_sha256_in_one_pass(self, tmp_path, hmac_and_sha256):
        f = tmp_path / "f"
        f.write_bytes(b"abc")
        assert hmac_and_sha256.hash_file(f) == [
            HashValue("hmac-sha256", _hmac(b"abc"), KEY_ID),
            HashValue("sha256", _sha256(b"abc")),
        ]

    def test_key_id_is_optional(self, tmp_path):
        f = tmp_path / "f"
        f.write_bytes(b"abc")
        (h,) = Hasher(algorithms=("hmac-sha256",), hmac_key=KEY).hash_file(f)
        assert h.key_id is None
        assert "trov:hashKeyId" not in h.to_jsonld()

    def test_hmac_requires_key(self):
        with pytest.raises(ValueError, match="HMAC key is required"):
            Hasher(algorithms=("hmac-sha256",))

    def test_unsupported_algorithm(self):
        with pytest.raises(ValueError, match="Unsupported"):
            Hasher(algorithms=("md5",))

    def test_empty_algorithms(self):
        with pytest.raises(ValueError, match="At least one"):
            Hasher(algorithms=())

    def test_duplicates_dropped(self):
        assert Hasher(algorithms=("sha256", "sha256")).algorithms == ("sha256",)


class TestMultipleHashes:
    def test_hash_value_key_id_roundtrip(self):
        h = HashValue("hmac-sha256", "ab", KEY_ID)
        assert h.to_jsonld()["trov:hashKeyId"] == KEY_ID
        assert HashValue.from_jsonld(h.to_jsonld()) == h

    def test_all_from_jsonld(self):
        data = [
            {"trov:hashAlgorithm": "hmac-sha256", "trov:hashValue": "aa"},
            {"trov:hashAlgorithm": "sha256", "trov:hashValue": "bb"},
        ]
        assert HashValue.all_from_jsonld(data) == [
            HashValue("hmac-sha256", "aa"),
            HashValue("sha256", "bb"),
        ]
        assert HashValue.all_from_jsonld(data[1]) == [HashValue("sha256", "bb")]

    def test_artifact_serialises_several_hashes_as_sorted_list(self):
        a = ResearchArtifact(
            "composition/1/artifact/0",
            [HashValue("sha256", "bb"), HashValue("hmac-sha256", "aa", KEY_ID)],
            "text/plain",
        )
        jld = a.to_jsonld()
        assert [h["trov:hashAlgorithm"] for h in jld["trov:hash"]] == [
            "hmac-sha256",
            "sha256",
        ]
        restored = ResearchArtifact.from_jsonld(jld)
        assert set(restored.hashes) == set(a.hashes)

    def test_artifact_main_hash_prefers_unkeyed_sha256(self):
        a = ResearchArtifact(
            "x", [HashValue("hmac-sha256", "aa"), HashValue("sha256", "bb")], "t"
        )
        assert a.hash == HashValue("sha256", "bb")
        b = ResearchArtifact("x", [HashValue("hmac-sha256", "aa")], "t")
        assert b.hash == HashValue("hmac-sha256", "aa")

    def test_artifact_needs_a_hash(self):
        with pytest.raises(ValueError):
            ResearchArtifact("x", [], "t")

    def test_matches_requires_agreement_on_shared_algorithms(self):
        a = ResearchArtifact(
            "x", [HashValue("hmac-sha256", "aa"), HashValue("sha256", "bb")], "t"
        )
        assert a.matches([HashValue("hmac-sha256", "aa")])
        assert a.matches([HashValue("sha256", "bb"), HashValue("sha512", "cc")])
        assert not a.matches([HashValue("hmac-sha256", "x"), HashValue("sha256", "y")])
        assert not a.matches([HashValue("sha512", "cc")])

    def test_partial_agreement_is_a_conflict(self):
        a = ResearchArtifact(
            "x", [HashValue("hmac-sha256", "aa"), HashValue("sha256", "bb")], "t"
        )
        with pytest.raises(HashConflictError, match="different key"):
            a.matches([HashValue("hmac-sha256", "zz"), HashValue("sha256", "bb")])

    def test_main_hash_survives_reload(self):
        """Without an unkeyed sha256 the choice must not depend on hash order."""
        a = ResearchArtifact(
            "x", [HashValue("sha512", "aa"), HashValue("hmac-sha256", "bb")], "t"
        )
        assert a.hash == HashValue("sha512", "aa")
        assert ResearchArtifact.from_jsonld(a.to_jsonld()).hash == a.hash

    def test_different_key_ids_are_not_compared(self):
        a = ResearchArtifact("x", [HashValue("hmac-sha256", "aa", "k1")], "t")
        assert not a.matches([HashValue("hmac-sha256", "aa", "k2")])

    def test_fingerprint_covers_every_hash(self):
        """Per the TROV spec: all values of all artifacts, sorted and joined."""
        artifacts = [
            ResearchArtifact(
                "a", [HashValue("hmac-sha256", "cc"), HashValue("sha256", "aa")], "t"
            ),
            ResearchArtifact("b", [HashValue("hmac-sha256", "bb")], "t"),
        ]
        fp = CompositionFingerprint.compute(artifacts)
        assert fp.hash == HashValue("sha256", _sha256(b"aabbcc"))


class TestArrangements:
    def test_shared_files_gain_sha256_restricted_ones_do_not(self, workflow):
        tro, _ = workflow
        by_path = {}
        for arr in tro.arrangements:
            for loc in arr.locations:
                by_path[loc.path] = tro.composition.get_by_id(loc.artifact_id)

        code = by_path["code.py"]
        assert {h.algorithm for h in code.hashes} == {"hmac-sha256", "sha256"}
        assert HashValue("hmac-sha256", _hmac(b"print(1)\n"), KEY_ID) in code.hashes
        # code.py is the same artifact in both arrangements
        assert len(tro.composition.artifacts) == 3

        restricted = by_path["restricted.csv"]
        assert restricted.hashes == [
            HashValue("hmac-sha256", _hmac(b"ssn\n123\n"), KEY_ID)
        ]
        assert _sha256(b"ssn\n123\n") not in json.dumps(tro.to_jsonld())

    def test_key_never_stored(self, workflow):
        tro, _ = workflow
        assert KEY.decode() not in json.dumps(tro.to_jsonld())

    def test_fingerprint_follows_merged_hashes(self, workflow):
        tro, _ = workflow
        expected = CompositionFingerprint.compute(tro.composition.artifacts)
        assert tro.composition.fingerprint == expected
        values = [h.value for a in tro.composition.artifacts for h in a.hashes]
        assert len(values) == 5

    def test_jsonld_roundtrip(self, workflow, tmp_path):
        tro, _ = workflow
        tro.save(tmp_path / "tro.jsonld")
        restored = TransparentResearchObject.load(tmp_path / "tro.jsonld")
        assert restored.to_jsonld() == tro.to_jsonld()

    def test_disjoint_algorithms_refused(self, tmp_path, hmac_only, hmac_and_sha256):
        """sha256, then hmac only, then both would record the file twice."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("same")
        comp = ArtifactComposition()
        ArtifactArrangement.from_directory(ws, comp, "arrangement/0")
        with pytest.raises(ValueError, match="hashed only with sha256"):
            ArtifactArrangement.from_directory(
                ws, comp, "arrangement/1", hasher=hmac_only
            )
        ArtifactArrangement.from_directory(
            ws, comp, "arrangement/1", hasher=hmac_and_sha256
        )
        assert len(comp.artifacts) == 1

    def test_other_key_id_is_disjoint(self, tmp_path, hmac_only):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("same")
        comp = ArtifactComposition()
        ArtifactArrangement.from_directory(ws, comp, "arrangement/0", hasher=hmac_only)
        other = Hasher(algorithms=("hmac-sha256",), hmac_key=KEY, key_id="k2")
        with pytest.raises(ValueError, match="key id 'org-key-1'"):
            ArtifactArrangement.from_directory(ws, comp, "arrangement/1", hasher=other)

    def test_disjoint_snapshot_refused(self, tmp_path, hmac_only):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("same")
        snap_comp = ArtifactComposition()
        snap = ArtifactArrangement.from_directory(ws, snap_comp, "arrangement/0")
        snap.save_snapshot(tmp_path / "snap.jsonld", snap_comp)
        tro = TransparentResearchObject()
        tro.add_arrangement(ws, hasher=hmac_only)
        with pytest.raises(ValueError, match="hashed only with hmac-sha256"):
            tro.add_arrangement_from_snapshot(tmp_path / "snap.jsonld")

    def test_wrong_key_refused(self, tmp_path, hmac_and_sha256):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("same")
        comp = ArtifactComposition()
        ArtifactArrangement.from_directory(
            ws, comp, "arrangement/0", hasher=hmac_and_sha256
        )
        wrong = Hasher(
            algorithms=("hmac-sha256", "sha256"), hmac_key=b"other", key_id=KEY_ID
        )
        with pytest.raises(HashConflictError):
            ArtifactArrangement.from_directory(ws, comp, "arrangement/1", hasher=wrong)
        assert len(comp.artifacts) == 1

    def test_reuse_keeps_fingerprint(self, tmp_path, hmac_and_sha256):
        """Re-adding unchanged files must not recompute the fingerprint."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("same")
        comp = ArtifactComposition()
        ArtifactArrangement.from_directory(
            ws, comp, "arrangement/0", hasher=hmac_and_sha256
        )
        fingerprint = comp.fingerprint
        ArtifactArrangement.from_directory(
            ws, comp, "arrangement/1", hasher=hmac_and_sha256
        )
        assert comp.fingerprint is fingerprint

    def test_snapshot_merges_extra_hashes(self, tmp_path, hmac_only, hmac_and_sha256):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("same")
        snap_comp = ArtifactComposition()
        snap = ArtifactArrangement.from_directory(
            ws, snap_comp, "arrangement/0", hasher=hmac_and_sha256
        )
        snap.save_snapshot(tmp_path / "snap.jsonld", snap_comp)

        tro = TransparentResearchObject()
        tro.add_arrangement(ws, hasher=hmac_only)
        tro.add_arrangement_from_snapshot(tmp_path / "snap.jsonld")
        (artifact,) = tro.composition.artifacts
        assert {h.algorithm for h in artifact.hashes} == {"hmac-sha256", "sha256"}


class TestVerification:
    def _verify(self, tro, idx, package, **kwargs):
        return ReplicationPackage.verify(
            tro.arrangements[idx], tro.composition, package, **kwargs
        )

    def test_final_arrangement_verifies_without_key(self, workflow):
        tro, ws = workflow
        assert self._verify(tro, 1, ws).is_valid

    def test_final_arrangement_verifies_with_key(self, workflow):
        tro, ws = workflow
        assert self._verify(tro, 1, ws, hmac_key=KEY, key_id=KEY_ID).is_valid

    def test_keyed_only_files_reported_others_checked(self, workflow):
        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        (ws / "result.txt").unlink()
        result = self._verify(tro, 0, ws)
        assert not result.is_valid
        assert [p for p, _ in result.files_unverifiable] == ["restricted.csv"]
        assert result.files_unverifiable[0][1] == (
            "hashed only with hmac-sha256 (key id 'org-key-1'); needs the HMAC key"
        )
        # code.py gained a sha256 in arrangement/1, so it is still checked
        assert not result.mismatched_hashes
        (ws / "code.py").write_bytes(b"print(2)\n")
        result = self._verify(tro, 0, ws)
        assert [m[0] for m in result.mismatched_hashes] == ["code.py"]

    def test_key_id_mismatch_explained(self, workflow):
        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        result = self._verify(tro, 0, ws, hmac_key=KEY, key_id="other")
        (reason,) = [r for p, r in result.files_unverifiable]
        assert reason == (
            "hashed only with hmac-sha256 (key id 'org-key-1'), "
            "but the key given has key id 'other'"
        )

    def test_files_hashed_only_as_needed(self, workflow, monkeypatch):
        """Only what the arrangement records is hashed; extra files are not read."""
        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        (ws / "extra.txt").write_bytes(b"x")
        hashed = []
        original = Hasher.hash_fileobj

        def spy(self, f):
            hashes = original(self, f)
            hashed.append([h.algorithm for h in hashes])
            return hashes

        monkeypatch.setattr(Hasher, "hash_fileobj", spy)
        result = self._verify(tro, 0, ws, hmac_key=KEY, key_id=KEY_ID)
        # code.py (also in the final arrangement, so it has a sha256) and
        # restricted.csv; extra.txt and result.txt are not in arrangement/0
        assert hashed == [["sha256", "hmac-sha256"], ["hmac-sha256"]]
        assert result.files_missing_in_arrangement == ["extra.txt", "result.txt"]

    def test_mismatch_shown_with_unkeyed_hash(self, workflow):
        """With the key, a mismatch still shows the sha256 anyone can check."""
        tro, ws = workflow
        (ws / "code.py").write_bytes(b"print(2)\n")
        result = self._verify(tro, 1, ws, hmac_key=KEY, key_id=KEY_ID)
        assert result.mismatched_hashes == [
            (
                "code.py",
                "sha256:" + _sha256(b"print(1)\n"),
                "sha256:" + _sha256(b"print(2)\n"),
            )
        ]

    def test_only_unverifiable_files_and_extras(self, tmp_path, hmac_only):
        """Without the key nothing needs hashing, which is not an error."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        tro = TransparentResearchObject()
        tro.add_arrangement(ws, comment="before", hasher=hmac_only)
        (ws / "extra.txt").write_bytes(b"x")
        result = self._verify(tro, 0, ws)
        assert [p for p, _ in result.files_unverifiable] == ["restricted.csv"]
        assert result.files_missing_in_arrangement == ["extra.txt"]
        assert not result.mismatched_hashes

    def test_extra_files_not_reported_as_mismatched(self, workflow):
        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        (ws / "extra.txt").write_bytes(b"x")
        result = self._verify(tro, 0, ws, hmac_key=KEY, key_id=KEY_ID)
        assert "extra.txt" in result.files_missing_in_arrangement
        assert not result.mismatched_hashes

    def test_empty_key_rejected(self, workflow):
        tro, ws = workflow
        with pytest.raises(ValueError, match="empty"):
            self._verify(tro, 1, ws, hmac_key=b"")
        with pytest.raises(ValueError, match="empty"):
            Hasher(algorithms=("hmac-sha256",), hmac_key=b"")

    def test_hmac_only_arrangement_with_key(self, workflow):
        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        (ws / "result.txt").unlink()
        assert self._verify(tro, 0, ws, hmac_key=KEY, key_id=KEY_ID).is_valid

    def test_wrong_key_blamed_when_sha256_matches(self, workflow):
        """The sha256 vouches for the content, so the key is what is wrong."""
        tro, ws = workflow
        result = self._verify(tro, 1, ws, hmac_key=b"wrong", key_id=KEY_ID)
        assert result.is_valid
        assert result.files_wrong_key == ["code.py", "result.txt"]
        assert not result.mismatched_hashes

    def test_wrong_key_still_fails_keyed_only_files(self, workflow):
        """Without an unkeyed hash a wrong key and changed content look alike."""
        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        (ws / "result.txt").unlink()
        result = self._verify(tro, 0, ws, hmac_key=b"wrong", key_id=KEY_ID)
        assert not result.is_valid
        assert [m[0] for m in result.mismatched_hashes] == ["restricted.csv"]
        assert result.files_wrong_key == ["code.py"]

    def test_changed_content_with_wrong_key_is_a_mismatch(self, workflow):
        tro, ws = workflow
        (ws / "code.py").write_bytes(b"print(2)\n")
        result = self._verify(tro, 1, ws, hmac_key=b"wrong", key_id=KEY_ID)
        assert [m[0] for m in result.mismatched_hashes] == ["code.py"]

    def test_tampering_detected(self, workflow):
        tro, ws = workflow
        (ws / "code.py").write_bytes(b"print(2)\n")
        result = self._verify(tro, 1, ws)
        assert [m[0] for m in result.mismatched_hashes] == ["code.py"]

    def test_zip_package(self, workflow, tmp_path):
        tro, ws = workflow
        archive = tmp_path / "pkg.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for f in sorted(ws.iterdir()):
                zf.write(f, f.name)
        assert self._verify(tro, 1, archive, hmac_key=KEY, key_id=KEY_ID).is_valid


class TestCLI:
    @pytest.fixture
    def env(self, tmp_path):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "code.py").write_bytes(b"print(1)\n")
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        key_file = tmp_path / "key"
        key_file.write_bytes(KEY)
        decl = tmp_path / "tro.jsonld"
        base = [
            "--declaration",
            str(decl),
            "--hmac-key-file",
            str(key_file),
            "--hmac-key-id",
            KEY_ID,
        ]
        return ws, decl, base

    def _artifacts(self, decl):
        graph = json.loads(decl.read_text())["@graph"][0]
        return graph["trov:hasComposition"]["trov:hasArtifact"]

    def test_workflow(self, env):
        ws, decl, base = env
        runner = CliRunner()
        r = runner.invoke(
            cli, base + ["arrangement", "add", "-a", "hmac-sha256", str(ws)]
        )
        assert r.exit_code == 0, r.output
        (ws / "restricted.csv").unlink()
        r = runner.invoke(
            cli,
            base + ["arrangement", "add", "-a", "hmac-sha256", "-a", "sha256", str(ws)],
        )
        assert r.exit_code == 0, r.output

        artifacts = self._artifacts(decl)
        shapes = sorted(
            len(a["trov:hash"]) if isinstance(a["trov:hash"], list) else 1
            for a in artifacts
        )
        assert shapes == [1, 2]

        # Without the key the final arrangement verifies; the first fails, as
        # restricted.csv is gone, and the loop goes on past it.
        r = runner.invoke(cli, ["--declaration", str(decl), "verify-package", str(ws)])
        assert "arrangement/0" in r.output and "arrangement/1" in r.output
        assert r.output.count("✓") == 1

        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        r = runner.invoke(
            cli,
            ["--declaration", str(decl), "verify-package", str(ws)]
            + ["-a", "arrangement/0"],
        )
        assert "Not checked: restricted.csv" in r.output
        assert "(key id 'org-key-1'); needs the HMAC key" in r.output
        (ws / "restricted.csv").unlink()

        r = runner.invoke(
            cli, base + ["verify-package", str(ws), "-a", "arrangement/1"]
        )
        assert "✓" in r.output

    def test_key_from_environment(self, env):
        ws, decl, _ = env
        r = CliRunner().invoke(
            cli,
            ["--declaration", str(decl), "arrangement", "add", "-a", "hmac-sha256"]
            + [str(ws)],
            env={"TRO_HMAC_KEY": KEY.decode()},
        )
        assert r.exit_code == 0, r.output
        values = {a["trov:hash"]["trov:hashValue"] for a in self._artifacts(decl)}
        assert _hmac(b"print(1)\n") in values

    def test_default_stays_sha256(self, env):
        ws, decl, base = env
        r = CliRunner().invoke(cli, base + ["arrangement", "add", str(ws)])
        assert r.exit_code == 0, r.output
        for a in self._artifacts(decl):
            assert a["trov:hash"]["trov:hashAlgorithm"] == "sha256"
            assert "trov:hashKeyId" not in a["trov:hash"]

    def test_hmac_without_key(self, env):
        ws, decl, _ = env
        r = CliRunner().invoke(
            cli,
            ["--declaration", str(decl), "arrangement", "add", "-a", "hmac-sha256"]
            + [str(ws)],
            env={"TRO_HMAC_KEY": None, "TRO_HMAC_KEY_FILE": None},
        )
        assert r.exit_code == 2
        assert "HMAC key is required" in r.output

    def test_key_and_key_file_exclusive(self, env):
        ws, _, base = env
        r = CliRunner().invoke(
            cli,
            base
            + ["--hmac-key", "x", "arrangement", "add", "-a", "hmac-sha256"]
            + [str(ws)],
        )
        assert r.exit_code == 2
        assert "mutually exclusive" in r.output

    def test_flag_beats_environment(self, env):
        ws, decl, base = env
        r = CliRunner().invoke(
            cli,
            base + ["arrangement", "add", "-a", "hmac-sha256", str(ws)],
            env={"TRO_HMAC_KEY": "from-env"},
        )
        assert r.exit_code == 0, r.output
        values = {a["trov:hash"]["trov:hashValue"] for a in self._artifacts(decl)}
        assert _hmac(b"print(1)\n") in values

    def test_stale_key_file_variable_ignored_when_unused(self, env, tmp_path):
        ws, decl, _ = env
        runner = CliRunner()
        stale = {"TRO_HMAC_KEY_FILE": str(tmp_path / "gone")}
        r = runner.invoke(
            cli, ["--declaration", str(decl), "arrangement", "add", str(ws)], env=stale
        )
        assert r.exit_code == 0, r.output
        r = runner.invoke(
            cli, ["--declaration", str(decl), "composition", "info"], env=stale
        )
        assert r.exit_code == 0, r.output
        r = runner.invoke(
            cli,
            ["--declaration", str(decl), "arrangement", "add", "-a", "hmac-sha256"]
            + [str(ws)],
            env=stale,
        )
        assert r.exit_code == 2
        assert "Cannot read HMAC key file" in r.output

    @pytest.mark.parametrize("how", ["flag", "file"])
    def test_empty_key_rejected(self, env, tmp_path, how):
        ws, decl, _ = env
        empty = tmp_path / "empty"
        empty.write_bytes(b"")
        key = ["--hmac-key", ""] if how == "flag" else ["--hmac-key-file", str(empty)]
        r = CliRunner().invoke(
            cli,
            ["--declaration", str(decl)]
            + key
            + ["arrangement", "add", "-a", "hmac-sha256", str(ws)],
        )
        assert r.exit_code == 2
        assert "empty" in r.output

    def test_refusals_are_clean_errors(self, env, tmp_path):
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(cli, base + ["arrangement", "add", str(ws)])
        before = decl.read_bytes()
        r = runner.invoke(
            cli, base + ["arrangement", "add", "-a", "hmac-sha256", str(ws)]
        )
        assert r.exit_code == 1
        assert "Error: " in r.output and "hashed only with sha256" in r.output
        assert decl.read_bytes() == before

    def test_broken_key_only_matters_where_needed(self, env, tmp_path):
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(cli, base + ["arrangement", "add", "-a", "hmac-sha256", str(ws)])
        (ws / "restricted.csv").unlink()
        runner.invoke(
            cli,
            base + ["arrangement", "add", "-a", "hmac-sha256", "-a", "sha256", str(ws)],
        )
        broken = {"TRO_HMAC_KEY_FILE": str(tmp_path)}  # a directory
        verify = ["--declaration", str(decl), "verify-package", str(ws), "-a"]
        r = runner.invoke(cli, verify + ["arrangement/1"], env=broken)
        assert r.exit_code == 0, r.output
        assert "✓" in r.output
        assert "ignoring the HMAC key" in r.output
        r = runner.invoke(cli, verify + ["arrangement/0"], env=broken)
        assert r.exit_code == 2
        assert "Cannot read HMAC key file" in r.output

    def test_broken_key_does_not_stop_the_loop(self, env, tmp_path):
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(cli, base + ["arrangement", "add", "-a", "hmac-sha256", str(ws)])
        (ws / "restricted.csv").unlink()
        runner.invoke(
            cli,
            base + ["arrangement", "add", "-a", "hmac-sha256", "-a", "sha256", str(ws)],
        )
        r = runner.invoke(
            cli,
            ["--declaration", str(decl), "verify-package", str(ws)],
            env={"TRO_HMAC_KEY_FILE": str(tmp_path)},  # a directory
        )
        # arrangement/1 matched, so the package passes despite the key
        assert r.exit_code == 0, r.output
        lines = r.output.splitlines()
        first = next(i for i, ln in enumerate(lines) if "'arrangement/0'" in ln)
        assert lines[first].endswith("✗")
        assert lines[first + 1].startswith("  Not checked: ")
        assert "Cannot read HMAC key file" in lines[first + 1]
        assert any("'arrangement/1'" in ln and ln.endswith("✓") for ln in lines)
        assert not any(ln.startswith("Error: ") for ln in lines)

        # When nothing matched, the key error is what the command exits with
        (ws / "code.py").write_bytes(b"changed")
        r = runner.invoke(
            cli,
            ["--declaration", str(decl), "verify-package", str(ws)],
            env={"TRO_HMAC_KEY_FILE": str(tmp_path)},
        )
        assert r.exit_code == 2
        assert r.output.splitlines()[-1].startswith("Error: ")

    def test_wrong_key_warning(self, env, tmp_path):
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(
            cli,
            base + ["arrangement", "add", "-a", "hmac-sha256", "-a", "sha256", str(ws)],
        )
        r = runner.invoke(
            cli,
            ["--declaration", str(decl), "--hmac-key", "wrong", "--hmac-key-id"]
            + [KEY_ID, "verify-package", str(ws)],
        )
        assert r.exit_code == 0, r.output
        assert "✓" in r.output
        assert "HMAC key given is probably not the one" in r.output

    def test_missing_key_exits_2(self, env):
        """No key at all is told apart from a mismatch, as an unreadable one is."""
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(cli, base + ["arrangement", "add", "-a", "hmac-sha256", str(ws)])
        verify = ["--declaration", str(decl), "verify-package", str(ws)]
        r = runner.invoke(cli, verify, env={"TRO_HMAC_KEY_FILE": None})
        assert r.exit_code == 2, r.output
        assert "can only be checked with the HMAC key" in r.output
        # A real mismatch besides decides the outcome
        (ws / "extra.txt").write_text("x")
        r = runner.invoke(cli, verify, env={"TRO_HMAC_KEY_FILE": None})
        assert r.exit_code == 1, r.output

    def test_unsupported_algorithm_does_not_replace_the_key(self, tmp_path):
        """{hmac-sha256, blake3} still needs the key: blake3 cannot be computed."""
        pkg = tmp_path / "pkg"
        pkg.mkdir()
        (pkg / "f").write_bytes(b"x")
        tro = TransparentResearchObject()
        tro.composition.add_artifact(
            ResearchArtifact(
                "composition/1/artifact/0",
                [HashValue("hmac-sha256", _hmac(b"x")), HashValue("blake3", "aa")],
                "text/plain",
            )
        )
        tro.arrangements.append(
            ArtifactArrangement(
                "arrangement/0",
                locations=[
                    ArtifactLocation(
                        "arrangement/0/location/0", "composition/1/artifact/0", "f"
                    )
                ],
            )
        )
        decl = tmp_path / "t.jsonld"
        tro.save(decl)
        verify = ["--declaration", str(decl), "verify-package", str(pkg)]
        runner = CliRunner()
        r = runner.invoke(cli, verify, env={"TRO_HMAC_KEY_FILE": str(tmp_path)})
        assert r.exit_code == 2, r.output
        assert "Cannot read HMAC key file" in r.output
        assert "ignoring the HMAC key" not in r.output
        r = runner.invoke(cli, ["--hmac-key", KEY.decode()] + verify)
        assert r.exit_code == 0, r.output

    def test_key_file_variable_checked_lazily(self, env, tmp_path):
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(cli, base + ["arrangement", "add", str(ws)])
        r = runner.invoke(
            cli,
            ["--declaration", str(decl), "composition", "info"],
            env={"TRO_HMAC_KEY_FILE": str(tmp_path)},
        )
        assert r.exit_code == 0, r.output

    def test_unknown_arrangement_still_fails(self, env):
        ws, decl, base = env
        runner = CliRunner()
        runner.invoke(cli, base + ["arrangement", "add", str(ws)])
        r = runner.invoke(
            cli, base + ["verify-package", str(ws), "-a", "arrangement/99"]
        )
        assert r.exit_code != 0

    def test_algorithm_with_snapshot_rejected(self, env, tmp_path):
        ws, _, base = env
        runner = CliRunner()
        snap = tmp_path / "snap.jsonld"
        r = runner.invoke(
            cli,
            base
            + ["arrangement", "snapshot", "-a", "hmac-sha256", "-o", str(snap)]
            + [str(ws)],
        )
        assert r.exit_code == 0, r.output
        assert KEY_ID in snap.read_text()
        r = runner.invoke(
            cli,
            base + ["arrangement", "add", "--from-snapshot", str(snap), "-a", "sha256"],
        )
        assert r.exit_code == 2
        assert "--from-snapshot" in r.output


class TestReviewRegressions:
    """Second review round."""

    def test_failed_add_leaves_composition_untouched(self, tmp_path, hmac_and_sha256):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "b.txt").write_text("existing")
        comp = ArtifactComposition()
        ArtifactArrangement.from_directory(
            ws, comp, "arrangement/0", hasher=hmac_and_sha256
        )
        before = (comp.to_jsonld(), comp.fingerprint)
        # a.txt is new and sorts first; b.txt then conflicts under another key
        (ws / "a.txt").write_text("new")
        wrong = Hasher(
            algorithms=("hmac-sha256", "sha256"), hmac_key=b"other", key_id=KEY_ID
        )
        with pytest.raises(HashConflictError):
            ArtifactArrangement.from_directory(ws, comp, "arrangement/1", hasher=wrong)
        assert (comp.to_jsonld(), comp.fingerprint) == before
        assert comp.find_matching([HashValue("sha256", _sha256(b"new"))]) is None

    def test_identical_files_in_one_scan_share_an_artifact(self, tmp_path):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "a.txt").write_text("same")
        (ws / "b.txt").write_text("same")
        (ws / "c.txt").write_text("other")
        comp = ArtifactComposition()
        arr = ArtifactArrangement.from_directory(ws, comp, "arrangement/0")
        assert [a.artifact_id for a in comp.artifacts] == [
            "composition/1/artifact/0",
            "composition/1/artifact/1",
        ]
        assert [loc.artifact_id for loc in arr.locations] == [
            "composition/1/artifact/0",
            "composition/1/artifact/0",
            "composition/1/artifact/1",
        ]

    def test_fingerprint_computed_once_per_arrangement(
        self, tmp_path, hmac_only, hmac_and_sha256, monkeypatch
    ):
        ws = tmp_path / "ws"
        ws.mkdir()
        for i in range(5):
            (ws / f"{i}.txt").write_text(str(i))
        comp = ArtifactComposition()
        calls = []
        real = CompositionFingerprint.compute.__func__
        monkeypatch.setattr(
            CompositionFingerprint,
            "compute",
            classmethod(lambda cls, a: calls.append(1) or real(cls, a)),
        )
        ArtifactArrangement.from_directory(ws, comp, "arrangement/0", hasher=hmac_only)
        ArtifactArrangement.from_directory(
            ws, comp, "arrangement/1", hasher=hmac_and_sha256
        )
        assert len(calls) == 2

    def test_index_follows_composition_changes(self):
        comp = ArtifactComposition.from_jsonld(
            {
                "@id": "composition/1",
                "trov:hasArtifact": [
                    {
                        "@id": "composition/1/artifact/0",
                        "trov:hash": {
                            "trov:hashAlgorithm": "hmac-sha256",
                            "trov:hashValue": "aa",
                        },
                    }
                ],
            }
        )
        (artifact,) = comp.artifacts
        assert comp.find_matching([HashValue("hmac-sha256", "aa")]) is artifact
        comp.add_hashes(artifact, [HashValue("sha256", "bb")])
        assert comp.find_matching([HashValue("sha256", "bb")]) is artifact

    def test_path_hash_map_pairs_with_sha256_for_file(self, workflow):
        from tro_utils.tro_utils import TRO

        tro, ws = workflow
        first = tro.arrangements[0].to_path_hash_map(tro.composition)
        assert first["restricted.csv"] is None
        assert first["code.py"] == TRO.sha256_for_file(str(ws / "code.py"))

    @pytest.mark.parametrize(
        "hashes, reason",
        [
            (
                [HashValue("blake3", "aa")],
                "hashed only with blake3, which tro-utils cannot compute",
            ),
            (
                [HashValue("none", "")],
                "recorded without a content hash (a symlink or other non-file)",
            ),
        ],
    )
    def test_uncomputable_hashes_not_checked(self, tmp_path, hashes, reason):
        (tmp_path / "f").write_text("x")
        comp = ArtifactComposition()
        comp.add_artifact(ResearchArtifact("composition/1/artifact/0", hashes, "t"))
        arr = ArtifactArrangement(
            "arrangement/0",
            locations=[
                ArtifactLocation(
                    "arrangement/0/location/0", "composition/1/artifact/0", "f"
                )
            ],
        )
        result = ReplicationPackage.verify(arr, comp, tmp_path)
        assert result.files_unverifiable == [("f", reason)]
        assert not result.mismatched_hashes

    def test_snapshot_with_dangling_location_changes_nothing(self, tmp_path):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "f.txt").write_text("content")
        snap_comp = ArtifactComposition()
        snap = ArtifactArrangement.from_directory(ws, snap_comp, "arrangement/0")
        data = snap.to_snapshot(snap_comp)
        data["trov:hasArtifactLocation"].append(
            {
                "@id": "arrangement/0/location/9",
                "@type": "trov:ArtifactLocation",
                "trov:artifact": {"@id": "composition/1/artifact/9"},
                "trov:path": "ghost.txt",
            }
        )
        target = ArtifactComposition()
        with pytest.raises(ValueError, match="artifact/9"):
            ArtifactArrangement.from_snapshot(data, target, "arrangement/0")
        assert target.artifacts == [] and target.fingerprint is None

    def test_tuple_api_explains_failure(self, workflow, tmp_path):
        from tro_utils.tro_utils import TRO

        tro, ws = workflow
        (ws / "restricted.csv").write_bytes(b"ssn\n123\n")
        (ws / "result.txt").unlink()
        tro.save(tmp_path / "t.jsonld")
        facade = TRO(filepath=str(tmp_path / "t.jsonld"))
        missing, mismatched, extra, valid = facade.verify_replication_package(
            "arrangement/0", str(ws)
        )
        assert not valid
        assert mismatched == [
            (
                "restricted.csv",
                "hmac-sha256:" + _hmac(b"ssn\n123\n"),
                None,
            )
        ]

    def test_short_hash_keeps_digits(self):
        from tro_utils.cli import _short_hash

        assert _short_hash("hmac-sha256:0123456789abcdef") == (
            "hmac-sha256:0123456789ab..."
        )
        assert _short_hash(None) == "[dim]None[/dim]"
