"""Optional, local/private ASR endpoint with an explicit evidence contract."""
from __future__ import annotations

import json
import math
import wave
from pathlib import Path

import httpx

from .config import Settings
from .media import ReviewRequired
from .subtitles import Word

CONTRACT = "crowbarr-word-confidence-v1"
MAX_AUDIO_BYTES = 12 * 1024**2  # One bounded five-minute PCM chunk (with overlap).
MAX_RESPONSE_BYTES = 8 * 1024**2


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_response(payload, settings: Settings, duration: float, speech_filter: bool):
    """Never substitute invented confidence or silently accept generic verbose_json."""
    if not isinstance(payload, dict) or (
        payload.get("contract") != CONTRACT
        or payload.get("model") != settings.external_asr.model
        or payload.get("revision") != settings.external_asr.revision
        or payload.get("speech_filter") is not speech_filter
    ):
        raise RuntimeError("External ASR did not satisfy the requested evidence contract")
    confidence = payload.get("language_probability")
    if not _number(confidence) or not 0 <= confidence <= 1:
        raise RuntimeError("External ASR did not return valid language confidence")
    if payload.get("language") != settings.language or confidence < 0.65:
        raise ReviewRequired("External ASR could not establish the expected spoken language")
    records = payload.get("words")
    if not isinstance(records, list):
        raise RuntimeError("External ASR did not return word timestamps")
    words = []
    for record in records:
        if not isinstance(record, dict):
            raise RuntimeError("External ASR returned malformed word evidence")
        start, end, probability = (record.get(k) for k in ("start", "end", "probability"))
        word = record.get("word")
        if not (
            all(_number(v) for v in (start, end, probability))
            and 0 <= start < end <= duration + 0.1
            and 0 <= probability <= 1
            and isinstance(word, str) and word.strip()
            and (not words or start >= words[-1].start)
        ):
            raise RuntimeError("External ASR returned invalid word evidence")
        words.append(Word(start, end, word.strip(), probability))
    if not words:
        raise ReviewRequired("No speech found in the selected audio track")
    issues = []
    if sum(w.probability < 0.5 for w in words) / len(words) > 0.1:
        issues.append("More than 10% of recognized words have low confidence")
    return words, issues


def transcribe_external(audio: Path, settings: Settings, speech_filter: bool = True):
    from .inference import publish_runtime, transcribe

    external = settings.external_asr
    if not external.enabled:
        raise RuntimeError("External ASR is not enabled")
    if audio.stat().st_size > MAX_AUDIO_BYTES:
        raise RuntimeError("External ASR audio chunk exceeds its bounded request limit")
    with wave.open(str(audio), "rb") as stream:
        duration = stream.getnframes() / stream.getframerate()
    transcribe.runtime = {"backend": "external", "requested_backend": "external",
                          "model": external.model, "revision": external.revision,
                          "fallback_reason": None, "compute_type": "server-managed"}
    publish_runtime()
    headers = {"Authorization": f"Bearer {external.api_key}"} if external.api_key else {}
    try:
        with httpx.Client(timeout=external.timeout_seconds, follow_redirects=False, trust_env=False) as client:
            with audio.open("rb") as source, client.stream(
                "POST", external.url + "/audio/transcriptions",
                headers=headers, files={"file": ("chunk.wav", source, "audio/wav")},
                data={"model": external.model, "response_format": "verbose_json",
                      "timestamp_granularities[]": "word", "expected_language": settings.language,
                      "speech_filter": str(speech_filter).lower(), "contract": CONTRACT,
                      "revision": external.revision},
            ) as response:
                response.raise_for_status()
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise RuntimeError("External ASR response exceeded its bounded limit")
        payload = json.loads(content)
    except (httpx.HTTPError, ValueError, UnicodeError):
        # Don't log HTTP URLs, response bodies, bearer tokens, or media paths.
        raise RuntimeError("External ASR request failed; check the configured private service") from None
    result = validate_response(payload, settings, duration, speech_filter)
    callback = getattr(transcribe, "progress", None)
    if callback:
        callback(duration, duration)
    return result
