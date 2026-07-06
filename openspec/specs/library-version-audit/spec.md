# Library-Version Audit Specification

## Purpose

Detects outdated, end-of-life, and vulnerable third-party libraries declared in a diff. Parses ecosystem manifests into a normalised `LibraryRef[]`, queries the live `osv.dev` advisory API with a 24h TTL cache and tenacity retry/back-off, falls back to an offline snapshot when the API is unreachable, and emits `Finding` objects.

## Requirements

### Requirement: Manifest Parsers Per Ecosystem

The system MUST ship a parser for each ecosystem below. Each parser SHALL return `LibraryRef[]` with `name`, `ecosystem`, and `version` resolved from the manifest and its lockfile when available.

| Ecosystem | Manifest(s) | Lockfile (optional) |
|-----------|-------------|---------------------|
| npm | `package.json` | `package-lock.json` |
| PyPI | `pyproject.toml`, `requirements.txt` | `uv.lock` |
| Cargo | `Cargo.toml` | `Cargo.lock` |
| Go | `go.mod` | `go.sum` |
| Maven | `pom.xml` | — |
| NuGet | `*.csproj`, `packages.config` | `packages.lock.json` |
| Ruby | `Gemfile` | `Gemfile.lock` |

#### Scenario: npm package + lockfile resolves deterministically

- GIVEN `package.json` declaring `"requests": "^2.31"` and `package-lock.json` pinning `2.31.0`
- WHEN the npm parser runs
- THEN a single `LibraryRef` is returned with `version="2.31.0"`

#### Scenario: Manifest with no lockfile still parses

- GIVEN `requirements.txt` listing `requests>=2.31` with no `uv.lock`
- WHEN the PyPI parser runs
- THEN one `LibraryRef` is returned with `version` taken from the constraint expression

#### Scenario: Unsupported ecosystem yields empty list + info finding

- GIVEN a diff containing `build.zig` (unsupported)
- WHEN parsers run
- THEN `LibraryRef[]` is empty and a single `info` `Finding` notes the unsupported ecosystem

### Requirement: Live osv.dev Lookup

The audit node MUST POST to `https://api.osv.dev/v1/query` per `LibraryRef` and SHALL attach `advisory_ids` from the response to the resulting `Finding`. Queries SHALL run concurrently up to `OSV_MAX_CONCURRENCY`.

#### Scenario: Known CVE surfaces advisory_ids

- GIVEN a `LibraryRef` for a package+version with a published CVE
- WHEN the osv.dev query completes
- THEN the resulting `Finding.severity` is set and `advisory_ids` lists every matching `OSV` id

#### Scenario: Clean library emits no advisory finding

- GIVEN a `LibraryRef` with no matching vulnerabilities
- WHEN the osv.dev query completes
- THEN no `Finding` is emitted for that library

### Requirement: TTL Cache, Retry, Graceful Degradation

The osv.dev client MUST cache successful responses for `ADVISORY_TTL_HOURS=24`. It MUST retry transient failures (network, 5xx, 429) via tenacity exponential back-off up to `OSV_MAX_RETRIES`. When retries exhaust, the node SHALL log a warning, return `advisory_ids=[]`, and MAY fall back to the offline snapshot.

#### Scenario: Cache hit avoids a second network call

- GIVEN the same `LibraryRef` queried twice within `ADVISORY_TTL_HOURS`
- WHEN the second query runs
- THEN exactly one HTTP request is issued (verifiable via transport mock)

#### Scenario: osv.dev timeout degrades gracefully

- GIVEN osv.dev times out for every retry attempt
- WHEN the audit node finishes
- THEN `advisory_ids` is empty for each `LibraryRef`, a warning is logged, and no exception escapes the node

### Requirement: Offline Snapshot Fallback

The audit node SHOULD use a local snapshot adapter (JSON shipped under `infrastructure/advisories/snapshots/`) when live queries fail and `OFFLINE_ADVISORIES=1` or the live client signals degraded mode. The snapshot MUST return the same `LibraryRef → advisory_ids` shape as the live client.

#### Scenario: Offline snapshot returns same shape as live

- GIVEN live mode is degraded and the snapshot covers the requested package
- WHEN the adapter is consulted
- THEN the returned mapping matches the live schema and the audit produces a normal `Finding`

### Requirement: Audit Output Contract

The audit node MUST emit one `Finding` per affected library with `lens="library_audit"` and `evidence` pointing to the manifest path. When the diff contains no manifests, the node SHALL run no osv.dev queries and SHALL emit no findings.

#### Scenario: Diff without manifests emits nothing

- GIVEN a diff touching only `.py` and `.ts` source files
- WHEN the audit node runs
- THEN it produces zero `Finding` objects and zero osv.dev HTTP calls