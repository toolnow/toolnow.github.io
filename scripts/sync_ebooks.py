#!/usr/bin/env python3
"""Auto-discover ebook samples under ebook/<slug>/index.html and generate ebook/index.html.

Usage:
  python3 scripts/sync_ebooks.py          # build/sync ebook/index.html (default)
  python3 scripts/sync_ebooks.py --build  # build/sync ebook/index.html
  python3 scripts/sync_ebooks.py --check  # verify ebook listing matches discovered samples
  python3 scripts/sync_ebooks.py --list   # print discovered sample metadata
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EBOOK_DIR = ROOT / "ebook"
CATALOG_PATH = ROOT / "scripts" / "ebooks.json"
SITE_URL = "https://toolnow.github.io"
GA_ID = "G-NJL173HHPY"
COUNT_TAG = '<script defer src="/assets/page.js"></script>'  # sync_site.py와 같은 값
ADSENSE_PUB = "ca-pub-2694553387439067"

COVER_CANDIDATES = ("cover.png", "cover.webp", "cover.jpg", "cover.jpeg")
DEFAULT_BADGE = "무료 샘플 공개 · 정식 출간 준비 중"
DEFAULT_CTA = "무료 샘플 읽기"
OVERRIDE_KEYS = ("badge", "title", "description", "meta", "cta", "cover", "hidden")


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def has_class(attrs: dict[str, str | None], cls: str) -> bool:
    raw = attrs.get("class") or ""
    return cls in raw.split()


class EbookSampleParser(HTMLParser):
    """Extract ebook sample metadata from HTML without external dependencies."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta_description = ""
        self.meta_robots = ""
        self.html_title = ""
        self.book_title = ""
        self.first_h1 = ""
        self.cover_book = ""
        self.cover_sample = ""
        self.eyebrow = ""
        self.book_sub = ""
        self.one_line = ""
        self.meta_items: list[str] = []
        self.cover_img: tuple[str, str | None, str | None] | None = None

        self._stack: list[tuple[str, dict[str, str | None]]] = []
        self._capture: dict[str, tuple[int, list[str]]] = {}
        self._meta_list_depth: int | None = None
        self._meta_li_depth: int | None = None
        self._meta_li_buf: list[str] = []
        self._cover_frame_depth: int | None = None

    def _start_capture(self, key: str, depth: int) -> None:
        if key not in self._capture and not self._is_done(key):
            self._capture[key] = (depth, [])

    def _is_done(self, key: str) -> bool:
        return bool(getattr(self, key))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = dict(attrs)
        self._stack.append((tag, ad))
        depth = len(self._stack)

        if tag == "meta":
            name = (ad.get("name") or "").lower()
            content = ad.get("content") or ""
            if name == "description" and not self.meta_description:
                self.meta_description = normalize_ws(content)
            elif name == "robots" and not self.meta_robots:
                self.meta_robots = normalize_ws(content)
        elif tag == "title":
            self._start_capture("html_title", depth)
        elif tag == "h1":
            self._start_capture("first_h1", depth)
            if has_class(ad, "book-title"):
                self._start_capture("book_title", depth)
        elif tag == "p":
            if has_class(ad, "book"):
                self._start_capture("cover_book", depth)
            elif has_class(ad, "sample"):
                self._start_capture("cover_sample", depth)
            elif has_class(ad, "eyebrow"):
                self._start_capture("eyebrow", depth)
            elif has_class(ad, "book-sub"):
                self._start_capture("book_sub", depth)
            elif has_class(ad, "one-line"):
                self._start_capture("one_line", depth)
        elif tag == "ul" and has_class(ad, "meta-list") and self._meta_list_depth is None:
            self._meta_list_depth = depth
        elif tag == "li" and self._meta_list_depth is not None and self._meta_li_depth is None:
            self._meta_li_depth = depth
            self._meta_li_buf = []
        elif tag == "div" and has_class(ad, "cover-frame") and self._cover_frame_depth is None:
            self._cover_frame_depth = depth
        elif tag == "img" and self._cover_frame_depth is not None and self.cover_img is None:
            src = ad.get("src") or ""
            if src:
                self.cover_img = (src, ad.get("width"), ad.get("height"))
        elif tag == "br" and "cover_book" in self._capture:
            self._capture["cover_book"][1].append(" ")

        if tag in {"meta", "img", "br", "link", "input", "hr"}:
            self._stack.pop()

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        # Void tags already popped in handle_starttag.
        if tag not in {"meta", "img", "br", "link", "input", "hr"} and self._stack:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        depth = len(self._stack)
        if not self._stack:
            return
        # Pop matching tag if present on stack
        match_idx = None
        for i in range(depth - 1, -1, -1):
            if self._stack[i][0] == tag:
                match_idx = i
                break
        if match_idx is None:
            return

        closing_depth = match_idx + 1
        del self._stack[match_idx:]

        finished = [k for k, (d, _) in self._capture.items() if d >= closing_depth]
        for key in finished:
            _, buf = self._capture.pop(key)
            val = normalize_ws("".join(buf))
            if val and not getattr(self, key):
                setattr(self, key, val)

        if self._meta_li_depth is not None and closing_depth <= self._meta_li_depth:
            item = normalize_ws("".join(self._meta_li_buf))
            if item:
                self.meta_items.append(item)
            self._meta_li_depth = None
            self._meta_li_buf = []

        if self._meta_list_depth is not None and closing_depth <= self._meta_list_depth:
            self._meta_list_depth = None

        if self._cover_frame_depth is not None and closing_depth <= self._cover_frame_depth:
            self._cover_frame_depth = None

    def handle_data(self, data: str) -> None:
        for _, buf in self._capture.values():
            buf.append(data)
        if self._meta_li_depth is not None:
            self._meta_li_buf.append(data)


def iter_sample_dirs() -> list[Path]:
    if not EBOOK_DIR.is_dir():
        return []
    dirs = []
    for entry in sorted(EBOOK_DIR.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name.startswith((".", "_")):
            continue
        if (entry / "index.html").is_file():
            dirs.append(entry)
    return dirs


def _resolve_cover(sample_dir: Path, parser: EbookSampleParser) -> tuple[str | None, str, str]:
    slug = sample_dir.name
    if parser.cover_img:
        src, width, height = parser.cover_img
        if not src.startswith(("http://", "https://", "/", "data:")):
            candidate = sample_dir / src
            if candidate.is_file():
                return (
                    f"/ebook/{slug}/{candidate.name}",
                    width or "1200",
                    height or "1800",
                )
    for name in COVER_CANDIDATES:
        if (sample_dir / name).is_file():
            return (f"/ebook/{slug}/{name}", "1200", "1800")
    return (None, "1200", "1800")


def parse_ebook_sample(sample_dir: Path) -> dict:
    slug = sample_dir.name
    text = (sample_dir / "index.html").read_text(encoding="utf-8")
    parser = EbookSampleParser()
    parser.feed(text)
    parser.close()

    cover, cover_width, cover_height = _resolve_cover(sample_dir, parser)

    if parser.book_title:
        title = parser.book_title
    elif parser.cover_book and parser.cover_sample:
        title = f"{parser.cover_book} ({parser.cover_sample})"
    elif parser.cover_book:
        title = parser.cover_book
    elif parser.first_h1:
        title = parser.first_h1
    elif parser.html_title:
        title = re.sub(r"\s*[—–-]\s*무료 샘플\s*$", "", parser.html_title).strip() or slug
    else:
        title = slug

    badge = parser.eyebrow or DEFAULT_BADGE
    description = parser.meta_description or parser.book_sub or parser.one_line or ""

    return {
        "slug": slug,
        "url": f"/ebook/{slug}/",
        "title": title,
        "badge": badge,
        "description": description,
        "meta": parser.meta_items,
        "cta": DEFAULT_CTA,
        "cover": cover,
        "cover_width": cover_width,
        "cover_height": cover_height,
        "noindex": "noindex" in parser.meta_robots.lower(),
        "hidden": False,
    }


def load_catalog() -> list[dict]:
    if not CATALOG_PATH.is_file():
        return []
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    items = data.get("ebooks", [])
    return items if isinstance(items, list) else []


def discover_ebooks() -> list[dict]:
    parsed_by_slug = {d.name: parse_ebook_sample(d) for d in iter_sample_dirs()}
    catalog = load_catalog()
    catalog_slugs: set[str] = set()
    ordered_configured: list[dict] = []

    for entry in catalog:
        slug = entry.get("slug")
        if not slug:
            continue
        catalog_slugs.add(slug)
        if slug not in parsed_by_slug:
            continue
        item = dict(parsed_by_slug[slug])
        for key in OVERRIDE_KEYS:
            if key in entry and entry[key] is not None:
                if key == "hidden":
                    item[key] = bool(entry[key])
                elif key == "meta":
                    item[key] = [str(v) for v in entry[key]]
                elif entry[key] != "":
                    item[key] = entry[key]
        if not item.get("hidden"):
            ordered_configured.append(item)

    unconfigured = [
        parsed_by_slug[slug]
        for slug in sorted(parsed_by_slug)
        if slug not in catalog_slugs
    ]

    return unconfigured + ordered_configured


def find_noindex_ebook_urls() -> list[str]:
    urls: list[str] = []
    for sample_dir in iter_sample_dirs():
        text = (sample_dir / "index.html").read_text(encoding="utf-8")
        parser = EbookSampleParser()
        parser.feed(text)
        parser.close()
        if "noindex" in parser.meta_robots.lower():
            urls.append(f"{SITE_URL}/ebook/{sample_dir.name}/")
    return urls


def render_ebook_card(item: dict) -> str:
    url = html.escape(item["url"], quote=True)
    title_esc = html.escape(item["title"])
    title_attr = html.escape(item["title"], quote=True)
    badge_esc = html.escape(item["badge"])
    desc_esc = html.escape(item["description"])
    cta_esc = html.escape(item["cta"])

    meta_html = ""
    if item.get("meta"):
        chips = "".join(f"<li>{html.escape(m)}</li>" for m in item["meta"])
        meta_html = f'\n    <ul class="ebook-meta">{chips}</ul>'

    cover = item.get("cover")
    if cover:
        cover_attr = html.escape(cover, quote=True)
        w = html.escape(str(item.get("cover_width", "1200")), quote=True)
        h = html.escape(str(item.get("cover_height", "1800")), quote=True)
        return (
            '<article class="ebook-card ebook-card--with-cover">\n'
            f'  <a class="ebook-cover" href="{url}">'
            f'<img src="{cover_attr}" alt="{title_attr} 표지" width="{w}" height="{h}" loading="lazy"></a>\n'
            '  <div class="ebook-body">\n'
            f'    <span class="status-badge">{badge_esc}</span>\n'
            f'    <h2><a href="{url}">{title_esc}</a></h2>\n'
            f'    <p class="ebook-desc">{desc_esc}</p>{meta_html}\n'
            f'    <p class="ebook-actions"><a class="btn" href="{url}">{cta_esc}</a></p>\n'
            "  </div>\n"
            "</article>"
        )

    return (
        '<article class="ebook-card">\n'
        '  <div class="ebook-body">\n'
        f'    <span class="status-badge">{badge_esc}</span>\n'
        f'    <h2><a href="{url}">{title_esc}</a></h2>\n'
        f'    <p class="ebook-desc">{desc_esc}</p>{meta_html}\n'
        f'    <p class="ebook-actions"><a class="btn" href="{url}">{cta_esc}</a></p>\n'
        "  </div>\n"
        "</article>"
    )


def render_ebook_index(ebooks: list[dict], header_html: str, footer_html: str) -> str:
    count = len(ebooks)
    if count > 0:
        meta_desc = (
            f"생활·실무·AI 주제를 바로 따라 할 수 있게 정리한 전자책을 준비 중입니다. "
            f"현재 무료 샘플 {count}편을 공개하고 있으며 판매 중인 상품은 없습니다."
        )
        og_desc = (
            f"전자책 정식 출간 준비 중. 현재 무료 샘플 {count}편을 공개하고 있으며 "
            f"유료 판매 중인 상품은 없습니다."
        )
        lede = (
            f"생활·실무·AI 주제를 바로 따라 할 수 있게 정리한 전자책을 준비하고 있습니다. "
            f"현재 무료 샘플 {count}편을 공개하고 있으며, 유료 판매 중인 상품은 없습니다."
        )
    else:
        meta_desc = "생활·실무·AI 주제를 바로 따라 할 수 있게 정리한 전자책을 준비 중입니다. 현재 판매 중인 상품은 없습니다."
        og_desc = "전자책 정식 출간 준비 중. 현재 유료 판매 중인 상품은 없습니다."
        lede = "생활·실무·AI 주제를 바로 따라 할 수 있게 정리한 전자책을 준비하고 있습니다. 현재 공개된 샘플이 없으며, 유료 판매 중인 상품은 없습니다."

    json_ld = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "전자책 — 오늘의 핫클릭",
            "description": meta_desc,
            "url": f"{SITE_URL}/ebook/",
            "inLanguage": "ko-KR",
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": count,
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": idx,
                        "name": item["title"],
                        "url": f"{SITE_URL}{item['url']}",
                    }
                    for idx, item in enumerate(ebooks, start=1)
                ],
            },
        },
        ensure_ascii=False,
        indent=1,
    )

    cards_html = "\n\n".join(render_ebook_card(item) for item in ebooks)
    list_html = f'<div class="ebook-list">\n{cards_html}\n</div>' if ebooks else (
        '<section class="notice-box"><p>현재 공개 중인 무료 샘플이 없습니다.</p></section>'
    )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>전자책 — 오늘의 핫클릭</title>
<meta name="description" content="{html.escape(meta_desc, quote=True)}">
<link rel="canonical" href="{SITE_URL}/ebook/">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">
<meta name="google-adsense-account" content="{ADSENSE_PUB}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="오늘의 핫클릭">
<meta property="og:title" content="전자책 — 오늘의 핫클릭">
<meta property="og:description" content="{html.escape(og_desc, quote=True)}">
<meta property="og:url" content="{SITE_URL}/ebook/">
<meta property="og:image" content="{SITE_URL}/assets/images/og-cover.jpg">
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
{header_html}
<main id="main" class="wrap">
<nav class="crumb"><a href="/">홈</a> › 전자책</nav>
<h1 class="page-title">전자책</h1>
<p class="lede">{html.escape(lede)}</p>

{list_html}

<section class="notice-box">
  <h2>출간 안내</h2>
  <p>현재 출간 준비 중인 상태이며, 결제나 판매 페이지가 아닙니다. 출간 일정과 구성이 확정되면 이 페이지에서 안내하겠습니다.</p>
  <p>다루었으면 하는 주제나 의견은 <a href="/contact.html">문의 페이지</a>로 보내 주세요.</p>
</section>
</main>
{footer_html}
</body>
</html>
"""


def build_ebook_index(header_html: str, footer_html: str) -> tuple[list[dict], bool]:
    ebooks = discover_ebooks()
    rendered = render_ebook_index(ebooks, header_html, footer_html)
    out_path = EBOOK_DIR / "index.html"
    current = out_path.read_text(encoding="utf-8") if out_path.is_file() else ""
    changed = current != rendered
    if changed:
        out_path.write_text(rendered, encoding="utf-8")
    return ebooks, changed


def check_ebooks(header_html: str, footer_html: str) -> list[str]:
    errors: list[str] = []
    catalog = load_catalog()
    for entry in catalog:
        slug = entry.get("slug")
        if slug and not (EBOOK_DIR / slug / "index.html").is_file():
            errors.append(
                f"[EBOOK-CONFIG] scripts/ebooks.json references missing sample: ebook/{slug}/index.html"
            )

    ebooks = discover_ebooks()
    out_path = EBOOK_DIR / "index.html"
    if not out_path.is_file():
        errors.append("[EBOOK] missing ebook/index.html (Run: python3 scripts/sync_ebooks.py)")
        return errors

    current = out_path.read_text(encoding="utf-8")
    for item in ebooks:
        if f'href="{item["url"]}"' not in current:
            errors.append(f"[EBOOK] ebook/index.html missing link to {item['url']}")
        cover = item.get("cover")
        if cover and not (ROOT / cover.lstrip("/")).is_file():
            errors.append(f"[EBOOK-COVER] {item['slug']}: missing cover file {cover}")

    expected = render_ebook_index(ebooks, header_html, footer_html)
    if current != expected:
        errors.append("[EBOOK-SYNC] ebook/index.html is out of sync. Run: python3 scripts/sync_ebooks.py")

    return errors


def _load_header_footer() -> tuple[str, str]:
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from sync_site import render_footer, render_header

    return render_header("ko", "ebook", variant="section"), render_footer("ko", variant="section")


def main() -> int:
    ap = argparse.ArgumentParser(description="Auto-discover ebook samples and sync ebook/index.html.")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--build", action="store_true", help="Generate ebook/index.html (default).")
    group.add_argument("--check", action="store_true", help="Verify ebook/index.html is in sync.")
    group.add_argument("--list", action="store_true", help="List discovered ebook sample metadata.")
    args = ap.parse_args()

    if args.list:
        ebooks = discover_ebooks()
        print(f"Discovered {len(ebooks)} ebook sample(s):")
        for idx, item in enumerate(ebooks, start=1):
            print(f"  {idx}. {item['slug']} -> {item['url']} (noindex={item['noindex']})")
            print(f"     title: {item['title']}")
            print(f"     badge: {item['badge']}")
            print(f"     desc : {item['description']}")
            print(f"     meta : {item['meta']}")
            print(f"     cover: {item['cover']}")
        return 0

    header_html, footer_html = _load_header_footer()
    if args.check:
        errors = check_ebooks(header_html, footer_html)
        if errors:
            print(f"FAILED with {len(errors)} ebook error(s):")
            for err in errors:
                print("  " + err)
            return 1
        ebooks = discover_ebooks()
        print(f"OK: ebook/index.html is in sync ({len(ebooks)} sample(s)).")
        return 0

    ebooks, changed = build_ebook_index(header_html, footer_html)
    status = "updated" if changed else "unchanged"
    slugs = ", ".join(item["slug"] for item in ebooks)
    print(f"ebook/index.html {status} ({len(ebooks)} sample(s): {slugs}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
