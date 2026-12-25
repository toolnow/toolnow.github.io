"""한국어 글과 영어 글에서 숫자를 뽑아 서로 맞는지 본다. publish_post.py가 쓴다.

"1,170만 원"과 "11.7 million won", "오후 6시"와 "6 p.m."을 같은 값으로 읽는다.
"five"나 "두 배"처럼 글자로 쓴 수와 달 이름은 상대편 숫자를 채워 주기만 하고, 없다고 따지지는 않는다.
"""

from __future__ import annotations

import re
from decimal import Decimal

NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:\.\d+)?"
KO_UNITS = {
    "천만": 10**7, "백만": 10**6, "십만": 10**5, "조": 10**12, "억": 10**8,
    "만": 10**4, "천": 10**3, "백": 10**2, None: 1,
}
EN_UNITS = {"trillion": 10**12, "billion": 10**9, "million": 10**6, "thousand": 10**3}
KO_RE = re.compile(rf"({NUM})(천만|백만|십만|조|억|만|천|백)?")
EN_RE = re.compile(rf"({NUM})(?:[\s-]?(trillion|billion|million|thousand)\b)?", re.I)
DATE_RE = re.compile(r"\b(\d{4})[.\-/]\s?(\d{1,2})[.\-/]\s?(\d{1,2})\b")
MONTHS = "january february march april may june july august september october november december".split()
EN_WORDS = {
    w: i
    for i, names in enumerate(
        "zero free no nothing none|one first once single|two second twice double both|three third triple|four fourth|five fifth|six sixth|"
        "seven seventh|eight eighth|nine ninth|ten tenth|eleven eleventh|twelve twelfth noon".split("|")
    )
    for w in names.split()
}
EN_WORDS |= {m: i for i, m in enumerate(MONTHS, 1)} | {m[:3]: i for i, m in enumerate(MONTHS, 1)} | {"sept": 9}
KO_WORDS = {
    "무료": 0,
    "한": 1, "하나": 1, "첫": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "네": 4, "넷": 4, "다섯": 5,
    "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10, "열두": 12, "정오": 12,
}
KO_WORD_RE = re.compile("|".join(sorted(KO_WORDS, key=len, reverse=True)))


def _dec(text: str) -> Decimal:
    return Decimal(text.replace(",", "")).normalize()


class Numbers:
    """한 덩어리 글에 나온 숫자들. found는 (가능한 값들, 원문 표기) 목록이다."""

    def __init__(self, text: str, lang: str, unit_hint: str = "") -> None:
        self.found: list[tuple[set[Decimal], str]] = []
        self.words: set[Decimal] = set()
        text = DATE_RE.sub(self._date, text)
        (self._read_ko if lang == "ko" else self._read_en)(text, unit_hint or text)
        self.values = set(self.words).union(*(values for values, _ in self.found))

    def _add(self, value: Decimal, shown: str, scales: set[int] = frozenset()) -> None:
        self.found.append(({value.normalize()} | {(value * s).normalize() for s in scales}, shown.strip()))

    def _date(self, m: re.Match) -> str:
        for part in m.groups():
            self._add(_dec(part), m.group(0))
        return " "

    def _pm(self, m: re.Match) -> str:
        hour = int(m.group("h"))
        self._add(Decimal(hour + 12 if hour < 12 else hour), m.group(0))
        return " " + (m.group("rest") or "").replace(":", " ") + " "

    def _read_ko(self, text: str, hint: str) -> None:
        text = re.sub(r"(?:오후|저녁|밤)\s?(?P<h>\d{1,2})시(?P<rest>)", self._pm, text)
        # 법 조문 번호의 "조"는 단위가 아니다
        text = re.sub(r"(제\s?\d+)조(?:의\s?(\d+))?", r"\1 \2 ", text)
        self.words = {Decimal(KO_WORDS[w]) for w in KO_WORD_RE.findall(text)}
        # "2,200만~2,600만"을 "2,200~2,600만"으로 줄이거나 표 머리에 단위를 적는 경우
        scales = {KO_UNITS[u] for u in re.findall(r"천만|백만|십만|억|만|천", hint)}
        parts: list[tuple[Decimal, int, int, int]] = []

        def flush() -> None:
            if parts:
                total = sum(p[0] for p in parts)
                self._add(total, text[parts[0][2]:parts[-1][3]], scales if parts[0][1] == 1 else set())
                parts.clear()

        for m in KO_RE.finditer(text):
            unit = KO_UNITS[m.group(2)]
            value = _dec(m.group(1)) * unit
            # "1억 7천만", "3만 5,000"처럼 이어 쓴 수는 하나로 더한다
            joined = parts and parts[-1][1] > 1 and value < parts[-1][1] and text[parts[-1][3]:m.start()] in ("", " ")
            if not joined:
                flush()
            parts.append((value, unit, m.start(), m.end()))
        flush()

    def _read_en(self, text: str, hint: str) -> None:
        text = re.sub(r"\b(?P<h>\d{1,2})(?P<rest>:\d\d)?\s?p\.?m\b", self._pm, text, flags=re.I)
        self.words = {Decimal(EN_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in EN_WORDS}
        # "between 22 and 26 million"의 22, 표 머리에 (million won)이라고 적은 표
        scales = {n for u, n in EN_UNITS.items() if u in hint.lower()}
        for m in EN_RE.finditer(text):
            unit = EN_UNITS.get((m.group(2) or "").lower(), 1)
            self._add(_dec(m.group(1)) * unit, m.group(0), scales if unit == 1 else set())

    def missing_from(self, other: "Numbers") -> list[str]:
        return list(dict.fromkeys(shown for values, shown in self.found if not values & other.values))
