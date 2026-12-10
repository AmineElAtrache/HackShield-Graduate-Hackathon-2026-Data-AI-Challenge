"""Validate claimant voice notes, transcribe them with Muse Voice Transcribe and extract cited facts."""

from __future__ import annotations

import io
import json
import os
import re
import wave
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .arabic_numbers import normalize_cardinals
from .arbiter import Evidence


MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_AUDIO_MS = 120_000
SAMPLE_RATES = frozenset({16_000, 24_000})
ASR_URL = "https://api.meta.ai/v1/asr/transcribe"
ASR_MODEL = "muse-voice-transcribe-1.0"
ASR_TIMEOUT_SECONDS = 45
ASR_KEYWORDS = [
    "constat", "devis", "pare-chocs", "portière", "aile", "collision", "franchise", "sinistre", "panne",
    "الكسيدة", "دخل فيا", "ضربني", "ماكانتش كسيدة", "الموطور", "البان", "درهم", "نونبر",
    "الطوموبيل", "الكونسطا", "الدوفي", "الكاراج", "البارشوك", "الديباناج",
]
# An amount is a conflict only when it differs from the form by both of these margins.
AMOUNT_CONFLICT_MIN_CENTS = 5_000
AMOUNT_CONFLICT_MIN_PERCENT = 10

ConflictCode = Literal["statement_date_conflict", "statement_amount_conflict", "statement_event_conflict"]


class AudioError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class WavInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_rate: int
    duration_ms: int


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: Annotated[str, Field(max_length=4000)]


class Transcript(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["transcribed", "asr_unavailable", "asr_not_authorized", "asr_invalid_response", "asr_timeout"]
    model: str
    duration_ms: int | None = None
    turns: list[Turn] = Field(default_factory=list, max_length=200)


class StatementFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["incident_date", "amount_cents", "event_type"]
    value: str | int
    currency: Literal["EUR", "MAD"] | None = None
    turn_id: int
    quote: str
    corroborated: bool | None = None


@dataclass(frozen=True)
class ArabicRecheck:
    turn_id: int
    full: Transcript
    window: Transcript
    alternate_window: Transcript | None = None


class ExchangeRate(BaseModel):
    mad_per_eur: str
    date: date
    source: str


def _configured_exchange_rate() -> ExchangeRate | None:
    rate = os.getenv("VERICLAIM_FX_MAD_PER_EUR", "").strip()
    rate_date = os.getenv("VERICLAIM_FX_RATE_DATE", "").strip()
    source = os.getenv("VERICLAIM_FX_RATE_SOURCE", "").strip()
    if not source or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", rate) or Decimal(rate) <= 0:
        return None
    try:
        parsed_date = date.fromisoformat(rate_date)
    except ValueError:
        return None
    if rate_date != parsed_date.isoformat():
        return None
    return ExchangeRate(mad_per_eur=rate, date=parsed_date, source=source)


def validate_wav(content: bytes) -> WavInfo:
    if len(content) > MAX_AUDIO_BYTES:
        raise AudioError("audio_too_large")
    if not content.startswith(b"RIFF") or content[8:12] != b"WAVE":
        raise AudioError("wav_required")
    try:
        with wave.open(io.BytesIO(content), "rb") as reader:
            channels, width, rate, frames = (
                reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getnframes(),
            )
            if reader.getcomptype() != "NONE":
                raise AudioError("wav_pcm_required")
    except (wave.Error, EOFError):
        raise AudioError("wav_required") from None
    if channels != 1 or width != 2 or rate not in SAMPLE_RATES:
        raise AudioError("wav_format_unsupported")
    duration_ms = frames * 1000 // rate
    if duration_ms == 0:
        raise AudioError("audio_empty")
    if duration_ms > MAX_AUDIO_MS:
        raise AudioError("audio_too_long")
    return WavInfo(sample_rate=rate, duration_ms=duration_ms)


def hosted_audio_allowed() -> bool:
    return os.environ.get("VERICLAIM_ALLOW_HOSTED_AUDIO") == "1" and bool(os.environ.get("META_API_KEY"))


def _asr_post(*, content: bytes, request: dict, api_key: str, timeout: float) -> dict:
    """Post one recording. A seam so tests can stub the provider."""
    import httpx

    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        response = client.post(
            ASR_URL, params={"sessionId": "vericlaim-" + uuid4().hex},
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            files={
                "request": (None, json.dumps(request), "application/json"),
                "audio": ("statement.wav", content, "audio/wav"),
            },
            timeout=timeout,
        )
    if response.status_code != 200:
        raise AudioError("asr_unavailable")
    try:
        return response.json()
    except ValueError:
        raise AudioError("asr_invalid_response") from None


def transcribe(content: bytes) -> Transcript:
    if not hosted_audio_allowed():
        return Transcript(status="asr_not_authorized", model=ASR_MODEL)
    transcript = _transcribe_pass(content, ["French", "Arabic"], ASR_KEYWORDS)
    if transcript.status in {"asr_timeout", "asr_unavailable"}:
        return _transcribe_pass(content, ["French", "Arabic"], ASR_KEYWORDS)
    return transcript


def _transcribe_pass(content: bytes, languages: list[str], keywords: list[str]) -> Transcript:
    request = {
        "model": ASR_MODEL, "audioEncoding": "WAV", "mode": "ENDPOINTING",
        "languageBias": languages, "keywords": keywords,
    }
    try:
        body = _asr_post(content=content, request=request, api_key=os.environ["META_API_KEY"],
                         timeout=ASR_TIMEOUT_SECONDS)
    except AudioError as exc:
        return Transcript(status=exc.code, model=ASR_MODEL)
    except Exception as exc:
        status = "asr_timeout" if "Timeout" in type(exc).__name__ else "asr_unavailable"
        return Transcript(status=status, model=ASR_MODEL)
    try:
        turns = [
            Turn(turn_id=item["turnId"], start_ms=item["startMs"], end_ms=item["endMs"],
                 text=item["transcript"].strip())
            for item in body.get("turns") or []
        ]
        if not turns and isinstance(body.get("transcript"), str) and body["transcript"].strip():
            turns = [Turn(turn_id=0, start_ms=0, end_ms=int(body.get("audioDurationMs") or 0),
                          text=body["transcript"].strip())]
        if (not any(turn.text for turn in turns)
                or len({turn.turn_id for turn in turns}) != len(turns)
                or any(turn.end_ms < turn.start_ms for turn in turns)):
            raise ValueError
        return Transcript(status="transcribed", model=ASR_MODEL,
                          duration_ms=body.get("audioDurationMs"), turns=turns)
    except (KeyError, TypeError, ValueError, AttributeError):
        return Transcript(status="asr_invalid_response", model=ASR_MODEL)


MONTHS = {
    "janvier": 1, "fevrier": 2, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
    "aout": 8, "août": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12, "décembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "ماي": 5, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "غشت": 8, "أغسطس": 8, "شتنبر": 9, "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10,
    "نونبر": 11, "نوفمبر": 11, "دجنبر": 12, "ديسمبر": 12,
}
MONTH_PATTERN = "|".join(sorted(map(re.escape, MONTHS), key=len, reverse=True))
ARABIC_MONTHS = [month for month in MONTHS if "\u0600" <= month[0] <= "\u06ff"]
ARABIC_TEXT = re.compile(r"[\u0621-\u064a]")
ARABIC_DATE_CUE = re.compile(r"(?<!\w)(?:اليوم|يوم|نهار|البارح|البارحة|أمس|امس|تاريخ|" +
                             "|".join(ARABIC_MONTHS) + r")(?!\w)")
ARABIC_DATE_HINTS = ["الحادث", "الكسيدة", "تاريخ الحادث", *ARABIC_MONTHS]
DATE_WINDOW_MS = 5_200
DATE_WINDOW_PADDING_MS = 400
DATE_PATTERNS = (
    re.compile(r"\b(?P<y>20\d{2})-(?P<m>\d{1,2})-(?P<d>\d{1,2})\b"),
    re.compile(r"\b(?P<d>\d{1,2})[/.](?P<m>\d{1,2})[/.](?P<y>20\d{2})\b"),
    re.compile(rf"(?<!\w)(?:le |on |the |يوم )?(?P<d>\d{{1,2}})(?:er|st|nd|rd|th)? (?:de )?(?P<mn>{MONTH_PATTERN})(?: (?P<y>20\d{{2}}))?(?!\w)", re.I),
    re.compile(rf"(?<!\w)(?P<mn>{MONTH_PATTERN}) (?P<d>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<y>20\d{{2}})(?!\w)", re.I),
)
DIRHAM_UNIT = r"(?:MAD|DHS?|dirhams?|(?:ال)?درهم|(?:ال)?دراهم)"
AMBIGUOUS_UNIT = re.compile(r"\b(?:و?(?:ال)?(?:ريال(?:ات)?|مليون(?:ين|ان|ات)?|ملايين)|riyals?|rials?)\b", re.I)
AMOUNT_PATTERN = re.compile(
    rf"(?:(?<!\w)(?P<prefix>eur|€|{DIRHAM_UNIT})\s?(?P<a>\d{{1,3}}(?:[ .\u202f]\d{{3}})+|\d+)(?:[,.](?P<ac>\d{{2}}))?)"
    rf"|(?:(?P<b>\d{{1,3}}(?:[ .\u202f]\d{{3}})+|\d+)(?:[,.](?P<bc>\d{{2}}))?\s?(?P<suffix>euros?|eur|€|يورو|أورو|اورو|{DIRHAM_UNIT})(?!\w))",
    re.I,
)
DARIJA_COLLISION = r"(?:ال)?كسيدة|دخل(?:ات)?\s+فيا|ضربني|تضربات"
DARIJA_MECHANICAL = r"(?:ال)?موطور|(?:ال)?بان"
INCIDENT_CONTEXT = re.compile(
    r"\b(?:accident|collision|choc|percut\w*|heurt\w*|accroch\w*|sinistre|incident|crash\w*|hit|panne|breakdown)\b|"
    rf"حادث|اصطدام|عطل|عطب|مضروبة|\b(?:{DARIJA_COLLISION}|{DARIJA_MECHANICAL})\b", re.I,
)
NEGATED_COLLISION = re.compile(
    r"\bpas (?:eu )?(?:de |d')(?:collision|choc|accident)\b|\baucune? (?:collision|choc)\b|"
    r"\bno collision\b|\bdid(?: not|n't) hit\b|\bwasn't (?:an )?accident\b|"
    r"لم يكن (?:هناك )?(?:اصطدام|حادث)|بدون اصطدام|بلا (?:كسيدة|صدمة)|ما ضربت والو|"
    r"ما\s*(?:كانت|وقعات)(?:ش)?\s+(?:حتى\s+)?(?:شي\s+)?(?:كسيدة|صدمة)", re.I,
)
COLLISION = re.compile(
    rf"\b(?:collision|choc|percut\w*|heurt\w*|accroch\w*|crash\w*|hit|rear-ended|{DARIJA_COLLISION})\b|اصطدام|صدم", re.I,
)
MECHANICAL = re.compile(rf"\b(?:panne|moteur|breakdown|engine (?:failure|stopped)|{DARIJA_MECHANICAL})\b|عطل|المحرك", re.I)
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
FRENCH_NUMBERS = {
    "zéro": 0, "zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6,
    "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14,
    "quinze": 15, "seize": 16, "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50,
    "soixante": 60, "cent": 100, "cents": 100, "mille": 1000, "premier": 1, "et": None,
}
NUMBER_RUN = re.compile(
    r"(?<!\w)(?:" + "|".join(sorted(FRENCH_NUMBERS, key=len, reverse=True)) + r")"
    r"(?:[\s-]+(?:" + "|".join(sorted(FRENCH_NUMBERS, key=len, reverse=True)) + r"))*(?!\w)",
    re.I,
)


def _french_number(words: list[str]) -> int:
    total = current = 0
    previous = None
    for word in words:
        value = FRENCH_NUMBERS[word]
        if value is None:
            continue
        if value == 1000:
            total += (current or 1) * 1000
            current = 0
        elif value == 100:
            current = (current or 1) * 100
        elif value == 20 and previous == 4:
            current += 76  # quatre-vingt: the 4 already added becomes 80.
        else:
            current += value
        previous = value
    return total + current


def normalize_numbers(text: str) -> str:
    """Rewrite spelled French numbers as digits. A lone article such as "un" stays a word."""
    text = text.translate(ARABIC_DIGITS)

    def replace(match: re.Match) -> str:
        words = [word.casefold() for word in re.split(r"[\s-]+", match.group(0)) if word]
        if words[0] == "et" or words[-1] == "et" or words in (["un"], ["une"]):
            return match.group(0)
        return str(_french_number(words))

    return NUMBER_RUN.sub(replace, text)


def _extract_statement(turns: list[Turn]) -> tuple[list[StatementFact], list[dict], list[int]]:
    facts: list[StatementFact] = []
    ambiguous_amounts = []
    unclear_dates = []
    for turn in turns:
        source = normalize_numbers(turn.text)
        text, offsets = normalize_cardinals(source)

        def quote(match: re.Match) -> str:
            return source[offsets[match.start()]:offsets[match.end()]].strip()

        if INCIDENT_CONTEXT.search(text):
            date_found = False
            for pattern in DATE_PATTERNS:
                for match in pattern.finditer(text):
                    groups = match.groupdict()
                    month = MONTHS[groups["mn"].casefold()] if groups.get("mn") else int(groups["m"])
                    try:
                        day = int(groups["d"])
                        parsed = date(int(groups.get("y") or 2000), month, day)
                        value = parsed.isoformat() if groups.get("y") else parsed.strftime("--%m-%d")
                    except ValueError:
                        continue
                    facts.append(StatementFact(kind="incident_date", value=value, turn_id=turn.turn_id,
                                               quote=quote(match)))
                    date_found = True
            if not date_found and ARABIC_DATE_CUE.search(text):
                unclear_dates.append(turn.turn_id)
        amount_spans = []
        for match in AMOUNT_PATTERN.finditer(text):
            whole = re.sub(r"[ .\u202f]", "", match.group("a") or match.group("b"))
            cents = int(match.group("ac") or match.group("bc") or 0)
            unit = match.group("prefix") or match.group("suffix")
            facts.append(StatementFact(kind="amount_cents", value=int(whole) * 100 + cents,
                                       currency="MAD" if re.fullmatch(DIRHAM_UNIT, unit, re.I) else "EUR",
                                       turn_id=turn.turn_id, quote=quote(match)))
            amount_spans.append((offsets[match.start()], offsets[match.end()]))
        spoken, original_offsets = normalize_cardinals(source, rewrite_numbers=False)
        for match in AMBIGUOUS_UNIT.finditer(spoken):
            start, end = original_offsets[match.start()], original_offsets[match.end()]
            if not any(left <= start < right for left, right in amount_spans):
                ambiguous_amounts.append({"turn_id": turn.turn_id, "quote": source[start:end]})
        for pattern, value in ((NEGATED_COLLISION, "no_collision"), (COLLISION, "collision"),
                               (MECHANICAL, "mechanical_failure")):
            if match := pattern.search(text):
                facts.append(StatementFact(kind="event_type", value=value, turn_id=turn.turn_id,
                                           quote=quote(match)))
                break
    by_turn = {turn.turn_id: normalize_numbers(turn.text) for turn in turns}
    cited = [fact for fact in facts if fact.quote and fact.quote in by_turn.get(fact.turn_id, "")]
    return cited, ambiguous_amounts, unclear_dates


def statement_facts(turns: list[Turn]) -> list[StatementFact]:
    """Extract facts with deterministic patterns and cite their transcript turns."""
    return _extract_statement(turns)[0]


def _date_window(content: bytes, turn: Turn, padding_ms: int, limit_ms: int) -> tuple[bytes, int, int]:
    """Take a bounded excerpt and keep its position on the original timeline."""
    with wave.open(io.BytesIO(content), "rb") as source:
        rate = source.getframerate()
        start_ms = max(0, turn.start_ms - padding_ms)
        end_ms = min(turn.end_ms + padding_ms, start_ms + limit_ms)
        start_frame = min(source.getnframes(), start_ms * rate // 1000)
        end_frame = min(source.getnframes(), end_ms * rate // 1000)
        source.setpos(start_frame)
        frames = source.readframes(max(0, end_frame - start_frame))
    result = io.BytesIO()
    with wave.open(result, "wb") as target:
        target.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        target.writeframes(frames)
    return result.getvalue(), start_frame * 1000 // rate, (end_frame - start_frame) * 1000 // rate


def _transcribe_date_window(content: bytes, turn: Turn, padding_ms: int, limit_ms: int) -> Transcript:
    excerpt, offset, duration = _date_window(content, turn, padding_ms, limit_ms)
    if not duration:
        return Transcript(status="asr_invalid_response", model=ASR_MODEL)
    transcript = _transcribe_pass(excerpt, ["Arabic"], ARABIC_DATE_HINTS)
    transcript.turns = [
        turn.model_copy(update={"start_ms": offset + turn.start_ms, "end_ms": offset + min(turn.end_ms, duration)})
        for turn in transcript.turns if turn.start_ms < duration
    ]
    return transcript


def _corroborated_date(readings: list[list[StatementFact]]) -> tuple[str | None, bool]:
    """Agree on the day and month independently of any disagreement about the year."""
    dates = [{str(fact.value) for fact in reading if fact.kind == "incident_date"} for reading in readings]
    days = [{value[-5:] for value in reading} for reading in dates]
    matched_days = {day for day in set().union(*days) if sum(day in reading for reading in days) >= 2}
    if len(matched_days) != 1:
        return None, False
    day, = matched_days
    full_dates = {value for value in set().union(*dates) if len(value) == 10 and value.endswith(day)}
    matched_full = {value for value in full_dates if sum(value in reading for reading in dates) >= 2}
    if len(matched_full) == 1:
        return matched_full.pop(), False
    return "--" + day, len(full_dates) > 1


def recheck_arabic_statement(
    content: bytes, transcript: Transcript, incident_date: date, declared_amount_cents: int, incident_type: str,
) -> ArabicRecheck | None:
    """Check doubtful dates with the same provider and audio, without claim values in the request."""
    if transcript.status != "transcribed" or not hosted_audio_allowed():
        return None
    dated_turn = next((turn for turn in transcript.turns
                       if ARABIC_TEXT.search(turn.text) and INCIDENT_CONTEXT.search(turn.text)
                       and ARABIC_DATE_CUE.search(turn.text)), None)
    if dated_turn is None:
        return None
    facts, _, unclear = _extract_statement(transcript.turns)
    conflicts = statement_conflicts(facts, incident_date, declared_amount_cents, incident_type)
    if not unclear and not {"statement_date_conflict", "statement_amount_conflict"}.intersection(conflicts):
        return None

    full = _transcribe_pass(content, ["Arabic"], ARABIC_DATE_HINTS)
    window = _transcribe_date_window(content, dated_turn, DATE_WINDOW_PADDING_MS, DATE_WINDOW_MS)
    candidate, _ = _corroborated_date([facts, statement_facts(full.turns), statement_facts(window.turns)])
    alternate = None
    if candidate is None:
        alternate = _transcribe_date_window(content, dated_turn, padding_ms=500, limit_ms=4_900)
    return ArabicRecheck(dated_turn.turn_id, full, window, alternate)


def _confirmed_arabic_facts(
    turns: list[Turn], facts: list[StatementFact], recheck: ArabicRecheck, unclear: list[int],
) -> tuple[list[Turn], list[StatementFact], list[int]]:
    full = statement_facts(recheck.full.turns)
    retry_sources = [(statement_facts(recheck.window.turns), recheck.window.turns),
                     (full, recheck.full.turns)]
    if recheck.alternate_window is not None:
        retry_sources.insert(1, (statement_facts(recheck.alternate_window.turns), recheck.alternate_window.turns))
    value, year_unclear = _corroborated_date([facts, *(reading for reading, _ in retry_sources)])
    confirmed = [fact for fact in facts if fact.kind != "incident_date"]
    if value is not None:
        date_fact, source = next(
            (fact, source)
            for reading, source in [(facts, turns), *retry_sources]
            for fact in reading
            if fact.kind == "incident_date"
            and (fact.value == value or (value.startswith("--") and str(fact.value).endswith(value[2:])))
        )
        if source is not turns:
            turn = next(turn for turn in source if turn.turn_id == date_fact.turn_id)
            new_id = max(turn.turn_id for turn in turns) + 1
            turns = sorted([*turns, turn.model_copy(update={"turn_id": new_id})], key=lambda turn: turn.start_ms)
            date_fact = date_fact.model_copy(update={"turn_id": new_id})
        confirmed.insert(0, date_fact.model_copy(update={"value": value, "corroborated": True}))
        unclear = [turn_id for turn_id in unclear if turn_id != recheck.turn_id]
    if value is None or year_unclear:
        unclear = sorted(set(unclear) | {recheck.turn_id})

    amounts = {(fact.currency, fact.value) for fact in full if fact.kind == "amount_cents"}
    confirmed = [
        fact.model_copy(update={"corroborated": (fact.currency, fact.value) in amounts})
        if fact.kind == "amount_cents" else fact
        for fact in confirmed
    ]
    return turns, confirmed, unclear


def statement_conflicts(
    facts: list[StatementFact], incident_date: date, declared_amount_cents: int, incident_type: str,
    *, exchange_rate: ExchangeRate | None = None,
) -> list[ConflictCode]:
    conflicts: list[ConflictCode] = []
    for fact in facts:
        if fact.kind == "incident_date":
            stated = str(fact.value)
            expected = incident_date.isoformat() if len(stated) == 10 else incident_date.strftime("--%m-%d")
            if stated != expected and "statement_date_conflict" not in conflicts:
                conflicts.append("statement_date_conflict")
        elif fact.kind == "amount_cents" and fact.corroborated is not False:
            compared_cents = int(fact.value)
            if fact.currency == "MAD":
                if exchange_rate is None:
                    continue
                compared_cents = Fraction(compared_cents) / Fraction(exchange_rate.mad_per_eur)
            gap = abs(compared_cents - declared_amount_cents)
            if (gap >= AMOUNT_CONFLICT_MIN_CENTS and gap * 100 >= declared_amount_cents * AMOUNT_CONFLICT_MIN_PERCENT
                    and "statement_amount_conflict" not in conflicts):
                conflicts.append("statement_amount_conflict")
        elif fact.kind == "event_type":
            stated_event = "mechanical_failure" if fact.value in {"mechanical_failure", "no_collision"} else "collision"
            if (incident_type in {"collision", "mechanical_failure"} and stated_event != incident_type
                    and "statement_event_conflict" not in conflicts):
                conflicts.append("statement_event_conflict")
    return conflicts


def statement_evidence(
    transcript: Transcript, attachment_id: str, *, incident_date: date, declared_amount_cents: int,
    incident_type: str, arabic_recheck: ArabicRecheck | None = None,
) -> Evidence:
    turns = transcript.turns if transcript.status == "transcribed" else []
    facts, ambiguous_amounts, unclear = _extract_statement(turns)
    if arabic_recheck is not None:
        turns, facts, unclear = _confirmed_arabic_facts(turns, facts, arabic_recheck, unclear)
    has_mad = any(fact.currency == "MAD" for fact in facts)
    exchange_rate = _configured_exchange_rate() if has_mad else None
    issues = []
    if ambiguous_amounts:
        issues.append("statement_amount_unit_ambiguous")
    if has_mad:
        issues.append("statement_currency_mismatch")
    if any(fact.corroborated is False for fact in facts):
        issues.append("statement_amount_unconfirmed")
    conflicts = statement_conflicts(facts, incident_date, declared_amount_cents, incident_type,
                                    exchange_rate=exchange_rate)
    if transcript.status != "transcribed":
        claim = "The claimant voice note could not be transcribed and needs a listen by a reviewer."
    elif conflicts:
        claim = "The claimant voice note contradicts the claim form: " + ", ".join(
            code.removeprefix("statement_").removesuffix("_conflict") for code in conflicts) + "."
    elif unclear:
        claim = "The incident date in the voice note needs to be checked against the recording."
    elif has_mad:
        claim = "The voice note quotes a dirham amount. The claim form uses euros."
    elif ambiguous_amounts:
        claim = "The voice note contains an amount with an unclear currency or unit."
    elif "statement_amount_unconfirmed" in issues:
        claim = "The amount in the voice note needs to be checked against the recording."
    else:
        claim = "The claimant voice note is consistent with the claim form."
    return Evidence(
        "ev-audio-statement", "audio", f"{attachment_id}#turns", claim,
        {
            "evidence_kind": "declaration",
            "status": transcript.status,
            "model": transcript.model,
            "attachment_id": attachment_id,
            "duration_ms": transcript.duration_ms,
            "turns": [turn.model_dump() for turn in turns],
            "facts": [fact.model_dump(exclude_none=True) for fact in facts],
            "conflicts": conflicts,
            "unclear_date_turn_ids": unclear,
            "requires_listening": transcript.status in {"asr_unavailable", "asr_timeout", "asr_invalid_response"},
            "issues": issues,
            "ambiguous_amount_units": ambiguous_amounts,
            **({"exchange_rate": exchange_rate.model_dump(mode="json")} if exchange_rate else {}),
            **({"arabic_recheck": {
                "trigger_turn_id": arabic_recheck.turn_id,
                "full": arabic_recheck.full.model_dump(mode="json"),
                "date_window": arabic_recheck.window.model_dump(mode="json"),
                **({"alternate_date_window": arabic_recheck.alternate_window.model_dump(mode="json")}
                   if arabic_recheck.alternate_window else {}),
            }} if arabic_recheck else {}),
        },
        1.0 if transcript.status == "transcribed" else 0.0,
    )
