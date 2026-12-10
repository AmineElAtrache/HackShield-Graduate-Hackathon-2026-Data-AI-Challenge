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


def stub_asr(monkeypatch, raw_turns, *, calls=None, duration_ms=14880):
    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")

    def fake(**options):
        if calls is not None:
            calls.append(options)
        return {"sessionId": "s", "transcript": " ".join(t["transcript"] for t in raw_turns),
                "audioDurationMs": duration_ms, "turns": raw_turns}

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
    assert {"الكسيدة", "دخل فيا", "ضربني", "ماكانتش كسيدة", "الموطور", "البان", "درهم"} <= set(
        call["request"]["keywords"]
    )
    assert [(t.turn_id, t.start_ms, t.end_ms) for t in transcript.turns] == [(0, 0, 10220), (1, 10700, 14380)]


@pytest.mark.parametrize("body", [{"turns": [], "transcript": ""}, {"turns": [{"turnId": 0}]}, {"turns": [{"turnId": 0, "startMs": 9, "endMs": 1,
                                                                         "transcript": "x"}]}, ["not", "a", "dict"]])
def test_transcribe_marks_malformed_responses(monkeypatch, body):
    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")
    monkeypatch.setattr(audio, "_asr_post", lambda **_: body)
    assert audio.transcribe(wav_bytes()).status == "asr_invalid_response"


def test_transcribe_retries_one_temporary_failure_with_the_original_wav(monkeypatch):
    content = wav_bytes()
    attempts = []

    def fake(**options):
        attempts.append(options["content"])
        if len(attempts) == 1:
            raise TimeoutError
        return {"turns": CONSISTENT}

    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")
    monkeypatch.setattr(audio, "_asr_post", fake)
    assert audio.transcribe(content).status == "transcribed"
    assert attempts == [content, content]


@pytest.mark.anyio
async def test_hosted_audio_timeout_holds_payment_and_serves_the_original_note(client, monkeypatch):
    attempts = []

    def timed_out(**options):
        attempts.append(options["content"])
        raise TimeoutError

    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")
    monkeypatch.setattr(audio, "_asr_post", timed_out)
    content = wav_bytes()
    response = await client.post("/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
                                 files={"audio": ("note.wav", content, "audio/wav")})
    result = response.raise_for_status().json()
    d = result["decision"]
    assert (d["route"], d["eligible_amount_cents"], d["fraud_score"]) == ("human_review", None, 0)
    assert d["route_reasons"] == ["claimant_statement_date_unclear"]
    assert {"C-03", "ev-audio-statement"} <= set(d["citations"])
    assert "statement_asr_timeout" in result["evidence_store"]["consistency"]["issues"]
    run_id = response.headers["X-Run-Id"]
    saved = (await client.get(f"/api/claims/{run_id}")).raise_for_status().json()
    assert saved["verification"]["status"] == "verified"
    assert saved["review"]["status"] == "pending"
    clip = await client.get(f"/api/claims/{run_id}/attachments/{saved['audio']['attachment_id']}")
    assert clip.content == content and attempts == [content, content]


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


@pytest.mark.parametrize("text,kind,value", [
    ("وقع لي حادث يوم سبعة عشر نونبر الفان وستة وعشرون", "incident_date", "2026-11-17"),
    ("وقع لي حادث يوم سبعتاشر نونبر الفان وستة وعشرون", "incident_date", "2026-11-17"),
    ("وقع الحادث نهار تسعود نونبر ألفين وستة وعشرين", "incident_date", "2026-11-09"),
    ("الدوفي هو الف تمنمائة وخمسون يورو", "amount_cents", 185000),
    ("الدوفي ثلاثة آلاف وأربعمائة يورو", "amount_cents", 340000),
    ("الحادث يوم تمنتاش ماي", "incident_date", "--05-18"),
])
def test_spoken_arabic_numbers_retain_the_original_turn_quote(text, kind, value):
    turn = audio.Turn(turn_id=4, start_ms=100, end_ms=1600, text=text)
    fact, = audio.statement_facts([turn])
    assert (fact.kind, fact.value, fact.turn_id) == (kind, value, 4)
    assert fact.quote in turn.text


@pytest.mark.parametrize("text,amounts", [
    ("الدوفي ألف وخمسمية درهم", [(150000, "MAD")]),
    ("ثلاثة لاف وربعمية درهم", [(340000, "MAD")]),
    ("خَمْسة و عِشْرين دْرْهَم", [(2500, "MAD")]),
    ("خلصت ميتين وخمسين درهم", [(25000, "MAD")]),
    ("MAD 3 400,50. خمسة دراهم. 1 850 EUR.", [(340050, "MAD"), (500, "MAD"), (185000, "EUR")]),
    ("الدوفي 200 DHS والفاتورة 210 DH", [(20000, "MAD"), (21000, "MAD")]),
    ("الدوفي 200 dirham والفاتورة 210 dh", [(20000, "MAD"), (21000, "MAD")]),
    ("الدّوفي تْسْعود لاف وتْمَنْمية أورو", [(980000, "EUR")]),
])
def test_currency_is_preserved_and_only_euros_compare_to_euro_form(text, amounts):
    facts = audio.statement_facts([audio.Turn(turn_id=1, start_ms=20, end_ms=8000, text=text)])
    assert [(f.value, f.currency) for f in facts] == amounts
    expected = ["statement_amount_conflict"] if (980000, "EUR") in amounts else []
    assert audio.statement_conflicts(facts, INCIDENT, DECLARED, "collision") == expected


def test_moroccan_claim_vocabulary_examples():
    samples = json.loads((ROOT / "demo/darija/vocabulary.json").read_bytes())["samples"]
    def facts(index):
        return audio.statement_facts([audio.Turn(turn_id=0, start_ms=0, end_ms=5000, text=samples[index]["text"])])
    assert [(f.kind, f.value) for f in facts(0)] == [
        ("incident_date", "2026-11-17"), ("amount_cents", 150000), ("event_type", "collision")]
    assert not [f for f in facts(1) if f.kind == "amount_cents"]
    assert [(f.value, f.currency) for f in facts(2)] == [(300000, "MAD"), (340000, "MAD")]
    assert [(f.kind, f.value) for f in facts(3)] == [("amount_cents", 25000), ("event_type", "no_collision")]


@pytest.mark.parametrize("event,value", [
    ("الكسيدة وقعات", "collision"), ("دخل فيا", "collision"), ("ضربني", "collision"),
    ("ماكانتش كسيدة", "no_collision"), ("الموطور حبس", "mechanical_failure"),
    ("البان وقعات", "mechanical_failure"),
])
def test_darija_event_terms_keep_the_spoken_date(event, value):
    note = statement([{"turnId": 0, "startMs": 150, "endMs": 4000,
                       "transcript": f"{event} نهار سبعتاش نونبر ألفين وستة وعشرين."}])
    assert [(f["kind"], f["value"]) for f in note.attributes["facts"]] == [
        ("incident_date", "2026-11-17"), ("event_type", value)]
    assert note.attributes["unclear_date_turn_ids"] == []


@pytest.mark.parametrize("spoken,amounts,units", [
    ("الدوفي فيه مليون وعشرين ريال", [], ["مليون", "ريال"]),
    ("الدوفي فيه خمسين رْيَال", [], ["رْيَال"]),
    ("الدوفي فيه مليون.", [], ["مليون"]),
    ("الدوفي فيه مليون درهم.", [(100000000, "MAD")], []),
    ("الدوفي فيه 1500 درهم والتصليح كان غادي يكلف مليون", [(150000, "MAD")], ["مليون"]),
])
def test_ambiguous_units_keep_words_without_a_guessed_conversion(spoken, amounts, units):
    note = statement([{"turnId": 0, "startMs": 150, "endMs": 4000, "transcript": spoken}])
    assert [(f["value"], f["currency"]) for f in note.attributes["facts"]] == amounts
    expected = [{"turn_id": 0, "quote": unit} for unit in units]
    assert note.attributes["ambiguous_amount_units"] == expected
    assert note.attributes["turns"][0]["text"] == spoken
    assert ("statement_amount_unit_ambiguous" in note.attributes["issues"]) == bool(units)


@pytest.mark.parametrize("rate,day,source,spoken,conflict", [
    (None, None, None, "ألف وخمسمية درهم", False),
    ("10", None, "Synthetic QA rate", "ألف وخمسمية درهم", False),
    (None, "2026-11-17", "Synthetic QA rate", "ألف وخمسمية درهم", False),
    ("10", "2026-11-17", None, "ألف وخمسمية درهم", False),
    ("0", "2026-11-17", "Synthetic QA rate", "ألف وخمسمية درهم", False),
    ("10", "2026-02-31", "Synthetic QA rate", "ألف وخمسمية درهم", False),
    ("10.0", "2026-11-17", "Synthetic QA rate", "ألف وخمسمية درهم", True),
    ("10", "2026-11-17", "Synthetic QA rate", "18 500 درهم", False),
])
@pytest.mark.anyio
async def test_mad_amount_compares_only_with_complete_valid_rate(client, monkeypatch, rate, day, source, spoken, conflict):
    for key, value in (("MAD_PER_EUR", rate), ("RATE_DATE", day), ("RATE_SOURCE", source)):
        if value is None:
            monkeypatch.delenv(f"VERICLAIM_FX_{key}", raising=False)
        else:
            monkeypatch.setenv(f"VERICLAIM_FX_{key}", value)
    stub_asr(monkeypatch, [{"turnId": 0, "startMs": 150, "endMs": 3000,
                           "transcript": f"الدوفي هو {spoken}. وفاتورة أخرى فيها مليون ريال."}])
    response = await client.post("/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
                                 files={"audio": ("note.wav", wav_bytes(seconds=4), "audio/wav")})
    result = response.raise_for_status().json()
    run_id = response.headers["X-Run-Id"]
    saved = (await client.get(f"/api/claims/{run_id}")).raise_for_status().json()
    decision = saved["decision"]
    assert decision["route"] == ("human_review" if conflict else "automatic")
    assert decision["eligible_amount_cents"] == (None if conflict else 155000)
    assert decision["fraud_score"] == 0 and saved["verification"]["status"] == "verified"
    audio_evidence = next(e["attributes"] for e in result["evidence_store"]["evidences"]
                          if e["evidence_id"] == "ev-audio-statement")
    assert audio_evidence["conflicts"] == (["statement_amount_conflict"] if conflict else [])
    assert audio_evidence["issues"] == ["statement_amount_unit_ambiguous", "statement_currency_mismatch"]
    assert set(audio_evidence["issues"]) <= set(result["evidence_store"]["consistency"]["issues"])
    fact, = audio_evidence["facts"]
    assert (fact["value"], fact["currency"], fact["quote"]) == (
        1850000 if spoken.startswith("18") else 150000, "MAD", spoken)
    if rate in {"10", "10.0"} and day == "2026-11-17" and source:
        assert audio_evidence["exchange_rate"] == {"mad_per_eur": rate, "date": day, "source": source}
    else:
        assert "exchange_rate" not in audio_evidence


UNCLEAR = [{"turnId": 2, "startMs": 1980, "endMs": 5660,
            "transcript": "الحادث وقع اليوم صباحا وين ضرب 26 في الدار"},
           {"turnId": 3, "startMs": 6380, "endMs": 12060,
            "transcript": "صدمة طوموبيل وخرب الباب اليسر الدوفة هو والتامان وخمسون يورو"}]


@pytest.mark.parametrize("full_date,window_date,full_amount,expected,flagged", [
    ("9", "تسعة", None, ["statement_date_conflict"], []),
    ("9", "19", None, [], [2]),
    ("9", "تسعة", "50", ["statement_date_conflict", "statement_amount_conflict"], []),
    ("17", "سبعة عشر", "1850", [], []),
])
@pytest.mark.anyio
async def test_arabic_retry_uses_the_same_recording_and_confirms_cited_facts(
    client, monkeypatch, full_date, window_date, full_amount, expected, flagged,
):
    primary = {"turnId": 2, "startMs": 1980, "endMs": 10000,
               "transcript": "الحادث وقع اليوم فالباركينغ. الدوفي خمسون يورو"}
    full_text = f"الحادث وقع يوم {full_date} نونبر 2026"
    if full_amount:
        full_text += f". الدوفي {full_amount} يورو"
    full = {"turnId": 0, "startMs": 1980, "endMs": 10000, "transcript": full_text}
    excerpt = {"turnId": 0, "startMs": 200, "endMs": 5100,
               "transcript": f"الحادث وقع يوم {window_date} نونبر ألفين وستة وعشرين"}
    original = wav_bytes(seconds=13)
    calls = []

    def fake(**options):
        alternate_reading = {"turnId": 0, "startMs": 150, "endMs": 2000, "transcript": "الحادث وقع اليوم"}
        readings = [primary, full, excerpt, alternate_reading]
        reading = readings[len(calls)]
        calls.append(options)
        return {"turns": [reading]}

    monkeypatch.setenv("VERICLAIM_ALLOW_HOSTED_AUDIO", "1")
    monkeypatch.setenv("META_API_KEY", "test-only-value")
    monkeypatch.setattr(audio, "_asr_post", fake)
    response = await client.post("/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
                                 files={"audio": ("note.wav", original, "audio/wav")})
    result = response.raise_for_status().json()
    run_id = response.headers["X-Run-Id"]
    saved = (await client.get(f"/api/claims/{run_id}")).raise_for_status().json()
    attributes = next(e["attributes"] for e in result["evidence_store"]["evidences"]
                      if e["evidence_id"] == "ev-audio-statement")
    assert attributes["conflicts"] == expected
    assert attributes["unclear_date_turn_ids"] == flagged
    held = bool(expected or flagged)
    assert saved["decision"]["route"] == ("human_review" if held else "automatic")
    assert saved["decision"]["eligible_amount_cents"] == (None if held else 155000)
    assert saved["decision"]["fraud_score"] == 0
    assert saved["verification"]["status"] == "verified"
    assert [call["request"]["languageBias"] for call in calls] == [
        ["French", "Arabic"], *([["Arabic"]] * (3 if flagged else 2))]
    assert calls[0]["content"] == calls[1]["content"] == original
    assert audio.validate_wav(calls[2]["content"]).duration_ms == audio.DATE_WINDOW_MS
    assert all("17" not in call["request"]["keywords"] and "9" not in call["request"]["keywords"] for call in calls)
    amount, = [f for f in attributes["facts"] if f["kind"] == "amount_cents"]
    assert amount["value"] == 5000 and amount["corroborated"] == (full_amount == "50")
    if not flagged:
        date_fact, = [f for f in attributes["facts"] if f["kind"] == "incident_date"]
        turn = next(turn for turn in attributes["turns"] if turn["turn_id"] == date_fact["turn_id"])
        assert date_fact["quote"] in turn["text"] and date_fact["corroborated"] is True
        assert turn["start_ms"] == 1780 and turn["end_ms"] == 6680
    clip = await client.get(f"/api/claims/{run_id}/attachments/{saved['audio']['attachment_id']}")
    assert clip.content == original


def test_arabic_alternate_window_corroborates_day_and_month_with_disputed_year():
    def caption(text):
        return audio.Transcript(status="transcribed", model=audio.ASR_MODEL, turns=[
            audio.Turn(turn_id=0, start_ms=1980, end_ms=5700, text=text)])

    original = caption("الحادث وقع اليوم")
    recheck = audio.ArabicRecheck(0, caption("الحادث وقع يوم يناير الفين وستة وعشرون"),
                                  caption("الحادث وقع يوم تسعة نونبر الفين وعشرون"),
                                  caption("الحادث وقع يوم 9 نونبر 2026"))
    evidence = audio.statement_evidence(original, "att-" + "a" * 32, incident_date=INCIDENT,
                                        declared_amount_cents=DECLARED, incident_type="collision",
                                        arabic_recheck=recheck)
    date_fact, = evidence.attributes["facts"]
    assert date_fact["value"] == "--11-09" and date_fact["corroborated"] is True
    assert evidence.attributes["conflicts"] == ["statement_date_conflict"]
    assert evidence.attributes["unclear_date_turn_ids"] == [0]


def test_unreadable_date_holds_payment_without_inventing_a_conflict_or_modifying_fraud():
    note = statement(UNCLEAR)
    assert note.attributes["unclear_date_turn_ids"] == [2]
    assert note.attributes["conflicts"] == []
    assert [f["kind"] for f in note.attributes["facts"]] == ["event_type"]
    case = prepare_claim(ROOT / "data", "CLM-SYN-001", statement=note)
    decision = case.result["decision"]
    assert (decision["route"], decision["eligible_amount_cents"], decision["fraud_score"]) == ("human_review", None, 0)
    assert decision["route_reasons"] == ["claimant_statement_date_unclear"]
    assert {"C-03", "ev-audio-statement"} <= set(decision["citations"])
    request = make_request("4" * 32, case.snapshot, case.contract_sha256, decision)
    assert request["snapshot"]["statement_date_unclear"] is True
    assert request["snapshot"]["statement_conflicts"] == []
    assert verify_request(request)["status"] == "verified"
    assert prepare_claim(ROOT / "data", "CLM-SYN-003", statement=note).result["decision"]["route"] == "fraud_review"


@pytest.mark.parametrize("heard,expected", [
    ("2026-11-09", "conflicts with the form date 2026-11-17"),
    ("2026-11-17", "matches the form date 2026-11-17"), (None, "Date still unclear"),
])
@pytest.mark.anyio
async def test_reviewer_can_annotate_only_the_flagged_turn(client, monkeypatch, heard, expected):
    stub_asr(monkeypatch, UNCLEAR)
    posted = await client.post("/api/claims/upload", data={"claim_json": json.dumps({"fixture_id": "CLM-SYN-001"})},
                               files={"audio": ("note.wav", wav_bytes(seconds=13), "audio/wav")})
    run_id = posted.raise_for_status().headers["X-Run-Id"]
    detail = f"/api/claims/{run_id}"
    before = (await client.get(detail)).json()
    url = f"/api/reviews/{run_id}/voice-date"
    check = {"expected_revision": 0, "turn_id": 2, "heard_date": heard}
    assert (await client.post(url, json={**check, "turn_id": 3})).status_code == 422
    assert (await client.post(url, json={**check, "heard_date": "2026-02-31"})).status_code == 422
    assert (await client.post(url, json=check)).status_code == 200
    assert (await client.post(url, json=check)).status_code == 409
    after = (await client.get(detail)).json()
    event, = after["review"]["events"]
    assert event["actor"] == "local_reviewer" and event["action"] == "check_voice_date"
    assert before["audio"]["attachment_id"] in event["reason"]
    assert "1980–5660 ms" in event["reason"] and expected in event["reason"]
    assert after["review"]["status"] == "pending" and after["review"]["revision"] == 1
    assert all(after[k] == before[k] for k in ("decision", "verification", "evidence_store", "audio"))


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
@pytest.mark.parametrize(
    "note", json.loads((ROOT / "demo/audio/scripts.json").read_bytes()), ids=lambda note: note["file"],
)
async def test_demo_upload_with_photo_estimate_and_scripted_transcript(client, monkeypatch, note):
    """Exercise all six demo WAVs offline using the original scripts as the ASR control."""
    demo = ROOT / "demo"
    wav = (demo / "audio" / note["file"]).read_bytes()
    duration = audio.validate_wav(wav).duration_ms
    raw_turn = {"turnId": 0, "startMs": 0, "endMs": duration, "transcript": note["text"]}
    calls = []
    stub_asr(monkeypatch, [raw_turn], calls=calls, duration_ms=duration)

    vision = json.loads((demo / "vision-replay.json").read_bytes())
    claim = {"fixture_id": note["claim_id"], "vision_run_id": vision["run_id"],
             "vision_attachment_id": vision["attachment_id"]}
    photo = ROOT / "web/public/damage-sample.webp"
    response = await client.post(
        "/api/claims/upload", data={"claim_json": json.dumps(claim), "vision_json": json.dumps(vision)},
        files={"audio": (note["file"], wav, "audio/wav"), "photo": (photo.name, photo.read_bytes(), "image/webp"),
               "estimate": ("estimate.pdf", (demo / "estimate.pdf").read_bytes(), "application/pdf")},
    )
    run_id = response.raise_for_status().headers["X-Run-Id"]
    saved = (await client.get(f"/api/claims/{run_id}")).raise_for_status().json()
    statement = next(item["attributes"] for item in saved["evidence_store"]["evidences"]
                     if item["evidence_id"] == "ev-audio-statement")
    assert calls[0]["content"] == wav
    assert saved["verification"]["status"] == "verified"
    assert saved["decision"]["route"] == note["expected_route"]
    assert saved["decision"]["eligible_amount_cents"] == (None if note["expected_conflicts"] else 155000)
    assert statement["conflicts"] == note["expected_conflicts"]
    playback = await client.get(f"/api/claims/{run_id}/attachments/{saved['audio']['attachment_id']}")
    assert playback.raise_for_status().content == wav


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
