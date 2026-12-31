# 0.4.21 performance candidate (Intel fork)

This branch merges the official main commit 19132428786ffdbc8898a26f3300efc445f57ada
(0.4.20) into the Intel fork at 69099b6c75e6f963cc7a8cbe1751a98842dd3f8b.
Original Intel precision fixes, render-device identification, concurrent ARR
catalog and incremental queue checks remain in place. Upstream now publishes
passing High Accuracy retimed results and can remove only a Bazarr download
that Crowbarr itself acquired and rejected (with a backup); isolate tests so
this cannot change existing media. High Accuracy now reuses unfiltered word
evidence rather than performing a second filtered recognition pass.

## Local inference, recommended first

Defaults remain unchanged. In Settings → Speech processing → Advanced, set
**Keep Intel model warm (seconds)** to 90 for a controlled A770 comparison (0
restores fresh job processes). The parent still claims one job at a time,
supervises generation/cancellation/timeouts and can kill the entire child
process group. Priority class, model/processing configuration, pause, idle TTL,
memory pressure, failed jobs, and shutdown retire the worker. The same worker
can reuse both the XPU model and the CPU multilingual detector. The worker does
not reserve GPU capacity globally. Fresh global XPU VRAM telemetry gates warm mode;
unsupported or stale memory telemetry is not treated as proof of available capacity.
After reclamation a cached low measurement may defer work until the next probe. A production TTL must be chosen using measured
VRAM headroom and interference with other services. Do not turn off existing
resource protections while testing.

Other changes apply without a new setting: indexed word lookup, per-job exact
lexical matching-block cache, no needless empty-source match, lazy audio
materialization, and targeted post-job file reconciliation instead of immediate
whole-catalog scans. The periodic full scanner still handles missed changes.
The audit policy and default internal fingerprints/recognition cache remain
unchanged. No library-wide recheck is necessary for the performance patch.

## External recognition (disabled by default)

Point Crowbarr at the centralized **private** speech endpoint only after testing
its contract. A generic OpenAI-compatible Whisper response usually does not
supply the required word confidence and independently detected language
confidence. The adapter fails closed without silently converting absent
confidence into a passing verdict. Do not send library audio to a third-party
host, and do not proxy machine APIs unnecessarily. Use the existing scoped
service credential. Select "Use for new work; keep finished results" when
changing model/backend if the owner does not want to re-audit settled items.

The private service or an explicitly configured local adapter must accept
POST <base-url>/audio/transcriptions (e.g. base ending in /v1). Multipart fields:
file (bounded PCM WAV), model, revision, response_format=verbose_json,
timestamp_granularities[]=word, expected_language, speech_filter (true/false),
contract=crowbarr-word-confidence-v1. Whisper still must detect language
independently; expected_language is not proof of language. The response must be
JSON matching this example:

```json
{"contract":"crowbarr-word-confidence-v1","model":"whisper","revision":"pinned-v1","speech_filter":true,"language":"en","language_probability":0.97,"words":[{"word":"hello","start":0.1,"end":0.5,"probability":0.92}]}
```

Word times are relative to the uploaded clip, all finite/in-bounds and
monotone, probabilities 0..1. Mark uncertain recognition comparable to the
internal backend as probability zero. Do not invent confidence. Return actual
model/revision, filter used, independently detected language and actual
confidence. A mismatched or unavailable service is not silently retried on
local GPU because that would compromise centrally managed scheduling and cache
provenance; disable the external setting to return to internal recognition.
Local distributed CPU language preflight and existing audit/retiming remain.
An opted-in external model has separate signature and transcript keys.

The centralized AI scheduler can later own GPU residency, concurrency, model
choice and cross-client resource management. This branch only implements the
client adapter, not the scheduler or the server-side evidence adapter.

## Sandbox qualification

Build only an isolated candidate from the pinned branch/commit with
Dockerfile.intel. Follow homelab policy and the Crowbarr performance playbook.
Use a disposable copy of appdata, explicitly approved test fixtures and a
separate port; exclude real ARR/Plex/Bazarr credentials, library writes, automatic
updates and whole-library scans. Do not publish a release or replace production.
Compare current and candidate, same files/model/settings: cold/warm per-stage
time, actual backend, GPU load/VRAM, loaded PCIe width/speed, Mover/storage I/O,
discovery DB traffic, cache hits and subtitle content/evidence. Test worker
cancellation, shutdown, TTL, manual-vs-background priority, replacement requests,
and XPU fallback. Verify external contract with a private mock and then an approved
private endpoint if it exists; do not enable external mode until real response
evidence is equivalent. Report results and propose a production cutover only after
the owner approves.
