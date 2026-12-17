# Contributing to Crowbarr

## Versioning

Crowbarr maintains two independent versions in `crowbarr/version.py`:

- **`APPLICATION_VERSION`**: Bump for each published release.
- **`AUDIT_POLICY_VERSION`**: Bump **only** when audit verdict behavior changes and existing `review`/`failed` jobs must be reconsidered. Do not bump for UI or app-only changes.

## Changelog Guidelines

Every version bump requires an entry in `CHANGELOG.md` under the corresponding version section (enforced by `tests/test_release.py`).

- **Focus on the user**: State what behavior changed and how it affects files, not commit summaries or code internals.
- **Be concise**: One line per behavior change. Avoid rationale and implementation details.
- **Keep sections separate**: Keep application changes distinct from audit policy changes.

### Example

- **Good**: `Untagged audio tracks are refused unless "Process audio without a language tag" is enabled.`
- **Bad**: `Verify spoken language using distributed multilingual speech samples before recognition or provider recovery.`

## Source handoff for 0.4.18

Start with the [local setup](README.md#development). The console entry point
`crowbarr/__main__.py` checks for installed updates and starts one Uvicorn worker.
`app.py:create_app` wires authenticated routes and the UI in `static/`.

1. `service.py` coordinates scans and job execution. `arr.py` discovers managed
   files, `library.py` checks paths and signatures, and `catalog.py` resolves rules.
2. Keep SQLite access behind `db.py:Database`. Bounded policy refreshes and
   concurrent manager discovery prevent large libraries from delaying claims.
   A cached eligibility decision alone cannot authorize publication.
3. `processor.py` coordinates recognition (`inference.py`, `intel_inference.py`),
   timing checks (`audit.py`) and atomic sidecar publication. Preserve originals,
   check current inputs and policy again before writing, and hold uncertain results
   for review. One recognition job at a time limits memory use.

The [upstream comparison](docs/upstream-sync.md) covers the merge through
`e60edb5`. Commit `69099b6` added per-job device evidence and clears it on claim
so an earlier run cannot misidentify the current GPU. This left audit policy
`0.3.9` and recognition cache version `2` intact. See `tests/test_progress.py`
and `tests/test_intel_inference.py`. Verify real XPU execution separately on
authorized hardware using a fresh, uncached job.

The [guide](https://github.com/jmello86/crowbarr/blob/intel/docs/implementation-guide/README.md) starts from a historical 0.4.14
baseline. Follow the [ledger](https://github.com/jmello86/crowbarr/blob/intel/docs/implementation-guide/progress.md) for status
and `crowbarr/version.py` for versions. Modules 01 and 02 are complete. Next is
[03.1](https://github.com/jmello86/crowbarr/blob/intel/docs/implementation-guide/modules/03-filesystem-cache.md). Test a scan-local
directory cache with counters, explicit subtitle-event invalidation, disappearing
directories and independent settings. Keep signatures fresh outside that context,
especially for approval, publication and downloads. Read the
[contracts](https://github.com/jmello86/crowbarr/blob/intel/docs/implementation-guide/contracts.md) before implementing.

## Development & Testing

- **Lint & Test**: Run `ruff check crowbarr tests integrations packaging` and `pytest`.
- **Test coverage**: Include behavioral tests for queue transitions, publication safety, and integrations. Do not download models in unit tests.
- **Automation first**: Features should operate via background discovery, events, and durable queues—not manual per-file triggers.

## Releases & Packaging

- This fork's `intel` branch uses `intel-image.yml` to test, build and publish
  `ghcr.io/jmello86/crowbarr:intel` and `latest-intel`, plus a `sha-COMMIT-intel` tag.
  Publishing requires the installed-runtime smoke checks and server health check.
  GitHub-hosted runners have no Intel GPU; record real XPU verification separately.
- The upstream CPU/CUDA and native release workflow below still targets `main`.

- Pushing a new `APPLICATION_VERSION` to `main` triggers the release workflow (builds native packages/containers and creates tags/releases). Do not create release tags manually.
- For packaging changes, run the Release workflow with `verify_only` on your branch to validate native dependencies before release.

## Security & UI

- **Sensitive data**: Never commit credentials, server inventories, chat exports, media files, generated subtitles, or model caches.
- **Frontend**: Use standard, accessible Bootstrap controls. Always render user-controlled content as plain text, never raw HTML.

