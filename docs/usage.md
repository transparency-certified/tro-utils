# Usage

## CLI

The `tro-utils` command-line tool is the primary interface for managing TROs.

### Global options

These options (or equivalent environment variables) apply to every command. They go right after
`tro-utils`, before the command name, which is why the synopses below start with
`tro-utils [GLOBAL OPTIONS]`:

```bash
tro-utils --hmac-key-file org.key verify-package my.jsonld package/   # works
tro-utils verify-package --hmac-key-file org.key my.jsonld package/   # Error: --hmac-key-file is a global option
```

Setting the environment variable instead (e.g. `TRO_HMAC_KEY_FILE`) works with any command.

| Option | Env var | Description |
|---|---|---|
| `--declaration PATH` | | Path to the `.jsonld` TRO file |
| `--profile PATH` | `TRS_PROFILE` | Path to the TRS profile JSON |
| `--gpg-fingerprint KEY` | `GPG_FINGERPRINT` | GPG key fingerprint for signing |
| `--gpg-passphrase PASS` | `GPG_PASSPHRASE` | GPG key passphrase |
| `--tro-creator TEXT` | `TRO_CREATOR` | Creator name for a new TRO; defaults to the TRS that assembled it, which `schema:creator` then references by `@id`, since `trov:wasAssembledBy` already defines it |
| `--tro-creator-type [person\|organization]` | `TRO_CREATOR_TYPE` | Whether `--tro-creator` names a `schema:Person` or a `schema:Organization` (default: `organization`) |
| `--tro-name TEXT` | | Name field for a new TRO |
| `--tro-description TEXT` | | Description field for a new TRO |
| `--hmac-key-file PATH` | `TRO_HMAC_KEY_FILE` | Secret key for `hmac-sha256` hashes, read as raw bytes (a trailing newline is part of the key) |
| `--hmac-key TEXT` | `TRO_HMAC_KEY` | Secret key for `hmac-sha256` hashes, as UTF-8 text |
| `--hmac-key-id TEXT` | `TRO_HMAC_KEY_ID` | Name of the HMAC key, recorded as `trov:hashKeyId` |

### The TRS profile

`--profile` points at a JSON file describing the Trusted Research System that
assembled the TRO. Its `@id` identifies the TRS and must be either an absolute
IRI or a compact IRI whose prefix is not `trov`, so that the same TRS carries
the same identifier in every declaration that mentions it:

```json
{
  "@id": "https://wholetale.org/",
  "schema:name": "Whole Tale",
  "schema:description": "A trusted research system",
  "schema:url": "https://wholetale.org/",
  "schema:email": "admin@wholetale.org",
  "schema:owner": {
    "@id": "https://orcid.org/0000-0002-1825-0097",
    "@type": "schema:Person",
    "schema:name": "Some Operator"
  },
  "trov:hasCapability": [
    {
      "@id": "https://wholetale.org/capability/internet-isolation",
      "@type": "trov:CanProvideInternetIsolation"
    },
    {
      "@id": "https://wholetale.org/capability/code-included",
      "@type": "trov:CanEnsureCodeIncludedInTROPackage"
    }
  ]
}
```

A capability is identified by the `@id` of its `trov:hasCapability` entry, and
that is what `trov:warrantedBy` points at from every performance attribute
claiming it. The capability belongs to the TRS and is shared across TROs, so
its `@id` is required, and must be a full URL the TRS controls, as above, or a
compact IRI that expands to one. It must not be a TROV term, such as
`trov:CanProvideInternetIsolation`: that names the vocabulary's class, and a
capability with it as its `@id` would be the same RDF node as the class. A
relative id such as `trs/capability/1` is rejected too, as is an `@id` two
capabilities share: in RDF they would be one node of both types.
Any other key on a capability, such as an `rdfs:label` or an `rdfs:seeAlso`
link to the TRS's own description of how it provides the capability, is
written into the declaration as given. A JSON-LD keyword such as
`@context` or `@reverse`, `rdf:type`, or a TROV term is refused: each would
change what the capability is, or say something about another node.

The TRS is a `schema:Organization`, so schema.org properties describe it.
`schema:name` and `schema:description` map onto typed fields; every other key,
schema.org or vendor-specific, is carried through to the declaration verbatim.
The exceptions, refused when the profile loads, are a JSON-LD keyword such as
`@context` or `@reverse`, `rdf:type`, a TROV term other than the TRS
properties described here, and another spelling of `schema:name` or
`schema:description`. Keys are checked by what they mean, not how they are
spelled, and so are the keys of a node nested in a value, such as a
`schema:owner` person: it may have an `@id` and an `@type`, but no other
keyword, `rdf:type` or TROV term. A language-tagged or typed value
(`{"@value": ..., "@language": "en"}`) and an `@list` or `@set` are fine. A
nested node with an `@id` and other keys describes the node it names, so its
`@id` may be anyone's, such as an owner's ORCID, but not one of the
declaration's own nodes (the TRS, a capability, procedure or custom term) nor
a term of rdf, rdfs, schema.org or TROV; refer to those by an `@id` alone. That includes `trov:name`, `trov:description`,
`trov:owner`, `trov:contact` and `trov:url`, which profiles written before
0.5.0 used: write `schema:name`, `schema:description`, `schema:owner`,
`schema:email` and `schema:url`. The same rule covers the other keys of an
operating procedure and of a `trov:customTerm` entry, which may also give an
`@type`, such as `rdfs:Class`: a name or a list of names, none of them a
keyword or a TROV class. The profile's own `@type` may be left out, as it
usually is, or be `trov:TrustedResearchSystem`, `schema:Organization` or both,
which is what is written; any other is refused. A profile's problems, those of
its capabilities, procedures and custom terms included, are reported together.

A profile may also declare the operating procedures the TRS follows, which a
performance can then name with `performance add --procedure`:

```json
"trov:hasOperatingProcedure": [
  {
    "@id": "https://wholetale.org/procedures/isolated-run",
    "@type": "trov:OperatingProcedure",
    "rdfs:label": "Isolated run",
    "rdfs:comment": "Runs the command in a container with no network.",
    "rdfs:seeAlso": { "@id": "https://docs.wholetale.org/isolated-run" }
  }
]
```

Like a capability, a procedure belongs to the TRS, so its `@id` is required and
must be an absolute IRI, or a compact IRI whose prefix is not `trov`, and not a
TROV term written in full; no two procedures may share one. `@type` may be
omitted; if given, it must be `trov:OperatingProcedure`. `rdfs:label` and
`rdfs:comment` are one string each, and `rdfs:seeAlso` one reference. A profile
breaking any of this is refused when it loads.

A capability's `@type` is usually one TROV defines. A TRS that enforces
something TROV has no term for may use a type of its own, under a prefix for a
namespace it owns, if it declares the type under `trov:customTerm` as a
subclass of `trov:TRSCapabilityType`. The same goes for a performance attribute
type, as a subclass of `trov:TRPAttributeType` (see the
[TROV Extension Guide](https://transparency-certified.github.io/trace-specification/docs/trov-extension-guide.html)):

```json
"trov:hasCapability": [
  {
    "@id": "https://wholetale.org/capability/audit-logging",
    "@type": "mytrs:CanProvideAuditLogging"
  }
],
"trov:customTerm": [
  {
    "@id": "mytrs:CanProvideAuditLogging",
    "rdfs:subClassOf": { "@id": "trov:TRSCapabilityType" }
  },
  {
    "@id": "mytrs:AuditLogging",
    "rdfs:subClassOf": { "@id": "trov:TRPAttributeType" }
  }
]
```

Each entry's `@id` must be an absolute IRI or a compact IRI outside TROV, and
its `rdfs:subClassOf` one reference to one of those two classes; no two entries
may share an `@id`. A type is matched against the entries as written, so
`mytrs:CanProvideAuditLogging` does not declare the same type written in full.
Map the prefix with the global `--extra-context mytrs=https://example.org/mytrs#`.
As tro-checks requires, the extra context only maps prefixes to namespaces:
absolute IRIs ending in `#` or `/`. `rdf`, `rdfs`, `schema` and `trov` keep
their namespaces, and no other prefix may stand for one of them or part of one
(`w3=http://www.w3.org/`).
Every capability needs its own `@id`, a custom-typed one included: named by its
type, it would be the same node as the type's entry here.
A profile with an undeclared custom capability type is refused when it loads,
and a declaration with an undeclared custom capability or performance attribute
type loads but cannot be saved. TRO attribute types stay TROV's own: the
specification gives no way to declare a custom one, and a declaration with
one loads but cannot be saved.

A profile may also say what the TRS does not claim, with `trov:disclaimer`, and
what it does not enforce or record, with `trov:limitation`. Both are shown in
the report:

```json
"trov:disclaimer": "Whole Tale does not assert that the analysis is correct, only that it ran as recorded.",
"trov:limitation": ["GPU access is not recorded", "The clock is not isolated"]
```

The disclaimer is one string. The limitations are an array of strings, one per
limitation, even when there is only one. TROV defines both, but the TRACE
Specification does not describe them yet (see
[trace-specification#55](https://github.com/transparency-certified/trace-specification/issues/55)),
so tro-utils follows tro-checks, which refuses a bare string for
`trov:limitation` and a language-tagged `{"@value": ..., "@language": ...}` in
either. tro-utils also refuses a blank disclaimer, an empty array, and a blank
or repeated limitation: a TRS with nothing to state leaves the property out.
Either may be written as a `trov:` name or as a full IRI, but not both, and not
under another TROV version's namespace. A profile breaking any of this is
refused when it loads, and a declaration that does loads but cannot be saved.
A `null` value is dropped, in a profile or a declaration, as JSON-LD ignores a
property whose value is `null`.

A bare relative reference such as `"trs"` does not qualify — it resolves
against whichever document happens to contain it — and is rejected rather than
silently replaced. When the profile states no `@id`, its `schema:url` is used if
it qualifies, and otherwise the TRS is recorded as
`https://w3id.org/trace/tro-utils#unidentified-trs`.

Declarations written before this rule carry `"@id": "trs"`. They still load, but
saving one raises until its TRS identifier is corrected:

```python
tro = TransparentResearchObject.load("old.jsonld")
tro.trs.trs_id = "https://wholetale.org/"
tro.save("old.jsonld")
```

Whatever identifier the TRS ends up with is also what `trov:wasConductedBy` and
the default `schema:creator` reference; a creator copied from the TRS in an old
declaration follows the corrected identifier.

### Commands

```
tro-utils [GLOBAL OPTIONS] verify-timestamp <declaration>
```
Verifies the RFC 3161 timestamp on the TRO against the declaration and `.sig`
as stored on disk. FreeTSA's certificates ship with tro-utils, so nothing is
downloaded, and they are checked as of the time in the timestamp: a timestamp
stays valid after FreeTSA replaces the certificate that signed it, or the
certificate expires. That time is FreeTSA's word, and revocation is not
checked, so this relies on FreeTSA keeping every key it has used private:
whoever obtained a retired key could make timestamps dated while its
certificate was valid. Checking a timestamp as of its own time needs OpenSSL
1.1.1 or later; LibreSSL, which macOS ships as `openssl`, checks it as of
now, so a timestamp whose certificate has expired fails there.

```
tro-utils [GLOBAL OPTIONS] verify-signature <declaration> [--gnupghome DIR | --keyring FILE | --use-embedded-key] [--fingerprint FPR ...] [--trs-keys FILE]
```
Verifies the TRS's GPG signature against the declaration as stored on disk.
How a TRS key comes to be trusted (the TRS's website, a registry, a fingerprint
published by a journal) is up to you, so tro-utils does not trust the
`trov:publicKey` embedded in the TRO. Where the key is looked up:

- By default, in your keyring (or in `--gnupghome`). If the key is missing, the
  command fails and prints its fingerprint; GnuPG is not allowed to fetch it by
  itself. If the key is in your keyring but you have not certified it
  (`gpg --lsign-key`), the command warns.
- `--keyring FILE`: only in a key file you obtained from the TRS, armored
  (`.asc`) or binary (`.gpg`). Your own keyring is neither used nor changed.
- `--use-embedded-key`: in the key embedded in the TRO, which on its own only
  shows that the TRO is self-consistent, not who signed it.

`--fingerprint` gives the fingerprint the signing key must have, as the TRS
publishes it (spaces are ignored; it can be given more than once, e.g. across
a key change). A signature by any other key fails. With a fingerprint you
trust, even `--use-embedded-key` is a sound check, e.g. for a SIVACOR TRO:

```
tro-utils verify-signature tro/tro-<id>.jsonld --use-embedded-key \
    --fingerprint "F7DB 4853 9F20 7AD4 612D C408 D8BB 2071 862A FF4A"
```

`--trs-keys FILE` goes further: it reads a key list saying which keys a TRS
signed with and when, as JSON, or as YAML if the file ends in `.yaml`/`.yml`.
The key is judged at the time of the TRO's trusted timestamp (the `.tsr`, which
is verified too), not by its current OpenPGP state, so a TRO signed before a
key was retired, or before it was compromised, still verifies. Unless
`--keyring` or `--gnupghome` is given, the key embedded in the TRO is used,
since the list vouches for its fingerprint.

```yaml
format: https://w3id.org/trace/trs-keys/v1
updated: 2026-11-16T00:00:00Z
systems:
  - ids: [https://sivacor.org/]   # every @id the TRS has used in trov:wasAssembledBy
    name: SIVACOR
    keys:
      - fingerprint: F7DB 4853 9F20 7AD4 612D C408 D8BB 2071 862A FF4A
        valid_from: 2025-11-13      # a bare date is midnight UTC
        status: current             # or retired (needs valid_until),
                                    # or compromised (needs compromised_since)
```

The signature fails if the list has no entry for the TRO's TRS, if the signing
key is not listed for it, if the timestamp falls outside the key's
`valid_from`..`valid_until`, or if it is at or after `compromised_since`. A
key compromised only after the timestamp passes with a warning. Without a
`.tsr`, only a `current` key passes, with a warning.

```
tro-utils [GLOBAL OPTIONS] verify-package <declaration> <package> [-a ARRANGEMENT] [-s SUBPATH] [-v]
```
Verifies a replication package (directory or `.zip`) against the hashes stored in an arrangement.
With `-a`, the command exits with status 1 unless the package matches that arrangement; without it,
every arrangement is tried and the command exits with status 1 unless at least one matches. It exits
with status 2 instead when the HMAC key (missing, unreadable, or under another key id) is all that
kept the package from matching.
Every hash that can be recomputed is checked; `hmac-sha256` hashes only when the HMAC key is given
(see [Keyed hashes](#keyed-hashes-hmac-sha256)).

```
tro-utils [GLOBAL OPTIONS] arrangement add <directory> [-m COMMENT] [-i IGNORE] [-a ALGORITHM ...]
tro-utils [GLOBAL OPTIONS] arrangement add --from-snapshot <snapshot.jsonld> [-m COMMENT]
tro-utils [GLOBAL OPTIONS] arrangement snapshot <directory> -o <snapshot.jsonld> [-m COMMENT] [-i IGNORE] [-a ALGORITHM ...]
tro-utils [GLOBAL OPTIONS] arrangement list [-v]
```
Adds a directory snapshot as a new arrangement, lists existing arrangements, or computes a
reusable arrangement snapshot file without a TRO (see [Arrangement snapshots](#arrangement-snapshots)).
`-a/--hash-algorithm` picks the algorithms files are hashed with (default: `sha256`); see
[Keyed hashes](#keyed-hashes-hmac-sha256).

```
tro-utils [GLOBAL OPTIONS] composition info [-v]
```
Shows artifacts in the current composition with their MIME type and hash.

```
tro-utils [GLOBAL OPTIONS] performance add [-m COMMENT] [-s START] [-e END] [-a TYPE[=CAPABILITY_ID]] [-A ACCESSED] [-M CONTRIBUTED] [-p PROCEDURE] [--command COMMAND]
tro-utils [GLOBAL OPTIONS] performance list [-v]
```
`add` records a `TrustedResearchPerformance` entry in the TRO; `list` lists the recorded
performances.
`-a` claims a performance attribute, and may be repeated. Given as a TROV type, such as
`-a trov:InternetIsolation`, it is warranted by the TRS capability of the type TROV pairs
with it. Given as `TYPE=CAPABILITY_ID`, it is warranted by that capability. A type the TRS
declares under `trov:customTerm` (see [The TRS profile](#the-trs-profile)) needs this
form, as TROV pairs it with no capability:

```bash
tro-utils --declaration my.jsonld performance add \
  -m "Processing run" \
  -a trov:InternetIsolation \
  -a mytrs:AuditLogging=https://wholetale.org/capability/audit-logging
```

`-p` records, as `trov:procedure`, the `@id` of the operating procedure the performance
followed, which the TRS must declare under `trov:hasOperatingProcedure`. `--command` records, as
`trov:command`, the command that started the performance, as one string. It has no
short form: `-c` is the global `--extra-context`.

```bash
tro-utils --declaration my.jsonld performance add \
  -m "Processing run" \
  -p https://wholetale.org/procedures/isolated-run \
  --command "python run.py --seed 1"
```

`-A` and `-M` can be repeated to reference multiple input or output arrangements:

```bash
tro-utils --declaration my.jsonld performance add \
  -m "Processing run" \
  -A arrangement/0 -A arrangement/1 \
  -M arrangement/2
```

`performance list` prints one line per performance; `-v` adds the start and end times, the
procedure and command, the accessed and contributed arrangements (with their mount paths,
if bound), and the performance attributes:

```
$ tro-utils --declaration my.jsonld performance list -v
Performance(id=trp/0): Processing run
  - Started: 2024-03-01T09:22:01+00:00
  - Ended: 2024-03-02T10:00:11+00:00
  - Procedure: https://wholetale.org/procedures/isolated-run
  - Command: python run.py --seed 1
  - Accessed:
    - arrangement/0 (bound to /mnt/input)
  - Contributed to:
    - arrangement/1
  - Attributes:
    - trov:InternetIsolation
```

```
tro-utils [GLOBAL OPTIONS] attribute add ATTRIBUTE_TYPE [-w WARRANT ...]
tro-utils [GLOBAL OPTIONS] attribute list
```
`add` records a TRO attribute, a transparency claim about the TRO as a whole, under
`trov:hasAttribute`, warranted as TROV says for its type. `trov:IdentifiesAllInputData` is
warranted by attributes of the TRO's performances; every other type by a TRS capability of
the type TROV pairs with it (see [Enums](#enums)). `-w` gives the `@id` of each warrant, and
can be repeated. Without `-w`, the attribute is warranted by the TRS capability of the
paired type, which the TRS must declare; `trov:IdentifiesAllInputData` has no default, so
it needs `-w`.

One of the warrants must be the one TROV names. Others may stand alongside it when TROV
says nothing about them — a resource outside the declaration named by an absolute IRI,
or a capability or performance attribute of the TRS's own type — but a warrant TROV rules
out, such as a `trov:CanExcludeOutputs` capability for `trov:InputsExcluded`, is refused.
Each warrant is recorded as given, and must match the `@id` of what it names exactly.

```bash
tro-utils --declaration my.jsonld attribute add trov:CodeIncludedInTROPackage
tro-utils --declaration my.jsonld attribute add trov:IdentifiesAllInputData \
  -w trp/0/attribute/0
```

`list` prints one line per attribute, with its warrants:

```
$ tro-utils --declaration my.jsonld attribute list
Attribute(id=tro/attribute/0): trov:CodeIncludedInTROPackage (warranted by https://wholetale.org/capability/code-included)
Attribute(id=tro/attribute/1): trov:IdentifiesAllInputData (warranted by trp/0/attribute/0)
```

```
tro-utils [GLOBAL OPTIONS] sign
```
Records the signing key's public half as `trov:publicKey`, and `trov:GPGSigning` as
`trov:signingMechanism`, in the declaration, saves the declaration, GPG-signs it
into a `.sig` file, and timestamps both into a `.tsr` file.
This is the only command that needs a GPG key.

```
tro-utils [GLOBAL OPTIONS] report -t TEMPLATE -o OUTPUT
```
Renders a Jinja2 report template with an embedded workflow diagram.

Text the TRS supplies (procedure labels, the disclaimer, limitations, commands) could
otherwise break the Markdown it lands in, so templates are rendered with four extra filters:
`md` escapes text so it shows as written, `cell` makes a value safe for a table cell (one
line, `|` escaped), `code` writes it as a code span in a table cell, and `link_target` makes
it safe as a `<...>` link destination. The bundled `tro_utils/default.jinja2` shows their use.
A template using them renders only through `tro-utils report` or `TRO.generate_report`.

---

## Arrangement snapshots

Scanning a large directory is expensive. `arrangement snapshot` decouples the scan from the TRO
creation step: compute the snapshot once and reuse it across multiple TROs or workflow runs.

### Compute a snapshot (no TRO required)

```bash
tro-utils arrangement snapshot /mnt/large-dataset \
  -m "Reference dataset v1.2" \
  -o dataset-v1.2.jsonld
```

This produces a self-contained JSON-LD file that records every file path and its SHA-256 hash,
along with the MIME type of each artifact. No TRO declaration file is needed.

### Reuse a snapshot when building a TRO

```bash
# Use the pre-computed snapshot instead of re-scanning
tro-utils --declaration my.jsonld arrangement add --from-snapshot dataset-v1.2.jsonld

# Optionally override the comment stored in the snapshot
tro-utils --declaration my.jsonld arrangement add \
  --from-snapshot dataset-v1.2.jsonld \
  -m "Static data mount"
```

Artifacts already present in the TRO composition are matched by content hash — no duplicates are
ever inserted, even if the same file appears in multiple snapshots or live arrangements.

---

## Keyed hashes (`hmac-sha256`)

A plain hash of a small or predictable file (an ID list, a short config) can be reversed by
guessing its content. When a TRO covers restricted data, hash its arrangements with
`hmac-sha256` instead: the hash depends on a secret key that stays with the organization and is
never written to the TRO. Repeat `-a` to record several hashes per file.

The usual pattern hashes every arrangement with `hmac-sha256`, so files can still be compared
across arrangements, and adds `sha256` to the final arrangement — after restricted data has been
removed — so that anyone can verify the published package:

```bash
export TRO_HMAC_KEY_FILE=/secure/tro-hmac.key TRO_HMAC_KEY_ID=org-key-2026

tro-utils --declaration my.jsonld arrangement add -a hmac-sha256 -m "Inputs" workdir/
# ... run the computation, remove restricted data ...
tro-utils --declaration my.jsonld arrangement add -a hmac-sha256 -a sha256 -m "Final" workdir/
```

An artifact gets one `trov:hash` entry per algorithm, and an artifact that appears in several
arrangements collects the hashes of all of them; files are matched across arrangements by the
algorithms they share. `--hmac-key-id` is recorded as `trov:hashKeyId` so verifiers know which
key to ask for. The composition fingerprint covers every hash value.

Two safeguards keep one file from being recorded as two artifacts:

- An arrangement must share at least one algorithm (and key id, for `hmac-sha256`) with every
  artifact already in the TRO. Adding a `sha256`-only TRO's directory again with only
  `-a hmac-sha256` is refused, as the two could not be told apart.
- A file whose `sha256` matches an artifact but whose `hmac-sha256` does not was hashed with a
  different key under the same key id; that is refused too.

`verify-package` checks every hash it can recompute. Without the key, the final arrangement is
still verified through its `sha256` hashes. Files with no hash that can be recomputed (only keyed
hashes and no key, an algorithm tro-utils does not implement such as `blake3`, or a symlink) are
listed as not checked, with the reason, while the rest of the arrangement is still verified. With
`TRO_HMAC_KEY_FILE` (and `TRO_HMAC_KEY_ID`, if one was recorded) set, the keyed hashes are checked
too:

```bash
tro-utils --hmac-key-file /secure/tro-hmac.key --hmac-key-id org-key-2026 \
  verify-package my.jsonld package/
```

Files in the package but not in the arrangement are listed as extra, by path only, with or
without the key.

If a file's `sha256` matches but its `hmac-sha256` does not, the content is as recorded and the key
given is the wrong one: the file passes, and `verify-package` warns about the key. A file with only
an `hmac-sha256` cannot be told apart from changed content, so with a wrong key it fails.

A key given on the command line takes precedence over one in the environment, and the key is read
only by commands that need it. An empty key is refused. If the key cannot be read, `verify-package`
still checks arrangements whose files all have unkeyed hashes, with a warning. Arrangements that
need the key are reported as not checked and the remaining ones are still verified; if none of the
checked arrangements matched, the command exits with the error (status 2). A file needs the key when
it has a keyed hash and no unkeyed one tro-utils can compute, e.g. `hmac-sha256` with `blake3`.

In the Python API, `get_arrangement_path_hash_map()` maps each path to its `sha256` (comparable with
`TRO.sha256_for_file()`), or to `None` for files that have only keyed hashes.

---

## Multiple accessed / contributed arrangements

A `TrustedResearchPerformance` can reference more than one input (accessed) or output (contributed)
arrangement. This models workflows that merge several data sources or produce several outputs.

### CLI

Repeat `-A` / `-M` as many times as needed:

```bash
tro-utils --declaration my.jsonld performance add \
  -m "Merge and process" \
  -A arrangement/0 \
  -A arrangement/1 \
  -M arrangement/2
```

When a single arrangement is provided the JSON-LD value is a plain object; when multiple are
provided it becomes a list — both forms are handled transparently on load.

### Python API

```python
tro.add_performance(
    start_time=start,
    end_time=end,
    comment="Merge and process",
    accessed_arrangement=["arrangement/0", "arrangement/1"],  # list accepted
    modified_arrangement="arrangement/2",                     # single string also accepted
    attrs=[TRPAttribute.NET_ISOLATION],
)
```

The `accessed_arrangement` and `modified_arrangement` parameters accept a single `str`,
a `(arrangement_id, mount_path)` tuple, a list of either, or `None`.

---

## Mount paths and `ArrangementBinding`

The same arrangement can be mounted at different paths in different performances (e.g.
`/input` in one run and `/output` in another).  To represent this unambiguously in RDF,
each reference is wrapped in an intermediate `trov:ArrangementBinding` object that ties the
arrangement, the mount path, and the performance together.

```json
"trov:accessedArrangement": [
  {
    "@id": "trp/0/binding/0",
    "@type": "trov:ArrangementBinding",
    "trov:arrangement": { "@id": "arrangement/0" },
    "trov:boundTo": "/mnt/input"
  }
]
```

Binding IDs are generated automatically when you call `add_performance`.
The `boundTo` field is optional — omit it when the path is not meaningful.

### CLI — `ARRANGEMENT_ID:MOUNT_PATH` syntax

Supply a mount path by separating the arrangement ID and path with `:`:

```bash
tro-utils --declaration my.jsonld performance add \
  --start 2024-01-01T10:00:00 \
  --end   2024-01-01T11:00:00 \
  -A arrangement/0:/mnt/input \
  -A arrangement/1 \
  -M arrangement/2:/mnt/output
```

Entries without a `:` are plain arrangement IDs (no mount path recorded).  The two forms
can be mixed freely in a single command.

### Python API

`add_performance` accepts each arrangement as either a plain `str` (no mount path)
or a `(arrangement_id, mount_path)` tuple:

```python
tro.add_performance(
    start_time=start,
    end_time=end,
    comment="Containerised run",
    accessed_arrangement=[
        ("arrangement/0", "/mnt/input"),  # tuple: (id, boundTo path)
        "arrangement/1",                  # plain string: no path
    ],
    modified_arrangement=("arrangement/2", "/mnt/output"),
    attrs=[TRPAttribute.NET_ISOLATION],
)
```

A single value or a list is accepted for both parameters.

The resolved `ArrangementBinding` objects are stored on
`TrustedResearchPerformance.accessed_arrangements` and
`TrustedResearchPerformance.contributed_to_arrangements`:

```python
for binding in perf.accessed_arrangements:
    print(binding.binding_id)       # e.g. "trp/0/binding/0"
    print(binding.arrangement_id)   # e.g. "arrangement/0"
    print(binding.path)             # e.g. "/mnt/input"  (or None)
```

---

### `TRO` — high-level facade

`tro_utils.tro_utils.TRO` is the recommended entry point for programmatic use.
It wraps `TransparentResearchObject` and adds signing, timestamping, and report generation.

```python
from tro_utils.tro_utils import TRO

# Create or load a TRO
tro = TRO(
    filepath="sample_tro.jsonld",
    gpg_fingerprint="ABCD1234...",
    gpg_passphrase="secret",
    profile="trs.jsonld",
    tro_creator="Alice",
    tro_creator_type="schema:Person",  # default: schema:Organization
    tro_name="My TRO",
    tro_description="A sample transparent research object",
)

# Add an arrangement (scans a directory)
tro.add_arrangement("/path/to/workdir", comment="Before workflow", ignore_dirs=[".git"])

# Or load a pre-computed snapshot (avoids rescanning an expensive directory)
tro.add_arrangement_from_snapshot("/path/to/dataset.jsonld", comment="Static mount")

# Record a performance
from datetime import datetime
tro.add_performance(
    start_time=datetime(2024, 3, 1, 9, 22, 1),
    end_time=datetime(2024, 3, 2, 10, 0, 11),
    comment="My workflow run",
    attrs=["trov:InternetIsolation"],
    accessed_arrangement="arrangement/0",   # str | (id, path) tuple | list | None
    modified_arrangement="arrangement/1",   # str | (id, path) tuple | list | None
)

# Record a claim about the TRO as a whole, warranted by default by the TRS
# capability that warrants it, or by the capabilities and performance
# attributes named in warranted_by
from tro_utils import TROAttributeType
tro.add_attribute(TROAttributeType.CODE_INCLUDED)
tro.add_attribute(
    TROAttributeType.IDENTIFIES_ALL_INPUT, warranted_by=["trp/0/attribute/0"]
)

# List what has been recorded (JSON-LD dicts, in insertion order).
# trov:accessedArrangement / trov:contributedToArrangement are always lists here.
for a in tro.list_arrangements():
    print(a["@id"], a["rdfs:comment"])
for p in tro.list_performances():
    print(p["@id"], p["rdfs:comment"], p.get("trov:startedAtTime"))
    for b in p["trov:accessedArrangement"]:
        print("  accessed", b["trov:arrangement"]["@id"], b.get("trov:boundTo"))
# trov:warrantedBy is always a list here.
for a in tro.list_attributes():
    print(a["@id"], a["@type"], [w["@id"] for w in a["trov:warrantedBy"]])

# Save, sign, and timestamp. request_timestamp() attaches trov:publicKey and
# trov:signingMechanism and re-saves the declaration before signing, so the .sig
# and .tsr always cover the declaration as it exists on disk.
tro.save()
tro.request_timestamp()
tro.verify_timestamp()   # needs neither a key nor the gpg binary
tro.verify_signature()   # needs the TRS's key in your keyring
tro.verify_signature(keyring="trs.asc")   # only the keys in that file
tro.verify_signature(fingerprints=["<full fingerprint published by the TRS>"])
tro.verify_signature(trs_keys="trs-keys.yaml")   # judged at the timestamp's time

# Verify a replication package
result = tro.verify_replication_package(
    arrangement_id="arrangement/1",
    package="/path/to/package.zip",
    subpath=None,
)
print(result.is_valid)          # True / False
print(result.mismatched_hashes) # list of (path, expected, actual) tuples

# Render a report
tro.generate_report(template="tro.md.jinja2", report="report.md")
```

#### Key properties

| Property | Returns | Description |
|---|---|---|
| `tro_filename` | `str` | Path to the `.jsonld` file |
| `sig_filename` | `str` | Path to the `.sig` file |
| `tsr_filename` | `str` | Path to the `.tsr` file |
| `data` | `dict` | Full JSON-LD representation (calls `to_jsonld()`) |

---

### `TransparentResearchObject` — data model

`tro_utils.models.TransparentResearchObject` is the root data-model class.
Use it directly when you need fine-grained control or are building tooling on top of the model.

```python
from tro_utils.models import TransparentResearchObject

# Load an existing TRO
tro = TransparentResearchObject.load("sample_tro.jsonld")

# Inspect structure
print(tro.name, tro.description)
print(tro.composition.artifacts)
for arr in tro.arrangements:
    print(arr.arrangement_id, arr.comment)
for perf in tro.performances:
    print(perf.performance_id, perf.started_at, perf.ended_at)

# Save
tro.save("output.jsonld")
```

#### Model hierarchy

```
TransparentResearchObject          tro.py
├── TrustedResearchSystem          trs.py
│   ├── TRSCapability[]            trs.py
│   ├── OperatingProcedure[]       trs.py
│   └── CustomTerm[]               trs.py
├── TimeStampingAuthority          tsa.py   (optional)
├── ArtifactComposition            composition.py
│   ├── ResearchArtifact[]         artifact.py
│   │   └── HashValue              hash_value.py
│   └── CompositionFingerprint     composition.py
├── ArtifactArrangement[]          arrangement.py
│   └── ArtifactLocation[]         arrangement.py
├── TrustedResearchPerformance[]   performance.py
│   ├── ArrangementBinding[]       performance.py  (accessed_arrangements)
│   ├── ArrangementBinding[]       performance.py  (contributed_to_arrangements)
│   └── PerformanceAttribute[]     performance.py
└── TROAttribute[]                 attribute.py
```

All model classes inherit from `TROVModel` and implement `to_jsonld()` / `from_jsonld()`.

`ArtifactArrangement` also supports standalone snapshot serialisation:

```python
from tro_utils.models import ArtifactArrangement, ArtifactComposition

# Compute and persist a snapshot (no TRO needed)
comp = ArtifactComposition()
arr = ArtifactArrangement.from_directory(
    "/mnt/large-dataset", comp, arrangement_id="arrangement/0", comment="Dataset v1.2"
)
arr.save_snapshot("dataset-v1.2.jsonld", comp)

# Later — merge the snapshot into any TRO's composition
tro_model = TransparentResearchObject.load("my.jsonld")
tro_model.add_arrangement_from_snapshot("dataset-v1.2.jsonld")
tro_model.save("my.jsonld")
```

---

### Enums

`tro_utils.TROVCapability` maps capability names to the `trov:Can*` capability types TROV 0.2 defines.
`tro_utils.TRPAttribute` maps the same names to the performance-attribute types they warrant,
and `tro_utils.TROAttributeType` to the TRO-attribute types.
Use `TROVCapability.translate(member)` to find the capability that warrants an attribute.

```python
from tro_utils import TROAttributeType, TROVCapability, TRPAttribute

cap = TROVCapability.NET_ISOLATION        # "trov:CanProvideInternetIsolation"
attr = TRPAttribute.NET_ISOLATION         # "trov:InternetIsolation"
assert TROVCapability.translate(attr) == cap

tro_attr = TROAttributeType.CODE_INCLUDED  # "trov:CodeIncludedInTROPackage"
assert TROVCapability.translate(tro_attr) == TROVCapability.CODE_INCLUDED
```

| Key | `TROVCapability` | `TRPAttribute` | `TROAttributeType` |
|-----|:---:|:---:|:---:|
| `RECORD_NETWORK` | ✓ | ✓ | |
| `NET_ISOLATION` | ✓ | ✓ | |
| `ENV_ISOLATION` | ✓ | ✓ | |
| `NON_INTERACTIVE` | ✓ | ✓ | |
| `REQUIRE_LOCAL_DATA` | ✓ | ✓ | |
| `SOFTWARE_RECORD` | ✓ | ✓ | |
| `MACHINE_ENFORCEMENT` | ✓ | ✓ | |
| `EXCLUDE_INPUT` | ✓ | | ✓ |
| `EXCLUDE_OUTPUT` | ✓ | | ✓ |
| `ALL_DATA_INCLUDED` | ✓ | | ✓ |
| `DATA_PERSIST` | ✓ | | ✓ |
| `OUTPUT_INCLUDED` | ✓ | | ✓ |
| `CODE_INCLUDED` | ✓ | | ✓ |
| `IDENTIFIES_ALL_INPUT` | | | ✓ |

`IDENTIFIES_ALL_INPUT` has no capability: TROV warrants it by attributes of the TRO's performances.

---

### `ReplicationPackage`

```python
from tro_utils.replication_package import ReplicationPackage

result = ReplicationPackage.verify(
    arrangement=tro.arrangements[1],
    composition=tro.composition,
    package="/path/to/package",   # directory or .zip
    subpath=None,
)

if not result.is_valid:
    print("Missing in arrangement:", result.files_missing_in_arrangement)
    print("Mismatched hashes:", result.mismatched_hashes)
    print("Missing in package:", result.files_missing_in_package)
```
