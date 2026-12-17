"""Main module — TRO facade.

The :class:`TRO` class is a thin facade that delegates data-model operations
to :class:`~tro_utils.models.TransparentResearchObject` while keeping
signing, timestamping, and report-generation logic here.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import importlib.resources
import json
import os
import pathlib
import re
import subprocess
import tempfile
from dataclasses import dataclass, field

from jinja2 import Environment
import graphviz

from . import __version__, tsa
from .models import TransparentResearchObject
from .models.tro import GPG_SIGNING, validate_extra_context
from .models.agent import ORGANIZATION, Agent
from .models.trs import TrustedResearchSystem
from .models.vocabulary import as_list, compact_trov, trov_key_problem, trov_keys
from .trs_keys import TRSKeyList, normalize_fingerprint

#: TRACE logo shown in report headers, bundled so reports don't depend on a
#: remote URL. Reduced to a 16-color palette to keep reports small; the
#: full-color original is at
#: https://transparency-certified.github.io/img/logo/trace-logo.png
_LOGO = importlib.resources.files(__package__) / "static" / "trace-logo.png"

GPG_HOME = os.environ.get("GPG_HOME")

# A key gpg fetches by itself, from a key server or a URL in the signature,
# is found by the fingerprint the signer chose, so it vouches for nothing.
_VERIFY_OPTIONS = ["--no-auto-key-retrieve"]


def _literal_text(item):
    """Return the text of one JSON-LD value: a plain literal, a value object
    such as ``{"@value": "...", "@language": "en"}``, or a reference
    ``{"@id": "..."}``, shown by its ``@id``."""
    if isinstance(item, dict):
        for key in ("@value", "@id"):
            if key in item:
                return str(item[key])
    return str(item)


def _literal_texts(value):
    """Return the text of each value of a property that may hold one value
    or an array of them, leaving out blank ones; see :func:`_literal_text`."""
    texts = (_literal_text(item) for item in as_list(value))
    return [text for text in texts if text.strip()]


def _label(value):
    """Return the text of an ``rdfs:label`` or ``rdfs:comment``, its values
    joined, or ``None`` if it has none or only blank ones."""
    return "; ".join(_literal_texts(value)) or None


# Every ASCII punctuation character may be backslash-escaped in CommonMark,
# and then stands for itself.
_MARKDOWN_PUNCTUATION = re.compile(r"""([!"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])""")


def _one_line(text):
    """Return *text* with its lines joined by spaces."""
    return " ".join(str(text).splitlines())


def _table_cell(value):
    """Return *value* as text for a table cell: one line, ``|`` escaped.

    The ``cell`` filter in report templates.  GFM splits a row on ``|``
    before reading anything else, even inside a code span, so this applies
    to text in every cell.
    """
    return _one_line(value).replace("|", "\\|")


def _markdown_text(value):
    """Return *value* as Markdown that shows it as written, on one line.

    The ``md`` filter in report templates, for text the TRS supplies, which
    must not become a heading, a list, a link, a code block or HTML.
    """
    lines = (line.strip() for line in str(value).splitlines())
    text = " ".join(line for line in lines if line)
    return _MARKDOWN_PUNCTUATION.sub(r"\\\1", text)


def _code_span(value):
    """Return *value* as a code span in a table cell.

    The ``code`` filter in report templates.  The span is fenced by a
    backtick run longer than any in *value*, so none of them ends it, and
    padded when CommonMark would otherwise strip a space from each end.

    A backslash before a ``|``, as in ``grep 'a\\|b'``, cannot be written
    in a code span every GFM renderer reads alike: some take the escaped
    ``\\\\|`` as a backslash and then the end of the cell.  Such text is
    written as an HTML ``<code>`` element instead, its pipes as ``&#124;``.
    """
    if re.search(r"\\\|", str(value)):
        code = _MARKDOWN_PUNCTUATION.sub(
            lambda m: "&#124;" if m[1] == "|" else "\\" + m[1], _one_line(value)
        )
        return f"<code>{code}</code>"
    text = _table_cell(value)
    longest = max(map(len, re.findall("`+", text)), default=0)
    fence = "`" * (longest + 1)
    if longest or (text[:1] == text[-1:] == " " and text.strip()):
        return f"{fence} {text} {fence}"
    return f"{fence}{text}{fence}"


def _link_target(value):
    """Return *value* for a link destination in angle brackets, ``<...>``,
    in a table cell.

    The ``link_target`` filter in report templates.
    """
    escaped = re.sub(r"([\\<>])", r"\\\1", str(value))
    return _table_cell(escaped)


def _report_environment():
    """Return the Jinja environment report templates are rendered in, with
    the ``cell``, ``code``, ``link_target`` and ``md`` filters."""
    env = Environment()
    env.filters.update(
        cell=_table_cell,
        code=_code_span,
        link_target=_link_target,
        md=_markdown_text,
    )
    return env


def _kill_gpg_agent(gnupghome):
    """Stop the gpg-agent serving *gnupghome*, which would outlive its removal."""
    try:
        subprocess.run(
            ["gpgconf", "--homedir", gnupghome, "--kill", "all"],
            check=False,
            capture_output=True,
        )
    except FileNotFoundError:
        pass


@dataclass
class SignatureVerification:
    """Result of :meth:`TRO.verify_signature`."""

    valid: bool
    status: str
    fingerprint: str | None
    username: str | None = None
    trust: str | None = None
    #: Whether something other than the TRO vouches for the key: an expected
    #: fingerprint it matched, a keyring file it was found in, or at least
    #: marginal validity in the keyring. Mere presence in the keyring does not.
    trusted: bool = False
    used_embedded_key: bool = False
    embedded_key_matches: bool | None = None
    #: The keyring file the key was looked up in, if one was given.
    keyring: str | None = None
    #: Whether the key matched an expected fingerprint; ``None`` if none given.
    fingerprint_matches: bool | None = None
    #: The key's status in the key list, if one was given and lists it.
    listed_status: str | None = None
    #: Time of the TRO's trusted timestamp, when a key list needed it.
    timestamp: datetime.datetime | None = None
    #: Conditions that did not fail the verification but should be reported.
    warnings: list[str] = field(default_factory=list)

    @property
    def key_missing(self) -> bool:
        """``True`` when the signing key is not in the keyring used."""
        return self.status == "no public key"


class TRO:
    gpg_fingerprint = None
    gpg_key_id = None
    gpg_passphrase = None
    basename = None
    profile = None
    _gpg_obj = None

    def __init__(
        self,
        filepath=None,
        gpg_fingerprint=None,
        gpg_passphrase=None,
        profile=None,
        tro_creator=None,
        tro_creator_type=None,
        tro_name=None,
        tro_description=None,
        extra_context=None,
    ):
        if filepath is None:
            self.basename = "some_tro"
            self.dirname = "."
        else:
            filepath_obj = pathlib.Path(filepath)
            self.basename = filepath_obj.stem
            self.dirname = (
                str(filepath_obj.parent)
                if filepath_obj.parent != pathlib.Path(".")
                else "."
            )

        if profile is not None and pathlib.Path(profile).exists():
            print(f"Loading profile from {profile}")
            with open(profile) as f:
                self.profile = json.load(f)
        else:
            self.profile = {
                "schema:description": "Default TRS with no capabilities",
                "trov:hasCapability": [],
                "trov:publicKey": None,
            }

        if not pathlib.Path(self.tro_filename).exists():
            trs = TrustedResearchSystem.from_profile(self.profile)
            # A bare name carries no type, so honour tro_creator_type and fall
            # back to an organization.  None lets the model credit the TRS.
            creator = None
            if tro_creator:
                creator = Agent(
                    name=tro_creator,
                    agent_type=tro_creator_type or ORGANIZATION,
                )
            self._model = TransparentResearchObject(
                creator=creator,
                name=tro_name or "Some TRO",
                description=tro_description or "Some description",
                trs=trs,
                created_with_name="tro-utils",
                created_with_version=__version__,
            )
        else:
            self._model = TransparentResearchObject.load(self.tro_filename)

        if extra_context:
            validate_extra_context(extra_context)
            self._model.extra_context.update(extra_context)

        # GPG configuration is only recorded here; nothing touches the keyring
        # until a signature is actually produced. See _gpg() and
        # attach_public_key().
        if gpg_fingerprint:
            self.gpg_fingerprint = gpg_fingerprint
        if gpg_passphrase:
            self.gpg_passphrase = gpg_passphrase

    # ------------------------------------------------------------------
    # File path helpers
    # ------------------------------------------------------------------

    @property
    def base_filename(self):
        if not self.basename:
            raise ValueError("basename is not set")
        return str((pathlib.Path(self.dirname) / self.basename).resolve())

    @property
    def tro_filename(self):
        return f"{self.base_filename}.jsonld"

    @property
    def sig_filename(self):
        return f"{self.base_filename}.sig"

    @property
    def tsr_filename(self):
        return f"{self.base_filename}.tsr"

    # ------------------------------------------------------------------
    # data property — computed from the underlying model
    # ------------------------------------------------------------------

    @property
    def data(self) -> dict:
        """Return the current JSON-LD representation of the TRO.

        Computed on every access from the underlying
        :class:`~tro_utils.models.TransparentResearchObject`.
        """
        return self._model.to_jsonld()

    # ------------------------------------------------------------------
    # Delegation helpers
    # ------------------------------------------------------------------

    def get_composition_seq(self):
        return len(self._model.composition.artifacts)

    def get_arrangement_seq(self):
        return len(self._model.arrangements)

    def list_arrangements(self):
        return self.data["@graph"][0]["trov:hasArrangement"]

    def list_performances(self):
        """Return the performances as JSON-LD dicts, in insertion order.

        Unlike the serialised declaration, ``trov:accessedArrangement`` and
        ``trov:contributedToArrangement`` are always lists (possibly empty), so
        callers need not special-case a single binding.
        """
        performances = []
        for perf in self._model.performances:
            data = perf.to_jsonld()
            data["trov:accessedArrangement"] = [
                b.to_jsonld() for b in perf.accessed_arrangements
            ]
            data["trov:contributedToArrangement"] = [
                b.to_jsonld() for b in perf.contributed_to_arrangements
            ]
            performances.append(data)
        return performances

    def list_attributes(self):
        """Return the TRO attributes as JSON-LD dicts, in insertion order.

        Unlike the serialised declaration, ``trov:warrantedBy`` is always a
        list, so callers need not special-case a single warrant.
        """
        attributes = []
        for attr in self._model.attributes:
            data = attr.to_jsonld()
            data["trov:warrantedBy"] = [{"@id": w} for w in attr.warranted_by_ids]
            attributes.append(data)
        return attributes

    def _find_arrangement(self, arrangement_id):
        arrangement = next(
            (a for a in self._model.arrangements if a.arrangement_id == arrangement_id),
            None,
        )
        if arrangement is None:
            available = [a.arrangement_id for a in self._model.arrangements]
            raise ValueError(
                f"Arrangement '{arrangement_id}' not found. "
                f"Available arrangements: {available}"
            )
        return arrangement

    def get_arrangement_path_hash_map(self, arrangement_id):
        """Return ``{path: "sha256:<hex>"}`` for an arrangement.

        See :meth:`~tro_utils.models.arrangement.ArtifactArrangement.to_path_hash_map`;
        paths whose files have only keyed hashes map to ``None``.
        """
        return self._find_arrangement(arrangement_id).to_path_hash_map(
            self._model.composition
        )

    def add_arrangement(
        self,
        directory,
        ignore_dirs=None,
        comment=None,
        resolve_symlinks=True,
        hasher=None,
    ):
        self._model.add_arrangement(
            directory=directory,
            comment=comment,
            ignore_dirs=ignore_dirs,
            resolve_symlinks=resolve_symlinks,
            hasher=hasher,
        )

    def add_arrangement_from_snapshot(self, filepath, comment=None):
        self._model.add_arrangement_from_snapshot(filepath=filepath, comment=comment)

    def save(self):
        self._model.save(self.tro_filename)

    # ------------------------------------------------------------------
    # Hashing utilities
    # ------------------------------------------------------------------

    @staticmethod
    def sha256_for_file(filepath, resolve_symlinks=True):
        from .models.arrangement import ArtifactArrangement

        return ArtifactArrangement._sha256_for_file(filepath, resolve_symlinks)

    # ------------------------------------------------------------------
    # Signing and timestamping
    # ------------------------------------------------------------------

    def _gpg(self):
        """Return the GPG interface, constructing it on first use.

        Instantiating :class:`gnupg.GPG` spawns the ``gpg`` binary, so it is
        deferred until a key is actually needed. Creating, mutating, saving,
        reporting on and verifying a TRO therefore require neither the binary
        nor a keyring.
        """
        if self._gpg_obj is None:
            import gnupg

            self._gpg_obj = gnupg.GPG(gnupghome=GPG_HOME, verbose=False)
        return self._gpg_obj

    def _resolve_key_id(self):
        """Resolve the configured fingerprint against the local keyring."""
        if self.gpg_fingerprint is None:
            raise RuntimeError("GPG fingerprint was not provided")
        if self.gpg_key_id is None:
            try:
                self.gpg_key_id = (
                    self._gpg().list_keys().key_map[self.gpg_fingerprint]["keyid"]
                )
            except KeyError:
                raise RuntimeError(
                    f"GPG key {self.gpg_fingerprint} was not found in the keyring"
                ) from None
        return self.gpg_key_id

    def attach_public_key(self):
        """Record the public half of the signing key in the declaration.

        Called by :meth:`request_timestamp` before the declaration is hashed or
        signed, so that ``trov:publicKey`` is by construction the public half of
        the key that produced the signature. A value supplied by a TRS profile
        acts as a default until it is replaced here.
        """
        self._model.trs.public_key = self._gpg().export_keys(self._resolve_key_id())

    def trs_signature(self):
        if self.gpg_fingerprint is None:
            raise RuntimeError("GPG fingerprint was not provided")
        if self.gpg_passphrase is None:
            raise RuntimeError("GPG passphrase was not provided")
        signature = self._gpg().sign(
            json.dumps(self.data, indent=2, sort_keys=True),
            keyid=self._resolve_key_id(),
            passphrase=self.gpg_passphrase,
            detach=True,
        )
        # The timestamp covers the LF-terminated signature, as for save().
        with open(self.sig_filename, "w", newline="\n") as fp:
            fp.write(str(signature))
        return signature

    def request_timestamp(self):
        """Request a timestamp from a remote TSA and store the result in a file.

        The public key and the signing mechanism are recorded and the
        declaration written out *before* anything is hashed, so that the
        signature and the timestamp both cover the declaration exactly as it
        ends up on disk. Injecting either any later — inside
        :meth:`trs_signature`, say — would make every TRO fail its own
        :meth:`verify_timestamp`.
        """
        self.attach_public_key()
        self._model.signing_mechanism = GPG_SIGNING
        self.save()
        ts_data = {
            "tro_declaration": hashlib.sha512(
                json.dumps(self.data, indent=2, sort_keys=True).encode("utf-8")
            ).hexdigest(),
            "trs_signature": hashlib.sha512(
                str(self.trs_signature()).encode("utf-8")
            ).hexdigest(),
        }
        tsr_payload = json.dumps(ts_data, indent=2, sort_keys=True).encode()
        tsr = tsa.request_token(tsr_payload)
        with open(self.tsr_filename, "wb") as fs:
            fs.write(tsr)

    def get_composition_info(self):
        return self.data["@graph"][0]["trov:hasComposition"]

    def created_with_mismatch(self):
        """Explain why this TRO may not verify with the running tro-utils.

        tro-utils makes no backward-compatibility guarantee, so a TRO is only
        guaranteed to verify with the version recorded in ``trov:createdWith``.

        Returns:
            A human-readable message if the TRO was created by different
            software or a different tro-utils version, otherwise ``None``.
        """
        name = self._model.created_with_name
        version = self._model.created_with_version
        if name == "tro-utils" and version == __version__:
            return None
        if not name and not version:
            return (
                "The TRO does not record which software created it "
                "(no trov:createdWith); it may not verify with "
                f"tro-utils {__version__}."
            )
        created = " ".join(filter(None, [name or "unknown software", version]))
        msg = (
            f"The TRO was created with {created}, but this is "
            f"tro-utils {__version__}."
        )
        if name == "tro-utils" and version:
            msg += f" Verify it with: pip install tro-utils=={version}"
        return msg

    def verify_timestamp(self, quiet=False):
        """Verify that a run is valid and signed.

        Args:
            quiet: Don't pass on what openssl prints.
        """

        try:
            with open(self.sig_filename, "rb") as fp:
                trs_signature = fp.read()
        except FileNotFoundError:
            raise RuntimeError("Signature file does not exist")
        # Hash the declaration as stored, as verify_signature() does: the
        # re-serialized model need not match the bytes that were timestamped.
        with open(self.tro_filename, "rb") as fp:
            declaration = fp.read()

        ts_data = {
            "tro_declaration": hashlib.sha512(declaration).hexdigest(),
            "trs_signature": hashlib.sha512(trs_signature).hexdigest(),
        }
        tsr_payload = json.dumps(ts_data, indent=2, sort_keys=True).encode()
        try:
            with open(self.tsr_filename, "rb") as fp:
                response = fp.read()
        except FileNotFoundError:
            raise RuntimeError("Timestamp file does not exist")

        try:
            tsa.verify_token(tsr_payload, response, quiet=quiet)
        except subprocess.CalledProcessError as err:
            mismatch = self.created_with_mismatch()
            if mismatch is None:
                raise
            raise RuntimeError(f"Timestamp verification failed. {mismatch}") from err

    def timestamp_time(self):
        """Return the time in the TRO's timestamp, without verifying it."""
        with open(self.tsr_filename, "rb") as fp:
            return tsa.token_time(fp.read())

    def verify_signature(
        self,
        use_embedded_key=False,
        gnupghome=None,
        keyring=None,
        fingerprints=None,
        trs_keys=None,
    ):
        """Verify the TRS signature against the declaration as stored on disk.

        The signing key is looked up in the verifier's keyring: tro-utils does
        not decide how a TRS key comes to be trusted. The ``trov:publicKey``
        embedded in the TRO is only attested by the TRO itself, so it is used
        for verification only when explicitly requested.

        Args:
            use_embedded_key: Verify with a throwaway keyring holding only the
                key embedded in the TRO instead of the verifier's keyring.
            gnupghome: GnuPG home of the keyring to use; defaults to
                ``GPG_HOME`` or GnuPG's own default.
            keyring: A key file (armored or binary) to verify with instead,
                through a throwaway keyring holding only the keys in it.
            fingerprints: Fingerprints the signing key is expected to have,
                e.g. as published by the TRS. A signature by any other key is
                reported as invalid.
            trs_keys: A key list (path or :class:`TRSKeyList`) saying which
                keys the TRS signed with and when. The key is then judged by
                the list at the time of the TRO's trusted timestamp, which is
                verified too, instead of by its current OpenPGP state. Unless
                ``gnupghome`` or ``keyring`` is given, the key embedded in
                the TRO is used, since the list vouches for its fingerprint.

        Returns:
            A :class:`SignatureVerification`.
        """
        import gnupg

        if use_embedded_key + bool(gnupghome) + bool(keyring) > 1:
            raise ValueError(
                "use_embedded_key, gnupghome and keyring are mutually exclusive"
            )
        expected = {normalize_fingerprint(fp) for fp in fingerprints or ()}
        key_list = None
        if trs_keys is not None:
            key_list = (
                trs_keys
                if isinstance(trs_keys, TRSKeyList)
                else TRSKeyList.load(trs_keys)
            )
            if not gnupghome and not keyring:
                use_embedded_key = True
        if not os.path.exists(self.sig_filename):
            raise RuntimeError("Signature file does not exist")
        with open(self.tro_filename, "rb") as fp:
            declaration = fp.read()
        public_key = self._model.trs.public_key
        # A key given twice, or under another TROV version, is read as none.
        problem = trov_key_problem(
            self._model.trs.extra_fields, "trov:publicKey", public_key is not None
        )
        if problem is not None:
            raise RuntimeError(f"The TRO's TRS {problem}")

        if use_embedded_key and not public_key:
            raise RuntimeError("The TRO does not embed a public key")

        throwaway = use_embedded_key or keyring is not None
        with tempfile.TemporaryDirectory() as tmp_home:
            try:
                if throwaway:
                    gpg = gnupg.GPG(gnupghome=tmp_home, options=_VERIFY_OPTIONS)
                    imported = (
                        gpg.import_keys(public_key)
                        if use_embedded_key
                        else gpg.import_keys_file(keyring)
                    )
                    if keyring is not None and not imported.fingerprints:
                        raise RuntimeError(f"No public keys found in {keyring}")
                else:
                    gpg = gnupg.GPG(
                        gnupghome=gnupghome or GPG_HOME, options=_VERIFY_OPTIONS
                    )

                result = gpg.verify_data(self.sig_filename, declaration)
                embedded = set()
                if public_key:
                    for key in gpg.scan_keys_mem(public_key):
                        embedded.add(key["fingerprint"])
                        embedded.update(s[2] for s in key.get("subkeys", []) if s[2])
            finally:
                if throwaway:
                    _kill_gpg_agent(tmp_home)

        fingerprint = (
            getattr(result, "pubkey_fingerprint", None)
            or result.fingerprint
            or result.key_id
        )
        # gpg reports VALIDSIG after EXPKEYSIG/REVKEYSIG, which overwrites
        # status with "signature valid"; key_status keeps the reason.
        status = result.key_status or result.status or "signature error"
        valid = bool(result.valid)
        # Before GnuPG 2.2.7 a missing key is reported by key ID only, which is
        # the tail of its fingerprint.
        signer = {result.fingerprint, fingerprint} - {None}

        warnings = []
        listed = None
        signed_at = None
        # VALIDSIG, i.e. the signature is cryptographically correct, whatever
        # gpg thinks of the key's expiry or revocation today.
        if key_list is not None and result.status == "signature valid":
            if os.path.exists(self.tsr_filename):
                try:
                    self.verify_timestamp(quiet=True)
                except subprocess.CalledProcessError as err:
                    raise RuntimeError(
                        "Timestamp verification failed, so the time of signing "
                        "is unknown"
                    ) from err
                signed_at = self.timestamp_time()
            trs_id = self._model.trs.trs_id
            listed_keys = key_list.keys_for(trs_id)
            listed = next(
                (k for k in listed_keys or () if k.fingerprint in signer), None
            )
            if listed_keys is None:
                valid = False
                status = f"the key list has no TRS with @id {trs_id}"
            elif listed is None:
                valid = False
                status = f"the signing key is not listed for {trs_id}"
            else:
                valid, message = listed.check(signed_at)
                if not valid:
                    status = message
                else:
                    status = "signature valid"
                    if message:
                        warnings.append(message)
                    if result.key_status:
                        warnings.append(
                            f"GnuPG reports: {result.key_status}; the key was "
                            "judged by the key list instead"
                        )
        if result.trust_level == result.TRUST_NEVER:
            valid = False
            status = "signing key is marked as never trusted"
        # The primary key or the subkey that made the signature may be named.
        fingerprint_matches = bool(signer & expected) if expected else None
        if valid and fingerprint_matches is False:
            valid = False
            status = "signing key does not have the expected fingerprint"
        return SignatureVerification(
            valid=valid,
            status=status,
            fingerprint=fingerprint,
            username=result.username,
            trust=result.trust_text if valid else None,
            trusted=valid
            and (
                fingerprint_matches is True
                or listed is not None
                or keyring is not None
                or (
                    not use_embedded_key
                    and result.trust_level is not None
                    and result.trust_level >= result.TRUST_MARGINAL
                )
            ),
            used_embedded_key=use_embedded_key,
            keyring=keyring,
            fingerprint_matches=fingerprint_matches,
            listed_status=listed.status if listed is not None else None,
            timestamp=signed_at,
            warnings=warnings,
            embedded_key_matches=(
                any(fp.endswith(s) for fp in embedded for s in signer)
                if embedded
                else None
            ),
        )

    # ------------------------------------------------------------------
    # Replication package verification
    # ------------------------------------------------------------------

    def verify_replication_package(
        self, arrangement_id, package, subpath=None, hmac_key=None, key_id=None
    ):
        """Verify *package* against an arrangement.

        Returns:
            ``(files_missing_in_arrangement, mismatched_hashes,
            files_missing_in_package, is_valid)``.  A file that could not be
            checked (see :meth:`check_replication_package`) is listed in
            ``mismatched_hashes`` with its expected hash and an actual hash of
            ``None``, so ``is_valid`` is false only when some list is not empty.
        """
        result = self.check_replication_package(
            arrangement_id, package, subpath, hmac_key, key_id
        )
        mismatched = list(result.mismatched_hashes)
        if result.files_unverifiable:
            artifacts = {
                loc.path: loc.artifact_id
                for loc in self._find_arrangement(arrangement_id).locations
            }
            composition = self._model.composition
            for path, _reason in result.files_unverifiable:
                artifact = composition.get_by_id(artifacts[path])
                mismatched.append((path, artifact.hash.to_string(), None))
            mismatched.sort(key=lambda m: m[0])
        return (
            result.files_missing_in_arrangement,
            mismatched,
            result.files_missing_in_package,
            result.is_valid,
        )

    def check_replication_package(
        self, arrangement_id, package, subpath=None, hmac_key=None, key_id=None
    ):
        """Like :meth:`verify_replication_package`, returning the full result.

        Returns:
            A :class:`~tro_utils.replication_package.VerificationResult`,
            which also lists the files that could not be checked.
        """
        from .replication_package import ReplicationPackage

        return ReplicationPackage.verify(
            self._find_arrangement(arrangement_id),
            self._model.composition,
            package,
            subpath,
            hmac_key,
            key_id,
        )

    # ------------------------------------------------------------------
    # Performance recording
    # ------------------------------------------------------------------

    def add_performance(
        self,
        start_time,
        end_time,
        comment=None,
        accessed_arrangement=None,  # str | (str, str|None) | list[...] | None
        modified_arrangement=None,  # str | (str, str|None) | list[...] | None
        attrs=None,
        extra_attributes=None,
        procedure=None,
        command=None,
    ):
        self._model.add_performance(
            start_time=start_time,
            end_time=end_time,
            comment=comment,
            accessed_arrangement=accessed_arrangement,
            modified_arrangement=modified_arrangement,
            attrs=attrs,
            extra_attributes=extra_attributes,
            procedure=procedure,
            command=command,
        )

    # ------------------------------------------------------------------
    # TRO attribute recording
    # ------------------------------------------------------------------

    def add_attribute(self, attr, warranted_by=None):
        """Record a transparency claim about the TRO as a whole.

        See :meth:`~tro_utils.models.TransparentResearchObject.add_attribute`.
        """
        return self._model.add_attribute(attr, warranted_by=warranted_by)

    # ------------------------------------------------------------------
    # Report generation
    # ------------------------------------------------------------------

    def _trs_statement_texts(self, term):
        """Return the text of every value the TRS's declaration gives for
        *term*, ``trov:disclaimer`` or ``trov:limitation``, under every key
        naming it; see :func:`_literal_texts`."""
        trs = self._model.trs.to_jsonld()
        return [
            text for key in trov_keys(trs, term) for text in _literal_texts(trs[key])
        ]

    def generate_report(self, template, report):
        graph = self.data["@graph"][0]
        artifact_lookup = {a.artifact_id: a for a in self._model.composition.artifacts}
        arrangements = {}
        for arr in self._model.arrangements:
            artifacts = {
                loc.path: {
                    "hash": artifact_lookup[loc.artifact_id].hash.to_string(),
                    "creator": "trs",
                    "createdDate": "None",
                }
                for loc in sorted(arr.locations, key=lambda _: _.path)
            }
            arrangements[arr.arrangement_id] = {
                "name": arr.comment,
                "artifacts": artifacts,
            }

        dot = graphviz.Digraph("TRO")
        dot.graph_attr["rankdir"] = "LR"
        dot.attr("edge", color="black")
        dot.graph_attr["dpi"] = "200"

        dot.attr("node", shape="box", style="filled, rounded", fillcolor="#FFFFD1")
        for arr_id in arrangements:
            dot.node(arrangements[arr_id]["name"])

        dot.attr("node", shape="box3d", style="filled, rounded", fillcolor="#D6FDD0")
        for perf in self._model.performances:
            dot.node(perf.comment)
            for ref in perf.accessed_arrangements:
                dot.edge(arrangements[ref.arrangement_id]["name"], perf.comment)
            for ref in perf.contributed_to_arrangements:
                dot.edge(perf.comment, arrangements[ref.arrangement_id]["name"])

        png_bytes = dot.pipe(format="png")
        png_base64 = base64.b64encode(png_bytes).decode("utf-8")

        keys = list(arrangements.keys())

        for n in reversed(range(1, len(keys))):
            for location in arrangements[keys[n]]["artifacts"]:
                if location in arrangements[keys[n - 1]]["artifacts"]:
                    if (
                        arrangements[keys[n]]["artifacts"][location]["hash"]
                        != arrangements[keys[n - 1]]["artifacts"][location]["hash"]
                    ):
                        arrangements[keys[n]]["artifacts"][location][
                            "status"
                        ] = "Changed"
                    else:
                        arrangements[keys[n]]["artifacts"][location][
                            "status"
                        ] = "Unchanged"
                else:
                    arrangements[keys[n]]["artifacts"][location]["status"] = "Created"

        procedures = [
            {
                "id": procedure.procedure_id,
                "label": _label(procedure.label),
                "comment": _label(procedure.comment),
                "see_also": procedure.see_also_id,
            }
            for procedure in self._model.trs.procedures
        ]
        # A performance's procedure is shown by its label, when it has one.
        # Procedure ids are read unchecked, so one that is not a string is
        # skipped.
        procedure_names = {
            procedure["id"]: procedure["label"]
            for procedure in procedures
            if isinstance(procedure["id"], str) and procedure["label"]
        }

        data = {
            **graph,
            # A creator that is the TRS is only referenced by @id in the
            # declaration; templates are given the full node, as before.
            "schema:creator": self._model.creator.to_jsonld(),
            "workflow_diagram": png_base64,
            "logo": base64.b64encode(_LOGO.read_bytes()).decode("utf-8"),
            "trps": [
                {
                    "id": perf.performance_id,
                    "started": perf.started_at.isoformat() if perf.started_at else None,
                    "ended": perf.ended_at.isoformat() if perf.ended_at else None,
                    "accessed": [
                        arrangements[ref.arrangement_id]["name"]
                        for ref in perf.accessed_arrangements
                    ],
                    "contributed": [
                        arrangements[ref.arrangement_id]["name"]
                        for ref in perf.contributed_to_arrangements
                    ],
                    "description": perf.comment,
                    "procedure": procedure_names.get(
                        perf.procedure_id, perf.procedure_id
                    ),
                    "command": perf.command,
                }
                for perf in self._model.performances
            ],
            "arrangements": arrangements,
            "capabilities": [
                {"type": compact_trov(cap.capability_type), "id": cap.capability_id}
                for cap in self._model.trs.capabilities
            ],
            "procedures": procedures,
            # As the declaration states them, under any spelling: a loaded
            # one may give a statement twice, or in a form save() refuses,
            # and the report must not hide what it signs.
            "disclaimer": self._trs_statement_texts("trov:disclaimer"),
            "limitations": self._trs_statement_texts("trov:limitation"),
            "attributes": [
                {
                    "type": compact_trov(attr.attribute_type),
                    "warranted_by": attr.warranted_by_ids,
                }
                for attr in self._model.attributes
            ],
        }

        with open(template) as file_:
            template = _report_environment().from_string(file_.read())

        with open(report, "w") as fh:
            fh.write(template.render(tro=data))
