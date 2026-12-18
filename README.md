# Transparent Research Object utils

[![PyPI version](https://img.shields.io/pypi/v/tro_utils.svg)](https://pypi.python.org/pypi/tro-utils)
[![Zenodo](https://zenodo.org/badge/765298086.svg)](https://zenodo.org/doi/10.5281/zenodo.11130420)
[![Documentation Status](https://readthedocs.org/projects/tro-utils/badge/?version=latest)](https://tro-utils.readthedocs.io/en/latest/?version=latest)

This package provides a set of utilities for working with Transparent Research Objects (TROs). It is designed to be used in conjunction with the [TRACE Specification](https://transparency-certified.github.io/trace-specification/docs/specifications.html), and writes TRO declarations in [TROV 0.2](https://w3id.org/trace/trov/0.2).

**📚 [Read the Full Documentation](https://tro-utils.readthedocs.io/en/latest/?version=latest)**

It uses the `Click` library to define commands and options. Here's a summary of the main features:

1. **Global Options**: The script defines several global options that can be used with any command, such as `--declaration`, `--profile`, `--gpg-fingerprint`, `--gpg-passphrase`, `--tro-creator`, `--tro-creator-type`, `--tro-name`, `--tro-description`, and the HMAC key options `--hmac-key-file`, `--hmac-key` and `--hmac-key-id`. These options can be used to specify various parameters for the TRO, and go before the command name, e.g. `tro-utils --hmac-key-file KEY verify-package TRO PACKAGE`.

2. **Commands**: The script defines several commands, each with its own set of options and arguments. The commands include:

   - `verify-timestamp`: Verifies the RFC 3161 timestamp on the TRO.

   - `verify-signature`: Verifies the TRS's GPG signature on the TRO against your keyring. Import the TRS's public key from a source you trust first, or pass the key file the TRS publishes with `--keyring`; `--fingerprint` requires a given signing key. `--trs-keys` checks the key against a list of the TRS's keys with their validity dates, at the time of the TRO's timestamp. `--use-embedded-key` alone only checks that the TRO is self-consistent.

   - `verify-package`: Verifies a replication package (directory or `.zip`) against the hashes stored in an arrangement. It exits with status 1 when the package does not match (the arrangement given with `-a`, or any arrangement without it), and with status 2 when the HMAC key is all that kept it from matching.

   - `arrangement`: Manages arrangements in the TRO. An arrangement is a snapshot of where files sat at one point in time; adding one records a location per file and registers any file the TRO has not seen before in the composition. Subcommands: `add` (scans a directory, or replays a pre-computed snapshot with `--from-snapshot`), `snapshot` (computes a reusable snapshot file from a directory without touching a TRO, so an expensive scan can be done once and shared across runs — see [Arrangement snapshots](https://tro-utils.readthedocs.io/en/latest/usage.html#arrangement-snapshots)) and `list` (lists available arrangements in the TRO).

   - `composition`: Manages compositions in the TRO. It has a subcommand `info` that gets info about the current composition.

   - `performance`: Manages performances in the TRO. Subcommands: `add` (adds a performance to the TRO; `-a` claims an attribute, a type TROV defines or one the TRS declares under `trov:customTerm`, and `-a TYPE=CAPABILITY_ID` names the capability that warrants it; `-p` names the TRS operating procedure it followed and `--command` records the command that started it) and `list` (lists the performances recorded in the TRO; `-v` also shows start/end times, the procedure and command, accessed and contributed arrangements with their mount paths, and performance attributes).

   - `attribute`: Manages TRO attributes, transparency claims about the TRO as a whole, recorded under `trov:hasAttribute`. Subcommands: `add` (records an attribute, warranted as TROV says for its type: by a TRS capability of the type TROV pairs with it, found by default or named with `-w`, or, for `trov:IdentifiesAllInputData`, by the performance attributes named with `-w`) and `list` (lists the attributes with their warrants).

   - `sign`: Signs the TRO. This records the public half of the signing key as `trov:publicKey` and the signing mechanism as `trov:signingMechanism` (`trov:GPGSigning`) in the declaration, saves the declaration, and then produces the signature and the RFC 3161 timestamp over it.

   - `report`: Generates a report of the TRO.

3. **TRO Interaction**: The script interacts with the TRO using the `TRO` class from the `tro_utils` module. It uses this class to create a new TRO, add arrangements and performances to the TRO, verify the TRO, and generate a report of the TRO.

4. **GPG is only used for signing**: `--gpg-fingerprint` and `--gpg-passphrase` are recorded but never resolved against a keyring until `sign` runs. Building, inspecting, reporting on and verifying a TRO therefore need no GPG key — and no `gpg` binary at all. As a consequence, `trov:publicKey` appears in the declaration only from `sign` onwards, and is by construction the public half of the key that produced the signature (a value supplied by a TRS profile acts as a default until then). The same goes for `trov:signingMechanism`, which `sign` sets to `trov:GPGSigning`; an unsigned TRO names no mechanism.

5. **The TRS is identified by a stable IRI**: the `@id` of the TRS a declaration defines must be an absolute IRI, or a compact IRI whose prefix is not `trov`, so that the same TRS carries the same identifier in every document that mentions it. A bare `"trs"` does not qualify — it resolves against whichever document happens to contain it. The identifier is taken from the profile's `@id`, else its `schema:url`, else a placeholder saying the TRS is unidentified; a non-conforming `@id` is reported rather than quietly replaced, and a declaration carrying one cannot be saved. Whatever the TRS ends up with is also what `trov:wasConductedBy` and the default `schema:creator` reference.

6. **Capabilities are named by a URL too**: a capability belongs to the TRS, not to one declaration, so every profile capability needs an `@id` — and that is what the `trov:warrantedBy` of each performance attribute points at. It must be a full URL the TRS controls, such as `https://trs.example.org/capability/internet-isolation`, or a compact IRI that expands to one. It must not be a TROV term: `trov:CanProvideInternetIsolation` names the vocabulary's class, and a capability with that `@id` would be the same RDF node as the class. A relative id such as `trs/capability/1` is reported rather than quietly rewritten, and a declaration carrying either cannot be saved.

7. **`schema:creator` is a person or an organization**: it serialises as a `schema:Person` or `schema:Organization` node rather than a bare name. `--tro-creator` supplies the name and `--tro-creator-type` says which of the two it is (default: `organization`). With neither given, the TRO is credited to the TRS that assembled it: `trov:wasAssembledBy` already defines the TRS, so `schema:creator` just references it by `@id` rather than defining it a second time. Such a creator keeps following the TRS, so correcting the TRS `@id` corrects it too, and `tro.creator` and the report still name the TRS. A creator that carries the TRS `@id` but describes some other agent is reported, and a declaration carrying one cannot be saved.

8. **Timestamps are timezone-aware**: `trov:startedAtTime`, `trov:endedAtTime` and `schema:dateCreated` always carry a UTC offset. A value given without one — `--start 2024-03-01T09:22:01`, or an offset-less timestamp in an older declaration — is read as local wall-clock time and stamped with the local offset, preserving the instant rather than relabelling it. Pass an explicit offset when the recording host and the reading host may sit in different zones.

9. **Declarations are reproducible**: artifacts and their locations are ordered by path, not by the order the filesystem happened to report them, so scanning the same tree twice — on two machines, or on two filesystems — yields the same artifact `@id`s and byte-identical output.

10. **Keyed hashes for restricted data**: `arrangement add` and `arrangement snapshot` take `-a/--hash-algorithm`, repeatable, so each arrangement can be hashed with its own set of algorithms (default: `sha256`). With `-a hmac-sha256`, a file's hash depends on a secret key that stays with the organization and is never written to the TRO; `--hmac-key-id` is recorded as `trov:hashKeyId`. The usual pattern hashes every arrangement with `hmac-sha256` and adds `sha256` to the final one, after restricted data is removed, so anyone can verify the published package — see [Keyed hashes](https://tro-utils.readthedocs.io/en/latest/usage.html#keyed-hashes-hmac-sha256).

## Installation

### Pre-requisites
Before you begin, you need to have the following installed on your system:

- GPG (only needed to `sign` a TRO)
- OpenSSL
- Python 3.8+

You can do this by running the following commands:

```bash
$ sudo apt-get install gnupg openssl python3 python3-pip    # on Debian/Ubuntu
$ brew install gnupg openssl python3                        # on macOS with Homebrew
```

If you only consume TROs — building, inspecting, reporting or `verify-timestamp` —
GPG is not required; OpenSSL still is. `verify-signature` needs GPG.

## Example Usage

Assumes that:

* this package is installed
* your GPG key is present (needed for the `sign` step only)
* `trs.jsonld` is available and defines TRS capabilities (see below for an example).
  The TRS is a `schema:Organization`, so it is described with schema.org
  properties — `schema:name`, `schema:description`, `schema:url`, `schema:email`,
  `schema:owner` — rather than `trov:` terms, which the TROV vocabulary does not
  define for it.

Example workflow:

```bash
$ cd /tmp
$ cat trs.jsonld
  {
    "@id": "http://127.0.0.1/",
    "rdfs:comment": "TRS that can monitor netowork accesses or provide Internet isolation",
    "trov:hasCapability": [
      {
        "@id": "http://127.0.0.1/capability/internet-access-recording",
        "@type": "trov:CanRecordInternetAccess"
      },
      {
        "@id": "http://127.0.0.1/capability/internet-isolation",
        "@type": "trov:CanProvideInternetIsolation"
      }
    ],
    "schema:owner": {
        "@id": "https://orcid.org/0000-0003-1709-3744",
        "@type": "schema:Person",
        "schema:name": "Kacper Kowalik"
    },
    "schema:description": "My local system",
    "schema:email": "root@dev.null",
    "schema:url": "http://127.0.0.1/",
    "schema:name": "shakuras"
  }
$ export GPG_FINGERPRINT=...
$ export GPG_PASSPHRASE=...
$ git clone https://github.com/transparency-certified/sample-trace-workflow /tmp/sample
# It's sufficient to pass the profile only once
$ tro-utils --declaration sample_tro.jsonld --profile trs.jsonld arrangement add /tmp/sample \
    -m "Before executing workflow" -i .git
  Loading profile from trs.jsonld
$ tro-utils --declaration sample_tro.jsonld arrangement list
  Arrangement(id=arrangement/0): Before executing workflow
$ pushd /tmp/sample && \
  docker build -t xarthisius/sample . && \
  ./run_locally.sh latest xarthisius && \
  popd
$ tro-utils --declaration sample_tro.jsonld arrangement add /tmp/sample \
    -m "After executing workflow" -i .git
$ tro-utils --declaration sample_tro.jsonld arrangement list
  Arrangement(id=arrangement/0): Before executing workflow
  Arrangement(id=arrangement/1): After executing workflow
$ tro-utils --declaration sample_tro.jsonld performance add \
  -m "My magic workflow" \
  -s 2024-03-01T09:22:01+00:00 \
  -e 2024-03-02T10:00:11+00:00 \
  -a trov:InternetIsolation \
  -a trov:InternetAccessRecording \
  -A arrangement/0 \
  -M arrangement/1
$ tro-utils --declaration sample_tro.jsonld performance list
  Performance(id=trp/0): My magic workflow
 $ tro-utils --declaration sample_tro.jsonld sign
 $ tro-utils --declaration sample_tro.jsonld verify-timestamp
   ...
   Verification: OK
 $ curl -LO https://raw.githubusercontent.com/craig-willis/trace-report/main/templates/tro.md.jinja2
 $ tro-utils --declaration sample_tro.jsonld report --template tro.md.jinja2 -o report.md
```

## Upgrading to 0.8.0

Declarations are now written in TROV 0.2: the `trov` prefix is
`https://w3id.org/trace/trov/0.2#` and `trov:vocabularyVersion` is `"0.2"`,
which TROV requires to match. TROV 0.2 defines the same terms as TROV 0.1, so
for a declaration that used them correctly nothing else in what gets written
changes. What changes is what tro-utils lets you write that TROV does not
allow:

- **TROV 0.1 declarations do not load.** Building on, signing, verifying or
  reporting on one is refused with a pointer to `tro-utils < 0.8.0`: check a
  TRO with the release that made it. Nor does a declaration whose `trov` prefix
  is not the namespace of the version it declares, or one in a TROV version
  newer than 0.2.
- **A capability or attribute with a TROV type TROV 0.2 does not define for it
  cannot be saved**, whether written as a `trov:` name or as a full IRI. A TRS
  profile listing `trov:CanDetectInternetAccess`, say, is refused as soon as it
  is loaded, before anything is hashed.
- **A capability needs an `@id` of its own, a URL, not a TROV term.** The
  TRACE Specification gives the TRS and its capabilities full URLs, as they
  are shared across TROs. Earlier releases named a profile capability
  without `@id` by its type, and the README's example profile gave
  `"@id": "trov:CanProvideInternetIsolation"` explicitly; either way the
  capability became the same RDF node as the TROV class, and every
  `trov:warrantedBy` pointed at the class. A profile capability without
  `@id`, or with a TROV term as its `@id` (under `trov:` or in full), is now
  refused when the profile loads. Give each a URL under a domain the TRS
  controls, such as `https://trs.example.org/capability/internet-isolation`;
  a compact IRI outside TROV, such as `ex:internet-isolation`, is still
  accepted. No two capabilities may share an `@id`: in RDF they would be one
  node of both types. A declaration made with such a profile loads, and can be
  reported on and verified, but cannot be saved — so not extended or
  signed — until its capability `@id`s and the warrants pointing at them are
  changed. Changing them changes what the capability is called, so do it
  once, for every TRO the TRS makes from then on. `attribute add -w` and
  `performance add -a TYPE=CAPABILITY_ID` name a capability by that URL.
- **A capability keeps its other keys.** Earlier releases kept only a
  capability's `@id` and `@type`, and dropped anything else (an
  `rdfs:label`, or an `rdfs:seeAlso` link to the TRS's documentation of
  the capability) without a word: from a profile, and from a loaded
  declaration when it was saved again. Such keys are now written as given.
  A key that would change what the capability is, or say something about
  another node, is refused instead: a JSON-LD keyword such as `@context`,
  `rdf:type`, or a TROV term.
- **The same goes for the other keys of the TRS, its operating procedures
  and its `trov:customTerm` entries.** A profile giving one of them a JSON-LD
  keyword, `rdf:type`, a TROV term tro-utils does not read there, or another
  spelling of a property the node already gives (`rdfs:subClassOf` in full
  beside `rdfs:subClassOf`, say) is refused when it loads; a declaration with
  one loads but cannot be saved. Keys are checked by what they mean, not how
  they are spelled, and so are the keys of any node nested in a value: a
  `schema:owner` whose node carries a TROV term is refused too, as is a
  nested node with an `@id` and other keys that describes one of the
  declaration's own nodes or a term of rdf, rdfs, schema.org or TROV. A
  language-tagged value, `@list` and `@set` remain fine. A custom term
  may still give an `@type` that is a name or a list of names, none of them
  a keyword or a TROV class, such as `rdfs:Class`. This refuses profiles that still use the names written
  before 0.5.0, which TROV never defined and tro-checks reports
  (`trov-terms-known`): rename `trov:name`, `trov:description`,
  `trov:owner`, `trov:contact` and `trov:url` to `schema:name`,
  `schema:description`, `schema:owner`, `schema:email` and `schema:url`.
  Reports on declarations written with those names still show them. A
  profile's `@type`, which was dropped without a word, must now be
  `trov:TrustedResearchSystem`, `schema:Organization` or both, which is what
  is written, however spelled; any other is refused, and a declaration whose
  TRS has another loads but cannot be saved, where it lost the other type
  before. A profile's problems, those of its capabilities, procedures and
  custom terms included, are reported together.
- **A capability or performance attribute of a type of the TRS's own needs
  that type declared under the TRS's `trov:customTerm`**, as the TRACE
  Specification requires: `{"@id": "mytrs:CanProvideAuditLogging",
  "rdfs:subClassOf": {"@id": "trov:TRSCapabilityType"}}` for a capability
  type, or `trov:TRPAttributeType` for a performance attribute type. Its
  capabilities, like any other, each need their own `@id`, not the type's.
  A TRS profile with an undeclared custom capability type is refused when it
  loads; a declaration with an undeclared custom capability or performance
  attribute type loads but cannot be saved. The declaration is matched as
  written, so `mytrs:CanProvideAuditLogging` does not declare the same type
  written in full. Each entry's `@id` must be an absolute or compact IRI
  outside TROV, and its `rdfs:subClassOf` one reference to one of those two
  classes; no two may share an `@id`. `performance add -a` now records a
  custom-typed attribute, given its warrant as
  `-a mytrs:AuditLogging=https://trs.example.org/capability/audit-logging`;
  a TROV type may name its warrant the same way, which picks among several
  capabilities of the paired type. TRO attribute types stay TROV's own: the
  specification gives no way to declare a custom one.
- **The only TROV types `performance add -a` accepts are the seven TRP
  attribute types.** TRO-level attributes (`trov:InputsExcluded`,
  `trov:OutputsExcluded`, `trov:AllInputDataIncludedInTROPackage`,
  `trov:InputDataPersistedAfterRun`, `trov:OutputDataIncludedInTROPackage`,
  `trov:CodeIncludedInTROPackage`) describe the TRO as a whole, and TROV does
  not allow them on a performance; tro-checks reports a declaration carrying
  one. Record them with the new `attribute add`, which puts them under
  `trov:hasAttribute`. `trov:RequiredInputDataExistsBeforeRun` and
  `trov:InternetAccessDetection` are gone, as no version of TROV defines them.
- **A claim must be warranted as TROV says, or the declaration cannot be
  saved.** A performance attribute must be warranted by a TRS capability of
  the type TROV pairs with it (`trov:InternetAccessRecording` by a
  `trov:CanRecordInternetAccess` capability), which `performance add` already
  required. A TRO attribute needs, among its warrants, a capability of the
  type TROV pairs with it, or, for `trov:IdentifiesAllInputData`, a
  performance attribute. Other warrants may stand alongside if TROV says
  nothing about them — a resource outside the declaration named by an
  absolute IRI, or a capability or performance attribute of the TRS's own
  type — but not if it rules them out: `trov:InputsExcluded` may be warranted
  by a `trov:CanExcludeInputs` capability and `https://example.com/policy`,
  not by a `trov:CanExcludeInputs` and a `trov:CanExcludeOutputs`
  capability. The TRACE
  Specification allows several warrants without saying whether each must
  fit; this is tro-utils' reading. A loaded declaration that breaks these
  rules — or has an empty `trov:warrantedBy`, or a warrant naming nothing in
  the declaration and nothing outside it — loads but cannot be saved. A
  warrant must be a reference, `{"@id": ...}` and nothing else: one with
  more in it, which earlier releases wrote back as a bare reference, losing
  the rest, is kept as written and cannot be saved. A performance attribute
  has exactly one warrant; a declaration giving it none, or something other
  than one reference, used to fail to load and now loads but cannot be
  saved.
- **A capability, performance attribute or TRO attribute has one `@type`, a
  string**, as the TRACE Specification gives it. A profile or declaration
  giving one several types, or none, is refused when it is read.
- **Operating procedures, `trov:procedure` and `trov:command` are new in
  TROV 0.2, and are checked.** A TRS profile may declare procedures under
  `trov:hasOperatingProcedure`, and `performance add` records the one a
  performance followed with `-p` and the command that started it with
  `--command` (there is no `-c`, which is the global `--extra-context`);
  the report shows both, and the TRS's `trov:disclaimer` and
  `trov:limitation`. Profiles that already carried
  `trov:hasOperatingProcedure` as a vendor key now have it checked when they
  load: each procedure needs an `@id` that is an absolute IRI or a compact
  IRI not under `trov`, and not a TROV term written in full, and an `@type`,
  if given, of `trov:OperatingProcedure`; no two may share an `@id`.
  `rdfs:label` and `rdfs:comment` are each at most one plain string, and
  `rdfs:seeAlso` at most one `{"@id": ...}` reference. The TRS's
  `trov:disclaimer` is one string, and its `trov:limitation` an array of
  strings, one per limitation, even when there is one, as tro-checks
  requires. tro-utils also refuses a blank disclaimer, an empty array, and
  a blank or repeated limitation. A profile giving either in another form
  is refused when it loads. A declaration whose procedures, disclaimer or
  limitations, or whose performance's `trov:procedure` or `trov:command`,
  break these rules — a procedure given as a bare IRI rather than a node, or
  a `trov:procedure` naming no procedure of the TRS, say — loads but cannot
  be saved. Each of these properties, and the TRS's `trov:hasCapability` and
  `trov:publicKey`, is read under its `trov:` name or as a full IRI, but not
  both, and not under another TROV version's namespace
  (`https://w3id.org/trace/trov/0.1#limitation`, say); a profile or
  declaration giving one that way is treated as breaking the rules. A
  disclaimer, limitation, procedure or command that is `null` is dropped,
  as JSON-LD ignores a property whose value is `null`.
- **`--extra-context` may only add prefixes and terms of its own.** Each
  entry is checked by what it expands to, however it is written. None may
  define a keyword such as `@vocab`; redefine a term of the `rdf`, `rdfs`,
  `schema` or `trov` vocabularies (`{"trov:hasCapability": {"@type":
  "@json"}}`); or stand for a keyword (`"kind": "@type"`), for a namespace
  or term of those vocabularies (`"tv": "trov:"`, `"kind": "rdf:type"`), or
  for part of one (`"w3": "http://www.w3.org/"`, under which
  `w3:1999/02/22-rdf-syntax-ns#type` is `rdf:type`). A term definition
  given as a node may give only `@id` and an `@type` that is a datatype or
  `@id`. Any of these would let a key mean what its spelling hides: give a
  node a second type, or skip a check.
- **Every command reports a profile or declaration it cannot use as an
  error message** rather than a traceback, and exits with status 1: a TRS
  profile that doesn't conform, a declaration this release can't read (a
  TROV 0.1 one, say), or one that loads but breaks a rule when saved. So
  does `performance add` for a missing capability or an unknown procedure.
  Nothing is written.
- **`--extra-context` cannot rebind `rdf`, `rdfs`, `trov` or `schema`.**
  Rebinding `trov` made a declaration that disagreed with its own version and
  could not be read back.
- **Python API:**
  - `TransparentResearchObject` loses its `vocabulary_version` field: a
    declaration is always written in TROV 0.2. Code that passes the fields
    after it positionally must pass them by keyword instead.
  - `TROVCapability` lists the 13 capability types of TROV 0.2. It loses
    `REQUIRE_INPUT_DATA` (`trov:CanRequireInputDataExistsBeforeRun`) and
    `NET_ACCESS` (`trov:CanDetectInternetAccess`), which TROV does not define.
  - `TRPAttribute` lists the 7 performance-attribute types. It loses those two
    keys, and the six TRO-level ones (`EXCLUDE_INPUT`, `EXCLUDE_OUTPUT`,
    `ALL_DATA_INCLUDED`, `DATA_PERSIST`, `OUTPUT_INCLUDED`, `CODE_INCLUDED`),
    which move to the new `TROAttributeType` alongside `IDENTIFIES_ALL_INPUT`
    (`trov:IdentifiesAllInputData`). See
    [Enums](https://tro-utils.readthedocs.io/en/latest/usage.html#enums).
  - `TROAttribute.warranted_by_id` is now `warranted_by_ids`, a list, as
    TROV allows a TRO attribute several warrants. A declaration with an array
    of warrants, which earlier releases could not load, now loads.
  - `TransparentResearchObject.add_attribute` and `TRO.add_attribute` record
    a TRO attribute, and `TRO.list_attributes` lists them.
  - `TrustedResearchSystem.procedures` holds the new `OperatingProcedure`
    models, and `TrustedResearchPerformance` gains `procedure_id` and
    `command`. `add_performance`, on both `TransparentResearchObject` and
    `TRO`, takes `procedure` and `command`, and refuses them in
    `extra_attributes`, where they could previously be passed.
  - `TrustedResearchSystem.custom_terms` holds the new `CustomTerm` models.
    An item of `add_performance`'s `attrs` may be a `(type, capability_id)`
    tuple naming the attribute's warrant.
  - `TRSCapability.from_profile_entry` requires an `@id`, and
    `validate_capability_id` refuses a TROV term. `is_conforming_capability_id`
    is now `is_conforming_trs_owned_id`, the rule capability, operating
    procedure and custom term `@id`s share.
  - `TRSCapability` gains `extra_fields`, holding a capability's keys other
    than `@id` and `@type`.
    `TRSCapability.extra_fields_problem()` reports the keys it cannot carry.
  - `TrustedResearchSystem.extra_fields_problem()` does the same for the
    TRS, and `refused_extra_keys` in `tro_utils.models.trs` is the rule all
    four share. `TrustedResearchSystem.type_as_written` holds a loaded
    declaration's TRS `@type`, which `trs_type_problem` checks. An `OperatingProcedure` or `CustomTerm` reports such keys
    through `problems()`.

## Upgrading to 0.7.0

Declarations written by 0.6.x still load, but two things changed in what gets
written, to meet the TRACE Specification as it is being developed (tro-checks'
`trace-main` version), and one in what can be saved:

- **`schema:creator` references the TRS instead of defining it again.** With no
  `--tro-creator`, 0.6.x wrote the TRS a second time under `schema:creator`, as
  well as under `trov:wasAssembledBy`. It is now written as
  `{"@id": "<TRS @id>"}`, so anything that reads `schema:creator["schema:name"]`
  straight from the JSON — a custom report template rendered outside
  `tro-utils report`, say, or another tool — now finds no name there. The name
  is under `trov:wasAssembledBy`; `tro-utils report` and `tro.creator` still
  give the full creator. A declaration carrying the copy loses it the next time
  it is saved (`arrangement add`, `performance add` or `sign`).
- **Signed TROs record `trov:signingMechanism`.** `sign` now sets it to
  `trov:GPGSigning`, before signing, so the signature and the timestamp cover
  it. A TRO signed by 0.6.x does not have it, and gains it only when signed
  again, which replaces its `.sig` and `.tsr`.
- **A creator that claims the TRS `@id` for another agent cannot be saved.**
  Giving `schema:creator` the TRS `@id` but a different name or type — a
  `schema:Person` with the TRS IRI, say — makes `save()` raise rather than
  write two conflicting descriptions of one node. Give the creator its own
  `@id`, or none.
- **Python API:**
  - `TransparentResearchObject.creator` is a property. While no other creator
    is given it is derived from the TRS on every read, so it follows changes
    to the TRS; correcting a legacy `"trs"` `@id` (see
    [Upgrading to 0.5.0](#upgrading-to-050)) corrects the creator too.
  - `TransparentResearchObject` has a new `signing_mechanism` field, `None`
    until the TRO is signed. It is placed after `tsa`, so code that passes the
    later fields positionally must pass them by keyword instead.

## Upgrading to 0.6.1

Two fixes to `verify-package`, one of which changes a Python return value.

- **Directory entries in a `.zip` are ignored.** `zip -r` and most GUI
  archivers store an entry for each directory (`data/`). 0.6.0 checked each
  one as an empty file outside the arrangement, so the archive of a matching
  directory failed and `verify-package` exited 1.
- **A file outside the arrangement is listed only as extra.** 0.5.x and 0.6.0
  also listed it under "Mismatched Files Found", with an expected hash of
  `None`.
- **Python API:** for the same reason, `VerificationResult.mismatched_hashes`
  and the mismatched list returned by `TRO.verify_replication_package()` no
  longer include files outside the arrangement; they are in
  `files_missing_in_arrangement` (the first item of the tuple) as before.
  Every entry in `mismatched_hashes` now has an expected hash.

## Upgrading to 0.6.0

Declarations are unchanged unless you ask for the new algorithms: without
`-a`, 0.6.0 writes the same bytes as 0.5.5. What changed is how
`verify-package` reports, one dependency, and a few Python return values.

- **`verify-package` exits non-zero when the package does not match.** 0.5.x
  exited 0 whatever it found. It now exits 1 unless the package matches the
  arrangement given with `--arrangement-id` or, without it, at least one of the
  arrangements tried, and 2 when the HMAC key (missing, unreadable, or under
  another key id) is all that kept it from matching. A script that runs it and
  carries on regardless will now stop on a mismatch; add `|| true` where that
  is really what you want.
- **Click 8.0 or later is required** (previously 7.0).
- **`verify-package --verbose` headings were the wrong way round** in 0.5.x:
  files present only in the package are now listed under "Extra Files Found",
  and files present only in the arrangement under "Missing Files Found".
- **Files that cannot be checked are reported as such.** A file whose hashes
  cannot be recomputed is listed as "Not checked", with the reason, instead
  of as a hash mismatch. That includes symlinks, which tro-utils records
  without a content hash; they still make the arrangement fail.
- **Python API:**
  - `ResearchArtifact` holds all of an artifact's hashes in `.hashes`, and its
    constructor accepts a list. `.hash` still works: it is the unkeyed sha256
    when there is one, so it is unchanged for TROs hashed with sha256 only.
  - `TRO.get_arrangement_path_hash_map()` and
    `ArtifactArrangement.to_path_hash_map()` map a file that has only keyed
    hashes to `None`.
  - `TRO.verify_replication_package()` lists a file it could not check as a
    mismatch whose actual hash is `None`. The new
    `TRO.check_replication_package()` returns the full result instead,
    including why each such file was not checked and which files' HMACs point
    at a wrong key.
- **Keep TROs with keyed hashes away from 0.5.x.** 0.5.x reads one hash per
  artifact. Re-saving such a TRO with it drops the other hashes and every
  `trov:hashKeyId`, and keeps a fingerprint that no longer matches the
  artifacts. Reading and reporting are unaffected.
- **`hmac-sha256` and `trov:hashKeyId` are newer than the released
  specification.** They are permitted by the TRACE Specification as it is
  being developed (tro-checks' `trace-main` version) but not by the
  `trace-2026-04-19` release, so a TRO that uses them fails tro-checks when
  checked against that release.

## Upgrading to 0.5.0

Declarations written by 0.4.x still load, but three things changed in what gets
written, and a fourth in what is accepted:

- **A TRS profile's `@id` is now honoured.** 0.4.x discarded it and wrote a bare
  `"trs"`; a profile that already declared a proper IRI silently lost it. If your
  profile states an `@id`, it must now conform (see feature 5 above) — and if it
  states none, the identifier comes from `schema:url`, which for most profiles
  is the same string you would have chosen anyway.
- **An existing declaration whose TRS `@id` is `"trs"` cannot be saved.** It
  loads fine, so reading, reporting and `verify-timestamp` keep working; writing
  it back needs the identifier corrected first:

  ```python
  tro = TransparentResearchObject.load("old.jsonld")
  tro.trs.trs_id = "https://example.org/trs"
  tro.save("old.jsonld")
  ```

- **`schema:creator` is a node, not a string**, so `tro.creator` is an `Agent`
  with a `.name`, and anything reading the serialised value as text (a report
  template, say) needs `["schema:name"]`.
- **A capability's `@id` must be an IRI.** 0.4.x profiles conventionally used
  `trs/capability/{i}`, which `trov:warrantedBy` then copied into every
  performance attribute. Drop the `@id` from each `trov:hasCapability` entry
  and the capability's own term is used instead. (Since 0.8.0, give each a
  URL instead; see [Upgrading to 0.8.0](#upgrading-to-080).)
- **Serialised output differs even when nothing else changed**: timestamps gain
  an offset and artifacts are path-ordered. Both change the bytes of a
  re-serialised declaration, which matters because a signature covers those
  bytes — re-saving a signed 0.4.x declaration invalidates its existing
  signature, so sign again afterwards.

## Credits

This package was created with [Cookiecutter](https://github.com/audreyr/cookiecutter) and the [audreyr/cookiecutter-pypackage](https://github.com/audreyr/cookiecutter-pypackage) project template.
