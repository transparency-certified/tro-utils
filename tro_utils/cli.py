"""Console script for tro_utils."""

import errno
import pathlib
import sys

import click
from click.core import ParameterSource
from rich.console import Console
from rich.table import Table

from . import TROAttributeType, TRPAttribute, __version__
from .models.arrangement import ArtifactArrangement
from .models.composition import ArtifactComposition
from .models.hashing import DEFAULT_ALGORITHMS, SUPPORTED_ALGORITHMS, Hasher, is_keyed
from .models.tro import validate_extra_context
from .models.vocabulary import compact_trov, reference_id
from .replication_package import ReplicationPackage
from .tro_utils import TRO, normalize_fingerprint

console = Console()


_KEY_HINT = "'--hmac-key' / '--hmac-key-file'"


def _hmac_key(ctx):
    """Return the HMAC key given with the global options, or ``None``.

    Only called when a key is actually needed, so that a stale
    ``TRO_HMAC_KEY_FILE`` does not break unrelated commands.
    """
    root = ctx.find_root()
    given = [n for n in ("hmac_key", "hmac_key_file") if root.params.get(n) is not None]
    if len(given) > 1:
        # A flag on the command line beats a variable in the environment.
        given = [
            n
            for n in given
            if root.get_parameter_source(n) == ParameterSource.COMMANDLINE
        ]
        if len(given) != 1:
            raise click.UsageError(
                "--hmac-key and --hmac-key-file (or TRO_HMAC_KEY and "
                "TRO_HMAC_KEY_FILE) are mutually exclusive."
            )
    if not given:
        return None
    if given[0] == "hmac_key_file":
        path = pathlib.Path(root.params["hmac_key_file"])
        try:
            key = path.read_bytes()
        except OSError as e:
            raise click.BadParameter(
                f"Cannot read HMAC key file {str(path)!r}: {e.strerror}",
                param_hint=_KEY_HINT,
            )
    else:
        key = root.params["hmac_key"].encode("utf-8")
    if not key:
        # Anyone could recompute hashes keyed with nothing.
        raise click.BadParameter("The HMAC key is empty.", param_hint=_KEY_HINT)
    return key


def _hasher(ctx, algorithms):
    """Build the Hasher for *algorithms* (default: sha256) and the global key options."""
    algorithms = tuple(algorithms) or DEFAULT_ALGORITHMS
    keyed = any(is_keyed(a) for a in algorithms)
    hmac_key = _hmac_key(ctx) if keyed else None
    if keyed and hmac_key is None:
        raise click.UsageError(
            "An HMAC key is required to hash with hmac-sha256. Pass it with "
            "--hmac-key-file, --hmac-key or TRO_HMAC_KEY."
        )
    return Hasher(
        algorithms=algorithms,
        hmac_key=hmac_key,
        key_id=ctx.find_root().params.get("hmac_key_id"),
    )


_hash_algorithm_option = click.option(
    "--hash-algorithm",
    "-a",
    "hash_algorithms",
    type=click.Choice(SUPPORTED_ALGORITHMS),
    multiple=True,
    help=(
        "Algorithm to hash files with. May be repeated to record several "
        "hashes per file, e.g. -a hmac-sha256 -a sha256. hmac-sha256 needs "
        "the global --hmac-key-file or --hmac-key. [default: sha256]"
    ),
)


def _parse_arrangement_ref(value: str) -> tuple[str, str | None]:
    """Parse ``ARRANGEMENT_ID`` or ``ARRANGEMENT_ID:MOUNT_PATH`` into a ``(id, path)`` tuple."""
    arrangement_id, _, path = value.partition(":")
    return (arrangement_id, path or None)


def _parse_attribute(value: str) -> str | tuple[str, str]:
    """Parse ``TYPE`` or ``TYPE=CAPABILITY_ID`` into what
    ``add_performance`` takes: the type, or a ``(type, capability_id)`` tuple.

    The value is split at the first ``=``, so a CAPABILITY_ID may contain one.

    Raises:
        ValueError: If TYPE, or CAPABILITY_ID after an ``=``, is empty.
    """
    attribute_type, sep, capability_id = value.partition("=")
    if not attribute_type or (sep and not capability_id):
        raise ValueError(f"{value!r} is not TYPE or TYPE=CAPABILITY_ID")
    return (attribute_type, capability_id) if sep else attribute_type


def _parse_attribute_values(ctx, param, value):
    """Parse ``--attribute`` values with :func:`_parse_attribute`."""
    try:
        return [_parse_attribute(v) for v in value]
    except ValueError as err:
        raise click.BadParameter(str(err), param=param, ctx=ctx) from err


def _parse_extra_context_value(ctx, param, value):
    """Parse ``--extra-context`` values into a JSON-LD context dict.

    Each value must be in ``PREFIX=URI`` form (e.g. ``ex=http://example.org/``).
    """
    result = {}
    for v in value:
        if "=" not in v:
            raise click.BadParameter(
                f"{v!r} is not a valid PREFIX=URI mapping.",
                param=param,
                ctx=ctx,
            )
        prefix, _, uri = v.partition("=")
        result[prefix] = uri
    try:
        validate_extra_context(result)
    except ValueError as err:
        raise click.BadParameter(str(err), param=param, ctx=ctx) from err
    return result


# click.DateTime()'s defaults accept no UTC offset, so add the offset-bearing
# variants.  Values given without one are treated as local time by the model.
_DATETIME_FORMATS = [
    "%Y-%m-%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S%z",
]

_TEMPLATES = {
    "default": {
        "description": "Default pretty template by Craig Willis",
        "filename": "default.jinja2",
    },
}


class _GlobalOptionsAware:
    """Make subcommands point at the global options, which go before them.

    The usage line reads ``tro-utils [GLOBAL OPTIONS] COMMAND [OPTIONS]``, and a
    global option given after the command is reported as being in the wrong
    place rather than as unknown.
    """

    def format_usage(self, ctx, formatter):
        if ctx.parent is None:
            return super().format_usage(ctx, formatter)
        root = ctx.find_root()
        sub_path = ctx.command_path[len(root.command_path) :]
        formatter.write_usage(
            f"{root.command_path} [GLOBAL OPTIONS]{sub_path}",
            " ".join(self.collect_usage_pieces(ctx)),
        )

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.NoSuchOption as e:
            root = ctx.find_root()
            global_opts = {
                opt
                for param in root.command.params
                if not param.is_eager
                for opt in param.opts + param.secondary_opts
            }
            name = e.option_name.partition("=")[0]
            if ctx.parent is None or name not in global_opts:
                raise
            sub_path = ctx.command_path[len(root.command_path) + 1 :]
            raise click.NoSuchOption(
                e.option_name,
                message=(
                    f"{name} is a global option and goes before the command: "
                    f"{root.command_path} {name} ... {sub_path} ..."
                ),
                ctx=ctx,
            ) from None


class _Command(_GlobalOptionsAware, click.Command):
    pass


class _Group(_GlobalOptionsAware, click.Group):
    command_class = _Command
    group_class = type

    def invoke(self, ctx):
        """Report what the model refuses as an error message, not a traceback.

        Whichever command meets them, a profile or declaration that cannot be
        used, a rule a declaration breaks when saved, and a file that cannot
        be read all end as ``Error: ...`` with exit status 1.
        """
        try:
            return super().invoke(ctx)
        except (click.Abort, click.exceptions.Exit):
            # click's own control flow, which subclasses RuntimeError.
            raise
        except (RuntimeError, ValueError, OSError) as err:
            if isinstance(err, OSError) and err.errno == errno.EPIPE:
                raise  # click's main() handles a closed pipe itself
            raise click.ClickException(str(err)) from err


class StringOrPath(click.ParamType):
    """Custom parameter type to accept either a valid string or a file path."""

    name = "string_or_path"

    def __init__(self, templates=None):
        if templates is None:
            templates = {}
        self.valid_strings = templates.keys()

    def convert(self, value, param, ctx):
        # Check if the value is in the allowed string set
        if value in self.valid_strings:
            return value
        # Check if the value is a valid path
        elif pathlib.Path(value).exists() and pathlib.Path(value).is_file():
            return value
        else:
            self.fail(
                f"'{value}' is neither a valid option ({', '.join(self.valid_strings)}) "
                f"nor a valid file path.",
                param,
                ctx,
            )


@click.group(
    cls=_Group,
    help=(
        "Create, sign and verify Transparent Research Objects. The options "
        "below are global: they go before the command name, e.g. "
        "'tro-utils --hmac-key-file KEY verify-package TRO PACKAGE'."
    ),
)
@click.version_option(__version__, "--version", "-v", prog_name="tro-utils")
@click.option(
    "--declaration",
    type=click.Path(),
    required=False,
    help="Path to the TRO declaration file",
)
@click.option(
    "--profile",
    envvar="TRS_PROFILE",
    type=click.Path(),
    required=False,
    help="Path to the TRS profile file",
)
@click.option(
    "--gpg-fingerprint",
    envvar="GPG_FINGERPRINT",
    type=click.STRING,
    required=False,
    help="GPG fingerprint for signing TRO",
)
@click.option(
    "--gpg-passphrase",
    envvar="GPG_PASSPHRASE",
    type=click.STRING,
    required=False,
    help="GPG passphrase for signing TRO",
)
@click.option(
    "--tro-creator",
    envvar="TRO_CREATOR",
    type=click.STRING,
    required=False,
    help="TRO creator (only used when creating a new TRO)",
)
@click.option(
    "--tro-creator-type",
    envvar="TRO_CREATOR_TYPE",
    type=click.Choice(["person", "organization"]),
    required=False,
    default="organization",
    show_default=True,
    help=(
        "Whether --tro-creator names a schema:Person or a schema:Organization "
        "(only used when creating a new TRO)"
    ),
)
@click.option(
    "--tro-name",
    envvar="TRO_NAME",
    type=click.STRING,
    required=False,
    help="TRO name (only used when creating a new TRO)",
)
@click.option(
    "--tro-description",
    envvar="TRO_DESCRIPTION",
    type=click.STRING,
    required=False,
    help="TRO description (only used when creating a new TRO)",
)
@click.option(
    "--extra-context",
    "-c",
    envvar="TRO_EXTRA_CONTEXT",
    type=click.STRING,
    required=False,
    multiple=True,
    callback=_parse_extra_context_value,
    is_eager=False,
    help=(
        "Extra PREFIX=URI vocabulary mapping to append to @context "
        "(e.g. ex=http://example.org/).  May be repeated."
    ),
)
@click.option(
    "--hmac-key-file",
    envvar="TRO_HMAC_KEY_FILE",
    # Not click.Path: that checks the file on every command, while the key
    # is read only by the commands that need it (see _hmac_key).
    type=click.STRING,
    required=False,
    help=(
        "File holding the secret key for hmac-sha256 hashes. Its bytes are "
        "the key as-is, a trailing newline included. Never stored in the TRO."
    ),
)
@click.option(
    "--hmac-key",
    envvar="TRO_HMAC_KEY",
    type=click.STRING,
    required=False,
    help=(
        "Secret key for hmac-sha256 hashes (UTF-8). Prefer --hmac-key-file or "
        "the environment variable, which stay out of the process list."
    ),
)
@click.option(
    "--hmac-key-id",
    envvar="TRO_HMAC_KEY_ID",
    type=click.STRING,
    required=False,
    help="Name of the HMAC key, recorded as trov:hashKeyId on hmac-sha256 hashes",
)
def cli(
    declaration,
    profile,
    gpg_fingerprint,
    gpg_passphrase,
    tro_creator,
    tro_creator_type,
    tro_name,
    tro_description,
    extra_context,
    hmac_key_file,
    hmac_key,
    hmac_key_id,
):
    pass


def _resolve_declaration(ctx, declaration):
    """Return the declaration given as an argument or as the global --declaration.

    The verify commands predate the global option and take the declaration as
    an argument; accept either, but not two different files.
    """
    global_declaration = ctx.parent.params.get("declaration")
    if declaration is None:
        declaration = global_declaration
    elif global_declaration is not None and (
        pathlib.Path(declaration).resolve()
        != pathlib.Path(global_declaration).resolve()
    ):
        raise click.UsageError(
            f"Got two different declarations: {global_declaration!r} "
            f"(--declaration) and {declaration!r}."
        )
    if declaration is None:
        raise click.UsageError(
            "Missing the declaration. Pass it as an argument or with the "
            f"global option: tro-utils --declaration FILE {ctx.info_name} ..."
        )
    if not pathlib.Path(declaration).exists():
        raise click.BadParameter(
            f"Path {declaration!r} does not exist.", param_hint="'--declaration'"
        )
    return declaration


@cli.command(
    help="Verify the TRO's timestamp (use verify-signature to check its signature)"
)
@click.argument("declaration", type=click.Path(exists=True), required=False)
@click.pass_context
def verify_timestamp(ctx, declaration):
    declaration = _resolve_declaration(ctx, declaration)
    tro = TRO(filepath=declaration)
    mismatch = tro.created_with_mismatch()
    if mismatch:
        click.secho(f"Warning: {mismatch}", fg="yellow", err=True)
    tro.verify_timestamp()


def _normalize_fingerprints(ctx, param, values):
    try:
        return tuple(normalize_fingerprint(value) for value in values)
    except ValueError as err:
        raise click.BadParameter(str(err)) from err


@cli.command(
    name="verify-signature",
    help="Verify the TRS signature of the TRO against your GPG keyring",
)
@click.argument("declaration", type=click.Path(exists=True), required=False)
@click.option(
    "--use-embedded-key",
    is_flag=True,
    help="Verify with the public key embedded in the TRO instead of your "
    "keyring. This only shows the TRO is self-consistent, not who signed it.",
)
@click.option(
    "--gnupghome",
    type=click.Path(exists=True, file_okay=False),
    help="GnuPG home directory holding the keys you trust",
)
@click.option(
    "--keyring",
    type=click.Path(exists=True, dir_okay=False),
    help="Key file (armored or binary), e.g. as published by the TRS, to "
    "verify with instead of your keyring. Only the keys in it are used.",
)
@click.option(
    "--fingerprint",
    "fingerprints",
    multiple=True,
    callback=_normalize_fingerprints,
    help="Full fingerprint the signing key must have, e.g. as published by "
    "the TRS. Can be given more than once.",
)
@click.option(
    "--trs-keys",
    type=click.Path(exists=True, dir_okay=False),
    help="TRS key list (JSON, or YAML if it ends in .yaml/.yml) saying which "
    "keys the TRS signed with and when. The key is judged by it at the time "
    "of the TRO's trusted timestamp, which is verified too. Uses the key "
    "embedded in the TRO unless --keyring or --gnupghome is given.",
)
@click.pass_context
def verify_signature(
    ctx, declaration, use_embedded_key, gnupghome, keyring, fingerprints, trs_keys
):
    declaration = _resolve_declaration(ctx, declaration)
    if use_embedded_key + bool(gnupghome) + bool(keyring) > 1:
        raise click.UsageError(
            "--use-embedded-key, --gnupghome and --keyring are mutually exclusive"
        )
    # TRO derives the .sig path from the stem and always reads <stem>.jsonld,
    # so any other name would verify a different file than the one given.
    if pathlib.Path(declaration).suffix != ".jsonld":
        raise click.BadParameter(
            f"expected a .jsonld declaration, got {declaration!r}",
            param_hint="DECLARATION",
        )
    tro = TRO(filepath=declaration)
    result = tro.verify_signature(
        use_embedded_key=use_embedded_key,
        gnupghome=gnupghome,
        keyring=keyring,
        fingerprints=fingerprints,
        trs_keys=trs_keys,
    )

    if result.key_missing and result.used_embedded_key:
        raise click.ClickException(
            "The public key embedded in the TRO (trov:publicKey) did not sign "
            f"it; the signing key is {result.fingerprint}."
        )
    if result.key_missing and result.keyring:
        raise click.ClickException(
            f"Signing key {result.fingerprint} is not in {result.keyring}."
        )
    if result.key_missing:
        raise click.ClickException(
            f"Signing key {result.fingerprint} is not in your keyring. Obtain "
            "the TRS's public key from a source you trust and import it with "
            "'gpg --import', or use --use-embedded-key to check only that the "
            "TRO is self-consistent."
        )
    if not result.valid:
        key = f" (key {result.fingerprint})" if result.fingerprint else ""
        raise click.ClickException(
            f"Signature verification failed: {result.status}{key}"
        )

    click.secho("Signature: OK", fg="green")
    click.echo(f"Signed by: {result.username}")
    click.echo(f"Key fingerprint: {result.fingerprint}")
    if result.fingerprint_matches:
        click.echo("Key confirmed by: the fingerprint you gave")
    if result.listed_status:
        click.echo(f"Key listed in: {trs_keys} ({result.listed_status})")
    if result.timestamp:
        click.echo(f"Timestamp: {result.timestamp.isoformat()}")
    if result.keyring:
        click.echo(f"Key found in: {result.keyring}")
    elif not result.used_embedded_key:
        click.echo(f"Key trust: {result.trust}")
    if not result.trusted and result.used_embedded_key:
        click.secho(
            "Warning: verified with the key embedded in the TRO; the key is "
            "attested only by the TRO itself.",
            fg="yellow",
            err=True,
        )
    elif not result.trusted:
        click.secho(
            "Warning: the signing key is in your keyring, but you have not "
            "certified it. Confirm its fingerprint against a source you "
            "trust, such as the TRS's website, then certify it with "
            f"'gpg --lsign-key {result.fingerprint}' or pass it with "
            "--fingerprint.",
            fg="yellow",
            err=True,
        )
    for warning in result.warnings:
        click.secho(f"Warning: {warning}", fg="yellow", err=True)
    if result.embedded_key_matches is False:
        click.secho(
            "Warning: the public key embedded in the TRO (trov:publicKey) is "
            "not the key that signed it.",
            fg="yellow",
            err=True,
        )


def _short_hash(hash_str):
    """Shorten ``"<algorithm>:<hex>"`` for display, keeping the algorithm whole."""
    if not hash_str:
        return "[dim]None[/dim]"
    algorithm, _, value = hash_str.partition(":")
    return f"{algorithm}:{value[:12]}..."


def _verification_key(ctx, tro):
    """Return ``key_for(arrangement_id)``, giving the HMAC key to verify with.

    The key is read only for an arrangement with keyed hashes.  If it cannot
    be read (an unreadable file, or two conflicting sources), that is an
    error only for an arrangement with files only the key can check (see
    ReplicationPackage.needs_key); others are checked through their unkeyed
    hashes, with a warning.
    """
    artifacts = {a.artifact_id: a for a in tro._model.composition.artifacts}
    state = {}

    def key_for(arrangement_id):
        arrangement = next(
            (a for a in tro._model.arrangements if a.arrangement_id == arrangement_id),
            None,
        )
        if arrangement is None:
            return None  # check_replication_package() reports it
        used = [
            artifacts[loc.artifact_id]
            for loc in arrangement.locations
            if loc.artifact_id in artifacts
        ]
        if not any(is_keyed(h.algorithm) for a in used for h in a.hashes):
            return None
        if not state:
            try:
                state["key"] = _hmac_key(ctx)
            except click.ClickException as e:
                state["error"] = e
        if "error" not in state:
            return state["key"]
        if any(ReplicationPackage.needs_key(a) for a in used):
            raise state["error"]
        if not state.get("warned"):
            click.secho(
                f"Warning: ignoring the HMAC key ({state['error'].format_message()}); "
                "checking unkeyed hashes only.",
                fg="yellow",
                err=True,
            )
            state["warned"] = True
        return None

    return key_for


@cli.command(
    help=(
        "Verify a replication package against the TRO. Exits 1 if the package "
        "does not match the arrangement given with --arrangement-id or, without "
        "it, any arrangement; exits 2 instead if the HMAC key (missing, "
        "unreadable or with another key id) is all that kept it from matching. "
        "To check hmac-sha256 hashes, pass the key with the global "
        "--hmac-key-file or --hmac-key (and --hmac-key-id), before "
        "'verify-package'."
    )
)
@click.argument("declaration", type=click.Path(exists=True), required=False)
# Optional only so that DECLARATION can be left out; the command checks it.
@click.argument(
    "package", type=click.Path(exists=True), required=False, metavar="PACKAGE"
)
@click.option(
    "--arrangement-id",
    "-a",
    type=click.STRING,
    required=False,
    help="ID of the arrangement to verify. If not provided all arrangements will be tried",
)
@click.option(
    "--subpath",
    "-s",
    type=click.STRING,
    required=False,
    help="Subpath within the package structure, e.g. if arrangement is stored in a subdirectory",
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    help="Show detailed information during verification",
)
@click.pass_context
def verify_package(ctx, declaration, package, arrangement_id, subpath, verbose):
    if package is None:
        # A single argument is the package; the declaration comes from
        # --declaration.
        declaration, package = None, declaration
    if package is None:
        raise click.MissingParameter(
            ctx=ctx, param_hint="'PACKAGE'", param_type="argument"
        )
    declaration = _resolve_declaration(ctx, declaration)
    subpath = subpath if subpath else None
    tro = TRO(filepath=declaration)
    if not arrangement_id:
        arrangements = [a["@id"] for a in tro.list_arrangements()]
    else:
        arrangements = [arrangement_id]

    key_for = _verification_key(ctx, tro)
    hmac_key_id = ctx.find_root().params.get("hmac_key_id")
    key_error = None
    matched = False
    blocked_by_key = False
    for arrangement in arrangements:
        msg = (
            f"Verifying that arrangement '{arrangement}' matches package contents "
            f"of '{package}"
        )
        if subpath:
            msg += f"::{subpath}"
        msg += "'"
        # Before the message, so a warning about the key gets its own line.
        try:
            hmac_key = key_for(arrangement)
        except click.ClickException as e:
            # This arrangement needs the key; the others are still checked
            # and the error is raised once they are.
            click.echo(msg, nl=False)
            click.secho(" ✗", fg="red")
            click.secho(f"  Not checked: {e.format_message()}", fg="yellow")
            key_error = e
            continue
        click.echo(msg, nl=False)
        result = tro.check_replication_package(
            arrangement, package, subpath, hmac_key, hmac_key_id
        )
        blocked_by_key = blocked_by_key or result.blocked_by_key
        extra = result.files_missing_in_arrangement  # in the package only
        mismatched = result.mismatched_hashes
        missing = result.files_missing_in_package  # in the arrangement only
        if result.is_valid:
            matched = True
            click.secho(" ✓", fg="green")
        else:
            click.secho(" ✗", fg="red")

        # Shown without --verbose: it is about how the check was run, not
        # about the package.
        for filepath, reason in result.files_unverifiable:
            click.secho(f"  Not checked: {filepath}: {reason}", fg="yellow")
        if result.files_wrong_key:
            click.secho(
                f"  Warning: {len(result.files_wrong_key)} file(s) match their "
                "unkeyed hashes but not their keyed ones; the HMAC key given is "
                "probably not the one the TRO was made with.",
                fg="yellow",
            )

        if extra and verbose:
            table = Table(
                title="[bold red]Extra Files Found[/bold red]", show_header=False
            )
            table.add_column("File", style="yellow")
            for e in extra:
                table.add_row(e)
            console.print(table)
            console.print()

        if mismatched and verbose:
            table = Table(title="[bold red]Mismatched Files Found[/bold red]")
            table.add_column("File", style="cyan")
            table.add_column("Expected Hash", style="green")
            table.add_column("Actual Hash", style="red")
            for filepath, expected_hash, actual_hash in mismatched:
                table.add_row(
                    filepath, _short_hash(expected_hash), _short_hash(actual_hash)
                )
            console.print(table)
            console.print()

        if missing and verbose:
            table = Table(
                title="[bold red]Missing Files Found[/bold red]", show_header=False
            )
            table.add_column("File", style="magenta")
            for m in missing:
                table.add_row(m)
            console.print(table)
            console.print()

    # With --arrangement-id that arrangement must match; without it, the
    # package is expected to match one of them.
    if not matched:
        if key_error is not None:
            raise key_error
        if blocked_by_key:
            raise click.UsageError(
                "Some files can only be checked with the HMAC key. Pass it "
                "with --hmac-key-file, --hmac-key or TRO_HMAC_KEY, and its "
                "--hmac-key-id if the TRO records one."
            )
        ctx.exit(1)


@cli.group(help="Manage arrangements in the TRO")
def arrangement():
    pass


@cli.group(help="Manage compositions in the TRO")
def composition():
    pass


@cli.group(help="Manage performances in the TRO")
def performance():
    pass


@cli.group(help="Manage TRO attributes: transparency claims about the TRO as a whole")
def attribute():
    pass


@composition.command(help="Get info about current composition")
@click.option("--verbose", "-v", is_flag=True, help="Show detailed information")
@click.pass_context
def info(ctx, verbose):
    tro = _load_existing_tro(ctx.parent.parent.params.get("declaration"))
    artifact_locs: dict = {}
    if verbose:
        for arr in tro._model.arrangements:
            for loc in arr.locations:
                artifact_locs.setdefault(loc.artifact_id, []).append(
                    {"@id": loc.location_id, "path": loc.path}
                )

    for artifact in tro._model.composition.artifacts:
        print(artifact.artifact_id)
        print(f"  - mimeType: {artifact.mime_type}")
        for h in artifact.hashes:
            print(f"  - {h}")
        if verbose:
            print("  - Arrangements:")
            for a in artifact_locs.get(artifact.artifact_id, []):
                print(f"    - {a['path']} (id={a['@id']})")


@arrangement.command(
    help="Compute an arrangement snapshot from a directory and save it to a file"
)
@click.option("--comment", "-m", type=click.STRING, required=False)
@click.option(
    "--ignore_dir",
    "-i",
    type=click.STRING,
    required=False,
    multiple=True,
    help="Directory name to exclude (repeatable). Defaults to .git; "
    "any -i replaces the default rather than adding to it.",
)
@click.option(
    "--output",
    "-o",
    type=click.Path(),
    required=True,
    help="Output snapshot file (.jsonld)",
)
@_hash_algorithm_option
@click.argument("directory", type=click.Path(exists=True))
@click.pass_context
def snapshot(ctx, directory, ignore_dir, comment, output, hash_algorithms):
    hasher = _hasher(ctx, hash_algorithms)
    composition = ArtifactComposition()
    arr = ArtifactArrangement.from_directory(
        directory=directory,
        composition=composition,
        arrangement_id="arrangement/0",
        comment=comment,
        ignore_dirs=list(ignore_dir) or None,
        hasher=hasher,
    )
    arr.save_snapshot(output, composition)
    click.echo(f"Snapshot saved to {output} ({len(arr.locations)} file(s))")


@arrangement.command(
    help="Add an arrangement to the TRO from a directory or a pre-computed snapshot"
)
@click.option("--comment", "-m", type=click.STRING, required=False)
@click.option(
    "--ignore_dir",
    "-i",
    type=click.STRING,
    required=False,
    multiple=True,
    help="Directory name to exclude (repeatable). Defaults to .git; "
    "any -i replaces the default rather than adding to it.",
)
@click.option(
    "--from-snapshot",
    type=click.Path(exists=True),
    required=False,
    help="Load arrangement from a pre-computed snapshot file instead of scanning a directory",
)
@_hash_algorithm_option
@click.argument("directory", type=click.Path(exists=True), required=False)
@click.pass_context
def add(ctx, directory, ignore_dir, comment, from_snapshot, hash_algorithms):
    if from_snapshot is None and directory is None:
        raise click.UsageError("Provide either DIRECTORY or --from-snapshot.")
    if from_snapshot is not None and directory is not None:
        raise click.UsageError("DIRECTORY and --from-snapshot are mutually exclusive.")
    if from_snapshot is not None and hash_algorithms:
        raise click.UsageError(
            "--hash-algorithm cannot be used with --from-snapshot; "
            "pass it to 'arrangement snapshot' instead."
        )
    hasher = _hasher(ctx, hash_algorithms) if directory is not None else None
    ctx = ctx.parent.parent
    declaration = ctx.params.get("declaration")
    gpg_fingerprint = ctx.params.get("gpg_fingerprint")
    gpg_passphrase = ctx.params.get("gpg_passphrase")
    profile = ctx.params.get("profile")
    tro_name = ctx.params.get("tro_name")
    tro_description = ctx.params.get("tro_description")
    tro_creator = ctx.params.get("tro_creator")
    tro_creator_type = ctx.params.get("tro_creator_type")
    extra_context = ctx.params.get("extra_context") or []
    tro = TRO(
        filepath=declaration,
        gpg_fingerprint=gpg_fingerprint,
        gpg_passphrase=gpg_passphrase,
        profile=profile,
        tro_creator=tro_creator,
        tro_creator_type=tro_creator_type,
        tro_name=tro_name,
        tro_description=tro_description,
        extra_context=extra_context or None,
    )
    # Hashes that cannot be compared with the composition, or that conflict
    # with it (e.g. a different HMAC key), are refused; nothing is saved.
    if from_snapshot:
        tro.add_arrangement_from_snapshot(from_snapshot, comment=comment)
    else:
        tro.add_arrangement(
            directory,
            ignore_dirs=list(ignore_dir) or None,
            comment=comment,
            hasher=hasher,
        )
    tro.save()


def _load_existing_tro(declaration, **kwargs):
    """Load the declaration a command needs, refusing to invent an empty one."""
    if declaration is None:
        raise click.UsageError(
            "--declaration is required. It is a global option, so it goes "
            "before the command: tro-utils --declaration FILE COMMAND ..."
        )
    tro = TRO(filepath=declaration, **kwargs)
    if not pathlib.Path(tro.tro_filename).exists():
        raise click.ClickException(
            f"Declaration file '{tro.tro_filename}' does not exist."
        )
    return tro


@arrangement.command(name="list", help="List available arrangements in the TRO")
@click.option("--verbose", "-v", is_flag=True, help="Show detailed information")
@click.pass_context
def list_arrangement(ctx, verbose):
    tro = _load_existing_tro(ctx.parent.parent.params.get("declaration"))
    for a in tro.list_arrangements():
        print(f"Arrangement(id={a['@id']}): {a['rdfs:comment']}")
        if verbose:
            print("  - Composition:")
            for c in a["trov:hasArtifactLocation"]:
                print(f"    - {c['trov:path']}")


@cli.command(help="Sign the TRO")
@click.pass_context
def sign(ctx):
    declaration = ctx.parent.params.get("declaration")
    gpg_fingerprint = ctx.parent.params.get("gpg_fingerprint")
    gpg_passphrase = ctx.parent.params.get("gpg_passphrase")
    profile = ctx.parent.params.get("profile")
    tro = _load_existing_tro(
        declaration,
        gpg_fingerprint=gpg_fingerprint,
        gpg_passphrase=gpg_passphrase,
        profile=profile,
    )
    # Saves the declaration before signing it, so a rule it breaks is
    # reported here too.
    tro.request_timestamp()


@cli.command(help="Generate a report of the TRO", name="report")
@click.option(
    "--template",
    "-t",
    type=StringOrPath(_TEMPLATES),
    required=True,
    help=f"Template file or one of the following: {', '.join(_TEMPLATES.keys())}",
)
@click.option(
    "--output", "-o", type=click.Path(), required=True, help="Output file in Markdown"
)
@click.pass_context
def generate_report(ctx, template, output):
    declaration = ctx.parent.params.get("declaration")
    if template in _TEMPLATES:
        template = pathlib.Path(__file__).parent / _TEMPLATES[template]["filename"]
        template = str(template.resolve())
    tro = _load_existing_tro(declaration)
    tro.generate_report(template, output)


@performance.command(help="Add performance to the TRO", name="add")
@click.option(
    "--comment",
    "-m",
    type=click.STRING,
    required=False,
    help="Description of the performance",
)
@click.option(
    "--start",
    "-s",
    type=click.DateTime(formats=_DATETIME_FORMATS),
    required=False,
    help="Start time of the performance (local time assumed if no UTC offset given)",
)
@click.option(
    "--end",
    "-e",
    type=click.DateTime(formats=_DATETIME_FORMATS),
    required=False,
    help="End time of the performance (local time assumed if no UTC offset given)",
)
@click.option(
    "--attribute",
    "-a",
    type=click.STRING,
    required=False,
    multiple=True,
    callback=_parse_attribute_values,
    help=(
        "Transparency attribute claimed for the performance: TYPE or "
        "TYPE=CAPABILITY_ID, naming the TRS capability that warrants it. "
        f"TYPE is one TROV defines ({', '.join(TRPAttribute.values)}), "
        "warranted by default by the TRS capability of the type TROV pairs "
        "with it, or one the TRS declares under trov:customTerm as a "
        "subclass of trov:TRPAttributeType, which needs CAPABILITY_ID. "
        "May be repeated."
    ),
)
@click.option(
    "--accessed",
    "-A",
    type=click.STRING,
    required=False,
    multiple=True,
    help="Accessed arrangement: ARRANGEMENT_ID or ARRANGEMENT_ID:MOUNT_PATH. May be repeated.",
)
@click.option(
    "--modified",
    "-M",
    type=click.STRING,
    required=False,
    multiple=True,
    help="Modified arrangement: ARRANGEMENT_ID or ARRANGEMENT_ID:MOUNT_PATH. May be repeated.",
)
@click.option(
    "--procedure",
    "-p",
    type=click.STRING,
    required=False,
    help=(
        "@id of the TRS operating procedure the performance followed; the "
        "TRS must declare it under trov:hasOperatingProcedure."
    ),
)
@click.option(
    # No -c: that is the global --extra-context, and taking it here would
    # record what was meant as context as the command.
    "--command",
    type=click.STRING,
    required=False,
    help="The command that started the performance, as one string.",
)
@click.pass_context
def performance_add(
    ctx, comment, start, end, attribute, accessed, modified, procedure, command
):
    ctx = ctx.parent.parent
    declaration = ctx.params.get("declaration")
    gpg_fingerprint = ctx.params.get("gpg_fingerprint")
    gpg_passphrase = ctx.params.get("gpg_passphrase")
    profile = ctx.params.get("profile")
    extra_context = ctx.params.get("extra_context") or []
    tro = TRO(
        filepath=declaration,
        gpg_fingerprint=gpg_fingerprint,
        gpg_passphrase=gpg_passphrase,
        profile=profile,
        extra_context=extra_context or None,
    )
    tro.add_performance(
        start,
        end,
        comment=comment,
        accessed_arrangement=[_parse_arrangement_ref(v) for v in accessed] or None,
        modified_arrangement=[_parse_arrangement_ref(v) for v in modified] or None,
        attrs=attribute,
        procedure=procedure,
        command=command,
    )
    tro.save()


@performance.command(name="list", help="List performances recorded in the TRO")
@click.option("--verbose", "-v", is_flag=True, help="Show detailed information")
@click.pass_context
def list_performance(ctx, verbose):
    tro = _load_existing_tro(ctx.parent.parent.params.get("declaration"))
    for p in tro.list_performances():
        print(f"Performance(id={p['@id']}): {p.get('rdfs:comment', '')}")
        if not verbose:
            continue
        print(f"  - Started: {p.get('trov:startedAtTime', 'n/a')}")
        print(f"  - Ended: {p.get('trov:endedAtTime', 'n/a')}")
        # As the model reads them: one that is malformed is not shown.
        procedure = reference_id(p.get("trov:procedure"))
        if procedure is not None:
            print(f"  - Procedure: {procedure}")
        if isinstance(p.get("trov:command"), str):
            print(f"  - Command: {p['trov:command']}")
        for label, key in (
            ("Accessed", "trov:accessedArrangement"),
            ("Contributed to", "trov:contributedToArrangement"),
        ):
            bindings = p.get(key, [])
            if not bindings:
                continue
            print(f"  - {label}:")
            for b in bindings:
                path = b.get("trov:boundTo")
                suffix = f" (bound to {path})" if path else ""
                print(f"    - {b['trov:arrangement']['@id']}{suffix}")
        attributes = p["trov:hasPerformanceAttribute"]
        if attributes:
            print("  - Attributes:")
            for attr in attributes:
                print(f"    - {compact_trov(attr['@type'])}")


@attribute.command(name="add", help="Add an attribute to the TRO")
@click.argument("attribute_type", type=click.Choice(TROAttributeType.values))
@click.option(
    "--warranted-by",
    "-w",
    type=click.STRING,
    required=False,
    multiple=True,
    help=(
        "@id of what warrants the claim. One must be a TRS capability of the "
        "type TROV pairs with ATTRIBUTE_TYPE or, for "
        "trov:IdentifiesAllInputData, a performance attribute; others may be "
        "resources outside the declaration. May be repeated. Default: the "
        "TRS capability of the paired type; trov:IdentifiesAllInputData has "
        "none."
    ),
)
@click.pass_context
def attribute_add(ctx, attribute_type, warranted_by):
    ctx = ctx.parent.parent
    # An attribute is warranted by what the declaration already records, so
    # it is never the start of a new one.
    tro = _load_existing_tro(
        ctx.params.get("declaration"),
        extra_context=ctx.params.get("extra_context") or None,
    )
    tro.add_attribute(attribute_type, warranted_by=list(warranted_by) or None)
    tro.save()


@attribute.command(name="list", help="List the attributes recorded for the TRO")
@click.pass_context
def list_attribute(ctx):
    tro = _load_existing_tro(ctx.parent.parent.params.get("declaration"))
    for a in tro.list_attributes():
        warrants = ", ".join(w["@id"] for w in a["trov:warrantedBy"])
        print(
            f"Attribute(id={a['@id']}): {compact_trov(a['@type'])} "
            f"(warranted by {warrants})"
        )


if __name__ == "__main__":
    sys.exit(cli())  # pragma: no cover
