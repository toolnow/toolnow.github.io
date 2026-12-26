#!/usr/bin/env python3
"""Sync toolnow.github.io navigation, topic pages, and sitemap, or check invariants.

Usage:
  python3 scripts/sync_site.py          # build/sync (default)
  python3 scripts/sync_site.py --build  # build/sync
  python3 scripts/sync_site.py --check  # verify links, tags, nav, sitemap, emails
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from sync_ebooks import (
    build_ebook_index,
    check_ebooks,
    discover_ebooks,
    find_noindex_ebook_urls,
    iter_sample_dirs,
)

ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://toolnow.github.io"
LASTMOD_NEW = "2026-12-21"
GA_ID = "G-NJL173HHPY"
COUNT_TAG = '<script defer src="/assets/page.js"></script>'  # 우리 서버의 방문 세기
ADSENSE_PUB = "ca-pub-2694553387439067"
CONTACT_FORM_URL = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLScdqpwgHN504PyEHRrAZAf2QIJmN2fx7eoooh_JvZ176yFseg/viewform"
)

TOP_NAV_KO = [
    ("/", "홈", "home"),
    ("/kr/", "한국어 글", "kr"),
    ("/en/", "English", "en"),
]

TOP_NAV_EN = [
    ("/", "Home", "home"),
    ("/kr/", "Korean", "kr"),
    ("/en/", "English", "en"),
]

SECTION_NAV_KO = [
    ("/", "홈", "home"),
    ("/kr/", "한국어 글", "kr"),
    ("/en/", "English", "en"),
    ("/tools/", "도구", "tools"),
    ("/games/", "게임", "games"),
    ("/ebook/", "전자책", "ebook"),
]

SECTION_NAV_EN = [
    ("/", "Home", "home"),
    ("/kr/", "Korean", "kr"),
    ("/en/", "English", "en"),
    ("/tools/", "Tools", "tools"),
    ("/games/", "Games", "games"),
    ("/ebook/", "Ebook", "ebook"),
]

# 상품 순위. 글은 scripts/build_ranking.py가 만들고, 글이 하나라도 있을 때만 메뉴와 첫 화면에 보인다.
RANKING_DIR = "kr/ranking"
RANKING_NAME = "상품 순위"
RANKING_DESC = "사기 전에 볼 만한 공개 시험표와 값을 모아 우리 기준으로 견줍니다. 점수를 매긴 방법과 아쉬운 점도 함께 적습니다."
SECTION_NAV_HREFS = ["/", "/kr/", "/en/", "/tools/", "/games/", "/ebook/"]
REQUIRED_NAV_HREFS = SECTION_NAV_HREFS
FORBIDDEN_BLOG_HREFS = ("/tools/", "/games/", "/ebook/")

SITEMAP_REQUIRED_NEW = [
    "/tools/",
    "/games/",
    "/ebook/",
    "/onlyme/",
]

# 첫 화면에서 하루 세 문제 투표로 들어가는 줄. index.html을 새로 만들어도 다시 넣는다.
ONLYME_LINK = (
    '<p class="onlyme-link"><a href="/onlyme/"><img src="/onlyme/gomnek-nod.webp" alt="" width="118" height="118">'
    "<span><strong>나만 그래?</strong> 하루 세 문제, 남들은 어떻게 살까?</span>"
    '<span class="more" aria-hidden="true">→</span></a></p>\n'
)

# 첫 화면 글 카드의 그림. 제목, 주소, 태그 차례로 낱말을 찾아 가장 먼저 맞는 그림을 쓴다. 좁은 주제를 위에 둔다.
# 새 주제가 생기면 assets/topics/에 640x360 SVG를 넣고 한 줄 더한다(그림에 숫자는 넣지 않는다).
CARD_ART = [
    ("christmas", r"크리스마스|성탄|christmas"),
    ("scholarship", r"장학금|등록금|대학|scholarship|tuition"),
    ("health", r"검진|건강보험|병원|의료|checkup|medical"),
    ("sleep", r"수면|불면|잠을|잠들|sleep|bedtime"),
    ("plane", r"마일리지|항공|여행|\bmiles\b|airline|travel"),
    ("exchange", r"환율|엔화|달러|환전|exchange rate|\byen\b"),
    ("pension", r"국민연금|퇴직연금|기초연금|national pension"),
    ("car", r"자동차|유류세|기름값|car[- ]tax|\bcars?\b"),
    ("home", r"월세|전세|청약|부동산|주택|\brent\b|housing"),
    ("leave", r"연차|휴가|공휴일|annual[- ]leave|vacation"),
    ("loan", r"대출|금리|이자|예금|적금|\bloans?\b|interest rate|mortgage"),
    ("wage", r"최저임금|월급|시급|임금|퇴직금|minimum[- ]wage|salary|severance"),
    ("support", r"장려금|지원금|보조금|수당|바우처|eitc|subsid|benefit"),
    ("receipt", r"연말정산|세액공제|소득공제|세금|부가세|연금저축|\btax"),
    ("ai", r"인공지능|부업|\bAI\b|side[- ]hustle"),
]
CARD_ART_DEFAULT = "news"
HOME_POSTS = 3

EXCLUDED_FROM_NAV_CHECK = {
    "games/gomnek-salary/index.html",  # preserved uncommitted edit; excluded per brief
}

STANDALONE_NAV_FILES = [
    "tools/index.html",
    "tools/unit-price-calculator/index.html",
    "tools/age.html",
    "tools/annual-leave-pay-calculator/index.html",
    "tools/car-tax.html",
    "tools/char-count.html",
    "tools/color.html",
    "tools/date-calculator/index.html",
    "tools/linebreak.html",
    "tools/lotto.html",
    "tools/password.html",
    "tools/percent.html",
    "tools/pomodoro.html",
    "tools/pyeong.html",
    "tools/qr.html",
    "tools/severance-pay-calculator/index.html",
    "tools/split.html",
    "ebook/living-30-sample/index.html",
    "games/fridge-merge/index.html",
]

# 심사 동안 검색에서 뺄 도구 목록. scripts/noindex_tools.json 의 "enabled" 를 false 로
# 바꾸고 sync_site.py 를 돌리면 noindex 가 지워지고 사이트맵에도 다시 들어간다.
NOINDEX_TOOLS_FILE = "scripts/noindex_tools.json"
NOINDEX_TAG = '<meta name="robots" content="noindex,follow" data-hold="review">'
SITEMAP_COPIES = ["sitemap-1.xml"]  # sitemap.xml 과 항상 같은 내용
TRUST_BOX_RE = re.compile(r'<aside class="trust-box".*?</aside>\n?', re.S)

ORIGINAL_SITEMAP_URLS = [
    f"{SITE_URL}/",
    f"{SITE_URL}/kr/",
    f"{SITE_URL}/en/",
    f"{SITE_URL}/about.html",
    f"{SITE_URL}/privacy.html",
    f"{SITE_URL}/contact.html",
    f"{SITE_URL}/kr/posts/2026-12-18-eitc-2027-expansion/",
    f"{SITE_URL}/en/posts/2026-12-18-eitc-2027-expansion/",
    f"{SITE_URL}/kr/posts/2026-12-17-asiana-miles-guide/",
    f"{SITE_URL}/en/posts/2026-12-17-asiana-miles-guide/",
    f"{SITE_URL}/kr/posts/2026-12-16-minimum-wage-2027/",
    f"{SITE_URL}/en/posts/2026-12-16-minimum-wage-2027/",
    f"{SITE_URL}/kr/posts/2026-12-15-year-end-tax-preview-1218/",
    f"{SITE_URL}/en/posts/2026-12-15-year-end-tax-preview-1218/",
    f"{SITE_URL}/kr/posts/2026-12-14-bedtime-rumination/",
    f"{SITE_URL}/en/posts/2026-12-14-bedtime-rumination/",
    f"{SITE_URL}/kr/posts/2026-12-13-dec31-car-tax-pension-900/",
    f"{SITE_URL}/en/posts/2026-12-13-dec31-car-tax-pension-900/",
    f"{SITE_URL}/kr/posts/2026-12-12-won-yen-820/",
    f"{SITE_URL}/en/posts/2026-12-12-won-yen-820/",
    f"{SITE_URL}/kr/posts/2026-12-11-rent-tax-credit-1400/",
    f"{SITE_URL}/en/posts/2026-12-11-rent-tax-credit-1400/",
    f"{SITE_URL}/tools/",
    f"{SITE_URL}/tools/unit-price-calculator/",
    f"{SITE_URL}/tools/car-tax.html",
    f"{SITE_URL}/tools/qr.html",
    f"{SITE_URL}/tools/severance-pay-calculator/",
    f"{SITE_URL}/tools/date-calculator/",
    f"{SITE_URL}/tools/loan-interest-calculator.html",
    f"{SITE_URL}/tools/annual-leave-pay-calculator/",
    f"{SITE_URL}/tools/char-count.html",
    f"{SITE_URL}/tools/age.html",
    f"{SITE_URL}/tools/pyeong.html",
    f"{SITE_URL}/tools/percent.html",
    f"{SITE_URL}/tools/password.html",
    f"{SITE_URL}/tools/split.html",
    f"{SITE_URL}/tools/linebreak.html",
    f"{SITE_URL}/tools/color.html",
    f"{SITE_URL}/tools/lotto.html",
    f"{SITE_URL}/tools/pomodoro.html",
    f"{SITE_URL}/games/gomnek-salary/",
    f"{SITE_URL}/games/fridge-merge/",
]


def load_topics() -> list[dict]:
    data = json.loads((ROOT / "scripts" / "topics.json").read_text(encoding="utf-8"))
    return data["topics"]


def load_noindex_tools() -> tuple[bool, list[str]]:
    data = json.loads((ROOT / NOINDEX_TOOLS_FILE).read_text(encoding="utf-8"))
    return bool(data["enabled"]), list(data["tools"])


def held_tool_urls() -> set[str]:
    enabled, tools = load_noindex_tools()
    return {f"{SITE_URL}/{rel}" for rel in tools} if enabled else set()


def required_sitemap_urls() -> list[str]:
    held = held_tool_urls()
    _, tools = load_noindex_tools()
    urls = list(ORIGINAL_SITEMAP_URLS)
    urls += [f"{SITE_URL}/{rel}" for rel in tools if f"{SITE_URL}/{rel}" not in urls]
    return [u for u in urls if u not in held]


def sync_noindex_tools() -> None:
    enabled, tools = load_noindex_tools()
    for rel in tools:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        cleaned = text.replace(NOINDEX_TAG + "\n", "")
        updated = cleaned
        if enabled:
            updated = re.sub(r"(</title>\n?)", lambda m: m.group(1) + NOINDEX_TAG + "\n", cleaned, count=1)
        if updated != text:
            path.write_text(updated, encoding="utf-8")


def render_trust_box(lang: str, checked: str) -> str:
    """글마다 붙는 '이렇게 만들어요' 상자. 날짜는 글의 JSON-LD dateModified 를 쓴다."""
    if lang == "en":
        y, m, d = (int(x) for x in checked.split("-"))
        month = [
            "January", "February", "March", "April", "May", "June", "July",
            "August", "September", "October", "November", "December",
        ][m - 1]
        return (
            '<aside class="trust-box" aria-label="How this article is made">'
            "<p><strong>How this article is made</strong></p>"
            "<p>We draft with AI tools, then check the figures and dates against official sources before publishing. When we cannot open the original, we check a press report and list it as the source. "
            f'Last checked: <time datetime="{checked}">{month} {d}, {y}</time>.</p>'
            f'<p>See something wrong? <a href="{CONTACT_FORM_URL}" target="_blank" rel="noopener">Tell us through the contact form</a>. '
            '<a href="/about.html#corrections">Corrections log</a></p></aside>'
        )
    return (
        '<aside class="trust-box" aria-label="이 글은 이렇게 만들어요">'
        "<p><strong>이 글은 이렇게 만들어요</strong></p>"
        "<p>AI 도구로 초안을 쓰고, 숫자와 날짜를 공식 원문과 대조한 뒤 올립니다. 원문을 열 수 없으면 보도로 확인하고 그 보도를 출처에 적습니다. "
        f'마지막으로 확인한 날: <time datetime="{checked}">{format_ko_date(checked)}</time></p>'
        f'<p>틀린 곳을 보셨다면 <a href="{CONTACT_FORM_URL}" target="_blank" rel="noopener">문의 폼으로 알려 주세요</a>. '
        '<a href="/about.html#corrections">고친 기록 보기</a></p></aside>'
    )


def inject_trust_box(text: str, lang: str) -> str:
    m = re.search(r'"dateModified":\s*"(\d{4}-\d{2}-\d{2})', text) or re.search(
        r'"datePublished":\s*"(\d{4}-\d{2}-\d{2})', text
    )
    if not m:
        raise ValueError("Post has no dateModified/datePublished in JSON-LD")
    # publish_post.py로 올린 글은 숫자를 확인한 날을 따로 적는다. 나중에 고친 글은 고친 날을 쓴다.
    published = re.search(r'"datePublished":\s*"(\d{4}-\d{2}-\d{2})', text)
    reviewed = re.search(r'"lastReviewed":\s*"(\d{4}-\d{2}-\d{2})', text)
    checked = reviewed.group(1) if reviewed and published and m.group(1) == published.group(1) else m.group(1)
    text = TRUST_BOX_RE.sub("", text)
    box = render_trust_box(lang, checked) + "\n"
    for anchor in ('<p class="pair-link">', "</article>"):
        if anchor in text:
            return text.replace(anchor, box + anchor, 1)
    raise ValueError("Post has neither pair-link nor </article>")


OG_IMAGE_RE = re.compile(r'<meta property="og:image" content="([^"]+)">\n')


def sync_twitter_image(text: str) -> str:
    """og:image 와 같은 그림을 twitter:image 로도 적는다."""
    text = re.sub(r'<meta name="twitter:image" content="[^"]*">\n', "", text)
    return OG_IMAGE_RE.sub(
        lambda m: m.group(0) + f'<meta name="twitter:image" content="{m.group(1)}">\n', text, count=1
    )


def html_pages() -> list[Path]:
    """검색 등록용 확인 파일을 뺀 모든 쪽."""
    return sorted(
        p for p in ROOT.rglob("*.html") if ".git" not in p.relative_to(ROOT).parts and not p.name.startswith("google")
    )


def sync_count_tag(text: str) -> str:
    """방문 세기를 </head> 바로 앞에 한 번만 둔다."""
    text = text.replace(COUNT_TAG + "\n", "")
    return text.replace("</head>", COUNT_TAG + "\n</head>", 1)


def format_ko_date(iso_date: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", iso_date.strip())
    if not m:
        return iso_date
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{y}년 {mo}월 {d}일"


def parse_posts(lang: str) -> list[dict]:
    posts = []
    for path in sorted((ROOT / lang / "posts").glob("*/index.html")):
        slug = path.parent.name
        text = path.read_text(encoding="utf-8")
        m = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            text,
            re.S,
        )
        if not m:
            raise ValueError(f"Missing JSON-LD in {path.relative_to(ROOT)}")
        ld = json.loads(m.group(1))
        tags = ld.get("articleSection") or []
        if isinstance(tags, str):
            tags = [tags]
        posts.append(
            {
                "slug": slug,
                "url": f"/{lang}/posts/{slug}/",
                "date": ld.get("datePublished", ""),
                "modified": (ld.get("dateModified") or ld.get("datePublished", ""))[:10],
                "title": ld.get("headline", slug),
                "description": ld.get("description", ""),
                "tags": [str(t).strip() for t in tags],
            }
        )
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    return posts


def parse_rankings() -> list[dict]:
    rankings = []
    for path in sorted((ROOT / RANKING_DIR).glob("*/index.html")):
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', path.read_text(encoding="utf-8"), re.S).group(1))
        short, teaser = split_title(ld["alternativeHeadline"])
        rankings.append(
            {
                "url": f"/{RANKING_DIR}/{path.parent.name}/",
                "date": ld["datePublished"],
                "modified": ld["dateModified"],
                "title": ld["headline"],
                "description": ld["description"],
                "short": short,
                "teaser": teaser,
            }
        )
    rankings.sort(key=lambda p: (p["date"], p["url"]), reverse=True)
    return rankings


def blog_nav(lang: str) -> list[tuple[str, str, str]]:
    if lang == "en":
        return TOP_NAV_EN
    ranking = [(f"/{RANKING_DIR}/", RANKING_NAME, "ranking")] if parse_rankings() else []
    return TOP_NAV_KO[:2] + ranking + TOP_NAV_KO[2:]


UNIT_PRICE_LINK = (
    '<p class="unit-link"><a href="/tools/unit-price-calculator/">'
    '<span>묶음이 더 쌀까?</span> <strong>단가 비교 계산기 →</strong></a></p>\n'
)


def render_ranking_link() -> str:
    """첫 화면에서 가장 새 순위 글로 가는 줄. 글이 없으면 비운다."""
    rankings = parse_rankings()
    if not rankings:
        return ""
    new = rankings[0]
    return (
        f'<p class="ranking-link"><a href="{new["url"]}"><img src="{new["url"]}art.svg#svgView(viewBox(92,34,482,296))" alt="" width="482" height="296">'
        f'<span><strong>{html.escape(new["short"])} 순위</strong> {html.escape(new["teaser"])}<em>광고 링크가 있는 글</em></span>'
        '<span class="more" aria-hidden="true">→</span></a></p>\n'
    )


def parse_kr_posts() -> list[dict]:
    return parse_posts("kr")


def parse_en_posts() -> list[dict]:
    return parse_posts("en")


def card_art(post: dict) -> str:
    for text in (post["title"], post["slug"].replace("-", " "), " ".join(post["tags"])):
        for name, pattern in CARD_ART:
            if re.search(pattern, text, re.I):
                return f"/assets/topics/{name}.svg"
    return f"/assets/topics/{CARD_ART_DEFAULT}.svg"


def newest_posts(lang: str) -> list[dict]:
    """새 글부터. 같은 날 글은 목록 페이지(kr/index.html, en/index.html)에 놓인 차례를 따른다."""
    order = _extract_link_order(ROOT / lang / "index.html")
    posts = sorted(parse_posts(lang), key=lambda p: order.get(p["url"], -1))
    return sorted(posts, key=lambda p: p["date"], reverse=True)[:HOME_POSTS]


def split_title(title: str) -> tuple[str, str]:
    """'큰 제목 — 덧붙임'을 나눈다. 나눌 곳이 없으면 덧붙임은 비운다."""
    head, _, tail = title.partition(" — ")
    if not tail:
        head, _, tail = title.partition(": ")
    return head.strip(), tail.strip()


def render_home_cards() -> str:
    out = []
    for post in newest_posts("kr"):
        head, tail = split_title(post["title"])
        sub = f'<span class="card-sub">{html.escape(tail)}</span>' if tail else ""
        out.append(
            f'<a class="card" href="{post["url"]}"><img src="{card_art(post)}" alt="" width="640" height="360">'
            f'<span class="card-body"><span class="card-date">{format_ko_date(post["date"][:10])}</span>'
            f'<span class="card-title">{html.escape(head)}</span>{sub}</span></a>'
        )
    return f'<div class="cards">{"".join(out)}</div>'


def render_home_list_en() -> str:
    out = []
    for post in newest_posts("en"):
        head, tail = split_title(post["title"])
        sub = f'<span class="row-desc">{html.escape(tail)}</span>' if tail else ""
        out.append(f'<li><a href="{post["url"]}"><span class="row-title">{html.escape(head)}</span>{sub}</a></li>')
    return (
        '<p class="lead">The news that costs money, explained in numbers.</p>'
        f'<ul class="post-list">{"".join(out)}</ul>'
    )


def sync_home_posts(text: str) -> str:
    """첫 화면의 최신 글 두 묶음을 글 파일에서 새로 만든다. 손으로 넣은 카드도 같은 모양으로 바뀐다."""
    for heading, body in (("최신 글 · 한국어", render_home_cards()), ("Latest · English", render_home_list_en())):
        pattern = re.compile(
            r"(<h2>" + re.escape(heading) + r"</h2>(?:(?!</section>).)*?)"
            r'(?:<div class="cards">|<p class="lead">)(?:(?!</section>).)*(?=</section>)',
            re.S,
        )
        text, count = pattern.subn(lambda m: m.group(1) + body + "\n", text, count=1)
        if count != 1:
            raise ValueError(f"Could not place latest posts under '{heading}' in index.html")
    return text


class PageMetaParser(HTMLParser):
    """Extract basic title, first h1, meta description, and robots directive."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_title = ""
        self.first_h1 = ""
        self.meta_description = ""
        self.meta_robots = ""
        self._in_title = False
        self._title_buf: list[str] = []
        self._in_h1 = False
        self._h1_buf: list[str] = []
        self._h1_done = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            name = ad.get("name", "").strip().lower()
            content = re.sub(r"\s+", " ", ad.get("content", "")).strip()
            if name == "description" and not self.meta_description:
                self.meta_description = content
            elif name == "robots" and not self.meta_robots:
                self.meta_robots = content
        elif tag == "title" and not self.html_title:
            self._in_title = True
            self._title_buf = []
        elif tag == "h1" and not self._h1_done:
            self._in_h1 = True
            self._h1_buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title = False
            val = re.sub(r"\s+", " ", "".join(self._title_buf)).strip()
            if val:
                self.html_title = val
        elif tag == "h1" and self._in_h1:
            self._in_h1 = False
            self._h1_done = True
            val = re.sub(r"\s+", " ", "".join(self._h1_buf)).strip()
            if val:
                self.first_h1 = val

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        if self._in_h1:
            self._h1_buf.append(data)


def _extract_link_order(index_path: Path) -> dict[str, int]:
    if not index_path.is_file():
        return {}
    text = index_path.read_text(encoding="utf-8")
    order: dict[str, int] = {}
    for m in re.finditer(r'''<a\b[^>]*href=(?:"([^"]+)"|'([^']+)')''', text, re.I):
        href = m.group(1) if m.group(1) is not None else m.group(2)
        if href.startswith("/") and href not in order:
            order[href] = len(order)
    return order


def _parse_page_meta(path: Path) -> PageMetaParser:
    parser = PageMetaParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def discover_tools() -> list[dict]:
    tools_dir = ROOT / "tools"
    if not tools_dir.is_dir():
        return []
    order_hint = _extract_link_order(tools_dir / "index.html")
    candidates: list[tuple[str, Path, str]] = []
    for entry in sorted(tools_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith((".", "_")):
            continue
        if entry.is_file() and entry.suffix == ".html" and entry.name != "index.html":
            candidates.append((f"/tools/{entry.name}", entry, entry.stem))
        elif entry.is_dir() and (entry / "index.html").is_file():
            candidates.append((f"/tools/{entry.name}/", entry / "index.html", entry.name))

    tools: list[dict] = []
    for url, path, fallback in candidates:
        meta = _parse_page_meta(path)
        if "noindex" in meta.meta_robots.lower():
            continue
        if meta.first_h1:
            title = meta.first_h1
        elif meta.html_title:
            title = re.sub(r"\s*[-—–]\s*toolnow\s*$", "", meta.html_title, flags=re.I)
            title = re.split(r"\s+[—–-]\s+", title, maxsplit=1)[0].strip() or fallback
        else:
            title = fallback
        tools.append(
            {
                "url": url,
                "title": title,
                "description": meta.meta_description,
            }
        )
    tools.sort(key=lambda item: (order_hint.get(item["url"], 10_000), item["title"], item["url"]))
    return tools


def discover_games() -> list[dict]:
    games_dir = ROOT / "games"
    if not games_dir.is_dir():
        return []
    order_hint = _extract_link_order(games_dir / "index.html")
    games: list[dict] = []
    for path in sorted(games_dir.glob("*/index.html"), key=lambda p: p.parent.name):
        if path.parent.name.startswith((".", "_")):
            continue
        url = f"/games/{path.parent.name}/"
        meta = _parse_page_meta(path)
        if "noindex" in meta.meta_robots.lower():
            continue
        if meta.html_title:
            title = re.split(r"\s*(?:\||—|–|\s-\s)\s*", meta.html_title, maxsplit=1)[0].strip()
        else:
            title = ""
        if not title:
            title = meta.first_h1 or path.parent.name
        desc = meta.meta_description
        prefix = f"{title} - "
        if desc.startswith(prefix):
            desc = desc[len(prefix):].strip()
        games.append(
            {
                "url": url,
                "title": title,
                "description": desc,
            }
        )
    onlyme = ROOT / "onlyme" / "index.html"
    if onlyme.is_file():
        meta = _parse_page_meta(onlyme)
        games.append({"url": "/onlyme/", "title": meta.first_h1, "description": meta.meta_description})
    games.sort(key=lambda item: (order_hint.get(item["url"], 10_000), item["title"], item["url"]))
    return games


def discover_info_pages() -> list[dict]:
    candidates = [
        ("/", "홈", "오늘의 핫클릭 메인 페이지"),
        ("/about.html", "소개", "블로그 운영 방식과 편집 원칙"),
        ("/contact.html", "문의", "오류 제보·인용·제휴 문의 안내"),
        ("/privacy.html", "개인정보처리방침", "광고·쿠키·분석 도구 안내"),
        ("/feed.xml", "RSS 피드", "최신 글 구독용 RSS XML"),
        ("/sitemap.xml", "XML 사이트맵", "검색엔진 크롤러용 sitemap.xml"),
    ]
    return [
        {"url": url, "title": title, "description": desc}
        for url, title, desc in candidates
        if resolve_local_path(url)
    ]


def match_posts_for_topic(posts: list[dict], topic: dict) -> list[dict]:
    tag_set = set(topic.get("tags", []))
    explicit_slugs = set(topic.get("explicit_slugs", []))
    matched = []
    for post in posts:
        if post["slug"] in explicit_slugs or any(t in tag_set for t in post["tags"]):
            matched.append(post)
    return matched


def render_header(lang: str, active: str | None, variant: str = "blog") -> str:
    if variant not in ("blog", "section"):
        raise ValueError(f"Unknown header variant: {variant}")
    if lang == "en":
        brand = "Today&#x27;s HotClick"
        aria = "Primary navigation"
        items = SECTION_NAV_EN if variant == "section" else blog_nav("en")
    else:
        brand = "오늘의 핫클릭"
        aria = "주요 메뉴"
        items = SECTION_NAV_KO if variant == "section" else blog_nav("ko")

    links = []
    for href, label, key in items:
        cur = ' aria-current="page"' if active == key else ""
        links.append(f'      <a href="{href}"{cur}>{label}</a>')
    links_html = "\n".join(links)
    return (
        '<header class="site-header">\n'
        '  <div class="wrap header-in">\n'
        f'    <a class="brand" href="/"><span class="mark">H</span><span class="brand-text">{brand}</span></a>\n'
        f'    <nav class="nav" aria-label="{aria}">\n'
        f"{links_html}\n"
        "    </nav>\n"
        "  </div>\n"
        "</header>"
    )


def render_footer(lang: str, variant: str = "blog") -> str:
    if variant not in ("blog", "section"):
        raise ValueError(f"Unknown footer variant: {variant}")
    if lang == "en":
        section_links = (
            '      <a href="/tools/">Tools</a>\n'
            '      <a href="/games/">Games</a>\n'
            '      <a href="/ebook/">Ebook</a>\n'
            if variant == "section"
            else ""
        )
        return (
            '<footer class="site-footer">\n'
            '  <div class="wrap">\n'
            '    <p class="f-brand">Today&#x27;s HotClick</p>\n'
            '    <p class="f-links">\n'
            '      <a href="/">Home</a>\n'
            '      <a href="/kr/">Korean</a>\n'
            '      <a href="/en/">English</a>\n'
            f"{section_links}"
            '      <a href="/about.html">About</a>\n'
            '      <a href="/privacy.html">Privacy</a>\n'
            '      <a href="/contact.html">Contact</a>\n'
            '      <a href="/sitemap.html">Sitemap</a>\n'
            "    </p>\n"
            f'    <p class="f-note">Contact us via the <a href="{CONTACT_FORM_URL}" target="_blank" rel="noopener">contact form</a>.</p>\n'
            '    <p class="f-copy">© 2026 Today&#x27;s HotClick. Articles summarize published reporting and statistics. Not investment advice.</p>\n'
            "  </div>\n"
            "</footer>"
        )
    section_links = (
        '      <a href="/tools/">도구</a>\n'
        '      <a href="/games/">게임</a>\n'
        '      <a href="/ebook/">전자책</a>\n'
        if variant == "section"
        else ""
    )
    return (
        '<footer class="site-footer">\n'
        '  <div class="wrap">\n'
        '    <p class="f-brand">오늘의 핫클릭</p>\n'
        '    <p class="f-links">\n'
        '      <a href="/">홈</a>\n'
        '      <a href="/kr/">한국어 글</a>\n'
        '      <a href="/en/">English</a>\n'
        f"{section_links}"
        '      <a href="/about.html">소개</a>\n'
        '      <a href="/privacy.html">개인정보처리방침</a>\n'
        '      <a href="/contact.html">문의</a>\n'
        '      <a href="/sitemap.html">Sitemap</a>\n'
        "    </p>\n"
        f'    <p class="f-note">문의는 <a href="{CONTACT_FORM_URL}" target="_blank" rel="noopener">문의 폼</a>에서 받습니다.</p>\n'
        '    <p class="f-copy">© 2026 오늘의 핫클릭. 본문은 공개 보도·통계를 정리한 것이며 투자 권유가 아닙니다.</p>\n'
        "  </div>\n"
        "</footer>"
    )


def render_topic_nav(topics: list[dict], active_slug: str | None, extra_class: str = "") -> str:
    cls = f"topic-nav {extra_class}".strip()
    parts = []
    all_cur = ' aria-current="page"' if active_slug == "all" else ""
    parts.append(f'<a href="/kr/"{all_cur}>전체</a>')
    for t in topics:
        cur = ' aria-current="page"' if active_slug == t["slug"] else ""
        parts.append(f'<a href="/kr/topics/{t["slug"]}/"{cur}>{html.escape(t["name"])}</a>')
    return f'<nav class="{cls}" aria-label="블로그 주제">{"".join(parts)}</nav>'


def render_topic_page(topic: dict, topics: list[dict], posts: list[dict]) -> str:
    slug = topic["slug"]
    name = topic["name"]
    desc = topic["description"]
    canonical = f"{SITE_URL}/kr/topics/{slug}/"
    title_esc = html.escape(f"{name} — 오늘의 핫클릭")
    desc_esc = html.escape(desc)
    name_esc = html.escape(name)

    json_ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": f"{name} — 오늘의 핫클릭",
            "description": desc,
            "url": canonical,
            "inLanguage": "ko-KR",
        },
        ensure_ascii=False,
        indent=1,
    )

    if posts:
        items = []
        for p in posts:
            items.append(
                f'<li><a href="{p["url"]}">'
                f'<span class="row-date">{html.escape(format_ko_date(p["date"]))}</span>'
                f'<span class="row-title">{html.escape(p["title"])}</span>'
                f'<span class="row-desc">{html.escape(p["description"])}</span>'
                f"</a></li>"
            )
        body_html = f'<ul class="post-list">{"".join(items)}</ul>'
    else:
        body_html = (
            '<section class="empty-topic">'
            '<span class="status-badge">준비 중</span>'
            f"<h2>{name_esc} 글을 준비하고 있습니다</h2>"
            "<p>아직 이 주제로 분류된 발행 글이 없습니다. 새 글이 발행되면 태그 메타데이터에 따라 이 목록에 자동으로 추가됩니다.</p>"
            '<p><a href="/kr/">전체 한국어 글 보기 →</a></p>'
            "</section>"
        )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title_esc}</title>
<meta name="description" content="{desc_esc}">
<link rel="canonical" href="{canonical}">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">
<meta name="google-adsense-account" content="{ADSENSE_PUB}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="오늘의 핫클릭">
<meta property="og:title" content="{title_esc}">
<meta property="og:description" content="{desc_esc}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{SITE_URL}/assets/images/og-cover.jpg">
<meta name="twitter:image" content="{SITE_URL}/assets/images/og-cover.jpg">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/style.css">
<link rel="alternate" type="application/rss+xml" title="RSS" href="/feed.xml">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_PUB}" crossorigin="anonymous"></script>
<script type="application/ld+json">{json_ld}</script>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{GA_ID}');
</script>
{COUNT_TAG}
</head>
<body>
<a class="skip" href="#main">본문 바로가기 / Skip to content</a>
{render_header("ko", "kr")}
<main id="main" class="wrap">
<nav class="crumb"><a href="/">홈</a> › <a href="/kr/">한국어 글</a> › {name_esc}</nav>
<h1 class="page-title">{name_esc}</h1>
<p class="lede">{desc_esc}</p>
{render_topic_nav(topics, slug)}
{body_html}
<p class="back"><a href="/kr/">← 한국어 글 전체 목록</a></p>
</main>
{render_footer("ko")}
</body>
</html>
"""


def render_ranking_hub(rankings: list[dict]) -> str:
    """주제 목록 페이지와 같은 뼈대를 쓴다."""
    topic = {"slug": "ranking", "name": RANKING_NAME, "description": RANKING_DESC}
    page = render_topic_page(topic, [], rankings)
    cards = "".join(
        f'<a class="card" href="{p["url"]}"><img src="{p["url"]}art.svg" alt="" width="640" height="360"><span class="card-body">'
        f'<span class="card-date">{format_ko_date(p["date"])}</span><span class="card-title">{html.escape(p["short"])} 순위</span>'
        f'<span class="card-desc">{html.escape(p["description"])}</span></span></a>'
        for p in rankings
    )
    page = re.sub(r'<ul class="post-list">.*?</ul>', lambda m: f'<div class="cards">{cards}</div>', page, count=1, flags=re.S)
    page = page.replace('<main id="main" class="wrap">', '<main id="main" class="wrap ranking">')
    page = page.replace(f"{SITE_URL}/kr/topics/ranking/", f"{SITE_URL}/{RANKING_DIR}/")
    page = page.replace(render_header("ko", "kr"), render_header("ko", "ranking"))
    page = page.replace(render_topic_nav([], "ranking") + "\n", '<p class="rk-ad"><strong>광고</strong> 이곳의 글에는 쿠팡 파트너스 링크가 있고, 이에 따른 일정액의 수수료를 제공받습니다.</p>\n')
    page = page.replace(f'<a href="/kr/">한국어 글</a> › {RANKING_NAME}', RANKING_NAME)
    page = page.replace('<p class="back"><a href="/kr/">← 한국어 글 전체 목록</a></p>', '<p class="back"><a href="/">← 홈으로</a></p>')
    return page.replace('<link rel="stylesheet" href="/assets/style.css">\n', '<link rel="stylesheet" href="/assets/style.css">\n<link rel="stylesheet" href="/assets/ranking.css">\n')


def replace_header_footer(text: str, lang: str, active: str | None, variant: str = "blog") -> str:
    header_html = render_header(lang, active, variant=variant)
    footer_html = render_footer(lang, variant=variant)
    text_new, h_count = re.subn(
        r'<header class="site-header">.*?</header>',
        header_html,
        text,
        count=1,
        flags=re.S,
    )
    if h_count != 1:
        raise ValueError("Expected exactly one <header class=\"site-header\"> block")
    text_new, f_count = re.subn(
        r'<footer class="site-footer">.*?</footer>',
        footer_html,
        text_new,
        count=1,
        flags=re.S,
    )
    if f_count != 1:
        raise ValueError("Expected exactly one <footer class=\"site-footer\"> block")
    return text_new


def inject_or_replace_topic_nav(text: str, nav_html: str, anchor_pattern: str) -> str:
    existing_re = re.compile(r'<nav class="topic-nav[^"]*"[^>]*>.*?</nav>', re.S)
    if existing_re.search(text):
        return existing_re.sub(nav_html.lstrip(), text, count=1)
    new_text, count = re.subn(
        anchor_pattern,
        lambda m: m.group(0) + nav_html,
        text,
        count=1,
        flags=re.S,
    )
    if count != 1:
        raise ValueError(f"Could not find anchor pattern: {anchor_pattern}")
    return new_text


def sync_sitemap(topics: list[dict]) -> None:
    sitemap_path = ROOT / "sitemap.xml"
    text = sitemap_path.read_text(encoding="utf-8")
    existing_locs = set(re.findall(r"<loc>(.*?)</loc>", text))

    # Ensure noindex ebook samples stay excluded
    for noindex_url in find_noindex_ebook_urls():
        if noindex_url in existing_locs:
            raise ValueError(f"noindex sample URL should not be in sitemap.xml: {noindex_url}")

    # Drop tools that are on hold
    for url in held_tool_urls():
        text = re.sub(rf"[ \t]*<url><loc>{re.escape(url)}</loc>.*?</url>\n", "", text)
    existing_locs = set(re.findall(r"<loc>(.*?)</loc>", text))

    # Posts: add missing ones and keep lastmod equal to the post's dateModified
    for post in parse_kr_posts() + parse_en_posts():
        full = f"{SITE_URL}{post['url']}"
        if full in existing_locs:
            text = re.sub(
                rf"(<loc>{re.escape(full)}</loc><lastmod>)[^<]*(</lastmod>)",
                lambda m, d=post["modified"]: m.group(1) + d + m.group(2),
                text,
            )

    to_add = []
    for rel in SITEMAP_REQUIRED_NEW:
        full = f"{SITE_URL}{rel}"
        if full not in existing_locs:
            to_add.append(
                f"  <url><loc>{full}</loc><lastmod>{LASTMOD_NEW}</lastmod>"
                f"<changefreq>weekly</changefreq><priority>0.8</priority></url>"
            )
    for post in parse_kr_posts() + parse_en_posts():
        full = f"{SITE_URL}{post['url']}"
        if full not in existing_locs:
            to_add.append(
                f"  <url><loc>{full}</loc><lastmod>{post['modified']}</lastmod>"
                f"<changefreq>monthly</changefreq><priority>0.8</priority></url>"
            )
    for full in required_sitemap_urls():
        if "/tools/" in full and full not in existing_locs and full != f"{SITE_URL}/tools/":
            to_add.append(
                f"  <url><loc>{full}</loc><lastmod>{LASTMOD_NEW}</lastmod>"
                f"<changefreq>monthly</changefreq><priority>0.7</priority></url>"
            )
    for t in topics:
        full = f"{SITE_URL}/kr/topics/{t['slug']}/"
        if full not in existing_locs:
            to_add.append(
                f"  <url><loc>{full}</loc><lastmod>{LASTMOD_NEW}</lastmod>"
                f"<changefreq>weekly</changefreq><priority>0.7</priority></url>"
            )

    rankings = parse_rankings()
    pages = [(p["url"], p["modified"], "0.8") for p in rankings]
    if rankings:
        pages.insert(0, (f"/{RANKING_DIR}/", max(p["modified"] for p in rankings), "0.8"))
    for url, modified, priority in pages:
        full = f"{SITE_URL}{url}"
        if full in existing_locs:
            text = re.sub(rf"(<loc>{re.escape(full)}</loc><lastmod>)[^<]*", rf"\g<1>{modified}", text)
        else:
            to_add.append(
                f"  <url><loc>{full}</loc><lastmod>{modified}</lastmod>"
                f"<changefreq>monthly</changefreq><priority>{priority}</priority></url>"
            )

    if to_add:
        block = "\n".join(to_add) + "\n</urlset>"
        text = re.sub(r"\s*</urlset>\s*$", "\n" + block, text)
    if not text.endswith("\n"):
        text += "\n"
    for name in ["sitemap.xml", *SITEMAP_COPIES]:
        out = ROOT / name
        if not out.is_file() or out.read_text(encoding="utf-8") != text:
            out.write_text(text, encoding="utf-8")


def _render_sitemap_cards(items: list[dict]) -> str:
    cards = []
    for item in items:
        url = html.escape(item["url"], quote=True)
        title_esc = html.escape(item["title"])
        desc = (item.get("description") or "").strip()
        desc_html = f'<span class="sitemap-item-desc">{html.escape(desc)}</span>' if desc else ""
        cards.append(
            f'<a class="sitemap-item" href="{url}">'
            f'<span class="sitemap-item-title">{title_esc}</span>'
            f"{desc_html}"
            "</a>"
        )
    return f'<div class="sitemap-grid">{"".join(cards)}</div>'


def _render_sitemap_post_list(posts: list[dict]) -> str:
    rows = []
    for p in posts:
        url = html.escape(p["url"], quote=True)
        title_esc = html.escape(p["title"])
        date_esc = html.escape(p.get("date", ""))
        date_html = f'<span class="sitemap-post-date">{date_esc}</span>' if date_esc else ""
        rows.append(
            f'<li><a href="{url}">'
            f'<span class="sitemap-post-title">{title_esc}</span>'
            f"{date_html}"
            "</a></li>"
        )
    return f'<ul class="sitemap-list">{"".join(rows)}</ul>'


def render_sitemap_html(
    topics: list[dict],
    kr_posts: list[dict],
    en_posts: list[dict],
    tools: list[dict],
    games: list[dict],
    ebooks: list[dict],
) -> str:
    info_pages = discover_info_pages()
    canonical = f"{SITE_URL}/sitemap.html"
    title_esc = "사이트맵 — 오늘의 핫클릭"
    desc = (
        f"오늘의 핫클릭의 한국어 글 {len(kr_posts)}편, 영문 글 {len(en_posts)}편, "
        f"무료 도구 {len(tools)}개, 웹 게임 {len(games)}개, 전자책 샘플 {len(ebooks)}편을 한눈에 모아 보는 HTML 사이트맵입니다."
    )
    desc_esc = html.escape(desc, quote=True)
    json_ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": title_esc,
            "description": desc,
            "url": canonical,
            "inLanguage": "ko-KR",
        },
        ensure_ascii=False,
        indent=1,
    )

    rankings = parse_rankings()
    ranking_html = (
        f"""<section id="ranking" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>{RANKING_NAME} <span class="sitemap-badge">{len(rankings)}</span></h2>
    <a class="more" href="/{RANKING_DIR}/">목록 보기 →</a>
  </div>
  {_render_sitemap_post_list(rankings)}
</section>

"""
        if rankings
        else ""
    )
    jump_items = [
        ("#kr-posts", "한국어 글", len(kr_posts)),
        *([("#ranking", RANKING_NAME, len(rankings))] if rankings else []),
        ("#en-posts", "English", len(en_posts)),
        ("#tools", "도구", len(tools)),
        ("#games", "게임", len(games)),
        ("#ebooks", "전자책", len(ebooks)),
        ("#info", "안내", len(info_pages)),
    ]
    jump_html = "".join(
        f'<a href="{href}">{label}<span class="sitemap-count">{count}</span></a>'
        for href, label, count in jump_items
    )

    topic_pills = []
    for t in topics:
        t_count = len(match_posts_for_topic(kr_posts, t))
        t_slug = html.escape(t["slug"], quote=True)
        t_name = html.escape(t["name"])
        topic_pills.append(
            f'<a href="/kr/topics/{t_slug}/">{t_name}<span class="sitemap-count">{t_count}</span></a>'
        )
    topics_html = (
        '<div class="sitemap-topics" aria-label="한국어 글 주제">'
        '<span class="sitemap-topics-label">주제</span>'
        f'{"".join(topic_pills)}'
        "</div>"
        if topic_pills
        else ""
    )

    kr_body = _render_sitemap_post_list(kr_posts) if kr_posts else '<p class="muted">등록된 글이 없습니다.</p>'
    en_body = _render_sitemap_post_list(en_posts) if en_posts else '<p class="muted">No published articles yet.</p>'
    tools_body = _render_sitemap_cards(tools) if tools else '<p class="muted">등록된 도구가 없습니다.</p>'
    games_body = _render_sitemap_cards(games) if games else '<p class="muted">등록된 게임이 없습니다.</p>'
    ebooks_body = _render_sitemap_cards(ebooks) if ebooks else '<p class="muted">공개된 전자책 샘플이 없습니다.</p>'
    info_body = _render_sitemap_cards(info_pages)

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title_esc}</title>
<meta name="description" content="{desc_esc}">
<link rel="canonical" href="{canonical}">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">
<meta name="google-adsense-account" content="{ADSENSE_PUB}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="오늘의 핫클릭">
<meta property="og:title" content="{title_esc}">
<meta property="og:description" content="{desc_esc}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{SITE_URL}/assets/images/og-cover.jpg">
<meta name="twitter:image" content="{SITE_URL}/assets/images/og-cover.jpg">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/style.css">
<link rel="alternate" type="application/rss+xml" title="RSS" href="/feed.xml">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_PUB}" crossorigin="anonymous"></script>
<script type="application/ld+json">{json_ld}</script>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{GA_ID}');
</script>
{COUNT_TAG}
</head>
<body>
<a class="skip" href="#main">본문 바로가기 / Skip to content</a>
{render_header("ko", None, variant="blog")}
<main id="main" class="wrap">
<nav class="crumb"><a href="/">홈</a> › 사이트맵</nav>
<h1 class="page-title">사이트맵</h1>
<p class="lede">블로그 글(한국어·English), 무료 도구, 웹 게임, 전자책 샘플과 사이트 안내 페이지를 한곳에 모았습니다.</p>

<nav class="sitemap-jump" aria-label="사이트맵 섹션 바로가기">{jump_html}</nav>

<section id="kr-posts" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>한국어 글 <span class="sitemap-badge">{len(kr_posts)}</span></h2>
    <a class="more" href="/kr/">목록 보기 →</a>
  </div>
  {topics_html}
  {kr_body}
</section>

{ranking_html}<section id="en-posts" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>English Articles <span class="sitemap-badge">{len(en_posts)}</span></h2>
    <a class="more" href="/en/">View all →</a>
  </div>
  {en_body}
</section>

<section id="tools" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>무료 도구 <span class="sitemap-badge">{len(tools)}</span></h2>
    <a class="more" href="/tools/">도구 모음 →</a>
  </div>
  {tools_body}
</section>

<section id="games" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>웹 게임 <span class="sitemap-badge">{len(games)}</span></h2>
    <a class="more" href="/games/">게임 목록 →</a>
  </div>
  {games_body}
</section>

<section id="ebooks" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>전자책 <span class="sitemap-badge">{len(ebooks)}</span></h2>
    <a class="more" href="/ebook/">전자책 목록 →</a>
  </div>
  {ebooks_body}
</section>

<section id="info" class="sitemap-section">
  <div class="sitemap-sec-head">
    <h2>사이트 안내 및 피드 <span class="sitemap-badge">{len(info_pages)}</span></h2>
  </div>
  {info_body}
</section>
</main>
{render_footer("ko", variant="blog")}
</body>
</html>
"""


def build_sitemap_html(
    topics: list[dict],
    kr_posts: list[dict],
    en_posts: list[dict],
    ebooks: list[dict],
) -> tuple[bool, dict[str, int]]:
    tools = discover_tools()
    games = discover_games()
    rendered = render_sitemap_html(topics, kr_posts, en_posts, tools, games, ebooks)
    out_path = ROOT / "sitemap.html"
    current = out_path.read_text(encoding="utf-8") if out_path.is_file() else ""
    changed = current != rendered
    if changed:
        out_path.write_text(rendered, encoding="utf-8")
    counts = {
        "kr": len(kr_posts),
        "en": len(en_posts),
        "tools": len(tools),
        "games": len(games),
        "ebooks": len(ebooks),
    }
    return changed, counts


def build() -> None:
    topics = load_topics()
    posts = parse_kr_posts()
    en_posts = parse_en_posts()

    # 0. Hold thin tools out of search (scripts/noindex_tools.json)
    sync_noindex_tools()

    # 1. Generate topic pages
    print("Topic classification (from scripts/topics.json):")
    for topic in topics:
        matched = match_posts_for_topic(posts, topic)
        out_path = ROOT / "kr" / "topics" / topic["slug"] / "index.html"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(render_topic_page(topic, topics, matched), encoding="utf-8")
        print(f"  - {topic['name']} ({topic['slug']}): {len(matched)} posts")

    # 1a. Ranking hub (articles come from scripts/build_ranking.py)
    rankings = parse_rankings()
    if rankings:
        (ROOT / RANKING_DIR / "index.html").write_text(render_ranking_hub(rankings), encoding="utf-8")

    # 1b. Auto-discover and regenerate ebook/index.html (keep full section menu)
    ebooks, ebook_changed = build_ebook_index(
        render_header("ko", "ebook", variant="section"),
        render_footer("ko", variant="section"),
    )
    ebook_state = "updated" if ebook_changed else "unchanged"
    print(f"Ebook index {ebook_state} ({len(ebooks)} samples: {', '.join(e['slug'] for e in ebooks)})")

    # 1c. Auto-generate human-readable sitemap.html
    sm_changed, sm_counts = build_sitemap_html(topics, posts, en_posts, ebooks)
    sm_state = "updated" if sm_changed else "unchanged"
    print(
        f"Sitemap HTML {sm_state} "
        f"(kr={sm_counts['kr']}, en={sm_counts['en']}, tools={sm_counts['tools']}, "
        f"games={sm_counts['games']}, ebooks={sm_counts['ebooks']})"
    )

    # 2. Sync headers/footers & topic nav across blog pages
    blog_targets: list[tuple[str, str, str | None]] = [
        ("index.html", "ko", "home"),
        ("kr/index.html", "ko", "kr"),
        ("en/index.html", "en", "en"),
        ("about.html", "ko", None),
        ("contact.html", "ko", None),
        ("privacy.html", "ko", None),
        ("404.html", "ko", None),
    ]
    for p in sorted((ROOT / "kr" / "posts").glob("*/index.html")):
        blog_targets.append((str(p.relative_to(ROOT)), "ko", "kr"))
    for p in sorted((ROOT / "en" / "posts").glob("*/index.html")):
        blog_targets.append((str(p.relative_to(ROOT)), "en", "en"))

    for p in rankings:
        blog_targets.append((f"{p['url'].strip('/')}/index.html", "ko", "ranking"))

    for rel, lang, active in blog_targets:
        path = ROOT / rel
        if not path.exists():
            print(f"  [skip missing] {rel}")
            continue
        text = path.read_text(encoding="utf-8")
        updated = replace_header_footer(text, lang, active, variant="blog")

        if rel == "index.html":
            nav_html = "\n  " + render_topic_nav(topics, None, extra_class="topic-strip")
            updated = inject_or_replace_topic_nav(
                updated,
                nav_html,
                r'<div class="block-head"><h2>최신 글 · 한국어</h2><a class="more" href="/kr/">전체 보기</a></div>',
            )
            updated = re.sub(r'<p class="onlyme-link">.*?</p>\n', "", updated, flags=re.S)
            if '<section class="block">' not in updated:
                raise ValueError("Could not place the /onlyme/ link in index.html")
            updated = re.sub(r'<p class="ranking-link">.*?</p>\n', "", updated, flags=re.S)
            updated = re.sub(r'<p class="unit-link">.*?</p>\n', "", updated, flags=re.S)
            updated = updated.replace('<section class="block">', ONLYME_LINK + render_ranking_link() + UNIT_PRICE_LINK + '<section class="block">', 1)
            updated = sync_home_posts(updated)
        elif rel == "kr/index.html":
            nav_html = "\n" + render_topic_nav(topics, "all")
            updated = inject_or_replace_topic_nav(
                updated,
                nav_html,
                r'<p class="lede">.*?</p>',
            )
        elif rel.startswith("kr/posts/") and rel.endswith("/index.html"):
            nav_html = "\n" + render_topic_nav(topics, None)
            updated = inject_or_replace_topic_nav(
                updated,
                nav_html,
                r'<nav class="crumb">.*?</nav>',
            )

        if "/posts/" in rel or rel.startswith(f"{RANKING_DIR}/"):
            updated = inject_trust_box(updated, lang)
        updated = sync_twitter_image(updated)

        if updated != text:
            path.write_text(updated, encoding="utf-8")

    # 2b. Sync headers/footers on section listing pages (keep full section menu)
    section_targets: list[tuple[str, str, str | None]] = [
        ("games/index.html", "ko", "games"),
    ]
    for rel, lang, active in section_targets:
        path = ROOT / rel
        if not path.exists():
            print(f"  [skip missing] {rel}")
            continue
        text = path.read_text(encoding="utf-8")
        updated = sync_twitter_image(replace_header_footer(text, lang, active, variant="section"))
        if updated != text:
            path.write_text(updated, encoding="utf-8")

    # 2c. Visit counter tag on every page
    for path in html_pages():
        text = path.read_text(encoding="utf-8")
        updated = sync_count_tag(text)
        if updated != text:
            path.write_text(updated, encoding="utf-8")

    # 3. Sync sitemap.xml
    sync_sitemap(topics)
    print("Sync complete.")


class LinkAndNavParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.all_hrefs: list[str] = []
        self.nav_hrefs: list[str] = []
        self.stylesheets: list[str] = []
        self.has_canonical = False
        self._in_nav = False
        self._nav_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = dict(attrs)
        if tag == "a" and ad.get("href"):
            href = ad["href"]
            self.all_hrefs.append(href)
            if self._in_nav:
                self.nav_hrefs.append(href)
        elif tag == "link":
            rel = (ad.get("rel") or "").lower()
            if rel == "canonical":
                self.has_canonical = True
            if rel == "stylesheet" and ad.get("href"):
                self.stylesheets.append(ad["href"])
        elif tag == "nav":
            cls = ad.get("class") or ""
            if cls in ("nav", "tn-nav") or "tn-nav" in cls.split() or "nav" in cls.split():
                self._in_nav = True
                self._nav_depth = 1
        elif self._in_nav and tag == "nav":
            self._nav_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self._in_nav:
            self._nav_depth -= 1
            if self._nav_depth <= 0:
                self._in_nav = False


def resolve_local_path(href: str) -> bool:
    if href.startswith(("http://", "https://", "mailto:", "tel:", "javascript:", "data:", "#")):
        return True
    parsed = urlparse(href)
    path_str = parsed.path
    if not path_str.startswith("/"):
        return True
    if path_str == "/":
        return (ROOT / "index.html").is_file()
    target = ROOT / path_str.lstrip("/")
    if target.is_file():
        return True
    if (target / "index.html").is_file():
        return True
    return False


def feed_date(stamp: str) -> str:
    """기존 ISO 시각과 피드의 표준 시각을 같은 오프셋의 RSS 날짜로 쓴다."""
    # fromisoformat은 +09:60도 +10:00으로 받아들이므로 오프셋을 먼저 검사한다.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.0+)?)?(?:Z|[+-]\d{2}:?[0-5]\d)", stamp):
        return format_datetime(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    when = parsedate_to_datetime(stamp)
    if when.utcoffset() is None or format_datetime(when) != stamp:
        raise ValueError(f"잘못된 RSS 날짜: {stamp}")
    return stamp


def feed_dates(text: str, *, allow_iso: bool = False) -> dict[str, str]:
    rss = ET.fromstring(text)
    if rss.tag != "rss" or rss.get("version") != "2.0" or len(rss.findall("channel")) != 1:
        raise ValueError("RSS 2.0 channel이 필요합니다.")
    dates = {}
    for item in rss.findall("channel/item"):
        link = item.findtext("link")
        if not link or any(len(item.findall(tag)) != 1 for tag in ("link", "guid", "pubDate")):
            raise ValueError(f"link, guid, pubDate가 하나씩 필요합니다: {link}")
        if item.findtext("guid") != link or link in dates:
            raise ValueError(f"guid 불일치 또는 중복 링크: {link}")
        stamp = item.findtext("pubDate")
        try:
            dates[link] = feed_date(stamp)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"잘못된 pubDate: {link} {stamp}") from exc
        if not allow_iso and stamp != dates[link]:
            raise ValueError(f"RSS 형식이 아닌 pubDate: {link} {stamp}")
    return dates


def update_feed(path: Path, entries: list[tuple[str, str, str]], stamp: str) -> None:
    """주소, 제목, 설명을 받아 새 글은 앞에 넣고 기존 글은 원래 자리와 시각을 유지한다."""
    published = feed_date(stamp)
    text = path.read_text(encoding="utf-8")
    dates = feed_dates(text, allow_iso=True)
    # XML 전체를 다시 직렬화하면 기존 공백과 엔티티 표기가 달라진다.
    blocks = list(re.finditer(r"<item>.*?</item>", text, re.S))
    if len(blocks) != len(dates):
        raise ValueError("feed.xml의 item 경계를 확인하세요.")
    by_url = dict(zip(dates, blocks))
    additions = []
    replacements = []
    for url, title, description in entries:
        item = (
            f"<item>\n    <title>{html.escape(title)}</title>\n    <link>{url}</link>\n"
            f'    <guid isPermaLink="true">{url}</guid>\n    <pubDate>{dates.get(url, published)}</pubDate>\n'
            f"    <description>{html.escape(description)}</description>\n  </item>"
        )
        if url in by_url:
            block = by_url[url]
            replacements.append((block.start(), block.end(), item))
        else:
            additions.append(item)
    for start, end, item in sorted(replacements, reverse=True):
        text = text[:start] + item + text[end:]
    if additions:
        pos = blocks[0].start() if blocks else text.index("</channel>")
        text = text[:pos] + "".join(item + "\n  " for item in additions) + text[pos:]
    feed_dates(text, allow_iso=True)
    path.write_text(text, encoding="utf-8")


def check_feed(path: Path, expected: set[str]) -> list[str]:
    try:
        links = set(feed_dates(path.read_text(encoding="utf-8")))
    except (OSError, ET.ParseError, ValueError) as exc:
        return [f"[RSS] {path.name}: {exc}"]
    return [f"[RSS] missing post {url}" for url in sorted(expected - links)] + [
        f"[RSS] unknown post {url}" for url in sorted(links - expected)
    ]


def check() -> int:
    topics = load_topics()
    errors: list[str] = []
    all_html = [str(p.relative_to(ROOT)) for p in html_pages()]

    blog_pages = {
        "index.html",
        "kr/index.html",
        "en/index.html",
        "about.html",
        "contact.html",
        "privacy.html",
        "404.html",
        "sitemap.html",
    }
    for p in (ROOT / "kr" / "posts").glob("*/index.html"):
        blog_pages.add(str(p.relative_to(ROOT)))
    for p in (ROOT / "en" / "posts").glob("*/index.html"):
        blog_pages.add(str(p.relative_to(ROOT)))
    for t in topics:
        blog_pages.add(f"kr/topics/{t['slug']}/index.html")
    rankings = parse_rankings()
    ranking_pages = {f"{p['url'].strip('/')}/index.html" for p in rankings}
    if rankings:
        blog_pages |= ranking_pages | {f"{RANKING_DIR}/index.html"}

    section_listing_pages = {
        "games/index.html",
        "ebook/index.html",
    }

    email_re = re.compile(r"(@gmail\.|@naver\.|@daum\.|@kakao\.)", re.I)
    header_re = re.compile(r'<header class="site-header">.*?</header>', re.S)
    footer_re = re.compile(r'<footer class="site-footer">.*?</footer>', re.S)
    href_re = re.compile(r'''href=(?:"([^"]*)"|'([^']*)')''', re.I)

    ebook_sample_files = {
        str((d / "index.html").relative_to(ROOT)) for d in iter_sample_dirs()
    }
    standalone_files = set(STANDALONE_NAV_FILES) | ebook_sample_files

    for rel in all_html:
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")

        parser = LinkAndNavParser()
        parser.feed(text)

        # 1. Internal links resolve
        for href in parser.all_hrefs:
            if href.startswith("/") and not resolve_local_path(href):
                errors.append(f"[404] {rel}: broken link {href}")

        # 2. GA4 tag on every HTML page
        if GA_ID not in text:
            errors.append(f"[GA] {rel}: missing {GA_ID}")

        # 2b. Visit counter tag, exactly once in <head>
        if text.count(COUNT_TAG) != 1 or COUNT_TAG + "\n</head>" not in text:
            errors.append(f"[COUNT] {rel}: visit counter tag is missing. Run: python3 scripts/sync_site.py")

        # 3. Personal emails check
        if email_re.search(text):
            errors.append(f"[EMAIL] {rel}: matched personal email domain")
        for m in re.finditer(r"mailto:", text, re.I):
            if rel != "tools/qr.html":
                errors.append(f"[MAILTO] {rel}: unexpected mailto: reference")

        # 4. Blog/topic page checks (blog-only 3-item nav, no section links in header/footer)
        if rel in blog_pages:
            if ADSENSE_PUB not in text:
                errors.append(f"[ADSENSE] {rel}: missing {ADSENSE_PUB}")
            if not parser.has_canonical:
                errors.append(f"[CANONICAL] {rel}: missing canonical link")
            expected_nav = [href for href, _, _ in blog_nav("en" if rel.startswith("en/") else "ko")]
            if parser.nav_hrefs != expected_nav:
                errors.append(f"[NAV] {rel}: nav hrefs {parser.nav_hrefs} != {expected_nav}")
            if CONTACT_FORM_URL not in text:
                errors.append(f"[FORM] {rel}: missing Google Form URL")
            h_match = header_re.search(text)
            f_match = footer_re.search(text)
            if not h_match:
                errors.append(f"[BLOG-MENU] {rel}: missing <header class=\"site-header\"> block")
            if not f_match:
                errors.append(f"[BLOG-MENU] {rel}: missing <footer class=\"site-footer\"> block")
            for block_name, block_match in (("header", h_match), ("footer", f_match)):
                if not block_match:
                    continue
                for hm in href_re.finditer(block_match.group(0)):
                    href = hm.group(1) if hm.group(1) is not None else hm.group(2)
                    if any(
                        href == prefix.rstrip("/") or href.startswith(prefix)
                        for prefix in FORBIDDEN_BLOG_HREFS
                    ):
                        errors.append(
                            f"[BLOG-MENU] {rel}: forbidden link {href} in {block_name}"
                        )

        if rel == "index.html" and ONLYME_LINK not in text:
            errors.append("[ONLYME] index.html: missing /onlyme/ link. Run: python3 scripts/sync_site.py")

        if rel == "index.html" and render_ranking_link() not in text:
            errors.append("[RANKING] index.html: ranking link is out of date. Run: python3 scripts/sync_site.py")

        if rel in ranking_pages:
            if 'class="rk-ad"' not in text or text.index('class="rk-ad"') > text.index("<h2"):
                errors.append(f"[RANKING] {rel}: the disclosure must come right after the title")
            for tag in re.findall(r'<a [^>]*link\.coupang\.com[^>]*>', text):
                if 'rel="sponsored nofollow noopener"' not in tag:
                    errors.append(f"[RANKING] {rel}: affiliate link without rel=sponsored nofollow noopener")

        if rel == "index.html":
            if text.count(UNIT_PRICE_LINK) != 1:
                errors.append("[HOME] index.html: check unit price link. Run: python3 scripts/sync_site.py")
            if sync_home_posts(text) != text:
                errors.append("[HOME] index.html: latest posts are out of date. Run: python3 scripts/sync_site.py")
            for name in [n for n, _ in CARD_ART] + [CARD_ART_DEFAULT]:
                if not (ROOT / "assets" / "topics" / f"{name}.svg").is_file():
                    errors.append(f"[HOME] missing card art assets/topics/{name}.svg")

        # 4b. Section listing page checks (full 6-item nav)
        if rel in section_listing_pages:
            if ADSENSE_PUB not in text:
                errors.append(f"[ADSENSE] {rel}: missing {ADSENSE_PUB}")
            if not parser.has_canonical:
                errors.append(f"[CANONICAL] {rel}: missing canonical link")
            if parser.nav_hrefs != SECTION_NAV_HREFS:
                errors.append(f"[NAV] {rel}: nav hrefs {parser.nav_hrefs} != {SECTION_NAV_HREFS}")
            if CONTACT_FORM_URL not in text:
                errors.append(f"[FORM] {rel}: missing Google Form URL")

        # 4c. Footer Sitemap link must point to /sitemap.html (not /sitemap.xml)
        if rel in (blog_pages | section_listing_pages):
            f_match = footer_re.search(text)
            if f_match and 'href="/sitemap.xml"' in f_match.group(0):
                errors.append(f"[FOOTER-SITEMAP] {rel}: footer links to /sitemap.xml instead of /sitemap.html")

        # 5. Standalone page checks (full 6-item nav)
        if rel in standalone_files:
            if "/assets/nav.css" not in parser.stylesheets:
                errors.append(f"[CSS] {rel}: missing /assets/nav.css")
            if parser.nav_hrefs[:6] != SECTION_NAV_HREFS:
                errors.append(f"[NAV] {rel}: nav hrefs {parser.nav_hrefs} != {SECTION_NAV_HREFS}")

    # 5b. Ebook listing sync & cover checks
    errors.extend(
        check_ebooks(
            render_header("ko", "ebook", variant="section"),
            render_footer("ko", variant="section"),
        )
    )

    # 5c. Human-readable sitemap.html sync check
    sitemap_html_path = ROOT / "sitemap.html"
    if not sitemap_html_path.is_file():
        errors.append("[SITEMAP-HTML] missing sitemap.html (Run: python3 scripts/sync_site.py)")
    else:
        expected_sm_html = render_sitemap_html(
            topics,
            parse_kr_posts(),
            parse_en_posts(),
            discover_tools(),
            discover_games(),
            discover_ebooks(),
        )
        if sitemap_html_path.read_text(encoding="utf-8") != expected_sm_html:
            errors.append("[SITEMAP-HTML] sitemap.html is out of sync. Run: python3 scripts/sync_site.py")

    posts = parse_kr_posts() + parse_en_posts()
    errors.extend(check_feed(ROOT / "feed.xml", {SITE_URL + p["url"] for p in posts + rankings}))

    # 6. Check sitemap.xml validity and URL coverage
    sitemap_path = ROOT / "sitemap.xml"
    try:
        tree = ET.parse(sitemap_path)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [el.text.strip() for el in tree.findall(".//sm:loc", ns) if el.text]
        loc_set = set(locs)
        expected_new = [f"{SITE_URL}{rel}" for rel in SITEMAP_REQUIRED_NEW] + [
            f"{SITE_URL}/kr/topics/{t['slug']}/" for t in topics
        ] + ([f"{SITE_URL}/{RANKING_DIR}/"] + [f"{SITE_URL}{p['url']}" for p in rankings] if rankings else [])
        for url in required_sitemap_urls() + expected_new:
            if url not in loc_set:
                errors.append(f"[SITEMAP] missing URL {url}")
        for noindex_url in find_noindex_ebook_urls():
            if noindex_url in loc_set:
                errors.append(f"[SITEMAP] noindex URL {noindex_url} must not be included")
        for url in sorted(held_tool_urls() & loc_set):
            errors.append(f"[SITEMAP] held tool {url} must not be included")
        for post in posts:
            if f"{SITE_URL}{post['url']}" not in loc_set:
                errors.append(f"[SITEMAP] missing post {post['url']}. Run: python3 scripts/sync_site.py")
        robots = (ROOT / "robots.txt").read_text(encoding="utf-8")
        for name in ["sitemap.xml", *SITEMAP_COPIES]:
            if f"Sitemap: {SITE_URL}/{name}" not in robots:
                errors.append(f"[ROBOTS] robots.txt does not list {name}")
        for name in SITEMAP_COPIES:
            copy = ROOT / name
            if not copy.is_file() or copy.read_bytes() != sitemap_path.read_bytes():
                errors.append(f"[SITEMAP] {name} differs from sitemap.xml. Run: python3 scripts/sync_site.py")
        sitemap_count = len(locs)
    except ET.ParseError as exc:
        errors.append(f"[SITEMAP] invalid XML: {exc}")
        sitemap_count = 0

    # 6b. Trust box on posts, noindex tag on held tools
    for lang, folder in (("kr", "kr/posts"), ("en", "en/posts"), ("kr", RANKING_DIR)):
        for path in sorted((ROOT / folder).glob("*/index.html")):
            text = path.read_text(encoding="utf-8")
            if inject_trust_box(text, lang) != text:
                errors.append(
                    f"[TRUST-BOX] {path.relative_to(ROOT)}: missing or outdated. Run: python3 scripts/sync_site.py"
                )
    enabled, held = load_noindex_tools()
    for rel in held:
        if (NOINDEX_TAG in (ROOT / rel).read_text(encoding="utf-8")) != enabled:
            errors.append(f"[NOINDEX] {rel}: tag does not match {NOINDEX_TOOLS_FILE}. Run: python3 scripts/sync_site.py")

    # 7. Ensure excluded gomnek file wasn't accidentally checked/required
    skipped = [r for r in EXCLUDED_FROM_NAV_CHECK if r in all_html]

    print(
        f"Checked {len(all_html)} HTML files ({len(blog_pages)} blog/topic, "
        f"{len(section_listing_pages)} section listings, "
        f"{len(standalone_files)} standalone, {len(ebook_sample_files)} ebook samples)."
    )
    print(f"Skipped nav injection (preserved): {', '.join(skipped) if skipped else 'none'}")
    print(f"Sitemap URLs: {sitemap_count}")
    if errors:
        print(f"FAILED with {len(errors)} error(s):")
        for e in errors:
            print("  " + e)
        return 1
    print("OK: all checks passed (0 errors).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync or check toolnow.github.io navigation & topics.")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--build", action="store_true", help="Build topic pages and sync nav/sitemap (default).")
    group.add_argument("--check", action="store_true", help="Verify site invariants without modifying files.")
    args = ap.parse_args()
    if args.check:
        return check()
    build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
