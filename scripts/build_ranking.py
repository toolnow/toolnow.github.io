#!/usr/bin/env python3
"""상품 순위 글을 자료 파일에서 만든다. 쓰는 법은 scripts/rankings/GUIDE.md.

  python3 scripts/build_ranking.py check   moisturizer-2026         자료와 링크만 살핀다
  python3 scripts/build_ranking.py publish moisturizer-2026         글을 만들고 메뉴, 첫 화면, 사이트맵, 피드까지 맞춘다
  python3 scripts/build_ranking.py preview moisturizer-2026 폴더     사이트를 폴더에 베껴 거기서만 만든다(링크가 비어도 됨)
      --fake-links                                                  시험용 링크를 넣어 본다

링크가 하나라도 비었거나 쿠팡 파트너스 링크가 아니면 publish는 아무것도 바꾸지 않고 1로 끝난다.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sync_site import ADSENSE_PUB, GA_ID, RANKING_DIR, ROOT, SITE_URL, format_ko_date  # noqa: E402

DATA = ROOT / "scripts" / "rankings"
KST = timezone(timedelta(hours=9))
BRAND = "오늘의 핫클릭"
PICKS = 5
LINK_HOST = "link.coupang.com"
DISCLOSURE = "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."
CARD_FIELDS = ["name", "brand", "size", "price", "price_from", "for", "pros", "cons", "similar"]
PREVIEW_MARK = ".ranking-preview"  # 이 파일이 있는 폴더에서만 빈 링크와 시험용 링크를 봐준다

esc = html.escape


def num(x: float) -> str:
    return f"{x:.1f}".removesuffix(".0")


# ---------------------------------------------------------------- 점수


def shares(spec: dict) -> dict[str, list[float]]:
    """제품마다 기준별로 만점의 몇 할을 받는지. 값은 시험한 제품 전체에서 견준다."""
    items = spec["items"]
    out: dict[str, list[float]] = {key: [] for key in items}
    for c in spec["criteria"]:
        values = {k: v[c["id"]] for k, v in items.items()}
        lo, hi = min(values.values()), max(values.values())
        for key, v in values.items():
            out[key].append(
                {"grade": v / 3, "cheap": (hi - v) / (hi - lo) if hi > lo else 1, "scale5": v / 5, "yes": v}[c["kind"]]
            )
    return out


def score_all(spec: dict) -> dict[str, dict[str, dict]]:
    """{방식: {제품: {score, parts}}}"""
    share = shares(spec)
    out = {}
    for mode in spec["modes"]:
        table = {}
        for key, parts in share.items():
            points = [w * s for w, s in zip(mode["weights"], parts)]
            table[key] = {"score": round(sum(points) + 1e-9, 1), "parts": [round(p + 1e-9, 1) for p in points], "raw": sum(points)}
        out[mode["id"]] = table
    return out


def order(table: dict[str, dict], keys: list[str]) -> list[str]:
    return sorted(keys, key=lambda k: -table[k]["raw"])


# ---------------------------------------------------------------- 살피기


def check(spec: dict, links: dict[str, str], today: date, preview: bool) -> tuple[list[str], list[str]]:
    errors, notes = [], []
    items, picks = spec["items"], spec["picks"]
    if len(picks) != PICKS or len(set(picks)) != PICKS:
        errors.append(f"picks에는 서로 다른 제품을 {PICKS}개 적으세요(지금 {len(picks)}개).")
    for mode in spec["modes"]:
        if len(mode["weights"]) != len(spec["criteria"]) or sum(mode["weights"]) != 100:
            errors.append(f"'{mode['label']}'의 비중은 기준 수만큼, 더해서 100이어야 합니다.")
    for key, item in items.items():
        missing = [c["id"] for c in spec["criteria"] if c["id"] not in item]
        if missing:
            errors.append(f"{key}: 점수에 쓸 값이 없습니다({', '.join(missing)}).")
    used: dict[str, str] = {}
    for key in picks:
        if key not in items:
            errors.append(f"picks의 {key}가 items에 없습니다.")
            continue
        missing = [f for f in CARD_FIELDS if not items[key].get(f)]
        if missing:
            errors.append(f"{key}: 글에 쓸 칸이 비었습니다({', '.join(missing)}).")
        if preview:
            continue
        link = (links.get(key) or "").strip()
        parsed = urlparse(link)
        if not link:
            errors.append(f"{key}: 링크가 비었습니다. links.json에 '{items[key]['name']} {items[key]['size']}'의 쿠팡 파트너스 링크를 넣으세요.")
        elif parsed.scheme != "https" or parsed.hostname != LINK_HOST or len(parsed.path) < 4 or re.search(r"[\s\"'<>]", link):
            errors.append(f"{key}: 쿠팡 파트너스 링크가 아닙니다. https://{LINK_HOST}/ 로 시작하는 링크를 넣으세요.")
        elif re.search(r"test|example|fake", link, re.I):
            errors.append(f"{key}: 시험용 링크입니다. 진짜 링크로 바꾸세요.")
        elif link in used:
            errors.append(f"{key}: {used[link]}와 링크가 같습니다.")
        used[link] = key
    age = (today - date.fromisoformat(spec["checked"])).days
    if age > 14:
        notes.append(f"값을 확인한 지 {age}일 지났습니다. 값을 다시 보고 data.json의 checked를 고치세요.")
    return errors, notes


# ---------------------------------------------------------------- 글 만들기


def josa(word: str, with_final: str, without: str) -> str:
    code = ord(word[-1]) - 0xAC00
    return word + (with_final if 0 <= code < 11172 and code % 28 else without)


def names(spec: dict, keys: list[str]) -> str:
    return ", ".join(spec["items"][k]["brand"] for k in keys)


def mode_messages(spec: dict, scores: dict, orders: dict[str, list[str]]) -> dict[str, str]:
    """방식마다 목록 아래에 보일 설명. 순위, 점수 차이, 목록에 없는 제품 이야기를 모두 그 방식의 점수로 쓴다."""
    items, base = spec["items"], orders["base"]
    left = [k for k in items if k not in spec["picks"]]
    skipped = [k for k in left if scores["base"][k]["raw"] > scores["base"][base[-1]]["raw"]]
    out = {}
    for mode in spec["modes"]:
        table, now = scores[mode["id"]], orders[mode["id"]]
        gap = round(table[now[0]]["score"] - table[now[1]]["score"], 1)
        apart = f"1위와 2위는 {num(gap)}점 차이" + ("라 사실상 비슷합니다." if gap < 3 else "입니다.")
        first, second = (items[k]["brand"] for k in now[:2])
        said = []
        if mode["id"] == "base":
            said.append(apart)
            other = next((m for m in spec["modes"] if orders[m["id"]][:2] != base[:2]), None)
            if other:
                a, b = (items[k]["brand"] for k in orders[other["id"]][:2])
                said.append(f"{other['say']} {josa(a, '과', '와')} {josa(b, '이', '가')} 앞에 섭니다.")
        elif now == base:
            said += [f"{mode['say']} 이 다섯의 순서는 기본과 같습니다.", apart]
        else:
            said += [f"{mode['say']} {josa(first, '이', '가')} 1위, {josa(second, '이', '가')} 2위입니다.", apart]

        def above(keys: list[str], with_final: str, without: str) -> str:
            high = [k for k in order(table, keys) if table[k]["raw"] > table[now[-1]]["raw"]]
            text = ", ".join(f"{items[k]['brand']}({table[k]['score']:.1f}점)" for k in high)
            return text and text + josa(items[high[-1]]["brand"], with_final, without).removeprefix(items[high[-1]]["brand"])

        if gone := above(skipped, "은", "는"):
            said.append(f"5위보다 점수가 높은 {gone} {spec['left_out_reason']}.")
        if others := above([k for k in left if k not in skipped], "이", "가"):
            said.append(f"다섯 제품은 기본 순위로 골라서, 이 기준으로는 목록에 없는 {others} 5위보다 점수가 높습니다.")
        out[mode["id"]] = " ".join(said)
    return out


def buy_button(item: dict, link: str) -> str:
    label = f"쿠팡에서 {item['name']} {item['size']} 보기"
    if not link:
        return f'<span class="rk-buy rk-buy-empty">{esc(label)} (링크 준비 중)</span>'
    return (
        f'<a class="rk-buy" href="{esc(link)}" target="_blank" rel="sponsored nofollow noopener">'
        f'<span>{esc(label)}</span><span class="rk-buy-note">광고 링크 · 새 창</span></a>'
    )


def render_pair(spec: dict, base: list[str]) -> str:
    """같은 시험 항목과 용량 표기를 쓰는 글만 pair_month로 켠다."""
    products = {}
    for key in base:
        item = spec["items"][key]
        unit = re.match(r"^[\d.,]+\s*(mL|g)\b", item["size"])
        if not unit or not re.fullmatch(r"[a-z0-9_-]+", key):
            raise ValueError(f"{key}: 비교할 제품의 ID와 용량 단위를 확인하세요.")
        products[key] = {
            **{field: item[field] for field in ("brand", "name", "size", "price", "price_from")},
            "measure": unit[1],
            "unit": f"1{unit[1]}당 {item['unit']}원",
            **{field: spec["grades"][str(item[field])] for field in ("moist", "keep")},
            **{field: f"{item[field]:.1f}점" for field in ("absorb", "sticky", "liked")},
        }
    data = esc(json.dumps(products, ensure_ascii=False, separators=(",", ":")))
    options = "".join(f'<option value="{k}">{esc(v["brand"])}</option>' for k, v in products.items())
    warning = (
        '<tr hidden class="rk-units"><td colspan="3">g은 무게, mL는 부피입니다. '
        '단위가 달라 단가만으로 어느 쪽이 더 싼지 알 수 없습니다.</td></tr>'
    )
    rows = "".join(
        f'<tr data-field="{field}"><th scope="row">{label}<small class="rk-same" hidden>같음</small></th><td></td><td></td></tr>'
        + (warning if field == "unit" else "")
        for field, label in [
            ("score", '순위·점수<small>100점 만점</small>'),
            ("price", "대략의 값"), ("unit", f'시험 단가<small>{esc(spec["pair_month"])}</small>'),
            ("moist", "보습력"), ("keep", "수분 유지"), ("absorb", "흡수"),
            ("sticky", "끈적임<small>낮을수록 좋음</small>"), ("liked", "만족도"),
        ]
    )
    return f"""<section class="rk-pair" id="compare" aria-label="두 제품 비교" data-products="{data}" hidden>
<div class="rk-pair-head"><h3>두 제품 비교</h3><a href="#all-products">전체 표 보기 ↓</a></div>
<div class="rk-pair-choices">
<select aria-label="왼쪽 제품" autocomplete="off">{options}</select>
<button type="button" aria-label="좌우 제품 바꾸기" title="좌우 제품 바꾸기">⇄</button>
<select aria-label="오른쪽 제품" autocomplete="off">{options}</select>
</div>
<p class="rk-pair-status" role="status"></p>
<p>제품마다 가격 확인 시점이 다를 수 있습니다. 실시간 가격이나 쿠팡 판매가가 아닙니다.</p>
<table aria-label="선택한 두 제품의 가격과 시험 결과">
<thead><tr><th scope="col">제품</th><th scope="col"></th><th scope="col"></th></tr></thead>
<tbody>{rows}</tbody></table>
<p>한국소비자원 시험표 기준 · 흡수와 만족도는 높을수록 좋습니다. 흡수·끈적임·만족도는 5점 만점입니다.</p>
<strong>가격 확인 시점</strong>
<div class="rk-pair-prices"></div>
<div class="rk-pair-links"><a></a><a></a></div>
<div class="rk-pair-share">
<button type="button">비교 링크 복사</button>
<p>선택한 두 제품과 점수 기준이 함께 공유됩니다. 이 글에는 쿠팡 광고 링크가 있습니다.</p>
<input type="text" readonly hidden aria-label="직접 복사할 비교 링크">
<span role="status"></span>
</div></section>"""


def render_article(spec: dict, links: dict[str, str]) -> str:
    items, criteria = spec["items"], spec["criteria"]
    scores = score_all(spec)
    orders = {m["id"]: order(scores[m["id"]], spec["picks"]) for m in spec["modes"]}
    base = orders["base"]
    messages = mode_messages(spec, scores, orders)
    base_weights = next(m["weights"] for m in spec["modes"] if m["id"] == "base")

    def modes_attr(key: str) -> str:
        data = {
            m["id"]: {
                "rank": orders[m["id"]].index(key) + 1,
                "score": f'{scores[m["id"]][key]["score"]:.1f}',
                "parts": [[num(p), w] for p, w in zip(scores[m["id"]][key]["parts"], m["weights"])],
            }
            for m in spec["modes"]
        }
        return esc(json.dumps(data, ensure_ascii=False, separators=(",", ":")))

    toggle = "".join(
        f'<button type="button" data-mode="{m["id"]}" data-msg="{esc(messages[m["id"]])}" '
        f'aria-pressed="{"true" if m["id"] == "base" else "false"}">{esc(m["label"])}</button>'
        for m in spec["modes"]
    )
    rows = "".join(
        f'<li data-modes="{modes_attr(k)}"><a href="#{k}"><span class="rk-no" data-rank>{i}</span>'
        f'<span class="rk-main"><span class="rk-name">{esc(items[k]["brand"])}<i>{esc(items[k]["name"].removeprefix(items[k]["brand"]))}</i></span>'
        f'<span class="rk-for">{esc(items[k]["for"])}</span></span>'
        f'<span class="rk-side"><span class="rk-score"><b data-score>{scores["base"][k]["score"]:.1f}</b>점</span>'
        f'<span class="rk-price">{esc(items[k]["price"])}</span></span></a></li>'
        for i, k in enumerate(base, 1)
    )

    def cell(item: dict, col: dict) -> str:
        v = item[col["key"]]
        if col.get("grade"):
            return f'<td><span class="rk-g rk-g{v}">{esc(spec["grades"][str(v)])}</span></td>'
        return f"<td>{esc(v if isinstance(v, str) else f"{v:.1f}" if isinstance(v, float) else str(v))}{col.get('suffix', '')}</td>"

    def size_short(item: dict) -> str:
        return f'<span>{esc(item["size"])}</span>'

    table_id = ' id="all-products"' if spec.get("pair_month") else ""
    table = (
        f'<div{table_id} class="rk-table" role="region" aria-label="다섯 제품 견줌 표" tabindex="0"><table><thead><tr><th scope="col">제품</th>'
        + "".join(f'<th scope="col">{esc(c["label"])}</th>' for c in spec["columns"])
        + "</tr></thead><tbody>"
        + "".join(
            f'<tr><th scope="row">{esc(items[k]["brand"])}{size_short(items[k])}</th>'
            + "".join(cell(items[k], c) for c in spec["columns"])
            + "</tr>"
            for k in base
        )
        + "</tbody></table></div>"
    )

    def bars(key: str) -> str:
        out = []
        for c, p, w in zip(criteria, scores["base"][key]["parts"], base_weights):
            pct = round(100 * p / w) if w else 0
            out.append(
                f'<li><span>{esc(c["label"])}</span><span class="rk-bar"><i style="width:{pct}%"></i></span>'
                f"<span class=\"rk-pt\"><b>{num(p)}</b>/{w}</span></li>"
            )
        return f'<ul class="rk-bars" aria-label="기준별 점수">{"".join(out)}</ul>'

    def detail_id(key: str) -> str:
        return f' id="{key}-details" tabindex="-1"' if spec.get("pair_month") else ""

    cards = "".join(
        f'<section class="rk-card" id="{k}" data-modes="{modes_attr(k)}">'
        f'<header><span class="rk-no" data-rank>{i}</span><div><h3>{esc(items[k]["name"])} <span>{esc(items[k]["size"])}</span></h3>'
        f'<p class="rk-for">이런 분께: {esc(items[k]["for"])}</p></div></header>'
        f'<p class="rk-cost"><strong>{esc(items[k]["price"])}</strong> {esc(items[k]["price_from"])}</p>'
        f'<div class="rk-two"{detail_id(k)}><div><h4>좋은 점</h4><ul class="rk-pros">{"".join(f"<li>{esc(x)}</li>" for x in items[k]["pros"])}</ul></div>'
        f'<div><h4>아쉬운 점</h4><ul class="rk-cons">{"".join(f"<li>{esc(x)}</li>" for x in items[k]["cons"])}</ul></div></div>'
        f'<div class="rk-why"><p>우리가 매긴 점수 <b data-score>{scores["base"][k]["score"]:.1f}</b>점 <span>(100점 만점)</span></p>{bars(k)}</div>'
        f'<p class="rk-similar"><strong>살 때 이름 확인</strong> {esc(items[k]["similar"])}</p>'
        f"{buy_button(items[k], links.get(k, ''))}</section>"
        for i, k in enumerate(base, 1)
    )

    sections = "".join(
        f"<h2>{esc(s['title'])}</h2><ul>{''.join(f'<li>{x}</li>' for x in s['list'])}</ul>"
        + (f"<p>{s['after']}</p>" if s.get("after") else "")
        for s in spec["sections"]
    )

    weights = (
        '<div class="rk-table rk-weights" role="region" aria-label="점수 비중 표" tabindex="0"><table><thead><tr><th scope="col">기준</th>'
        + "".join(f'<th scope="col">{esc(m["label"])}</th>' for m in spec["modes"])
        + "</tr></thead><tbody>"
        + "".join(
            f'<tr><th scope="row">{esc(c["label"])}</th>' + "".join(f"<td>{m['weights'][i]}</td>" for m in spec["modes"]) + "</tr>"
            for i, c in enumerate(criteria)
        )
        + "</tbody></table></div>"
    )
    helps = "".join(f"<li><strong>{esc(c['label'])}</strong>: {esc(c['help'])}</li>" for c in criteria)
    grade_kinds = [c["label"] for c in criteria if c["kind"] == "grade"]
    grade_line = (
        f"<p>{esc(josa(', '.join(grade_kinds), '은', '는'))} '{esc(spec['grades']['3'])}'이면 만점, "
        f"'{esc(spec['grades']['2'])}'이면 3분의 2, '{esc(spec['grades']['1'])}'이면 3분의 1을 줬습니다. 등급은 시험표에 적힌 그대로이고, 점수로 바꾼 것은 우리입니다.</p>"
        if grade_kinds
        else ""
    )
    all_modes = "".join(
        f"<li><strong>{esc(m['label'])}</strong>: {names(spec, orders[m['id']])}. {esc(messages[m['id']])}</li>" for m in spec["modes"]
    )

    everyone = order(scores["base"], list(items))
    lowest = scores["base"][base[-1]]["raw"]
    left = [k for k in everyone if k not in spec["picks"]]
    skipped = [k for k in left if scores["base"][k]["raw"] > lowest]
    rest = [k for k in left if k not in skipped]
    said = []
    if skipped:
        said.append(
            "기본 점수는 더 높았지만 "
            + ", ".join(f"{items[k]['name']}({num(scores['base'][k]['score'])}점)" for k in skipped)
            + f"은 {spec['left_out_reason']}."
        )
    if rest:
        said.append(
            "다섯 안에 들지 못한 제품의 기본 점수는 "
            + ", ".join(f"{items[k]['brand']} {num(scores['base'][k]['score'])}점" for k in rest)
            + "입니다."
        )
    left_html = f"<p>{esc(' '.join(said))}</p>" if said else ""

    sources = "".join(
        f'<li><a href="{esc(u)}" target="_blank" rel="noopener">{esc(t)}</a>{": " + esc(n) if n else ""}</li>'
        for t, u, n, key in spec["sources"]
        if not key or key in spec["picks"]
    )
    limits = "".join(f"<li>{esc(x)}</li>" for x in spec["limits"])

    shortcut = pair = ""
    if spec.get("pair_month"):
        shortcut = '<a class="rk-pair-jump" href="#compare" hidden>두 제품 비교하기 ↓</a>'
        pair = render_pair(spec, base)

    return f"""<p class="rk-ad"><strong>광고</strong> {DISCLOSURE}</p>{shortcut}
<div class="rk-top">
<h2>결론부터</h2>
<div class="rk-toggle" role="group" aria-label="무엇을 더 크게 볼지 고르기" hidden>{toggle}</div>
<ol class="rk-list" data-sort>{rows}</ol>
<p class="rk-msg" role="status" data-msg>{esc(messages["base"])}</p>
</div>
<div class="post-body">
<p class="rk-intro">{spec["intro"]} 자료는 <time datetime="{spec["checked"]}">{format_ko_date(spec["checked"])}</time>에 확인했습니다.</p>
<h2>한눈에 견주기</h2>{pair}
<p class="rk-swipe">표를 옆으로 밀면 더 보입니다.</p>
{table}
<p class="rk-note">{esc(spec["table_note"])}</p>
<h2>제품별로 보기</h2>
<div class="rk-cards" data-sort>{cards}</div>
{sections}
<h2>점수는 이렇게 매겼습니다</h2>
<ul>{helps}</ul>
{weights}
{grade_line}
<p>비중은 시험표를 <strong>본 뒤에</strong> 정했습니다. 그래서 비중을 바꾸면 순서가 어떻게 달라지는지도 함께 적습니다.</p>
<ul>{all_modes}</ul>
{left_html}
<h2>이 순위의 한계</h2>
<ul>{limits}</ul>
<h2>자료 출처</h2>
<p class="rk-note">모두 {format_ko_date(spec["checked"])}에 확인했습니다.</p>
<ul class="sources">{sources}</ul>
</div>
"""


SCRIPT = """<script>
(function(){
  var box=document.querySelector('.rk-toggle');if(!box)return;
  var buttons=box.querySelectorAll('button'),msg=document.querySelector('p[data-msg]');
  function show(mode){
    document.querySelectorAll('[data-sort]').forEach(function(list){
      Array.from(list.children).map(function(el){
        var d=JSON.parse(el.dataset.modes)[mode];
        el.querySelector('[data-rank]').textContent=d.rank;
        el.querySelector('[data-score]').textContent=d.score;
        el.querySelectorAll('.rk-bars li').forEach(function(li,i){
          var p=d.parts[i];
          li.hidden=!p[1];
          li.querySelector('i').style.width=(p[1]?100*p[0]/p[1]:0)+'%';
          li.querySelector('.rk-pt').innerHTML='<b>'+p[0]+'</b>/'+p[1];
        });
        return [d.rank,el];
      }).sort(function(a,b){return a[0]-b[0]}).forEach(function(x){list.appendChild(x[1])});
    });
  }
  buttons.forEach(function(b){b.addEventListener('click',function(){
    buttons.forEach(function(o){o.setAttribute('aria-pressed',String(o===b))});
    show(b.dataset.mode);msg.textContent=b.dataset.msg;
  })});
  box.hidden=false;
})();
</script>"""


def render_page(slug: str, spec: dict, links: dict[str, str], published: str, modified: str, noindex: bool) -> str:
    title = spec["title"].format(n=len(spec["picks"]))
    page, cover = f"{SITE_URL}/{RANKING_DIR}/{slug}/", f"{SITE_URL}/{RANKING_DIR}/{slug}/cover.jpg"
    hub = f"{SITE_URL}/{RANKING_DIR}/"
    pair_script = '<script src="/assets/ranking-pair.js"></script>' if spec.get("pair_month") else ""
    full_title, desc = esc(f"{title} — {BRAND}"), esc(spec["description"])
    org = {"@type": "Organization", "name": BRAND}
    article = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "description": spec["description"],
        "datePublished": published,
        "dateModified": modified,
        "inLanguage": "ko",
        "image": [cover],
        "author": {**org, "url": f"{SITE_URL}/"},
        "publisher": {**org, "logo": {"@type": "ImageObject", "url": f"{SITE_URL}/assets/favicon.svg"}},
        "mainEntityOfPage": {"@type": "WebPage", "@id": page, "lastReviewed": spec["checked"]},
        "articleSection": spec["tags"],
        "alternativeHeadline": f'{spec["short"]} — {spec["teaser"].format(n=len(spec["picks"]))}',
    }
    crumbs = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "홈", "item": f"{SITE_URL}/"},
            {"@type": "ListItem", "position": 2, "name": "상품 순위", "item": hub},
            {"@type": "ListItem", "position": 3, "name": title},
        ],
    }

    def ld(data: dict) -> str:
        return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")

    head, _, tail = title.partition(" — ")
    heading = f"{esc(head)} <span>{esc(tail)}</span>" if tail else esc(head)
    robots = "noindex,nofollow" if noindex else "index,follow,max-image-preview:large,max-snippet:-1"
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{page}">
<meta name="robots" content="{robots}">
<meta name="google-adsense-account" content="{ADSENSE_PUB}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{BRAND}">
<meta property="og:title" content="{full_title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{page}">
<meta property="og:image" content="{cover}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/style.css">
<link rel="stylesheet" href="/assets/ranking.css">
<link rel="alternate" type="application/rss+xml" title="RSS" href="/feed.xml">
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADSENSE_PUB}" crossorigin="anonymous"></script>
<script type="application/ld+json">{ld(article)}</script>
<script type="application/ld+json">{ld(crumbs)}</script>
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
<main id="main" class="wrap ranking">
<nav class="crumb"><a href="/">홈</a> › <a href="/{RANKING_DIR}/">상품 순위</a></nav>
<article class="post"><h1>{heading}</h1>
{render_article(spec, links)}</article>
<p class="back"><a href="/{RANKING_DIR}/">← 상품 순위 전체 보기</a></p>
</main>
<footer class="site-footer"></footer>
{SCRIPT}{pair_script}
</body>
</html>
"""


def sync_feed(slug: str, spec: dict, stamp: str) -> None:
    """피드에 한 번만 넣는다. 다시 만들면 제목과 설명만 바꾼다."""
    path = ROOT / "feed.xml"
    text = path.read_text(encoding="utf-8")
    full = f"{SITE_URL}/{RANKING_DIR}/{slug}/"
    title, desc = esc(spec["title"].format(n=len(spec["picks"]))), esc(spec["description"])
    old = re.search(rf"  <item>\n(?:(?!</item>).)*?<guid[^>]*>{re.escape(full)}</guid>.*?</item>\n", text, re.S)
    if old:
        stamp = re.search(r"<pubDate>(.*?)</pubDate>", old.group(0)).group(1)
    item = (
        f"  <item>\n    <title>{title}</title>\n    <link>{full}</link>\n"
        f'    <guid isPermaLink="true">{full}</guid>\n    <pubDate>{stamp}</pubDate>\n'
        f"    <description>{desc}</description>\n  </item>\n"
    )
    text = text.replace(old.group(0), item) if old else text.replace("  <item>\n", item + "  <item>\n", 1)
    path.write_text(text, encoding="utf-8")


def load(slug: str) -> tuple[dict, dict[str, str]]:
    folder = DATA / slug
    if not (folder / "data.json").is_file():
        raise SystemExit(f"scripts/rankings/{slug}/data.json이 없습니다.")
    return (
        json.loads((folder / "data.json").read_text(encoding="utf-8")),
        json.loads((folder / "links.json").read_text(encoding="utf-8")),
    )


def report(errors: list[str], notes: list[str]) -> None:
    for n in notes:
        print(f"알림: {n}")
    for e in errors:
        print(f"고칠 곳: {e}")


def build(slug: str) -> int:
    preview = (ROOT / PREVIEW_MARK).is_file()
    spec, links = load(slug)
    now = datetime.now(KST).replace(microsecond=0)
    errors, notes = check(spec, links, now.date(), preview)
    pictures = [DATA / slug / name for name in ("cover.jpg", "art.svg")]
    errors += [f"그림이 없습니다: scripts/rankings/{slug}/{p.name}" for p in pictures if not p.is_file()]
    report(errors, notes)
    if errors:
        print("공개용 글을 만들지 않았습니다. 바뀐 파일도 없습니다.")
        return 1
    out = ROOT / RANKING_DIR / slug
    published = now.date().isoformat()
    if (out / "index.html").is_file():
        old = re.search(r'"datePublished": "([\d-]+)"', (out / "index.html").read_text(encoding="utf-8"))
        published = old.group(1) if old else published
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        render_page(slug, spec, links, published, max(published, spec["checked"]), preview), encoding="utf-8"
    )
    for p in pictures:
        shutil.copyfile(p, out / p.name)
    sync_feed(slug, spec, now.isoformat())
    for flag in ("--build", "--check"):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "sync_site.py"), flag], capture_output=True, text=True)
        if r.returncode:
            print(r.stdout + r.stderr)
            return 1
    print(f"만들었습니다: {RANKING_DIR}/{slug}/index.html")
    return 0


def preview(slug: str, out: Path, fake: bool) -> int:
    out = out.resolve()
    if out.is_relative_to(ROOT):
        raise SystemExit("미리보기 폴더는 저장소 밖에 두세요.")
    if out.exists():
        if not (out / PREVIEW_MARK).is_file():
            raise SystemExit(f"이미 있는 폴더입니다: {out}")
        shutil.rmtree(out)
    shutil.copytree(ROOT, out, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    (out / PREVIEW_MARK).write_text("", encoding="utf-8")
    if fake:
        path = out / "scripts" / "rankings" / slug / "links.json"
        keys = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({k: f"https://{LINK_HOST}/a/TEST-{k}" for k in keys}), encoding="utf-8")
    return subprocess.run([sys.executable, str(out / "scripts" / "build_ranking.py"), "publish", slug]).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="상품 순위 글 만들기")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("check", "publish", "preview"):
        p = sub.add_parser(cmd)
        p.add_argument("slug")
        if cmd == "preview":
            p.add_argument("out", type=Path)
            p.add_argument("--fake-links", action="store_true")
    a = ap.parse_args()
    if a.cmd == "preview":
        return preview(a.slug, a.out, a.fake_links)
    if a.cmd == "publish":
        return build(a.slug)
    errors, notes = check(*load(a.slug), datetime.now(KST).date(), False)
    report(errors, notes)
    print("고칠 곳이 있습니다." if errors else "이상 없습니다.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
