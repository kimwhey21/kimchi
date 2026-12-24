"""scripts.phrase_size — 검색되는 말의 경쟁 글 수·띠·순위. 바깥 호출은 전부 가짜로 막는다."""
import datetime as dt
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from scripts import phrase_size as ps


def setUpModule():
    """옛 방법 시험은 바꾸는 날(SWITCH)이 지난 뒤에도 옛 방법으로 돈다. 새 방법은 RenewedTest가 본다."""
    p = mock.patch.object(ps, "SWITCH", dt.date.max)
    p.start()
    unittest.addModuleCleanup(p.stop)


def _posts(n, start=0, title="남의 글", who="someone"):
    return [{"title": title, "link": f"https://blog.naver.com/{who}/{start + i}", "bloggerlink": f"blog.naver.com/{who}"} for i in range(n)]


class _Resp:
    def __init__(self, body): self._b = json.dumps(body).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


NOW = dt.datetime(2026, 11, 14, 3, 0, tzinfo=dt.timezone.utc)   # 한국 시간 11월 14일 낮 12시


def _fake(totals=None, pages=None, tool=None, trend=None, news=None, docs=None):
    """블로그 검색: query → total, (query, start) → items. 키워드 도구: tool = [(relKeyword, pc, mobile)].
    검색어 트렌드: trend = {말: {기간: 비율}}. 뉴스: news = {말: ([몇 시간 전, …], 전체 건수)}. 웹문서: docs = {말: [(주소, 제목)]}."""
    def opener(req, timeout=0):
        from email.utils import format_datetime
        from urllib.parse import parse_qs, urlparse
        u = urlparse(req.full_url)
        if u.path == "/search-trend/v1/search":
            assert req.get_header("X-ncp-apigw-api-key-id") == "id" and req.get_header("Content-type") == "application/json"
            body = json.loads(req.data)
            assert 1 <= len(body["keywordGroups"]) <= 5
            return _Resp({"results": [{"title": g["groupName"], "data": [{"period": k, "ratio": v} for k, v in (trend or {}).get(g["groupName"], {}).items()]}
                                      for g in body["keywordGroups"]]})
        if u.path in ("/search/v1/news", "/search/v1/webkr"):
            assert req.get_header("X-ncp-apigw-api-key-id") == "nid" and req.get_header("X-ncp-apigw-api-key") == "nsec"
            query = parse_qs(u.query)["query"][0]
            if u.path.endswith("webkr"):
                return _Resp({"items": [{"link": link, "title": title, "description": "설명"} for link, title in (docs or {}).get(query, [])]})
            hours, total = (news or {}).get(query, ([], 0))
            return _Resp({"total": total, "items": [{"title": f"<b>{query}</b> 기사 {i}", "originallink": f"https://www.press{i}.co.kr/a", "link": "https://n.news.naver.com/x",
                                                    "pubDate": format_datetime(NOW - dt.timedelta(hours=h))} for i, h in enumerate(hours)]})
        if u.netloc == "api.searchad.naver.com":
            assert u.path == "/keywordstool" and req.get_header("X-customer") == "cust" and req.get_header("X-api-key") == "lic"
            assert req.get_header("X-signature") and req.get_header("X-timestamp")
            return _Resp({"keywordList": [{"relKeyword": k, "monthlyPcQcCnt": pc, "monthlyMobileQcCnt": mo} for k, pc, mo in (tool or [])]})
        q = parse_qs(u.query)
        query, start = q["query"][0], int(q["start"][0])
        assert req.get_header("X-ncp-apigw-api-key-id") == "id" and req.get_header("X-ncp-apigw-api-key") == "sec"
        return _Resp({"total": (totals or {}).get(query, 0), "items": (pages or {}).get((query, start), [])})
    return opener


class PhraseSizeTest(unittest.TestCase):
    def test_band_thresholds(self):
        self.assertEqual([ps.band(n) for n in (0, ps.NARROW, ps.NARROW + 1, ps.MIDDLE, ps.MIDDLE + 1)],
                         ["좁음", "좁음", "보통", "보통", "넓음"])

    def test_no_keys_is_loud_not_silent(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")):
            with self.assertRaises(ps.NoKeys):
                ps.load_keys()
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(ps.main(["아무 말"]), 2)
            self.assertIn("NAVER_CLIENT_ID", err.getvalue())

    AD = {"NAVER_CLIENT_ID": "id", "NAVER_CLIENT_SECRET": "sec", "SEARCHAD_CUSTOMER_ID": "cust", "SEARCHAD_API_KEY": "lic", "SEARCHAD_SECRET": "c2VjcmV0"}

    def _run(self, argv, **fake):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.AD, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", _fake(**fake)), mock.patch.object(ps.time, "sleep", lambda s: None), \
                redirect_stdout(out), redirect_stderr(err):
            rc = ps.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_pick_prefers_narrow_band_with_most_searches(self):
        """좁음 띠에서 검색 수가 가장 많은 말. 검색이 많아도 넓음은 안 고르고, 좁음에 있으면 보통의 큰 말도 안 고른다."""
        rc, out, _ = self._run(["큰 말", "중간 말", "좁은 말", "sk 좁은 말", "아무도 안 찾는 말"],
                               totals={"큰 말": 900_000, "중간 말": 40_000, "좁은 말": 9_000, "sk 좁은 말": 5_000, "아무도 안 찾는 말": 30},
                               tool=[("큰말", 9000, 30000), ("중간말", 20000, 90000), ("좁은말", 60, 220), ("SK좁은말", 700, 3000), ("아무도안찾는말", "< 10", "< 10")])
        self.assertEqual(rc, 0)
        self.assertIn("→ 고를 말: sk 좁은 말 (월 검색 3,700회 · 경쟁 글 5,000편 · 좁음)", out)
        self.assertTrue(out.splitlines()[0].startswith("좁음") and out.splitlines()[-2].startswith("넓음"))
        for secret in ("lic", "c2VjcmV0", "cust"):
            self.assertNotIn(secret, out)

    def test_pick_falls_back_to_middle_band(self):
        rc, out, _ = self._run(["중간 말", "조용한 말"], totals={"중간 말": 40_000, "조용한 말": 100}, tool=[("중간말", 100, 400), ("조용한말", "< 10", 20)])
        self.assertIn("→ 고를 말: 중간 말", out)

    def test_no_pick_when_only_wide_or_unsearched(self):
        rc, out, _ = self._run(["큰 말", "조용한 말"], totals={"큰 말": 900_000, "조용한 말": 100}, tool=[("큰말", 9000, 30000), ("조용한말", "< 10", 20)])
        self.assertIn("→ 고를 말이 없습니다", out)

    def test_without_ad_keys_says_volume_was_not_measured(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"NAVER_CLIENT_ID": "id", "NAVER_CLIENT_SECRET": "sec"}, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", _fake(totals={"좁힌 말": 1_200})), redirect_stdout(out):
            self.assertEqual(ps.main(["좁힌 말"]), 0)
        self.assertIn("월 검색 수는 재지 못했습니다", out.getvalue())
        self.assertIn("→ 좁은 말: 좁힌 말", out.getvalue())

    def test_related_lists_seed_words_by_volume(self):
        rc, out, _ = self._run(["--related", "연금저축 공제"], totals={"연금저축한도": 8_000, "연금저축": 1_000_000},
                               tool=[("연금저축", 6000, 20000), ("연금저축한도", 300, 900), ("전혀다른말", 5000, 5000), ("공제작은말", 10, 20)])
        self.assertEqual(rc, 0)
        self.assertIn("연금저축한도", out); self.assertNotIn("전혀다른말", out); self.assertNotIn("공제작은말", out)
        self.assertIn("→ 고를 말: 연금저축한도", out)

    def test_related_says_when_the_tool_has_no_relations_for_a_news_word(self):
        """검색광고 도구는 광고가 붙지 않는 말(뉴스로 뜬 말)에 넣은 말 하나만 준다 — 조용히 그 말만 재지 않고 --variants로 보낸다."""
        rc, out, _ = self._run(["--related", "증안펀드"], totals={"증안펀드": 20_000}, tool=[("증안펀드", 47200, 124100)])
        self.assertEqual(rc, 0)
        self.assertIn("연관어를 주지 않습니다", out)
        self.assertIn('--variants "증안펀드"', out)
        rc, out, _ = self._run(["--related", "연금저축 공제"], totals={"연금저축한도": 8_000},
                               tool=[("연금저축", 6000, 20000), ("연금저축한도", 300, 900)])
        self.assertNotIn("연관어를 주지 않습니다", out)

    def test_variants_finds_other_spellings_actually_used(self):
        """같은 뜻 다른 표기: 줄임말·다른 이름(증안기금·증시안정기금), 토씨는 떼고, 한 번만 나온 꼴은 버리고, 넣은 말 자체는 빼다."""
        texts = ["증안펀드 가동되나? 증안기금 규모와 투입 시기", "증안기금이 다시 나온다", "증안펀드는 증시안정기금 투입과 같다",
                 "증시안정기금 투입 소식", "증안펀드란 무엇일까", "증안펀드가 주목받는다", "증권사 실적", "증권사 전망", "증안폰드 오타"]
        got = [r["phrase"] for r in ps.variant_candidates("증안펀드", texts)]
        self.assertEqual(got[:2], ["증안기금", "증시안정기금"])
        self.assertNotIn("증안펀드", got); self.assertNotIn("증권사", got); self.assertNotIn("증안폰드", got)
        self.assertFalse(any(g.startswith("증안펀드") for g in got))
        two = ps.variant_candidates("적대적 인수합병", ["적대적 M&A 사례", "적대적 M&A는 왜", "적대적 인수합병 방어", "적대적 관계 정리", "적대적 관계"])
        self.assertEqual(two[0]["phrase"], "적대적 M&A")
        self.assertNotIn("적대적 관계", [r["phrase"] for r in two])
        sub = ps.variant_candidates("손정의 SK하이닉스", ["손정의, 하이닉스 인수 검토", "손정의 하이닉스 통째로", "손정의 SK하이닉스 인수"])
        self.assertEqual(sub[0]["phrase"], "손정의 하이닉스")

    def test_variants_mode_measures_seed_and_spellings_together(self):
        items = [{"title": t, "description": ""} for t in ("증안기금 규모", "증안기금이 다시", "증안펀드 가동")]
        rc, out, _ = self._run(["--variants", "증안펀드"], totals={"증안펀드": 20_000, "증안기금": 4_400},
                               pages={("증안펀드", 1): items}, tool=[("증안펀드", 47200, 124100), ("증안기금", 4310, 12100)])
        self.assertEqual(rc, 0)
        self.assertIn("같은 뜻인지 보기 문장으로 확인하고", out)
        self.assertIn("보기: 증안기금 규모", out)
        self.assertIn("→ 고를 말: 증안기금 (월 검색 16,410회 · 경쟁 글 4,400편 · 좁음)", out)
        rc, out, _ = self._run(["--variants", "외로운 말"], totals={"외로운 말": 100}, tool=[("외로운말", 100, 100)])
        self.assertIn("두 번 이상 나오지 않았습니다", out)

    def test_aimed_phrase_reads_both_places(self):
        """노린 말은 `ko.search_phrase`가 정한 자리지만 원고 맨 위에 적혀도 순위를 잰다(빈칸으로 읽혀 기록이 빠졌다)."""
        self.assertEqual(ps.aimed_phrase({"ko": {"search_phrase": " 배당 역송금 "}}), "배당 역송금")
        self.assertEqual(ps.aimed_phrase({"search_phrase": "자사주 취득 한도", "ko": {}}), "자사주 취득 한도")
        self.assertEqual(ps.aimed_phrase({"search_phrase": "밖", "ko": {"search_phrase": "안"}}), "안")
        self.assertEqual(ps.aimed_phrase({"ko": {"search_phrase": ""}}), "")

    def test_related_needs_ad_keys(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"NAVER_CLIENT_ID": "id", "NAVER_CLIENT_SECRET": "sec"}, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), redirect_stderr(err):
            self.assertEqual(ps.main(["--related", "씨앗"]), 2)
        self.assertIn("SEARCHAD", err.getvalue())

    def test_main_sorts_narrow_first_and_never_prints_keys(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"NAVER_CLIENT_ID": "id", "NAVER_CLIENT_SECRET": "sec"}, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", _fake(totals={"넓은 말": 900_000, "좁힌 말": 1_200})), redirect_stdout(out):
            self.assertEqual(ps.main(["넓은 말", "좁힌 말"]), 0)
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("좁음") and "좁힌 말" in lines[0])
        self.assertTrue(lines[1].startswith("넓음"))
        self.assertIn("→ 좁은 말: 좁힌 말", lines[-1])
        self.assertNotIn("sec", out.getvalue())

    def test_main_says_so_when_nothing_is_narrow(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"NAVER_CLIENT_ID": "id", "NAVER_CLIENT_SECRET": "sec"}, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", _fake(totals={"큰 말": 500_000})), redirect_stdout(out):
            ps.main(["큰 말"])
        self.assertIn("좁은 말이 없습니다", out.getvalue())

    def test_failed_phrase_is_counted_not_swallowed(self):
        def boom(req, timeout=0):
            raise ps.urllib.error.URLError("down")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"NAVER_CLIENT_ID": "id", "NAVER_CLIENT_SECRET": "sec"}, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", boom), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(ps.main(["말"]), 3)
        self.assertIn("받지 못했습니다: 말", err.getvalue())

    def test_rank_finds_blog_on_second_page(self):
        mine = [{"title": "<b>우리</b> 글", "link": "https://blog.naver.com/ourblog/22", "bloggerlink": "blog.naver.com/ourblog"}]
        with mock.patch.object(ps.urllib.request, "urlopen", _fake(totals={"말": 500}, pages={("말", 1): _posts(ps.PAGE), ("말", ps.PAGE + 1): _posts(6, ps.PAGE) + mine})), \
                mock.patch.object(ps.time, "sleep", lambda s: None):
            r = ps.rank("말", r"blog\.naver\.com/ourblog(/|$)", keys=("id", "sec"))
        self.assertEqual((r["rank"], r["title"], r["band"]), (ps.PAGE + 7, "우리 글", "좁음"))

    def test_never_asks_for_more_than_a_page(self):
        """100건을 한 번에 받으면 순위가 30씩 틀린다 — 쪽 크기를 넘겨 부르지 않는다."""
        seen = []
        def opener(req, timeout=0):
            from urllib.parse import parse_qs, urlparse
            seen.append(int(parse_qs(urlparse(req.full_url).query)["display"][0]))
            return _Resp({"total": 5, "items": []})
        with mock.patch.object(ps.urllib.request, "urlopen", opener):
            ps.rank("말", "x", keys=("id", "sec")); ps.size("말", keys=("id", "sec"))
        self.assertLessEqual(max(seen), 20)
        self.assertEqual(ps.PAGE, 20)

    def test_rank_skips_the_posts_naver_repeats_after_seventy(self):
        """네이버는 서로 다른 글을 70편쯤만 주고 그 뒤 쪽은 51~70번째를 되풀이한다 — 되풀이된 글을 빼야 61~70위가 맞게 적힌다."""
        listing = _posts(64) + _posts(1, 900, "우리 글", "ourblog") + _posts(5, 64)
        pages = {("말", 1): listing[:20], ("말", 21): listing[20:40], ("말", 41): listing[40:60], **{("말", st): listing[50:70] for st in range(61, 182, 20)}}
        calls = []
        fake = _fake(totals={"말": 500}, pages=pages)
        with mock.patch.object(ps.urllib.request, "urlopen", lambda req, timeout=0: calls.append(1) or fake(req, timeout)), \
                mock.patch.object(ps.time, "sleep", lambda s: None):
            r = ps.rank("말", r"blog\.naver\.com/ourblog(/|$)", depth=120, keys=("id", "sec"))
        self.assertEqual((r["rank"], len(calls)), (65, 4))

    def test_rank_none_when_not_within_depth(self):
        with mock.patch.object(ps.urllib.request, "urlopen", _fake(totals={"말": 90_000}, pages={("말", s): _posts(ps.PAGE, s) for s in range(1, 182, ps.PAGE)})), \
                mock.patch.object(ps.time, "sleep", lambda s: None):
            r = ps.rank("말", r"blog\.naver\.com/ourblog(/|$)", keys=("id", "sec"))
        self.assertIsNone(r["rank"])
        self.assertEqual(r["band"], "넓음")


class _Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


class TimingTest(unittest.TestCase):
    """때를 재는 값(2026-11-14): 기사 24시간·검색 추세·제철. 바깥 호출은 전부 가짜다."""
    ENV = {**PhraseSizeTest.AD, "NAVER_NEWS_CLIENT_ID": "nid", "NAVER_NEWS_CLIENT_SECRET": "nsec"}

    def _run(self, argv, env=None, **fake):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or self.ENV, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", _fake(**fake)), mock.patch.object(ps.time, "sleep", lambda s: None), \
                mock.patch.object(ps.dt, "datetime", _Clock), redirect_stdout(out), redirect_stderr(err):
            rc = ps.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_new_event_phrase_is_picked_by_news_when_volume_is_not_there_yet(self):
        """오늘 처음 뜬 이름+사건은 월 검색이 0으로 나온다 — 24시간 기사가 몰렸으면 고른다. 늘 기사가 많은 흔한 말은 아니다."""
        rc, out, err = self._run(["새 사건 이름", "흔한 말", "조용한 말"], totals={"새 사건 이름": 900, "흔한 말": 3_000, "조용한 말": 50},
                                 tool=[("새사건이름", "< 10", "< 10"), ("흔한말", 20, 40), ("조용한말", "< 10", "< 10")],
                                 news={"새 사건 이름": ([1] * 30 + [40] * 20, 1_200), "흔한 말": ([2] * 48 + [30] * 52, 250_000), "조용한 말": ([300], 80)})
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("→ 고를 말: 새 사건 이름 (새로 뜬 말 — 월 검색은 아직 안 잡혔고 지난 24시간 기사 30건 · 경쟁 글 900편 · 좁음)", out)
        self.assertIn("기사 24시간   30건", out)
        self.assertEqual(sum("기사 몰림" in line for line in out.splitlines()), 1)

    def test_measured_volume_still_wins_over_news(self):
        rc, out, _ = self._run(["찾는 말", "기사만 많은 말"], totals={"찾는 말": 5_000, "기사만 많은 말": 800},
                               tool=[("찾는말", 300, 900), ("기사만많은말", "< 10", 20)], news={"기사만 많은 말": ([1] * 40, 500)})
        self.assertIn("→ 고를 말: 찾는 말 (월 검색 1,200회", out)

    def test_news_cap_prints_as_more_than(self):
        rc, out, _ = self._run(["큰 사건"], totals={"큰 사건": 100}, tool=[("큰사건", 5000, 9000)], news={"큰 사건": ([1] * ps.NEWS_CAP, 3_000)})
        self.assertIn(f"기사 24시간 {ps.NEWS_CAP}+건", out)

    def test_without_news_keys_still_picks_and_says_so(self):
        rc, out, err = self._run(["찾는 말"], env=PhraseSizeTest.AD, totals={"찾는 말": 5_000}, tool=[("찾는말", 300, 900)])
        self.assertEqual(rc, 0)
        self.assertIn("→ 고를 말: 찾는 말", out)
        self.assertIn("기사 수는 재지 못했습니다", err)
        self.assertTrue(out.splitlines()[-1].startswith("→"))

    def test_surge_is_yesterday_over_the_fourteen_days_before(self):
        today = dt.date(2026, 11, 14)
        flat = {(today - dt.timedelta(days=i)).isoformat(): 2.0 for i in range(2, 17)}
        self.assertEqual(ps.surge({**flat, "2026-11-13": 6.0}, today), 3.0)
        self.assertEqual(ps.surge(flat, today), 1.0)                       # 새벽이라 어제 값이 아직 없으면 그제 값으로
        self.assertIsNone(ps.surge({"2026-11-01": 5.0}, today))            # 요즘 검색이 없다
        self.assertEqual(ps.surge({"2026-11-13": 4.0}, today), 99.0)       # 전에 없던 말

    def test_rising_needs_enough_searchers_or_a_news_burst(self):
        self.assertFalse(ps.is_rising({"surge": 28.0, "searches": 100}))    # 하루 서너 번 찾는 말의 배수는 우연이다
        self.assertTrue(ps.is_rising({"surge": 2.0, "searches": 5_000}))
        self.assertTrue(ps.is_rising({"surge": 5.8, "searches": 20, "news24": 27, "news_total": 900}))

    def test_trend_groups_five_per_call_and_joins_spaced_and_unspaced(self):
        bodies = []
        def opener(req, timeout=0):
            bodies.append(json.loads(req.data))
            return _Resp({"results": [{"title": g["groupName"], "data": [{"period": "2026-11-13", "ratio": 1.5}]} for g in bodies[-1]["keywordGroups"]]})
        with mock.patch.object(ps.urllib.request, "urlopen", opener), mock.patch.object(ps.time, "sleep", lambda s: None):
            got = ps.trend([f"말 {i}" for i in range(7)], ("id", "sec"), dt.date(2026, 10, 25), dt.date(2026, 11, 14))
        self.assertEqual([len(b["keywordGroups"]) for b in bodies], [5, 2])
        self.assertEqual(bodies[0]["keywordGroups"][0]["keywords"], ["말 0", "말0"])
        self.assertEqual(got["말 6"], {"2026-11-13": 1.5})

    def _trend_with(self, codes):
        """검색어 트렌드가 codes 차례로 답한다(숫자면 그 HTTP 오류, None이면 받음). (결과 또는 예외, 물은 수, 쉰 초들)"""
        calls, waits = [], []
        def opener(req, timeout=0):
            code = codes[len(calls)]; calls.append(code)
            if code is not None:
                raise ps.urllib.error.HTTPError(req.full_url, code, "Bad Request", {}, io.BytesIO(b'{"errorMessage":"why"}'))
            return _Resp({"results": [{"title": "말", "data": [{"period": "2026-11-13", "ratio": 2.0}]}]})
        ps.TREND_RETRIED.clear()
        with mock.patch.object(ps.urllib.request, "urlopen", opener), mock.patch.object(ps.time, "sleep", waits.append):
            try:
                got = ps.trend(["말"], ("id", "sec"), dt.date(2026, 10, 25), dt.date(2026, 11, 14))
            except ps.urllib.error.URLError as e:
                got = e
        return got, len(calls), [w for w in waits if w >= 1]

    def test_trend_asks_again_after_a_momentary_rejection_and_says_so(self):
        got, n, waits = self._trend_with([400, None])
        self.assertEqual(got, {"말": {"2026-11-13": 2.0}})
        self.assertEqual((n, waits), (2, [1.0]))
        self.assertEqual(ps.TREND_RETRIED, ["말"])
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(ps._report([]), 0)                      # 받았으니 실패는 아니다
        self.assertIn("다시 물어 받았습니다 — 말", err.getvalue())

    def test_trend_gives_up_after_three_asks_with_naver_reason(self):
        got, n, waits = self._trend_with([400, 429, 400])
        self.assertIsInstance(got, ps.urllib.error.URLError)
        self.assertIn("HTTP 400", str(got)); self.assertIn("why", str(got))
        self.assertEqual((n, waits), (3, [1.0, 3.0]))
        self.assertIn(type(got), ps.NET_ERRORS)                      # timing이 잡아 '못 받음'으로 센다
        got, n, _ = self._trend_with([401])                          # 열쇠 문제는 다시 묻지 않는다
        self.assertEqual(n, 1); self.assertIn("HTTP 401", str(got))
        ps.TREND_RETRIED.clear()

    def test_in_season_needs_a_real_peak_near_now(self):
        dec_peak = {m: 5.0 for m in range(1, 13)} | {12: 100.0, 1: 60.0}
        self.assertTrue(ps.in_season(dec_peak, dt.date(2026, 11, 14)))      # 다음 달이 꼭대기
        self.assertTrue(ps.in_season(dec_peak, dt.date(2026, 12, 3)))
        self.assertFalse(ps.in_season(dec_peak, dt.date(2026, 6, 1)))
        self.assertFalse(ps.in_season({m: 90.0 for m in range(1, 13)} | {11: 100.0}, dt.date(2026, 11, 14)))   # 일 년 내내 비슷하면 제철이 없다
        self.assertFalse(ps.in_season({}, dt.date(2026, 11, 14)))

    def test_seasons_asks_for_the_last_twelve_full_months(self):
        seen = {}
        def opener(req, timeout=0):
            seen.update(json.loads(req.data))
            return _Resp({"results": [{"title": "배당락일", "data": [{"period": "2025-12-01", "ratio": 100}, {"period": "2026-10-01", "ratio": 3}]}]})
        with mock.patch.object(ps.urllib.request, "urlopen", opener), mock.patch.object(ps.time, "sleep", lambda s: None):
            got = ps.seasons(["배당락일"], ("id", "sec"), dt.date(2026, 11, 14))
        self.assertEqual((seen["startDate"], seen["endDate"], seen["timeUnit"]), ("2025-11-01", "2026-10-31", "month"))
        self.assertEqual(got["배당락일"], {12: 100.0, 10: 3.0})

    def test_news_mode_lists_latest_and_needs_news_keys(self):
        rc, out, _ = self._run(["--news", "어떤 사건"], news={"어떤 사건": ([2, 5, 30], 77)})
        self.assertEqual(rc, 0)
        self.assertIn("어떤 사건: 지난 24시간 기사 2건 (전체 77건)", out)
        self.assertIn("press0.co.kr", out); self.assertIn("어떤 사건 기사 0", out); self.assertNotIn("<b>", out)
        rc, out, err = self._run(["--news", "어떤 사건"], env=PhraseSizeTest.AD)
        self.assertEqual(rc, 2)
        self.assertIn("NAVER_NEWS_CLIENT_ID", err)

    def test_official_mode_keeps_only_official_hosts(self):
        rc, out, _ = self._run(["--official", "연금저축 세액공제"], docs={"연금저축 세액공제": [
            ("https://www.nts.go.kr/a", "연금계좌 <b>세액공제</b> 안내"), ("https://blog.naver.com/x/1", "블로그 글"), ("https://www.hankyung.com/a", "기사"),
            ("https://open.krx.co.kr/b", "거래소"), ("https://www.fss.or.kr/c", "금감원"), ("https://notfss.or.kr.evil.com/d", "가짜")]})
        self.assertEqual(rc, 0)
        for host in ("nts.go.kr", "open.krx.co.kr", "fss.or.kr"):
            self.assertIn(host + "  ", out)
        for bad in ("blog.naver.com", "hankyung", "evil.com", "<b>"):
            self.assertNotIn(bad, out)

    def test_timing_failure_is_reported_but_does_not_block_the_pick(self):
        base = _fake(totals={"찾는 말": 5_000}, tool=[("찾는말", 300, 900)])
        def opener(req, timeout=0):
            if "/search/v1/news" in req.full_url or "/search-trend/" in req.full_url:
                raise ps.urllib.error.URLError("down")
            return base(req, timeout)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.ENV, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps.urllib.request, "urlopen", opener), mock.patch.object(ps.time, "sleep", lambda s: None), redirect_stdout(out), redirect_stderr(err):
            rc = ps.main(["찾는 말"])
        self.assertEqual(rc, 3)
        self.assertIn("→ 고를 말: 찾는 말", out.getvalue())
        self.assertIn("기사 수: 찾는 말", err.getvalue()); self.assertIn("검색 추세", err.getvalue())

    def test_guide_topics_reads_the_routine_list(self):
        """가이드 지시문의 주제 줄 꼴이 바뀌면 `--guide`가 빈 목록으로 조용히 돌지 않게 — 실제 지시문에서 쉰 개 넘게 읽혀야 한다."""
        topics = ps.guide_topics()
        self.assertGreater(len(topics), 50)
        self.assertEqual(len({t["slug"] for t in topics}), len(topics))
        self.assertTrue(all(t["group"] and t["phrase"] for t in topics))

    def test_guide_topics_marks_first_groups(self):
        """머리줄 끝의 (먼저)는 그 갈래에만 걸리고 다음 갈래로 새지 않는다."""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            doc = ps.Path(d) / "g.md"
            doc.write_text("**K. 누구나** (먼저)\n- `k-one` — 돈 (돈 말)\n**A. 세금** — 갈래\n- `a-one` — 세금 (세금 말)\n", encoding="utf-8")
            self.assertEqual([(t["slug"], t["first"]) for t in ps.guide_topics(doc)], [("k-one", True), ("a-one", False)])

    def test_official_covers_social_insurance_sites(self):
        for host in ("www.nhis.or.kr", "nps.or.kr", "www.comwel.or.kr", "www.nts.go.kr"):
            self.assertTrue(ps.OFFICIAL.search(host), host)
        self.assertFalse(ps.OFFICIAL.search("blog-nhis.or.kr"))

    def test_guide_orders_rising_then_in_season_then_the_rest(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            doc = ps.Path(d) / "g.md"
            doc.write_text("**A. 세금**\n- `written-one` — 이미 쓴 것 (쓴 말)\n- `plain-one` — 평범한 것 (평범한 말)\n"
                           "**C. 거래 규칙**\n- `season-one` — 제철인 것 (제철 말)\n- `hot-one` — 뜨는 것 (뜨는 말)\n"
                           "**K. 누구나 걸리는 돈** (먼저)\n- `first-one` — 먼저 쓸 것 (먼저 말)\n", encoding="utf-8")
            (ps.Path(d) / "ko_written-one.json").write_text("{}", encoding="utf-8")
            months = lambda peak: {f"{2025 + (m < 11)}-{m:02d}-01": (100.0 if m == peak else 5.0) for m in range(1, 13)}   # noqa: E731
            days = {(dt.date(2026, 11, 14) - dt.timedelta(days=i)).isoformat(): 1.0 for i in range(2, 16)}
            def trend_for(body_unit_month):
                return ({"쓴 말": months(12), "평범한 말": months(6), "제철 말": months(12), "뜨는 말": months(6), "먼저 말": months(6)} if body_unit_month
                        else {"평범한 말": {**days, "2026-11-13": 1.0}, "제철 말": {**days, "2026-11-13": 1.0}, "뜨는 말": {**days, "2026-11-13": 4.0}, "먼저 말": {**days, "2026-11-13": 1.0}})
            daily, monthly = _fake(trend=trend_for(False)), _fake(trend=trend_for(True))
            base = _fake(totals={"평범한 말": 2_000, "제철 말": 80_000, "뜨는 말": 90_000, "먼저 말": 95_000},
                         tool=[("쓴말", 500, 500), ("평범한말", 900, 900), ("제철말", 700, 700), ("뜨는말", 800, 800), ("먼저말", 100, 100)], news={})
            def opener(req, timeout=0):
                if "/search-trend/" in req.full_url:
                    return (monthly if json.loads(req.data)["timeUnit"] == "month" else daily)(req, timeout)
                return base(req, timeout)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, self.ENV, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                    mock.patch.object(ps, "GUIDE_DOC", doc), mock.patch.object(ps, "GUIDES", ps.Path(d)), \
                    mock.patch.object(ps.urllib.request, "urlopen", opener), mock.patch.object(ps.time, "sleep", lambda s: None), \
                    mock.patch.object(ps.dt, "datetime", _Clock), redirect_stdout(out), redirect_stderr(err):
                rc = ps.main(["--guide"])
        self.assertEqual((rc, err.getvalue()), (0, ""))
        lines = out.getvalue().splitlines()
        self.assertIn("남은 주제 4개", lines[0])
        self.assertEqual([line.rsplit("→ ", 1)[1] for line in lines[1:5]], ["first-one", "hot-one", "season-one", "plain-one"])
        self.assertTrue(lines[1].startswith("K 먼저"))
        self.assertIn("검색 뜨는 중", lines[2]); self.assertTrue(lines[3].startswith("C 제철"))
        self.assertIn("이미 쓴 주제 가운데 지금이 제철인 것", lines[5]); self.assertIn("쓴 말(12월)", lines[5])


class RenewedTest(unittest.TestCase):
    """SWITCH 날부터의 방법. 가짜 네이버가 2027-01-25의 제한을 그대로 건다 — 넘는 요청이 하나라도 나가면 실패한다."""

    def _run(self, argv, blog=None, news=None, tool=None, docs=None, days=0):
        """blog = {말: [제목, …]}(관련도순), news = {말: [몇 시간 전, …]}(관련도순)."""
        from email.utils import format_datetime
        from urllib.parse import parse_qs, urlparse
        base = _fake(tool=tool)
        def opener(req, timeout=0):
            u = urlparse(req.full_url)
            if not u.path.startswith("/search/v1/"):
                return base(req, timeout)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            assert int(q["display"]) <= 20 and int(q["start"]) <= 181 and q.get("sort") != "date", q
            a, b = int(q["start"]) - 1, int(q["start"]) - 1 + int(q["display"])
            if u.path.endswith("blog"):
                rows = [{"title": t, "link": f"https://blog.naver.com/x/{i}"} for i, t in enumerate((blog or {}).get(q["query"], []))]
            elif u.path.endswith("news"):
                rows = [{"title": f"기사 {i}", "originallink": f"https://www.press{i}.co.kr/a", "pubDate": format_datetime(NOW - dt.timedelta(hours=h))}
                        for i, h in enumerate((news or {}).get(q["query"], []))]
            else:
                rows = [{"title": t, "link": link, "description": ""} for link, t in (docs or {}).get(q["query"], [])]
            return _Resp({"total": min(len(rows) * 1000, 200), "items": rows[a:b]})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, TimingTest.ENV, clear=True), mock.patch.object(ps, "KEY_FILE", ps.Path("/nonexistent/x.env")), \
                mock.patch.object(ps, "SWITCH", dt.date(2026, 11, 14) + dt.timedelta(days=days)), \
                mock.patch.object(ps.urllib.request, "urlopen", opener), mock.patch.object(ps.time, "sleep", lambda s: None), \
                mock.patch.object(ps.dt, "datetime", _Clock), redirect_stdout(out), redirect_stderr(err):
            rc = ps.main(argv)
        return rc, out.getvalue(), err.getvalue()

    BLOG = {"큰 말": ["큰 말 풀이"] * 70, "중간 말": ["중간 말"] * 20 + ["딴 글"] * 50, "좁은 말": ["말이 좁은 이유"] * 5 + ["딴 글"] * 65}
    TOOL = [("큰말", 9000, 30000), ("중간말", 2000, 9000), ("좁은말", 60, 220)]

    def test_capped_total_does_not_make_every_phrase_narrow(self):
        """전체 건수가 모두 200으로 와도 넓은 말은 넓음이다 — 이 공지에서 가장 조용히 틀릴 곳."""
        rc, out, err = self._run(["큰 말", "중간 말", "좁은 말"], blog=self.BLOG, tool=self.TOOL)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual([line[:2] for line in out.splitlines()[:3]], ["좁음", "보통", "넓음"])
        self.assertIn("→ 고를 말: 좁은 말 (월 검색 280회 · 제목 경쟁 5/40편 · 좁음)", out)
        self.assertNotIn("200편", out)

    def test_day_before_the_switch_still_uses_the_old_way(self):
        with self.assertRaises(AssertionError):     # 옛 방법은 최신순 100건을 부른다 — 그래서 SWITCH가 1월 25일보다 앞이어야 한다
            self._run(["좁은 말"], blog=self.BLOG, tool=self.TOOL, days=1)

    def test_switch_is_before_naver_closes_the_old_values(self):
        import re
        real = re.search(r"^SWITCH = dt\.date\((\d+), (\d+), (\d+)\)", ps.Path(ps.__file__).read_text(encoding="utf-8"), re.M)
        self.assertLess(dt.date(*map(int, real.groups())), dt.date(2027, 1, 25))

    def test_news_marks_from_relevance_order(self):
        blog = {k: ["딴 글"] * 70 for k in ("뜬 말", "넘친 말", "잠잠한 말")} | {"흔한 말": ["흔한 말"] * 70}
        news = {"뜬 말": [1] * 9 + [50] * 91, "넘친 말": [1] * 30 + [50] * 70, "잠잠한 말": [1] * 3 + [900] * 97, "흔한 말": [1] * 12 + [50] * 88}
        rc, out, _ = self._run(list(blog), blog=blog, news=news, tool=[("없는말", 1, 1)])
        line = {k: next(x for x in out.splitlines() if x.endswith("  " + k)) for k in blog}
        self.assertIn("기사 24시간   9/100건", line["뜬 말"]); self.assertIn("기사 몰림", line["뜬 말"]); self.assertNotIn("기사 넘침", line["뜬 말"])
        self.assertIn("기사 넘침", line["넘친 말"])
        self.assertNotIn("기사 몰림", line["잠잠한 말"]); self.assertNotIn("기사 몰림", line["흔한 말"])

    def test_every_mode_stays_inside_the_limits(self):
        rc, out, _ = self._run(["--news", "뜬 말"], news={"뜬 말": [30, 2, 5]})
        self.assertEqual(rc, 0)
        self.assertIn("지난 24시간 기사 2건 (관련도순 3건 가운데)", out)
        self.assertLess(out.index("press1.co.kr"), out.index("press2.co.kr"))       # 시간순으로 다시 세운다
        rc, out, _ = self._run(["--official", "말"], docs={"말": [(f"https://a{i}.com/", "x") for i in range(25)] + [("https://www.nts.go.kr/a", "국세청")]})
        self.assertIn("nts.go.kr", out)                                              # 둘째 쪽에 있어도 찾는다
        rc, out, _ = self._run(["--variants", "증안펀드"], blog={"증안펀드": ["증안기금 규모", "증안기금이 다시", "증안펀드 가동"]}, tool=[("증안펀드", 1, 1)])
        self.assertIn("증안기금", out)
        self.assertEqual(self._run(["--related", "큰 말"], blog=self.BLOG, tool=self.TOOL)[0], 0)


if __name__ == "__main__":
    unittest.main()
