import hashlib
import json
import multiprocessing
import time
import wave

import httpx
import pytest

from crowbarr import inference, processor, service
from crowbarr.audit import _WordTimeIndex
from crowbarr.config import ConfigStore, Settings
from crowbarr.db import Database
from crowbarr.external_inference import CONTRACT, transcribe_external, validate_response
from crowbarr.subtitles import Word


@pytest.mark.parametrize("words", [
    [Word(0, 1, "a", .9), Word(1, 3, "b", .9), Word(1, 2, "c", .9), Word(2, 3, "d", .9)],
    [Word(2, 3, "a", .9), Word(0, 1, "b", .9)],
    [Word(4, 2, "invalid", .9), Word(1, 2, "valid", .9)],
    [Word(1, float("nan"), "invalid", .9), Word(1, 2, "valid", .9)],
])
def test_index_preserves_order_and_exact_containment(words):
    index = _WordTimeIndex(words)
    for start, end in [(0, 3), (1, 2), (1, 1), (2, 3), (0, 2), (3, 2), (float("nan"), 3)]:
        assert index.contained(start, end) == [w for w in words if w.start >= start and w.end <= end]


def test_cached_recognition_does_not_materialize_audio(tmp_path):
    media, audio = tmp_path / "video.mkv", tmp_path / "never.wav"
    media.write_bytes(b"fixture")
    calls = []

    def materialize():
        calls.append("decode")
        return audio

    def recognize(*_):
        calls.append("recognize")
        return [Word(0, 1, "hello", .9)], []

    settings = Settings()
    arguments = media, audio, settings, tmp_path / "state", tmp_path / "models", recognize
    assert not processor._recognized_words(*arguments, ensure_audio=materialize)[2]
    assert processor._recognized_words(*arguments, ensure_audio=materialize)[2]
    assert calls == ["decode", "recognize"]


def test_warm_and_external_off_preserve_old_fingerprint():
    from crowbarr.config import FINGERPRINT_FIELDS

    settings = Settings(warm_model_seconds=60)
    original = {k: getattr(settings, k) for k in FINGERPRINT_FIELDS if k != "high_accuracy"}
    assert settings.fingerprint() == hashlib.sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()
    assert Settings().fingerprint() == settings.fingerprint()


def test_completed_reconciles_one_path_without_waking_full_scan(tmp_path, monkeypatch):
    store, db = ConfigStore(tmp_path), Database(tmp_path / "crowbarr.db")
    daemon = service.Service(store, db)
    queued, policies = [], []
    monkeypatch.setattr(service, "queue_media", lambda path, *_: queued.append(str(path)))
    monkeypatch.setattr(db, "refresh_library_policy", lambda paths: policies.extend(paths))
    daemon.reconcile_completed({"media": "/media/one.mkv"})
    assert queued == policies == ["/media/one.mkv"]
    assert not daemon.scan_event.is_set()


def external_settings():
    return Settings(external_asr={"enabled": True, "url": "http://private-asr:8000/v1",
                                 "api_key": "test-key", "model": "whisper", "revision": "pinned-v1"})


def response():
    return {"contract": CONTRACT, "model": "whisper", "revision": "pinned-v1",
            "speech_filter": True, "language": "en", "language_probability": .95,
            "words": [{"word": "Hello", "start": .1, "end": .5, "probability": .9}]}


@pytest.mark.parametrize("change", [
    {"contract": None}, {"revision": "wrong"}, {"speech_filter": False},
    {"language_probability": None}, {"words": [{"word": "Hello", "start": .1, "end": .5}]},
])
def test_external_rejects_missing_evidence(change):
    with pytest.raises(RuntimeError):
        validate_response({**response(), **change}, external_settings(), 1, True)


def test_external_endpoint_is_explicit_and_secrets_are_redacted(tmp_path, monkeypatch):
    settings = external_settings()
    store = ConfigStore(tmp_path)
    store.save(settings)
    assert not Settings().external_asr.enabled
    assert store.public()["external_asr"]["has_api_key"]
    assert "api_key" not in store.public()["external_asr"]
    assert settings.fingerprint() != Settings().fingerprint()
    audio = tmp_path / "chunk.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 16000, 16000, "NONE", "not compressed"))
        wav.writeframes(b"\0" * 32000)
    client = httpx.Client

    def handler(request):
        assert request.url.path == "/v1/audio/transcriptions"
        assert request.headers["Authorization"] == "Bearer test-key"
        assert b"chunk.wav" in request.read()
        return httpx.Response(200, json=response())

    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))
    monkeypatch.setattr(inference.transcribe, "progress", None, raising=False)
    words, issues = transcribe_external(audio, settings)
    assert words == [Word(.1, .5, "Hello", .9)]
    assert not issues
    assert inference.transcribe.runtime["backend"] == "external"


def test_warm_process_is_reused_and_closed(tmp_path):
    settings = Settings(device="xpu", compute_type="float16", warm_model_seconds=45)
    db = Database(tmp_path / "crowbarr.db")
    context = multiprocessing.get_context("spawn")
    # Missing files take the real superseded path, without any model/GPU or media writes.
    jobs = [db.enqueue(str(tmp_path / f"missing-{i}.mkv"), "fixture", None, 0, origin="manual")
            for i in range(2)]
    warm = service._WarmSession(context, str(tmp_path), ("test",), False)
    pid = warm.child.pid
    try:
        for identifier in jobs:
            job = db.claim()
            assert job["id"] == identifier
            warm.submit(job, settings)
            deadline = time.monotonic() + 15
            while warm.child.is_alive() and not warm.completed and time.monotonic() < deadline:
                warm.wait(.2)
            assert warm.completed and warm.child.pid == pid
            assert db.get(identifier)["state"] == "superseded"
    finally:
        warm.close()


def test_matching_blocks_reused_only_within_job(monkeypatch):
    from crowbarr import subtitles

    original = subtitles.SequenceMatcher
    calls = []

    def counter(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(subtitles, "SequenceMatcher", counter)
    source, words = ["one", "two", "three"], ["noise", "one", "two", "three"]
    token = subtitles.match_cache.set({})
    try:
        first = subtitles.matching_blocks(source, words)
        assert subtitles.matching_blocks(source[:], words[:]) == first
        assert len(calls) == 1
        subtitles.matching_blocks(source, words[::-1])
        assert len(calls) == 2
    finally:
        subtitles.match_cache.reset(token)
    assert subtitles.matching_blocks(source, words) == first
    assert len(calls) == 3
