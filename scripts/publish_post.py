#!/usr/bin/env python3
"""원고 한 파일을 한국어 글과 영어 글로 만들고, 정한 시각에 올린다. 원고 쓰는 법은 scripts/DRAFT_GUIDE.md.

  python3 scripts/publish_post.py check 원고.md    고칠 곳만 알려 준다(파일을 바꾸지 않음)
  python3 scripts/publish_post.py build 원고.md    이 폴더에 글 두 편을 만들고 --build, --check까지 돌린다
  python3 scripts/publish_post.py run --drafts 폴더 --state 폴더    때가 된 원고를 올린다(타이머가 부른다)
  python3 scripts/publish_post.py list --drafts 폴더 --state 폴더   원고마다 지금 상태를 보여 준다

끝난 값: 0 됨(또는 할 일 없음), 1 거절이나 실패.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from draft_numbers import MONTHS, Numbers  # noqa: E402
from sync_site import ADSENSE_PUB, GA_ID, SITE_URL, format_ko_date  # noqa: E402

KST = timezone(timedelta(hours=9))
MAX_LATE = timedelta(hours=3)
RETRY_EVERY = timedelta(minutes=5)
REMOTE = "https://github.com/toolnow/toolnow.github.io.git"
CHECKED_WITHIN_DAYS = 7
RELATED_POSTS = 7
MAX_DRAFT_BYTES = 200_000
USER_AGENT = "Mozilla/5.0 (compatible; link-check)"

FIELDS = ["주소", "올릴 시각", "확인됨", "확인한 날", "계산기",
          "한국어 제목", "한국어 설명", "한국어 태그", "영어 제목", "영어 설명", "영어 태그"]
OPTIONAL_FIELDS = ["숫자 예외", "날짜 연도"]
YES, NO = {"예", "yes"}, {"아니오", "no"}
BODY_MARKS = {"# 한국어": "ko", "# English": "en"}
DIRS = {"ko": "kr", "en": "en"}
NAMES = {"ko": "한국어", "en": "영어"}
FAQ_HEADINGS = {"자주 묻는 질문", "FAQ", "Frequently asked questions"}
SOURCE_HEADINGS = {"ko": "자료 출처", "en": "Sources"}
KO_WEEKDAYS = "월화수목금토일"
EN_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

LINK_RE = re.compile(r"\[([^\[\]]+)\]\(([^()\s]+)\)")
URL_RE = re.compile(r"(?:https?://[A-Za-z0-9.-]+(?::\d+)?(?:[/?#]|$)|/(?!/))[A-Za-z0-9\-._~:/?#@!$&'*+,;=%]*")
BAD_CHARS_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069]")
PRIVATE_PATTERNS = [
    ("이메일 주소", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|mailto:", re.I)),
    ("휴대전화 번호", re.compile(r"(?<!\d)(?:\+82[\s-]?|0)1[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)")),
    ("주민등록번호", re.compile(r"(?<!\d)\d{6}\s?-\s?[1-8]\d{6}(?!\d)")),
    ("카드 번호", re.compile(r"(?<!\d)\d{4}([\s-])\d{4}\1\d{4}\1\d{4}(?!\d)")),
    ("컴퓨터 안의 경로", re.compile(r"(?:/home|/Users|/root)/\w|[A-Za-z]:\\Users\\", re.I)),
    ("비밀 키", re.compile(r"\b(?:gh[pousr]_|github_pat_|xox[abp]-|AKIA|AIza)[\w-]{10,}|\bsk-[\w-]{0,12}[A-Za-z0-9]{20,}|-----BEGIN")),
]
LEFTOVER_RE = re.compile(r"TODO|TBD|FIXME|XXX|lorem ipsum|○○|여기에 (?:쓰|적|넣)", re.I)


class Rejected(Exception):
    """원고를 고쳐야 한다."""

    def __init__(self, reasons: list[str] | str) -> None:
        self.reasons = [reasons] if isinstance(reasons, str) else list(reasons)
        super().__init__("\n".join(self.reasons))


class Trouble(Exception):
    """원고 탓이 아니다(네트워크, GitHub). 조금 뒤 다시 해 볼 만하다."""


# ---------------------------------------------------------------- 원고 읽기


@dataclass
class Block:
    kind: str  # h2 h3 p ul ol table
    line: int
    text: str = ""
    items: list = field(default_factory=list)  # 목록은 문자열, 표는 [칸, ...]


@dataclass
class Draft:
    meta: dict[str, str]
    body: dict[str, list[Block]]
    raw: str
    publish_at: datetime
    checked: str

    @property
    def confirmed(self) -> bool:
        return self.meta["확인됨"].lower() in YES

    @property
    def slug(self) -> str:
        return f"{self.publish_at:%Y-%m-%d}-{self.meta['주소']}"

    def title(self, lang: str) -> str:
        return self.meta[f"{NAMES[lang]} 제목"]

    def description(self, lang: str) -> str:
        return self.meta[f"{NAMES[lang]} 설명"]

    def tags(self, lang: str) -> list[str]:
        return [t.strip() for t in self.meta[f"{NAMES[lang]} 태그"].split(",") if t.strip()]

    def url(self, lang: str) -> str:
        return f"/{DIRS[lang]}/posts/{self.slug}/"


def read_meta(lines: list[str], errors: list[str]) -> tuple[dict[str, str], int]:
    """맨 위 --- 사이의 '이름: 값'. (값들, 본문이 시작하는 줄)"""
    if not lines or lines[0].strip() != "---":
        raise Rejected("첫 줄은 ---이어야 합니다. 예시 원고의 맨 위 칸을 그대로 베껴 채우세요.")
    meta: dict[str, str] = {}
    for n, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            break
        if not line.strip():
            continue
        key, colon, value = line.partition(":")
        key = key.strip()
        if not colon or key not in FIELDS + OPTIONAL_FIELDS:
            errors.append(f"{n}번째 줄: 모르는 칸입니다({key[:30]}). 쓸 수 있는 칸: {', '.join(FIELDS + OPTIONAL_FIELDS)}")
        elif key in meta:
            errors.append(f"{n}번째 줄: '{key}' 칸이 두 번 나옵니다. 하나만 남기세요.")
        else:
            meta[key] = value.strip()
    else:
        raise Rejected("맨 위 칸을 닫는 ---가 없습니다.")
    empty = [k for k in FIELDS if not meta.get(k)]
    if empty:
        errors.append(f"빠진 칸: {', '.join(empty)}")
    return meta, n


def split_row(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def read_blocks(lines: list[tuple[int, str]], errors: list[str]) -> list[Block]:
    blocks: list[Block] = []
    cur: Block | None = None
    for n, raw in lines:
        line = raw.strip()
        item = re.match(r"([-*]|\d+\.)\s+(.*)", line)
        if not line:
            cur = None
        elif re.match(r"#{1,6}\s", line):
            m = re.match(r"(#{2,3})\s+(.+)", line)
            if m:
                blocks.append(Block("h" + str(len(m.group(1))), n, m.group(2).strip()))
            else:
                errors.append(f"{n}번째 줄: 본문 제목은 ##나 ###만 씁니다.")
            cur = None
        elif re.match(r"!\[|>|```|~~~|(?:-{3,}|\*{3,})$", line):
            errors.append(f"{n}번째 줄: 그림, 인용, 코드, 가로줄은 쓸 수 없습니다. 문단이나 목록으로 바꾸세요.")
            cur = None
        elif line.startswith("|"):
            if not cur or cur.kind != "table":
                cur = Block("table", n)
                blocks.append(cur)
            cur.items.append(split_row(line))
        elif item and (raw[0].isspace() and cur and cur.kind in ("ul", "ol")):
            errors.append(f"{n}번째 줄: 목록 안의 목록은 쓸 수 없습니다. 한 단계로 펴 주세요.")
        elif item and not raw[0].isspace():
            kind = "ul" if item.group(1) in "-*" else "ol"
            if not cur or cur.kind != kind:
                cur = Block(kind, n)
                blocks.append(cur)
            cur.items.append(item.group(2))
        elif cur and cur.kind in ("ul", "ol"):
            cur.items[-1] += " " + line
        elif cur and cur.kind == "p":
            cur.text += " " + line
        else:
            cur = Block("p", n, line)
            blocks.append(cur)
    for b in blocks:
        if b.kind != "table":
            continue
        if len(b.items) < 3 or not all(re.fullmatch(r":?-+:?", c) for c in b.items[1]):
            errors.append(f"{b.line}번째 줄: 표는 머리 줄, |---|---| 줄, 내용 줄 차례로 씁니다.")
            continue
        del b.items[1]
        if any(len(row) != len(b.items[0]) for row in b.items):
            errors.append(f"{b.line}번째 줄: 표의 칸 수가 줄마다 다릅니다.")
    return blocks


def parse_draft(data: bytes) -> Draft:
    if len(data) > MAX_DRAFT_BYTES:
        raise Rejected("원고가 너무 큽니다(200KB까지).")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise Rejected("원고를 UTF-8로 저장해 주세요.") from None
    errors: list[str] = []
    lines = text.split("\n")
    for n, line in enumerate(lines, 1):
        if BAD_CHARS_RE.search(line):
            errors.append(f"{n}번째 줄: 눈에 보이지 않는 특수 글자가 있습니다. 그 줄을 다시 입력하세요.")
        if re.search(r"<[A-Za-z/!?]", line):
            errors.append(f"{n}번째 줄: HTML은 쓸 수 없습니다. 굵게는 **글자**, 링크는 [글자](주소)로 쓰세요.")
        if LEFTOVER_RE.search(line):
            errors.append(f"{n}번째 줄: 덜 쓴 자리가 남아 있습니다({LEFTOVER_RE.search(line).group(0)}).")
        for what, pattern in PRIVATE_PATTERNS:
            if pattern.search(line):
                errors.append(f"{n}번째 줄: {what}로 보이는 것이 있습니다. 지우세요.")
    meta, body_start = read_meta(lines, errors)

    parts: dict[str, list[tuple[int, str]]] = {}
    lang = None
    for n, line in enumerate(lines[body_start:], body_start + 1):
        mark = BODY_MARKS.get(line.strip())
        if mark:
            if mark in parts:
                errors.append(f"{n}번째 줄: '{line.strip()}'이 두 번 나옵니다.")
            lang = mark
            parts.setdefault(lang, [])
        elif lang:
            parts[lang].append((n, line))
        elif line.strip():
            errors.append(f"{n}번째 줄: 본문은 '# 한국어' 아래에 쓰세요.")
    for mark, lang in BODY_MARKS.items():
        if not any(line.strip() for _, line in parts.get(lang, [])):
            errors.append(f"'{mark}' 본문이 없습니다.")
    body = {lang: read_blocks(parts.get(lang, []), errors) for lang in DIRS}

    publish_at, checked = datetime.max.replace(tzinfo=KST), ""
    try:
        publish_at = datetime.strptime(meta.get("올릴 시각", ""), "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    except ValueError:
        if meta.get("올릴 시각"):
            errors.append("올릴 시각은 2026-12-27 16:00처럼 한국 시간으로 적으세요.")
    try:
        checked = datetime.strptime(meta.get("확인한 날", ""), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        if meta.get("확인한 날"):
            errors.append("확인한 날은 2026-12-26처럼 적으세요.")
    if meta.get("주소") and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", meta["주소"]) or len(meta.get("주소", "")) > 60:
        errors.append("주소는 영어 소문자, 숫자, -만 써서 60자 안으로 적으세요.")
    elif re.match(r"\d{4}-\d{2}-\d{2}", meta.get("주소", "")):
        errors.append("주소에서 날짜를 빼세요. 올릴 시각의 날짜가 앞에 저절로 붙습니다.")
    if meta.get("확인됨") and meta["확인됨"].lower() not in YES | NO:
        errors.append("확인됨은 '예'나 '아니오'로 적으세요.")
    if "날짜 연도" in meta and not re.fullmatch(r"[1-9][0-9]{3}", meta["날짜 연도"]):
        errors.append("날짜 연도는 2027처럼 네 자리 연도로 적으세요. 쓰지 않으려면 칸을 지우세요.")
    for key, limit in (("한국어 제목", 90), ("영어 제목", 140), ("한국어 설명", 220), ("영어 설명", 400)):
        if len(meta.get(key, "")) > limit:
            errors.append(f"{key}이 너무 깁니다({len(meta[key])}자, {limit}자까지).")
        if re.search(r"\*\*|\]\(", meta.get(key, "")):
            errors.append(f"{key}에는 굵게나 링크를 쓸 수 없습니다.")
    if errors:
        raise Rejected(errors)
    return Draft(meta, body, text, publish_at, checked)


# ---------------------------------------------------------------- 검사


def sections(blocks: list[Block]) -> list[list[Block]]:
    out: list[list[Block]] = [[]]
    for b in blocks:
        if b.kind == "h2":
            out.append([])
        out[-1].append(b)
    return out


def heading(section: list[Block]) -> str:
    return section[0].text if section and section[0].kind == "h2" else "첫머리"


def texts(blocks: list[Block]) -> list[str]:
    out = []
    for b in blocks:
        out += [b.text] if b.text else [" | ".join(i) if isinstance(i, list) else i for i in b.items]
    return out


def plain(text: str) -> str:
    """숫자를 견줄 글자만 남긴다. 다른 글로 가는 링크는 그 글의 제목이라 뺀다."""
    text = LINK_RE.sub(lambda m: " " if "/posts/" in m.group(2) else m.group(1), text)
    return re.sub(r"\*+|\^", " ", text)


def is_faq(section: list[Block]) -> bool:
    return heading(section) in FAQ_HEADINGS


def is_sources(section: list[Block], lang: str) -> bool:
    return heading(section) == SOURCE_HEADINGS[lang]


def local_path(url: str) -> str:
    """우리 사이트 주소면 /로 시작하는 주소로 바꾼다."""
    return url[len(SITE_URL):] or "/" if url == SITE_URL or url.startswith(SITE_URL + "/") else url


def check_shape(d: Draft, errors: list[str]) -> None:
    faq_counts = {}
    for lang in DIRS:
        name, parts = NAMES[lang], sections(d.body[lang])
        if not parts[0] or parts[0][0].kind != "p":
            errors.append(f"{name}: 첫 제목(##) 앞에 여는 문단을 하나 쓰세요.")
        faq = [s for s in parts if is_faq(s)]
        faq_counts[lang] = sum(b.kind == "h3" for s in faq for b in s)
        if faq_counts[lang] < 2:
            errors.append(f"{name}: '## {'자주 묻는 질문' if lang == 'ko' else 'FAQ'}' 아래에 ### 질문을 두 개 이상 쓰세요.")
        for section in faq:
            for q, a in zip(section[1:], section[2:] + [Block("h3", 0)]):
                if q.kind == "h3" and a.kind == "h3":
                    errors.append(f"{q.line}번째 줄: 질문에 답이 없습니다.")
        src = [s for s in parts if is_sources(s, lang)]
        if not any(LINK_RE.search(i) and "http" in i for s in src for b in s if b.kind == "ul" for i in b.items):
            errors.append(f"{name}: '## {SOURCE_HEADINGS[lang]}' 아래에 원문 링크를 단 목록을 쓰세요.")
        if not any(b.kind == "table" for b in d.body[lang]):
            errors.append(f"{name}: 표가 없습니다. 하나 이상 넣으세요.")
        if not 2 <= len(d.tags(lang)) <= 6:
            errors.append(f"{name} 태그는 쉼표로 나눠 2~6개 적으세요.")
        for text in texts(d.body[lang]):
            if text.count("**") % 2:
                errors.append(f"{name}: 굵게 표시(**)의 짝이 안 맞습니다: {text[:30]}")
            if "](" in LINK_RE.sub("", text):
                errors.append(f"{name}: 링크 모양이 틀렸습니다. [글자](주소)에서 주소의 빈칸과 괄호는 %20, %28, %29로 쓰세요: {text[:30]}")
    if faq_counts["ko"] != faq_counts["en"]:
        errors.append(f"질문 수가 다릅니다(한국어 {faq_counts['ko']}개, 영어 {faq_counts['en']}개).")


def check_numbers(d: Draft, errors: list[str]) -> None:
    exempt = d.meta.get("숫자 예외", "")
    allowed = Numbers(exempt, "ko").values | Numbers(exempt, "en").values

    def compare(ko: Numbers, en: Numbers, ko_other: Numbers, en_other: Numbers, where: str) -> None:
        said = []
        for name, mine, other in (("한국어", ko, en_other), ("영어", en, ko_other)):
            only = [s for s in mine.missing_from(other) if not Numbers(s, "ko").values & allowed
                    and not Numbers(s, "en").values & allowed]
            if only:
                said.append(f"{name}에만 {', '.join(only[:6])}")
        if said:
            errors.append(f"숫자가 다릅니다. {where}: {' / '.join(said)}")

    parts = {lang: sections(d.body[lang]) for lang in DIRS}
    # 출처의 조문 번호나 문서 이름은 두 말이 다를 수 있어 뺀다
    body = {lang: [s for s in parts[lang] if not is_sources(s, lang)] for lang in DIRS}
    if len(body["ko"]) != len(body["en"]):
        errors.append(f"## 제목 수가 다릅니다(한국어 {len(body['ko']) - 1}개, 영어 {len(body['en']) - 1}개). 같은 차례로 맞추세요.")
        return
    whole = {
        lang: Numbers("\n".join([d.title(lang), d.description(lang)] + [plain(t) for s in body[lang] for t in texts(s)]), lang)
        for lang in DIRS
    }
    head = {lang: Numbers(f"{d.title(lang)}\n{d.description(lang)}", lang) for lang in DIRS}
    compare(head["ko"], head["en"], whole["ko"], whole["en"], "제목과 설명")
    for ko, en in zip(body["ko"], body["en"]):
        name = f"'{heading(ko)}'"
        tables = {"ko": [b for b in ko if b.kind == "table"], "en": [b for b in en if b.kind == "table"]}
        prose = {
            lang: Numbers("\n".join(plain(t) for t in texts([b for b in part if b.kind != "table"])), lang)
            for lang, part in (("ko", ko), ("en", en))
        }
        compare(prose["ko"], prose["en"], whole["ko"], whole["en"], name)
        if [len(t.items) for t in tables["ko"]] != [len(t.items) for t in tables["en"]]:
            errors.append(f"표의 수나 줄 수가 다릅니다. {name}")
            continue
        for kt, et in zip(tables["ko"], tables["en"]):
            if len(kt.items[0]) != len(et.items[0]):
                errors.append(f"표의 칸 수가 다릅니다. {name} (한국어 {kt.line}번째 줄, 영어 {et.line}번째 줄)")
                continue
            for i, (kr, er) in enumerate(zip(kt.items, et.items)):
                for kc, ec, kh, eh in zip(kr, er, kt.items[0], et.items[0]):
                    k = Numbers(plain(kc), "ko", f"{kc} {kh}")
                    e = Numbers(plain(ec), "en", f"{ec} {eh}")
                    compare(k, e, k, e, f"{name} 표 {i + 1}번째 줄 '{kr[0][:20]}'")


def check_dates(d: Draft, now: datetime, errors: list[str]) -> None:
    today, day = now.astimezone(KST).date(), d.publish_at.date()
    if now > d.publish_at + MAX_LATE or day < today:
        errors.append(f"올릴 시각이 지났습니다({d.publish_at:%Y-%m-%d %H:%M}). 올릴 시각과 본문의 날짜를 고치세요.")
    if d.publish_at > now + timedelta(days=60):
        errors.append(f"올릴 시각이 두 달 넘게 남았습니다({day}). 연도를 확인하세요.")
    checked = date.fromisoformat(d.checked)
    if checked > min(today, day):
        errors.append(f"확인한 날({checked})이 아직 오지 않은 날입니다.")
    elif (day - checked).days > CHECKED_WITHIN_DAYS:
        errors.append(f"확인한 날({checked})이 올리는 날보다 {(day - checked).days}일 앞입니다. 숫자를 다시 확인하고 날짜를 고치세요.")

    def real(shown: str, year: str | None, month: int, dom: int, weekday: int | None) -> None:
        """있는 날짜인지, 적힌 요일이 맞는지. 연도를 모르면 올리는 날에서 가장 가까운 해로 본다."""
        days = []
        for y in [int(year)] if year else [day.year - 1, day.year, day.year + 1]:
            try:
                days.append(date(y, month, dom))
            except ValueError:
                pass
        if not days:
            if year or (month, dom) != (2, 29):
                errors.append(f"없는 날짜입니다: {shown.strip()}")
            return
        near = min(days, key=lambda x: abs(x - day))
        if weekday is not None and near.weekday() != weekday:
            errors.append(f"요일이 틀립니다: {shown.strip()} ({near}은 {KO_WEEKDAYS[near.weekday()]}요일)")

    ko = "\n".join([d.title("ko"), d.description("ko")] + [plain(t) for t in texts(d.body["ko"])])
    en = "\n".join([d.title("en"), d.description("en")] + [plain(t) for t in texts(d.body["en"])])
    default_year = d.meta.get("날짜 연도")

    def year_of(m: re.Match, written: str | None, today_before: str) -> str | None:
        """적힌 해, 없으면 '날짜 연도' 칸. '오늘' 바로 뒤의 날짜는 올리는 날이라 칸을 따르지 않는다."""
        is_today = re.search(today_before + r"\Z", m.string[max(0, m.start() - 10):m.start()], re.I)
        return written or (None if is_today else default_year)

    ko_today, en_today = r"오늘\s?\(?\s?", r"\btoday\s?[(,]\s?"
    ko_date = r"(?:(\d{4})년\s?)?(\d{1,2})월\s?(\d{1,2})일"
    for m in re.finditer(ko_date + r"(?:\s?\(?([월화수목금토일])(?:요일|\)))?", ko):
        real(m.group(0), year_of(m, m.group(1), ko_today), int(m.group(2)), int(m.group(3)),
             KO_WEEKDAYS.index(m.group(4)) if m.group(4) else None)
    month = "|".join(f"{x}|{x[:3]}\\.?" for x in MONTHS) + r"|sept\.?"
    week = "|".join(f"{x}|{x[:3]}" for x in EN_WEEKDAYS)
    en_date = rf"(?:\b({week}),?\s)?\b({month})\s(\d{{1,2}})(?!\d)(?:,\s(\d{{4}}))?(?:\s\(({week})\))?"
    for m in re.finditer(en_date, en, re.I):
        named = (m.group(1) or m.group(5) or "")[:3].lower()
        real(m.group(0), year_of(m, m.group(4), en_today), [x[:3] for x in MONTHS].index(m.group(2)[:3].lower()) + 1, int(m.group(3)),
             [x[:3] for x in EN_WEEKDAYS].index(named) if named else None)
    for m in re.finditer(ko_today + ko_date, ko):
        if (int(m.group(2)), int(m.group(3))) != (day.month, day.day) or (m.group(1) or str(day.year)) != str(day.year):
            errors.append(f"'오늘'이라고 적은 날짜가 올리는 날({day})과 다릅니다: {m.group(0)}")
    for m in re.finditer(en_today + en_date, en, re.I):
        if (m.group(2)[:3].lower(), int(m.group(3))) != (MONTHS[day.month - 1][:3], day.day) or (m.group(4) or str(day.year)) != str(day.year):
            errors.append(f"'today'라고 적은 날짜가 올리는 날({day})과 다릅니다: {m.group(0)}")


def links_of(d: Draft, lang: str) -> list[str]:
    return [local_path(m.group(2)) for t in texts(d.body[lang]) for m in LINK_RE.finditer(t)]


def quote_url(url: str) -> str:
    """주소에 한글이 그대로 있으면 %로 바꾼다."""
    return urllib.parse.quote(url, safe="-._~:/?#@!$&'*+,;=%")


def check_links(d: Draft, root: Path, errors: list[str]) -> list[str]:
    """사이트 안 링크를 확인하고, 바깥 링크 목록을 돌려준다."""
    outside: list[str] = []
    calculator = local_path(d.meta["계산기"])
    if calculator != "없음":
        if not calculator.startswith("/tools/"):
            errors.append("계산기 칸에는 /tools/로 시작하는 주소나 '없음'을 적으세요.")
        else:
            for lang in DIRS:
                if calculator not in links_of(d, lang):
                    errors.append(f"{NAMES[lang]}: 본문에 계산기 링크({calculator})가 없습니다.")
    for lang in DIRS:
        for url in dict.fromkeys(links_of(d, lang)):
            if not URL_RE.fullmatch(quote_url(url)):
                errors.append(f"{NAMES[lang]}: 링크 주소가 틀렸습니다. https://나 /로 시작해야 합니다: {url[:80]}")
            elif url.startswith("/"):
                path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
                target = (root / path.lstrip("/")).resolve()
                inside = target.is_relative_to(root.resolve())
                if not inside or not (target.is_file() or (path.endswith("/") and (target / "index.html").is_file())):
                    errors.append(f"{NAMES[lang]}: 사이트에 없는 주소입니다: {url}")
                elif path.startswith(f"/{DIRS['en' if lang == 'ko' else 'ko']}/"):
                    errors.append(f"{NAMES[lang]}: 다른 말로 된 글로 가는 링크입니다: {url}")
            else:
                outside.append(quote_url(url))
    return list(dict.fromkeys(outside))


def public_host(url: str) -> None:
    """바깥 링크를 열어 보기 전에, 이 컴퓨터나 내부망을 가리키는 주소를 막는다."""
    parts = urllib.parse.urlsplit(url)
    for info in socket.getaddrinfo(parts.hostname or "", parts.port or 443, proto=socket.IPPROTO_TCP):
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise PermissionError("내부 주소")


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_host(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_link(url: str) -> tuple[bool, str]:
    """(고쳐야 하나, 까닭). 까닭이 비면 열린 것이다. 공공 사이트는 자동 접속을 막기도 해서 404류만 거절한다."""
    try:
        public_host(url)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.build_opener(SafeRedirect).open(req, timeout=12):
            return False, ""
    except urllib.error.HTTPError as e:
        e.close()
        return e.code in (404, 410), f"HTTP {e.code}"
    except socket.gaierror as e:
        return e.errno == socket.EAI_NONAME, "없는 사이트 이름"
    except PermissionError as e:
        return True, str(e)
    except Exception as e:  # 시간 초과, 인증서, 끊김
        return False, type(e).__name__


def check_outside(urls: list[str], errors: list[str]) -> list[str]:
    notes = []
    with ThreadPoolExecutor(6) as pool:
        for url, (broken, why) in zip(urls, pool.map(open_link, urls)):
            if broken:
                errors.append(f"열리지 않는 링크입니다({why}): {urllib.parse.unquote(url)}")
            elif why:
                notes.append(f"직접 열어 보세요. 자동으로는 확인하지 못했습니다({why}): {urllib.parse.unquote(url)}")
    return notes


def site_posts(root: Path, lang: str) -> list[dict]:
    """새 글부터. 목록 페이지에 놓인 차례를 그대로 쓴다."""
    text = (root / DIRS[lang] / "index.html").read_text(encoding="utf-8")
    rows = re.findall(r'<li><a href="([^"]+)">.*?<span class="row-title">(.*?)</span>', text, re.S)
    return [{"url": u, "title": html.unescape(t)} for u, t in rows]


def check_duplicate(d: Draft, root: Path, errors: list[str]) -> None:
    for lang in DIRS:
        for path in sorted((root / DIRS[lang] / "posts").glob("*")):
            if re.sub(r"^\d{4}-\d{2}-\d{2}-", "", path.name) == d.meta["주소"]:
                errors.append(f"이미 있는 주소입니다: /{DIRS[lang]}/posts/{path.name}/. 새 글이면 주소를 바꾸세요.")
        for post in site_posts(root, lang):
            if post["title"].casefold() == d.title(lang).casefold():
                errors.append(f"제목이 같은 글이 이미 있습니다: {post['url']}")


def check_topic(d: Draft, root: Path, errors: list[str]) -> None:
    topics = json.loads((root / "scripts" / "topics.json").read_text(encoding="utf-8"))["topics"]
    known = [t for topic in topics for t in topic["tags"]]
    if not set(known) & set(d.tags("ko")):
        errors.append(f"한국어 태그에 주제 태그를 하나 넣으세요: {', '.join(topic['tags'][0] for topic in topics)}")


def check_draft(d: Draft, root: Path, now: datetime, online: bool = True) -> list[str]:
    """고칠 곳이 있으면 Rejected. 없으면 참고할 말을 돌려준다."""
    errors: list[str] = []
    check_shape(d, errors)
    check_numbers(d, errors)
    check_dates(d, now, errors)
    check_duplicate(d, root, errors)
    check_topic(d, root, errors)
    outside = check_links(d, root, errors)
    notes = check_outside(outside, errors) if online else []
    if errors:
        raise Rejected(errors)
    return notes


# ---------------------------------------------------------------- HTML 만들기


def esc(text: str) -> str:
    return html.escape(text)


def inline(text: str) -> str:
    links: list[str] = []

    def link(m: re.Match) -> str:
        url = local_path(m.group(2))
        blank = "" if url.startswith("/") else ' target="_blank" rel="noopener"'
        links.append(f'<a href="{esc(quote_url(url))}"{blank}>{marks(html.escape(m.group(1), quote=False))}</a>')
        return f"\x00{len(links) - 1}\x00"

    def marks(s: str) -> str:
        s = re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\*(\S(?:[^*]*\S)?)\*", r"<em>\1</em>", s)
        return re.sub(r"\^([^\s^]{1,8})\^", r"<sup>\1</sup>", s)

    # 링크를 먼저 빼 두고 나머지 글자를 전부 HTML 글자로 바꾼 뒤 굵게 표시만 살린다
    out = marks(html.escape(LINK_RE.sub(link, text), quote=False))
    return re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], out)


def render_body(d: Draft, lang: str) -> str:
    out = []
    for section in sections(d.body[lang]):
        for b in section:
            if b.kind == "h3" and is_faq(section):
                out.append(f"<h3>Q. {inline(re.sub(r'^Q[.:]?\s+', '', b.text))}</h3>")
            elif b.kind in ("h2", "h3", "p"):
                out.append(f"<{b.kind}>{inline(b.text)}</{b.kind}>")
            elif b.kind == "table":
                head, *rows = [[inline(c) for c in row] for row in b.items]
                out.append("<table>\n<thead><tr>" + "".join(f"<th>{c}</th>" for c in head) + "</tr></thead>\n<tbody>")
                out += ["<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows]
                out.append("</tbody>\n</table>")
            else:
                cls = ' class="sources"' if b.kind == "ul" and is_sources(section, lang) else ""
                out.append(f"<{b.kind}{cls}>")
                out += [f"<li>{inline(i)}</li>" for i in b.items]
                out.append(f"</{b.kind}>")
    return "\n".join(out)


def reading_minutes(d: Draft, lang: str) -> int:
    text = plain(" ".join(texts(d.body[lang])))
    return max(1, round(len(re.sub(r"\s", "", text)) / 600 if lang == "ko" else len(text.split()) / 200))


def show_date(day: date, lang: str) -> str:
    return format_ko_date(day.isoformat()) if lang == "ko" else f"{day:%B} {day.day}, {day.year}"


def render_post(d: Draft, lang: str, root: Path) -> str:
    """최근 글과 같은 뼈대. 메뉴, 주제 줄, 확인 상자, 바닥글은 sync_site.py --build가 채운다."""
    ko = lang == "ko"
    other = "en" if ko else "ko"
    day = d.publish_at.date()
    brand = "오늘의 핫클릭" if ko else "Today's HotClick"
    title, desc = d.title(lang), d.description(lang)
    full_title, page = esc(f"{title} — {brand}"), SITE_URL + d.url(lang)
    cover = f"{SITE_URL}/assets/images/og-cover.jpg"
    org = {"@type": "Organization", "name": brand}
    ld = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "description": desc,
        "datePublished": day.isoformat(),
        "dateModified": day.isoformat(),
        "inLanguage": lang,
        "image": [cover],
        "author": {**org, "url": f"{SITE_URL}/"},
        "publisher": {**org, "logo": {"@type": "ImageObject", "url": f"{SITE_URL}/assets/favicon.svg"}},
        "mainEntityOfPage": {"@type": "WebPage", "@id": page, "lastReviewed": d.checked},
        "articleSection": d.tags(lang),
    }
    ld_text = json.dumps(ld, ensure_ascii=False, indent=1).replace("<", "\\u003c")
    minutes = reading_minutes(d, lang)
    related = "".join(
        f'<li><a href="{esc(p["url"])}">{esc(p["title"])}</a></li>' for p in site_posts(root, lang)[:RELATED_POSTS]
    )
    crumb = ("홈", "한국어 글") if ko else ("Home", "English")
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{page}">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">
<meta name="google-adsense-account" content="{ADSENSE_PUB}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{esc(brand)}">
<meta property="og:title" content="{full_title}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{page}">
<meta property="og:image" content="{cover}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/style.css">
<link rel="alternate" type="application/rss+xml" title="RSS" href="/feed.xml">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_PUB}" crossorigin="anonymous"></script>
<link rel="alternate" hreflang="{lang}" href="{page}">
<link rel="alternate" hreflang="{other}" href="{SITE_URL}{d.url(other)}">
<script type="application/ld+json">{ld_text}</script>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{GA_ID}');
</script>
</head>
<body>
<a class="skip" href="#main">본문 바로가기 / Skip to content</a>
<header class="site-header"></header>
<main id="main" class="wrap">
<nav class="crumb"><a href="/">{crumb[0]}</a> › <a href="/{DIRS[lang]}/">{crumb[1]}</a></nav>\
<article class="post"><h1>{esc(title)}</h1>\
<p class="meta"><time datetime="{day}">{show_date(day, lang)}</time> · {f"약 {minutes}분" if ko else f"about {minutes} min read"}</p>\
<p class="tags">{"".join(f"<span>{esc(t)}</span>" for t in d.tags(lang))}</p><div class="post-body">
{render_body(d, lang)}
</div><p class="pair-link">{"English version" if ko else "한국어 판본"}: <a href="{d.url(other)}">{esc(d.title(other))}</a></p></article>\
<section class="related"><h2>{"같이 보면 좋은 글" if ko else "More from this site"}</h2><ul>{related}</ul></section></main>
<footer class="site-footer"></footer>
</body>
</html>
"""


def insert_once(path: Path, anchor: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if anchor not in text:
        raise RuntimeError(f"{path.name}에서 새 글을 넣을 자리({anchor})를 찾지 못했습니다.")
    before = anchor.startswith("  <item>")
    path.write_text(text.replace(anchor, new + anchor if before else anchor + new, 1), encoding="utf-8")


def add_post(d: Draft, root: Path) -> None:
    pages = {lang: render_post(d, lang, root) for lang in DIRS}
    items = ""
    for lang, page in pages.items():
        out = root / d.url(lang).strip("/") / "index.html"
        out.parent.mkdir(parents=True)
        out.write_text(page, encoding="utf-8")
        title, desc = esc(d.title(lang)), esc(d.description(lang))
        insert_once(
            root / DIRS[lang] / "index.html",
            '<ul class="post-list">',
            f'<li><a href="{d.url(lang)}"><span class="row-date">{show_date(d.publish_at.date(), lang)}</span>'
            f'<span class="row-title">{title}</span><span class="row-desc">{desc}</span></a></li>',
        )
        full = SITE_URL + d.url(lang)
        items += (
            f"  <item>\n    <title>{title}</title>\n    <link>{full}</link>\n"
            f'    <guid isPermaLink="true">{full}</guid>\n    <pubDate>{d.publish_at.isoformat()}</pubDate>\n'
            f"    <description>{desc}</description>\n  </item>\n"
        )
    insert_once(root / "feed.xml", "  <item>\n", items)
    sitemap = root / "sitemap.xml"
    text = sitemap.read_text(encoding="utf-8")
    for page in ("/", "/kr/", "/en/"):
        text = re.sub(rf"(<loc>{re.escape(SITE_URL + page)}</loc><lastmod>)[^<]*", rf"\g<1>{d.publish_at:%Y-%m-%d}", text)
    sitemap.write_text(text, encoding="utf-8")


def sync_site(root: Path) -> None:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    for flag in ("--build", "--check"):
        r = subprocess.run([sys.executable, "scripts/sync_site.py", flag], cwd=root, env=env,
                           capture_output=True, text=True, timeout=120)
        if r.returncode:
            tail = [x.strip() for x in (r.stdout + r.stderr).splitlines() if x.strip()][-4:]
            raise Trouble(f"sync_site.py {flag} 실패: " + " / ".join(tail))


def build_into(d: Draft, root: Path) -> None:
    """글 두 편을 넣는다. 도중에 실패하면 모두 되돌린다."""
    before = {p: p.read_bytes() for p in root.rglob("*") if p.suffix in (".html", ".xml") and ".git" not in p.parts}
    try:
        add_post(d, root)
        sync_site(root)
    except BaseException:
        for lang in DIRS:
            shutil.rmtree(root / d.url(lang).strip("/"), ignore_errors=True)
        for path, data in before.items():
            if not path.is_file() or path.read_bytes() != data:
                path.write_bytes(data)
        raise


# ---------------------------------------------------------------- 예약해서 올리기


def git(cwd: Path, *args: str, trouble: bool = False) -> str:
    """trouble=True면 실패를 '잠시 뒤 다시 할 일'로 본다."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        raise Trouble(f"git {args[0]}이 3분 안에 끝나지 않았습니다.") from None
    if r.returncode:
        why = (r.stderr.strip().splitlines() or ["까닭 없음"])[-1][:200]
        raise (Trouble if trouble else RuntimeError)(f"git {args[0]} 실패: {why}")
    return r.stdout.strip()


class Runner:
    def __init__(self, drafts: Path, state: Path, remote: str = REMOTE, site: str = SITE_URL, notify: str = "",
                 wait: float = 900, pause: float = 10, online: bool = True) -> None:
        self.drafts, self.state, self.remote, self.site = drafts, state, remote, site
        self.notify_cmd, self.wait, self.pause, self.online = notify, wait, pause, online
        self.repo, self.work, self.log_file = state / "repo", state / "work", state / "state.json"
        self.log: dict[str, dict] = json.loads(self.log_file.read_text("utf-8")) if self.log_file.is_file() else {}

    def save(self, name: str, **entry) -> None:
        self.log[name] = {**self.log.get(name, {}), **entry}
        tmp = self.log_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.log, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.log_file)

    def tell(self, message: str) -> None:
        print(message, flush=True)
        with (self.state / "alerts.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now(KST):%Y-%m-%d %H:%M:%S} {message}\n")
        if self.notify_cmd:
            try:
                subprocess.run(shlex.split(self.notify_cmd), input=message, text=True, timeout=30, check=True)
            except Exception as e:
                print(f"알림 명령 실패: {e}", file=sys.stderr)

    def run(self, now: datetime | None = None) -> int:
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / "lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("앞선 실행이 아직 끝나지 않았습니다.")
                return 0
            results = [self.one(path, now or datetime.now(KST)) for path in sorted(self.drafts.glob("*.md"))]
        return 0 if all(results) else 1

    def one(self, path: Path, now: datetime) -> bool:
        """원고 하나를 본다. 이번에 실패했으면 False."""
        name, data = path.name, path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if self.log.get(name, {}).get("sha") != sha:  # 새 원고이거나 고친 원고
            if name in self.log and self.log[name]["status"] == "올림" and self.log[name]["address"] in data.decode("utf-8", "replace"):
                return True  # 이미 올린 원고를 나중에 손댄 것
            self.log.pop(name, None)
        entry = self.log.get(name, {})
        if entry.get("status") in ("올림", "거절", "늦음", "포기"):
            return True
        try:
            d = parse_draft(data)
        except Rejected as e:
            self.save(name, sha=sha, status="거절", reason=str(e))
            self.tell(f"[블로그] {name} 거절\n{e}")
            return False
        if now < d.publish_at:
            return True
        late = now > d.publish_at + MAX_LATE or now.astimezone(KST).date() != d.publish_at.date()
        if late:
            if entry.get("pushed"):
                status, why = "포기", f"올렸지만 3시간 안에 화면에서 확인하지 못했습니다. 직접 열어 보세요: {self.site}{d.url('ko')}"
            else:
                status, why = "늦음", f"정한 시각({d.publish_at:%m-%d %H:%M})보다 3시간 넘게 늦었거나 날이 바뀌어 올리지 않았습니다. 올릴 시각을 고치면 다시 예약됩니다."
            if entry.get("reason"):
                why += f" 앞선 문제: {entry['reason']}"
            self.save(name, sha=sha, status=status, reason=why)
            self.tell(f"[블로그] {name} {why}")
            return False
        if not d.confirmed:
            if entry.get("status") != "확인 없음":
                self.save(name, sha=sha, status="확인 없음", reason="확인됨이 '예'가 아닙니다.")
                self.tell(f"[블로그] {name} 올릴 시각이 됐지만 확인됨이 '예'가 아니라 올리지 않았습니다.")
                return False
            return True
        if entry.get("tried") and now - datetime.fromisoformat(entry["tried"]) < RETRY_EVERY:
            return True
        self.save(name, sha=sha, status="올리는 중", tried=now.isoformat(), address=d.meta["주소"])
        try:
            commit = self.publish(name, d, sha, now)
            self.save(name, pushed=commit)
            self.verify(d, commit)
        except Rejected as e:
            self.save(name, status="거절", reason=str(e))
            self.tell(f"[블로그] {name} 거절\n{e}")
            return False
        except Trouble as e:
            if entry.get("reason") != str(e):
                self.tell(f"[블로그] {name} 아직 못 끝냈습니다. 5분마다 다시 합니다. {e}")
            self.save(name, status="다시 시도", reason=str(e))
            return False
        except Exception as e:
            why = f"{type(e).__name__}: {e}"
            self.save(name, status="포기", reason=why)
            self.tell(f"[블로그] {name} 올리지 못했습니다. {why}")
            return False
        self.save(name, status="올림", reason="", at=datetime.now(KST).isoformat(timespec="seconds"))
        self.tell(f"[블로그] 올렸습니다. {self.site}{d.url('ko')} {self.site}{d.url('en')}")
        return True

    def fresh_main(self) -> Path:
        """지금의 origin/main을 빈 작업 폴더에 꺼낸다."""
        if not (self.repo / ".git").is_dir():
            shutil.rmtree(self.repo, ignore_errors=True)
            git(self.state, "clone", "--quiet", "--no-checkout", self.remote, str(self.repo), trouble=True)
        git(self.repo, "fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main", trouble=True)
        shutil.rmtree(self.work, ignore_errors=True)
        git(self.repo, "worktree", "prune")
        git(self.repo, "worktree", "add", "--quiet", "--detach", str(self.work), "origin/main")
        return self.work

    def publish(self, name: str, d: Draft, sha: str, now: datetime) -> str:
        """올린 커밋을 돌려준다. 이미 이 원고로 올라가 있으면 그 커밋을 찾아 돌려준다."""
        mark = f"Draft: {d.meta['주소']} {sha[:12]}"
        try:
            for _ in range(3):
                work = self.fresh_main()
                done = git(work, "log", "-1", "--format=%H", "--fixed-strings", f"--grep={mark}")
                if done:
                    return done
                check_draft(d, work, now, self.online)
                build_into(d, work)
                git(work, "add", "-A")
                changed = git(work, "diff", "--cached", "--name-status").splitlines()
                odd = [c for c in changed if c.startswith("D") or c.split("\t")[-1].startswith("scripts/")]
                if odd:
                    raise RuntimeError(f"글과 상관없는 파일이 바뀌어 멈췄습니다: {odd[0]}")
                git(work, "commit", "--quiet", "-m", f"Publish {d.slug} (KR/EN)", "-m", mark)
                commit = git(work, "rev-parse", "HEAD")
                try:
                    git(work, "push", "--quiet", "origin", "HEAD:refs/heads/main", trouble=True)
                    return commit
                except Trouble as e:
                    # 그사이 main이 바뀌었으면 새 main 위에서 처음부터 다시 만든다. 강제로 밀지 않는다.
                    failure = e
            raise failure
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def verify(self, d: Draft, commit: str) -> None:
        """글 두 편이 열리고 첫 화면에 새 카드가 보일 때까지 기다린다."""
        wanted = [(d.url(lang), f"<h1>{esc(d.title(lang))}</h1>", f"{NAMES[lang]} 글") for lang in DIRS] + [
            ("/", f'<a class="card" href="{d.url("ko")}">', "첫 화면의 한국어 카드"),
            ("/", f'<li><a href="{d.url("en")}">', "첫 화면의 영어 글"),
        ]
        deadline = time.monotonic() + self.wait
        while True:
            missing = []
            for path, needle, what in wanted:
                try:
                    req = urllib.request.Request(f"{self.site}{path}?v={commit[:12]}", headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(req, timeout=20) as r:
                        if needle not in r.read().decode("utf-8", "replace"):
                            missing.append(f"{what} 안 보임")
                except urllib.error.HTTPError as e:
                    e.close()
                    missing.append(f"{what} 안 열림({e.code})")
                except Exception as e:
                    missing.append(f"{what} 안 열림({type(e).__name__})")
            if not missing:
                return
            if time.monotonic() > deadline:
                raise Trouble(f"GitHub에는 올렸지만 사이트에서 확인하지 못했습니다: {', '.join(missing)}")
            time.sleep(self.pause)

    def show(self) -> int:
        for path in sorted(self.drafts.glob("*.md")):
            data = path.read_bytes()
            entry = self.log.get(path.name, {})
            if entry.get("sha") != hashlib.sha256(data).hexdigest() and entry.get("status") != "올림":
                entry = {}
            try:
                d = parse_draft(data)
                when = f"{d.publish_at:%m-%d %H:%M}"
                status = entry.get("status") or ("예약됨" if d.confirmed else "확인 기다림")
            except Rejected as e:
                when, status, entry = "-", "거절", {"reason": str(e)}
            print(f"{path.name}  {when}  {status}" + (f"  {entry['reason'].splitlines()[0]}" if entry.get("reason") else ""))
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("check", "build"):
        p = sub.add_parser(cmd)
        p.add_argument("draft", type=Path)
        p.add_argument("--offline", action="store_true", help="바깥 링크를 열어 보지 않는다")
    for cmd in ("run", "list"):
        p = sub.add_parser(cmd)
        p.add_argument("--drafts", type=Path, required=True)
        p.add_argument("--state", type=Path, required=True)
        p.add_argument("--remote", default=REMOTE)
        p.add_argument("--site", default=SITE_URL)
        p.add_argument("--notify", default="", help="알림을 표준 입력으로 받을 명령")
    args = ap.parse_args()
    if args.cmd in ("run", "list"):
        runner = Runner(args.drafts.resolve(), args.state.resolve(), args.remote, args.site.rstrip("/"), args.notify)
        return runner.run() if args.cmd == "run" else runner.show()

    root = Path(__file__).resolve().parent.parent
    try:
        d = parse_draft(args.draft.read_bytes())
        notes = check_draft(d, root, datetime.now(KST), online=not args.offline)
        if args.cmd == "build":
            build_into(d, root)
    except (Rejected, Trouble, RuntimeError, OSError) as e:
        print(f"거절: {args.draft}\n{e}", file=sys.stderr)
        return 1
    for note in notes:
        print(note)
    print(f"{'만들었습니다' if args.cmd == 'build' else '이상 없습니다'}: {d.url('ko')} {d.url('en')} (올릴 시각 {d.publish_at:%Y-%m-%d %H:%M})")
    if not d.confirmed:
        print("확인됨이 '아니오'라 예약 시각이 돼도 올라가지 않습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
