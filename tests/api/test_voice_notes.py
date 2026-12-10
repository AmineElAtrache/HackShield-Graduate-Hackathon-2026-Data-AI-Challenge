import io
import json
import wave
from datetime import date

import pytest

from src.vericlaim import audio
from src.vericlaim.arbiter import decide
from src.vericlaim.pipeline import prepare_claim
from src.vericlaim.verifier import make_request, verify_request
from test_fixture_api import ROOT
from test_pdf_upload import anyio_backend, client  # noqa: F401


INCIDENT = date(2026, 11, 17)
DECLARED = 185000
# Transcripts returned by Muse Voice Transcribe for the synthetic notes in demo/audio.
CONSISTENT = [
    {"turnId": 0, "startMs": 0, "endMs": 10220, "transcript": (
        "Bonjour. J'ai eu un accident le 17 novembre 2026 en me garant. Une voiture a heurté ma portière gauche.")},
    {"turnId": 1, "startMs": 10700, "endMs": 14380, "transcript": "Le devis du garage est de 1850 euros."},
]
DATE_CONFLICT = [{"turnId": 0, "startMs": 0, "endMs": 14060, "transcript": (
    "Bonjour, l'accident a eu lieu le neuf novembre deux mille-vingt-six sur le parking. Une voiture a heurté "
    "ma portière gauche. Le devis est de mille-huit-cent-cinquante euros.")}]


def wav_bytes(*, rate=24000, channels=1, width=2, seconds=1.0):
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(b"\0" * int(rate * seconds) * channels * width)
    return output.getvalue()


def turns(raw):
    return [audio.Turn(turn_id=t["turnId"], start_ms=t["startMs"], end_ms=t["endMs"], text=t["transcript"]) for t in raw]


def stub_asr(monkeypatch, raw_turns, *, calls=None):
    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")

    def fake(**options):
        if calls is not None:
            calls.append(options)
        return {"sessionId": "s", "transcript": " ".join(t["transcript"] for t in raw_turns),
                "audioDurationMs": 14880, "turns": raw_turns}

    monkeypatch.setattr(audio, "_asr_post", fake)


@pytest.mark.parametrize("kwargs,code", [
    ({"rate": 44100}, "wav_format_unsupported"),
    ({"channels": 2}, "wav_format_unsupported"),
    ({"width": 1}, "wav_format_unsupported"),
    ({"seconds": 121, "rate": 16000}, "audio_too_long"),
    ({"seconds": 0}, "audio_empty"),
])
def test_wav_validation_rejects_unsupported_audio(kwargs, code):
    with pytest.raises(audio.AudioError, match=f"^{code}$"):
        audio.validate_wav(wav_bytes(**kwargs))


def test_wav_validation_rejects_non_wav_bytes():
    with pytest.raises(audio.AudioError, match="^wav_required$"):
        audio.validate_wav(b"ID3" + b"\0" * 100)
    assert audio.validate_wav(wav_bytes(rate=16000, seconds=2)).duration_ms == 2000


def test_transcribe_requires_explicit_hosted_audio_permission(monkeypatch):
    monkeypatch.delenv("VERICLAIM_ALLOW_HOSTED_AUDIO", raising=False)
    monkeypatch.setenv("META_API_KEY", "test-only-value")
    monkeypatch.setattr(audio, "_asr_post", lambda **_: pytest.fail("Unexpected hosted audio call"))
    assert audio.transcribe(wav_bytes()).status == "asr_not_authorized"


def test_transcribe_sends_endpointing_request_and_keeps_turn_times(monkeypatch):
    calls = []
    stub_asr(monkeypatch, CONSISTENT, calls=calls)
    transcript = audio.transcribe(wav_bytes())
    (call,) = calls
    assert call["request"]["model"] == "muse-voice-transcribe-1.0"
    assert call["request"]["mode"] == "ENDPOINTING"
    assert call["request"]["audioEncoding"] == "WAV"
    assert call["request"]["languageBias"] == ["French", "Arabic"]
    assert [(t.turn_id, t.start_ms, t.end_ms) for t in transcript.turns] == [(0, 0, 10220), (1, 10700, 14380)]


@pytest.mark.parametrize("body", [{"turns": [{"turnId": 0}]}, {"turns": [{"turnId": 0, "startMs": 9, "endMs": 1,
                                                                         "transcript": "x"}]}, ["not", "a", "dict"]])
def test_transcribe_marks_malformed_responses(monkeypatch, body):
    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")
    monkeypatch.setattr(audio, "_asr_post", lambda **_: body)
    assert audio.transcribe(wav_bytes()).status == "asr_invalid_response"


def test_facts_cite_their_turn_and_spelled_numbers_are_read():
    facts = audio.statement_facts(turns(CONSISTENT))
    assert {(f.kind, f.value, f.turn_id) for f in facts} == {
        ("incident_date", "2026-11-17", 0), ("event_type", "collision", 0), ("amount_cents", 185000, 1),
    }
    spelled = audio.statement_facts(turns(DATE_CONFLICT))
    assert ("incident_date", "2026-11-09") in {(f.kind, f.value) for f in spelled}
    assert ("amount_cents", 185000) in {(f.kind, f.value) for f in spelled}
    for fact in spelled:
        assert fact.quote in audio.normalize_numbers(DATE_CONFLICT[0]["transcript"])


@pytest.mark.parametrize("text,expected", [
    ("J'ai eu un accident le 17 novembre 2026. Le devis est de 1850 euros.", []),
    ("L'accident a eu lieu le 9 novembre 2026.", ["statement_date_conflict"]),
    ("Le choc a eu lieu le 17/11/2026.", []),
    ("La réparation coûtera 3 400 €.", ["statement_amount_conflict"]),
    ("La réparation coûtera 1 900 €.", []),
    ("Il n'y a pas eu de collision, le moteur est tombé en panne.", ["statement_event_conflict"]),
    ("وقع لي حادث يوم 17 نونبر 2026 والدوفي 1850 يورو", []),
    ("وقع لي حادث يوم ٩ نونبر ٢٠٢٦", ["statement_date_conflict"]),
    ("My car was hit on November 17, 2026. The estimate is EUR 1850.", []),
    ("The white car is fine and nothing happened on 2 March 2026.", []),
])
def test_conflict_rules(text, expected):
    facts = audio.statement_facts([audio.Turn(turn_id=0, start_ms=0, end_ms=1000, text=text)])
    assert audio.statement_conflicts(facts, INCIDENT, DECLARED, "collision") == expected


def statement(raw):
    transcript = audio.Transcript(status="transcribed", model=audio.ASR_MODEL, turns=turns(raw))
    return audio.statement_evidence(transcript, "att-" + "a" * 32, incident_date=INCIDENT,
                                    declared_amount_cents=DECLARED, incident_type="collision")


def test_conflict_routes_an_automatic_claim_to_review_without_changing_fraud_or_payout():
    baseline = prepare_claim(ROOT / "data", "CLM-SYN-001")
    consistent = prepare_claim(ROOT / "data", "CLM-SYN-001", statement=statement(CONSISTENT))
    conflicted = prepare_claim(ROOT / "data", "CLM-SYN-001", statement=statement(DATE_CONFLICT))
    assert baseline.result["decision"]["route"] == consistent.result["decision"]["route"] == "automatic"
    decision = conflicted.result["decision"]
    assert decision["route"] == "human_review"
    assert decision["route_reasons"] == ["claimant_statement_conflict"]
    assert decision["eligible_amount_cents"] is None
    assert decision["fraud_score"] == baseline.result["decision"]["fraud_score"]
    assert {"C-03", "ev-audio-statement"} <= set(decision["citations"])


def test_fraud_route_keeps_priority_over_a_statement_conflict():
    conflicted = prepare_claim(ROOT / "data", "CLM-SYN-003", statement=statement(DATE_CONFLICT))
    assert conflicted.result["decision"]["route"] == "fraud_review"


def test_offline_verifier_recomputes_the_statement_route():
    case = prepare_claim(ROOT / "data", "CLM-SYN-001", statement=statement(DATE_CONFLICT))
    decision = case.result["decision"]
    request = make_request("4" * 32, case.snapshot, case.contract_sha256, decision)
    assert request["snapshot"]["statement_conflicts"] == ["statement_date_conflict"]
    assert verify_request(request)["status"] == "verified"
    for forbidden in ("neuf novembre", "turns", "att-"):
        assert forbidden not in json.dumps(request)
    automatic = decide(prepare_claim(ROOT / "data", "CLM-SYN-001").snapshot)
    stale = make_request("4" * 32, case.snapshot, case.contract_sha256, {**decision, **{
        key: automatic[key] for key in ("decision", "route", "eligible_amount_cents", "citations")}})
    with pytest.raises(ValueError):
        verify_request(stale)


@pytest.mark.anyio
@pytest.mark.parametrize("raw,route", [(CONSISTENT, "automatic"), (DATE_CONFLICT, "human_review")])
async def test_upload_voice_note_saves_turns_and_serves_wav(client, monkeypatch, raw, route):
    stub_asr(monkeypatch, raw)
    content = wav_bytes(seconds=2)
    response = await client.post(
        "/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
        files={"audio": ("note.wav", content, "audio/wav")},
    )
    assert response.status_code == 200, response.text
    run_id = response.headers["X-Run-Id"]
    saved = (await client.get(f"/api/claims/{run_id}")).raise_for_status().json()
    assert saved["decision"]["route"] == route
    assert saved["verification"]["status"] == "verified"
    assert saved["model_stages"]["voice_note"] == "transcribed"
    assert saved["audio"]["duration_ms"] == 2000
    (evidence,) = [e for e in saved["evidence_store"]["evidences"] if e["evidence_id"] == "ev-audio-statement"]
    assert evidence["source_type"] == "audio"
    assert [t["start_ms"] for t in evidence["attributes"]["turns"]] == [t["startMs"] for t in raw]
    served = await client.get(f"/api/claims/{run_id}/attachments/{saved['audio']['attachment_id']}")
    assert served.status_code == 200
    assert served.headers["content-type"] == "audio/wav"
    assert served.content == content


@pytest.mark.anyio
async def test_upload_rejects_compressed_or_stereo_audio(client, monkeypatch):
    stub_asr(monkeypatch, CONSISTENT)
    for content, code in ((b"ID3" + b"\0" * 64, "wav_required"), (wav_bytes(channels=2), "wav_format_unsupported")):
        response = await client.post(
            "/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
            files={"audio": ("note.wav", content, "audio/wav")},
        )
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == code


@pytest.mark.anyio
async def test_upload_without_hosted_audio_permission_keeps_the_baseline_route(client, monkeypatch):
    monkeypatch.delenv("VERICLAIM_ALLOW_HOSTED_AUDIO", raising=False)
    monkeypatch.setattr(audio, "_asr_post", lambda **_: pytest.fail("Unexpected hosted audio call"))
    response = await client.post(
        "/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
        files={"audio": ("note.wav", wav_bytes(), "audio/wav")},
    )
    saved = response.raise_for_status().json()
    assert saved["decision"]["route"] == "automatic"
    assert "statement_asr_not_authorized" in saved["evidence_store"]["consistency"]["issues"]
