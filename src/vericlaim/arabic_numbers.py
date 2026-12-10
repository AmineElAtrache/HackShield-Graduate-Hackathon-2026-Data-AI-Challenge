"""Read Arabic and Moroccan Arabic cardinals while retaining transcript offsets."""

import re
import unicodedata


_VALUES = {
    0: "صفر", 1: "واحد واحدة احد احدي", 2: "اثنان اثنين اثنتان اثنا اثنتا جوج زوج",
    3: "ثلاث ثلاثة تلات تلاتة", 4: "اربع اربعة ربعة", 5: "خمس خمسة",
    6: "ست ستة", 7: "سبع سبعة", 8: "ثمان ثمانية ثماني تمن تمانية تمنية",
    9: "تسع تسعة تسعود", 10: "عشر عشرة", 11: "حداش حداشر",
    12: "طناش اثناش", 13: "تلتاش تلاتاش تلتاشر تلاتاشر", 14: "ربعطاش ربعتاش ربعتاشر",
    15: "خمسطاش خمستاش خمستاشر", 16: "سطاش ستاش ستاشر", 17: "سبعتاش سبعطاش سبعتاشر",
    18: "تمنطاش تمنتاش تمنتاشر", 19: "تسعطاش تسعتاش تسعتاشر",
    20: "عشرون عشرين", 30: "ثلاثون ثلاثين تلاتين", 40: "اربعون اربعين",
    50: "خمسون خمسين", 60: "ستون ستين", 70: "سبعون سبعين",
    80: "ثمانون ثمانين تمانين", 90: "تسعون تسعين",
    100: "مائة مئة مية ميا", 200: "مائتان مئتان مائتين ميتين",
    300: "ثلاثمائة ثلاثمئة تلتمية", 400: "اربعمائة اربعمئة ربعمية",
    500: "خمسمائة خمسمئة خمسمية", 600: "ستمائة ستمئة ستمية",
    700: "سبعمائة سبعمئة سبعمية", 800: "ثمانمائة ثمانمئة تمنمائة تمنمية",
    900: "تسعمائة تسعمئة تسعمية", 1000: "الف الاف لاف", 2000: "الفان الفين",
    1_000_000: "مليون ملايين", 2_000_000: "مليونين مليونان",
}
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ـ": ""})


def _fold(word: str) -> str:
    return "".join(c for c in word.translate(_FOLD) if not unicodedata.combining(c))


_WORDS = {_fold(word): value for value, words in _VALUES.items() for word in words.split()}
_TOKEN = re.compile(r"[\u0621-\u065f\u0670]+")


def _under_thousand(parts: list[int]) -> int | None:
    if not parts:
        return 0
    hundred = 0
    if len(parts) >= 2 and 3 <= parts[0] <= 9 and parts[1] == 100:
        hundred, parts = parts[0] * 100, parts[2:]
    elif 100 <= parts[0] < 1000:
        hundred, parts = parts[0], parts[1:]
    if not parts:
        return hundred
    if len(parts) == 1 and parts[0] < 100:
        return hundred + parts[0]
    if len(parts) == 2 and 1 <= parts[0] <= 9 and (parts[1] == 10 or 20 <= parts[1] < 100):
        return hundred + sum(parts)
    return None


def _scaled_number(parts: list[int], scale: int, read_smaller) -> int | None:
    scales = [i for i, value in enumerate(parts) if value >= scale]
    if not scales:
        return read_smaller(parts)
    if len(scales) != 1:
        return None
    index = scales[0]
    multiplier = read_smaller(parts[:index]) if index else 1
    remainder = read_smaller(parts[index + 1:])
    if not multiplier or remainder is None or (index and parts[index] != scale):
        return None
    return multiplier * parts[index] + remainder


def _thousands(parts: list[int]) -> int | None:
    return _scaled_number(parts, 1000, _under_thousand)


def _cardinal(parts: list[int]) -> int | None:
    return _scaled_number(parts, 1_000_000, _thousands)


def number_spans(text: str):
    """Yield (start, end, value) for complete phrases, skipping orphan conjunctions."""
    parts: list[int] = []
    start = end = 0
    for token in _TOKEN.finditer(text):
        word = _fold(token.group())
        if word == "و":
            continue
        # واحد starts with waw itself. Strip the conjunction only on a second lookup.
        joined = word not in _WORDS and word.startswith("و")
        value = _WORDS.get(word[1:] if joined else word)
        gap = text[end:token.start()]
        if parts and (value is None or not (gap.isspace() or gap.strip() == "و")):
            number = _cardinal(parts)
            if number is not None:
                yield start, end, number
            parts = []
        if value is None or (not parts and (joined or text[:token.start()].rstrip().endswith(" و"))):
            continue
        if not parts:
            start = token.start()
        parts.append(value)
        end = token.end()
    if parts:
        number = _cardinal(parts)
        if number is not None:
            yield start, end, number


def normalize_cardinals(text: str, *, rewrite_numbers: bool = True) -> tuple[str, list[int]]:
    """Map boundaries in normalized text back to the words in the cited turn."""
    pieces = []
    offsets = [0]
    cursor = 0
    for start, end, number in number_spans(text) if rewrite_numbers else ():
        digits = str(number)
        pieces.extend((text[cursor:start], digits))
        offsets.extend(range(cursor + 1, start + 1))
        offsets.extend([start] * (len(digits) - 1) + [end])
        cursor = end
    pieces.append(text[cursor:])
    offsets.extend(range(cursor + 1, len(text) + 1))
    normalized = "".join(pieces)
    # Vowel marks in TTS scripts do not change the currency, month or event.
    # Keep offsets into the original turn for the reviewer's quotation.
    chars = []
    boundaries = [0]
    for index, char in enumerate(normalized, 1):
        if "\u0600" <= char <= "\u06ff" and unicodedata.combining(char):
            boundaries[-1] = offsets[index]
        else:
            chars.append(char)
            boundaries.append(offsets[index])
    return "".join(chars), boundaries
