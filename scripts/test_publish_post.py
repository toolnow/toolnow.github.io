#!/usr/bin/env python3
"""publish_post.py 시험. 임시 사본과 로컬 원격 저장소만 쓰고 인터넷에는 나가지 않는다.

  python3 scripts/test_publish_post.py
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_ranking as ranking
import sync_site
import publish_post as pp  # noqa: E402
from draft_numbers import Numbers  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = (ROOT / "scripts" / "draft_example.md").read_text(encoding="utf-8")
AT = datetime(2026, 12, 29, 16, 0, tzinfo=pp.KST)
READY = EXAMPLE.replace("확인됨: 아니오", "확인됨: 예")
KO_URL = "/kr/posts/2026-12-29-loan-term-10-vs-20-years/"


def sh(*args: str, cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


def reasons(text: str, now: datetime = AT, root: Path = ROOT) -> str:
    try:
        pp.check_draft(pp.parse_draft(text.encode()), root, now, online=False)
    except pp.Rejected as e:
        return str(e)
    return ""


class NumberTest(unittest.TestCase):
    def same(self, ko: str, en: str) -> None:
        k, e = Numbers(ko, "ko"), Numbers(en, "en")
        self.assertEqual((k.missing_from(e), e.missing_from(k)), ([], []), (ko, en))

    def test_same_value_different_writing(self) -> None:
        self.same("1,170만 원", "11.7 million won")
        self.same("1억 7천만 원", "170 million won")
        self.same("3만 5,000원", "35,000 won")
        self.same("1월 7일 오후 6시", "6 p.m. on January 7")
        self.same("상시 5인 이상", "five or more employees")
        self.same("2,200만~2,600만 원", "22 to 26 million won")
        self.same("근로기준법 제55조", "Article 55")

    def test_different_value(self) -> None:
        self.assertEqual(Numbers("1,170만 원", "ko").missing_from(Numbers("1.17 million won", "en")), ["1,170만"])


class CheckTest(unittest.TestCase):
    def rejects(self, old: str, new: str, *words: str, **kw) -> None:
        self.assertIn(old, EXAMPLE)
        said = reasons(EXAMPLE.replace(old, new, 1), **kw)
        for word in words:
            self.assertIn(word, said)

    def test_example_passes(self) -> None:
        self.assertEqual(reasons(EXAMPLE), "")

    def test_missing_parts(self) -> None:
        self.rejects("계산기: /tools/loan-interest-calculator.html\n", "", "빠진 칸: 계산기")
        self.rejects("# English\n", "", "'# English' 본문이 없습니다")
        self.rejects("## FAQ", "## Questions", "영어: '## FAQ'")
        self.rejects("## 자료 출처", "## 참고", "한국어: '## 자료 출처'")

    def test_links(self) -> None:
        self.rejects("](/kr/posts/2026-12-24-loan-interest-repayment/)", "](/kr/posts/nope/)", "사이트에 없는 주소")
        self.rejects("](/kr/posts/2026-12-24-loan-interest-repayment/)", "](/../../etc/passwd)", "사이트에 없는 주소")
        self.rejects("](https://finlife.fss.or.kr/)", "](javascript:alert)", "링크 주소가 틀렸습니다")
        self.assertEqual(pp.inline('[a](https://x.kr/"onclick="a)'),
                         '<a href="https://x.kr/%22onclick=%22a" target="_blank" rel="noopener">a</a>')
        self.rejects("[금융상품한눈에](https", "[금융상품한눈에](https x", "링크 모양이 틀렸습니다")

    def test_inner_addresses_are_not_opened(self) -> None:
        for url in ("http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/", "http://10.0.0.1/"):
            self.assertTrue(pp.open_link(url)[0], url)

    def test_numbers(self) -> None:
        self.rejects("| 518,192 won |", "| 518,129 won |", "'기간별로 한 표에 놓으면' 표 2번째 줄", "한국어에만 518,192", "영어에만 518,129")
        self.rejects("about 13.73 million won more", "about 1.373 million won more", "영어에만 1.373 million")
        self.rejects("영어 제목: Stretching a Loan by 10 Years Costs 2.1", "영어 제목: Stretching a Loan by 10 Years Costs 2.7", "제목과 설명", "2.7")
        allowed = EXAMPLE.replace("about 13.73 million won more", "about 13.7 million won more")
        self.assertIn("숫자가 다릅니다", reasons(allowed))
        self.assertEqual(reasons(allowed.replace("확인됨:", "숫자 예외: 1,373만, 13.7 million\n확인됨:", 1)), "")

    def test_private_things(self) -> None:
        for text, what in (("me" + "@example.com", "이메일"), ("010-" + "1234-5678", "휴대전화"),
                           ("900101-" + "1234567", "주민등록번호"), ("/home/" + "me/x", "경로"), ("ghp_" + "a" * 30, "비밀 키")):
            self.rejects("## 세 줄 요약", f"{text}\n\n## 세 줄 요약", what)

    def test_dates(self) -> None:
        self.rejects("확인한 날: 2026-12-25", "확인한 날: 2026-12-10", "19일 앞")
        self.rejects("확인한 날: 2026-12-25", "확인한 날: 2026-12-30", "아직 오지 않은")
        self.rejects("## 세 줄 요약", "2027년 1월 7일(금)까지입니다.\n\n## 세 줄 요약", "요일이 틀립니다", "목요일")
        self.rejects("## The short version", "Closes Friday, January 7, 2027.\n\n## The short version", "요일이 틀립니다")
        self.rejects("## 세 줄 요약", "2월 30일\n\n## 세 줄 요약", "없는 날짜")
        self.rejects("## 세 줄 요약", "오늘(2026년 12월 28일)\n\n## 세 줄 요약", "'오늘'이라고")
        self.assertIn("올릴 시각이 지났습니다", reasons(EXAMPLE, now=AT + timedelta(days=1)))

    def test_date_year(self) -> None:
        def said(year: str | None, ko: str = "", en: str = "", title: str = "") -> str:
            text = EXAMPLE if year is None else EXAMPLE.replace("확인됨:", f"날짜 연도: {year}\n확인됨:", 1)
            text = text.replace("한국어 제목: ", f"한국어 제목: {title}", 1).replace("영어 제목: ", f"영어 제목: {title and 'Sep 13 '}", 1)
            text = text.replace("## 세 줄 요약", f"{ko}\n\n## 세 줄 요약", 1)
            return reasons(text.replace("## The short version", f"{en}\n\n## The short version", 1))

        # 2027-09-13은 월요일, 2026-09-13은 일요일
        monday = ("9월 13일(월)", "Sep 13 (Mon)")
        sunday = ("9월 13일(일)", "Sunday, September 13")
        self.assertEqual(said("2027", *monday), "")
        self.assertEqual(said("2027", *monday, title="9월 13일(월) "), "")
        self.assertEqual(said("2027", *sunday).count("요일이 틀립니다"), 2)
        self.assertIn("요일이 틀립니다", said("2027", title="9월 13일(일) "))
        # 칸이 없으면 올리는 날(2026-12-29)에서 가장 가까운 해
        self.assertEqual(said(None, *sunday), "")
        self.assertEqual(said(None, *monday).count("요일이 틀립니다"), 2)
        # 적힌 연도가 칸보다 먼저다
        self.assertEqual(said("2027", "2026년 9월 13일(일)", "Sunday, September 13, 2026"), "")
        self.assertEqual(said("2027", "2026년 9월 13일(월)", "Monday, September 13, 2026").count("요일이 틀립니다"), 2)
        # 그 해에 없는 날짜
        self.assertEqual(said(None, "2월 29일", "February 29"), "")
        self.assertEqual(said("2028", "2월 29일", "February 29"), "")
        self.assertEqual(said("2027", "2월 29일", "February 29").count("없는 날짜"), 2)
        # '오늘'은 칸이 있어도 올리는 날이다(2026-12-29는 화요일, 2027-12-29는 수요일)
        self.assertEqual(said("2027", "오늘(12월 29일 화요일)", "today (Tuesday, December 29)"), "")
        self.assertEqual(said("2027", "오늘 12월 29일(수)", "today (Wednesday, December 29)").count("요일이 틀립니다"), 2)
        self.assertIn("'오늘'이라고", said("2027", "오늘(12월 28일)", "December 28"))
        self.assertIn("'오늘'이라고", said("2027", "오늘(2027년 12월 29일)", "December 29, 2027"))
        for bad in ("", "27", "20270", "2027년", "올해", "0000", "２０２７"):
            self.assertIn("네 자리 연도", said(bad), bad)

    def test_existing_address(self) -> None:
        self.rejects("주소: loan-term-10-vs-20-years", "주소: loan-interest-repayment", "이미 있는 주소")

    def test_html_is_refused_and_escaped(self) -> None:
        self.rejects("## 세 줄 요약", "<script>alert(1)</script>\n\n## 세 줄 요약", "HTML은 쓸 수 없습니다")
        self.assertEqual(pp.inline('1 < 2 & [a<b](/x?a=1&b=2) **굵게**'),
                         '1 &lt; 2 &amp; <a href="/x?a=1&amp;b=2">a&lt;b</a> <strong>굵게</strong>')


class FeedTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "feed.xml"
        shutil.copyfile(ROOT / "feed.xml", self.path)
        self.spec = {"title": "시험 {n}", "picks": [1], "description": "A & B"}
        root = patch.object(ranking, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_pair(self) -> None:
        draft = pp.parse_draft(READY.encode())
        for rel in ("kr/index.html", "en/index.html", "sitemap.xml"):
            (self.root / rel).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / rel, self.root / rel)
        pp.add_post(draft, self.root)
        items = ET.parse(self.path).findall("channel/item")
        for item, lang in zip(items[:2], ("ko", "en"), strict=True):
            url = pp.SITE_URL + draft.url(lang)
            self.assertEqual(item.findtext("link"), url)
            self.assertEqual(item.findtext("guid"), url)
            self.assertEqual(item.findtext("pubDate"), "Tue, 29 Dec 2026 16:00:00 +0900")
            self.assertEqual(sum(x.findtext("link") == url for x in items), 1)

    def test_ranking_and_shared_feed(self) -> None:
        ranking.sync_feed("sample", self.spec, "2026-12-26T14:01:02-03:30")
        with patch.object(ranking, "RANKING_DIR", "kr/household"):
            ranking.sync_feed("sample", self.spec, AT.isoformat())
        ranking.sync_feed("sample", dict(self.spec, title="수정"), AT.isoformat())
        items = ET.parse(self.path).findall("channel/item")
        self.assertEqual(sum(x.findtext("link").endswith("/sample/") for x in items), 2)
        self.assertTrue(items[0].findtext("link").endswith("/kr/household/sample/"))
        self.assertEqual(items[0].findtext("pubDate"), "Tue, 29 Dec 2026 16:00:00 +0900")
        self.assertEqual(items[1].findtext("pubDate"), "Sat, 26 Dec 2026 14:01:02 -0330")
        self.assertEqual(items[1].findtext("title"), "수정")
        self.assertEqual(items[1].findtext("description"), "A & B")

    def test_invalid_stamp_leaves_feed_intact(self) -> None:
        before = self.path.read_bytes()
        for stamp in ("bad", "2026-12-26T16:00:00", "2026-02-30T16:00:00+09:00", "2026-12-26T16:00:00+09:60"):
            with self.assertRaises(ValueError):
                ranking.sync_feed("sample", self.spec, stamp)
            self.assertEqual(self.path.read_bytes(), before)

        ranking.sync_feed("sample", self.spec, AT.isoformat())
        broken = self.path.read_bytes().replace(b"16:00:00 +0900", b"16:00:00", 1)
        self.path.write_bytes(broken)
        with self.assertRaises(ValueError):
            ranking.sync_feed("sample", self.spec, AT.isoformat())
        self.assertEqual(self.path.read_bytes(), broken)

    def test_check_feed(self) -> None:
        rss = ET.parse(self.path)
        channel = rss.find("channel")
        item = channel.find("item")
        expected = {x.findtext("link") for x in channel.findall("item")}
        self.assertFalse(sync_site.check_feed(self.path, expected))
        self.assertTrue(sync_site.check_feed(self.path, expected - {item.findtext("link")}))
        channel.append(item)
        rss.write(self.path, encoding="utf-8")
        self.assertTrue(sync_site.check_feed(self.path, expected))
        channel.remove(item)
        item.find("pubDate").text = AT.isoformat()
        rss.write(self.path, encoding="utf-8")
        self.assertTrue(sync_site.check_feed(self.path, expected))
        self.path.write_text("<rss>")
        self.assertTrue(sync_site.check_feed(self.path, expected))


class PublishTest(unittest.TestCase):
    """임시 폴더: origin.git(로컬 원격), other(다른 사람), drafts, state"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.base = Path(tempfile.mkdtemp(prefix="publish-test-"))
        seed = cls.base / "seed"
        for rel in sh("git", "ls-files", "-co", "--exclude-standard", cwd=ROOT).splitlines():
            if (ROOT / rel).is_file():
                (seed / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / rel, seed / rel)
        sh("git", "init", "-q", "-b", "main", cwd=seed)
        cls.identify(seed)
        sh("git", "add", "-A", cwd=seed)
        sh("git", "commit", "-qm", "seed", cwd=seed)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.base)

    @staticmethod
    def identify(repo: Path) -> None:
        sh("git", "config", "user.name", "test", cwd=repo)
        sh("git", "config", "user.email", "test@users.noreply.github.com", cwd=repo)

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(dir=self.base))
        self.origin, self.other = self.dir / "origin.git", self.dir / "other"
        sh("git", "clone", "-q", "--bare", str(self.base / "seed"), str(self.origin), cwd=self.dir)
        sh("git", "clone", "-q", str(self.origin), str(self.other), cwd=self.dir)
        self.identify(self.other)
        self.drafts = self.dir / "drafts"
        self.drafts.mkdir()
        self.site_down = False
        test = self

        class Site(BaseHTTPRequestHandler):
            """로컬 원격의 main을 GitHub Pages처럼 보여 준다."""

            def do_GET(self) -> None:
                rel = self.path.split("?")[0].lstrip("/") + "index.html"
                r = subprocess.run(["git", "show", f"main:{rel}"], cwd=test.origin, capture_output=True)
                self.send_response(503 if test.site_down else 404 if r.returncode else 200)
                self.end_headers()
                self.wfile.write(r.stdout)

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def runner(self) -> pp.Runner:
        r = pp.Runner(self.drafts, self.dir / "state", str(self.origin), f"http://127.0.0.1:{self.server.server_port}",
                      wait=0.3, pause=0.1, online=False)
        if not r.repo.exists():
            r.state.mkdir()
            sh("git", "clone", "-q", "--no-checkout", str(self.origin), str(r.repo), cwd=self.dir)
            self.identify(r.repo)
        return r

    def tick(self, now: datetime) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.runner().run(now)
        return code, out.getvalue()

    def put(self, text: str = READY) -> None:
        (self.drafts / "a.md").write_text(text, encoding="utf-8")

    def commits(self) -> int:
        return int(sh("git", "rev-list", "--count", "main", cwd=self.origin))

    def status(self) -> str:
        return json.loads((self.dir / "state" / "state.json").read_text("utf-8"))["a.md"]["status"]

    def test_publish_once_on_time(self) -> None:
        self.put()
        self.assertEqual(self.tick(AT - timedelta(minutes=1)), (0, ""))
        self.assertEqual(self.commits(), 1)
        code, said = self.tick(AT)
        self.assertEqual((code, self.status()), (0, "올림"), said)
        self.assertEqual(self.commits(), 2)
        self.assertEqual(self.tick(AT + timedelta(minutes=1)), (0, ""))
        # 상태 파일이 사라지거나, 올린 직후 꺼졌어도 두 번 올리지 않는다
        (self.dir / "state" / "state.json").unlink()
        self.assertEqual(self.tick(AT + timedelta(minutes=2))[0], 0)
        # 올린 뒤 원고를 손대도 마찬가지
        self.put(READY + "\n")
        self.assertEqual(self.tick(AT + timedelta(minutes=9))[0], 0)
        self.assertEqual(self.commits(), 2)

        sh("git", "pull", "-q", cwd=self.other)
        page = (self.other / KO_URL.strip("/") / "index.html").read_text("utf-8")
        recent = (ROOT / "kr/posts/2026-12-24-loan-interest-repayment/index.html").read_text("utf-8")
        for part in ('<nav class="topic-nav"', '<aside class="trust-box"', '<p class="pair-link">', '<meta name="twitter:image"',
                     '<script defer src="/assets/page.js"></script>'):
            self.assertEqual((page.count(part), recent.count(part)), (1, 1), part)
        self.assertIn('마지막으로 확인한 날: <time datetime="2026-12-25">', page)
        feed = (self.other / "feed.xml").read_text("utf-8")
        self.assertEqual(feed.count(f"<link>{pp.SITE_URL}{KO_URL}</link>"), 1)
        self.assertIn("<loc>https://toolnow.github.io/</loc><lastmod>2026-12-29<", (self.other / "sitemap.xml").read_text("utf-8"))

    def test_someone_else_pushes_meanwhile(self) -> None:
        self.put()
        real, calls = pp.build_into, []

        def build(d, root):
            real(d, root)
            if not calls:  # 글을 만드는 사이 다른 사람이 먼저 올린다
                calls.append(1)
                (self.other / "note.txt").write_text("other")
                sh("git", "add", "-A", cwd=self.other)
                sh("git", "commit", "-qm", "other", cwd=self.other)
                sh("git", "push", "-q", cwd=self.other)

        pp.build_into = build
        try:
            code, said = self.tick(AT)
        finally:
            pp.build_into = real
        self.assertEqual(code, 0, said)
        log = sh("git", "log", "--format=%s", "main", cwd=self.origin).splitlines()
        self.assertEqual(log, ["Publish 2026-12-29-loan-term-10-vs-20-years (KR/EN)", "other", "seed"])

    def test_not_confirmed_then_confirmed(self) -> None:
        self.put(EXAMPLE)
        code, said = self.tick(AT)
        self.assertEqual(code, 1)
        self.assertIn("확인됨이 '예'가 아니라", said)
        self.assertEqual(self.tick(AT + timedelta(minutes=1)), (0, ""))
        self.put()
        self.assertEqual(self.tick(AT + timedelta(hours=1))[0], 0)
        self.assertEqual(self.commits(), 2)

    def test_too_late(self) -> None:
        self.put()
        code, said = self.tick(AT + timedelta(hours=3, minutes=1))
        self.assertEqual((code, self.commits(), self.status()), (1, 1, "늦음"))
        self.assertIn("올리지 않았습니다", said)
        self.assertEqual(self.tick(AT + timedelta(hours=4)), (0, ""))

    def test_late_but_within_three_hours(self) -> None:
        self.put()
        self.assertEqual(self.tick(AT + timedelta(hours=2, minutes=59))[0], 0)
        self.assertEqual(self.commits(), 2)

    def test_site_does_not_show_the_post(self) -> None:
        self.put()
        self.site_down = True
        code, said = self.tick(AT)
        self.assertEqual((code, self.commits(), self.status()), (1, 2, "다시 시도"))
        self.assertIn("한국어 글 안 열림(503)", said)
        self.site_down = False
        code, said = self.tick(AT + timedelta(minutes=6))
        self.assertEqual((code, self.commits(), self.status()), (0, 2, "올림"), said)

    def test_remote_is_down(self) -> None:
        self.put()
        self.runner()
        self.origin.rename(self.dir / "gone")
        self.assertEqual(self.tick(AT)[0], 1)
        (self.dir / "gone").rename(self.origin)
        self.assertEqual(self.tick(AT + timedelta(minutes=5))[0], 0)
        self.assertEqual(self.commits(), 2)

    def test_same_post_put_up_by_hand(self) -> None:
        d = pp.parse_draft(READY.encode())
        pp.build_into(d, self.other)
        sh("git", "add", "-A", cwd=self.other)
        sh("git", "commit", "-qm", "by hand", cwd=self.other)
        sh("git", "push", "-q", cwd=self.other)
        self.put()
        code, said = self.tick(AT)
        self.assertEqual((code, self.commits(), self.status()), (1, 2, "거절"))
        self.assertIn("이미 있는 주소", said)

    def test_failed_build_leaves_no_trace(self) -> None:
        feed = self.other / "feed.xml"
        feed.write_text("<rss></rss>")
        sh("git", "commit", "-qam", "broken feed", cwd=self.other)
        with self.assertRaises(RuntimeError):
            pp.build_into(pp.parse_draft(READY.encode()), self.other)
        self.assertEqual(sh("git", "status", "--porcelain", cwd=self.other), "")


if __name__ == "__main__":
    unittest.main()
