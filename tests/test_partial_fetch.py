"""종목 하나가 실패해도 그날 시세 전체를 버리지 않는지 봅니다.

2026-09-01에 원/달러 하나가 결측(NaN)이라 코스피·코스닥과 종목 27개를 통째로
버렸습니다. 그날 한국장 시황은 나가지 못했습니다. 환율 한 줄을 못 쓰는 것과
그날 시황이 통째로 없는 것은 다른 크기의 손해입니다.

그래서 **필수(지수)만 실패시키고 나머지는 빼고 진행**합니다. 이 파일은 그
경계가 흐트러지지 않는지 확인합니다.
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from src import fetch_kr, fetch_us


def _entry(ticker: str, name: str, date: str = "2026-09-04") -> dict:
    return {"ticker": ticker, "name": name, "name_en": name, "price": 100.0,
            "change_pct": 1.01, "series": [99.0, 100.0], "unit": "",
            "history": {"dates": ["2026-09-03", date], "close": [99.0, 100.0]},
            "trading_date": date}


class UsPartialFetchTest(unittest.TestCase):
    CONFIG = {
        "macro": [
            {"ticker": "^DJI", "name": "다우존스"},
            {"ticker": "^GSPC", "name": "S&P500"},
            {"ticker": "^IXIC", "name": "나스닥종합"},
            {"ticker": "GC=F", "name": "국제 금"},
        ],
        # 실제 코어는 16종목입니다. 픽스처가 2개면 하나만 빠져도 50%가 되어
        # 커버리지 하한(80%)과 부딪힙니다.
        "watchlist": [
            {"ticker": t, "name": n} for t, n in (
                ("NVDA", "엔비디아"), ("TSLA", "테슬라"), ("AAPL", "애플"),
                ("MSFT", "마이크로소프트"), ("AMZN", "아마존"), ("META", "메타"),
                ("MU", "마이크론"), ("INTC", "인텔"), ("COIN", "코인베이스"),
                ("MRNA", "모더나"),
            )
        ],
    }

    def _run(self, failing: set[str]):
        def fake_one(ticker, name="", **kw):
            if ticker in failing:
                raise ValueError(f"{ticker}: 시세 데이터에 결측값(NaN)이 있습니다.")
            return _entry(ticker, name)

        with mock.patch.object(fetch_us, "_fetch_one", side_effect=fake_one), \
             mock.patch.object(fetch_us.yaml, "safe_load", return_value=self.CONFIG), \
             mock.patch.object(fetch_us, "second_series", side_effect=lambda t, d: {d: 100.0}), \
             mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-09-03": 99.0, "2026-09-04": 100.0}), \
             mock.patch.object(fetch_us, "cnbc_settle", return_value=None), \
             mock.patch.object(fetch_us, "_fetch_dynamic_tier", return_value={}):
            return fetch_us.fetch_all()

    def test_macro_failure_stops_instead_of_dropping(self) -> None:
        """2026-10-05: 미국장도 빼지 않는다 — 전에는 지수 셋만 필수였고 금·VIX·종목은 빠진 채 글이 나갈 수 있었다."""
        with self.assertRaises(ValueError) as ctx:
            self._run({"GC=F"})
        self.assertIn("국제 금(GC=F)", str(ctx.exception))

    def test_stock_failure_stops_instead_of_dropping(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run({"TSLA"})
        self.assertIn("테슬라(TSLA)", str(ctx.exception))

    def test_official_close_disagreement_stops(self) -> None:
        def fake_one(ticker, name="", **kw):
            return _entry(ticker, name)
        with mock.patch.object(fetch_us, "_fetch_one", side_effect=fake_one), \
             mock.patch.object(fetch_us.yaml, "safe_load", return_value=self.CONFIG), \
             mock.patch.object(fetch_us, "second_series", side_effect=lambda t, d: {d: 101.0 if t == "NVDA" else 100.0}), \
             mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-09-03": 99.0, "2026-09-04": 100.0}), \
             mock.patch.object(fetch_us, "cnbc_settle", return_value=None), \
             mock.patch.object(fetch_us, "_fetch_dynamic_tier", return_value={}):
            with self.assertRaises(ValueError) as ctx:
                fetch_us.fetch_all()
        self.assertIn("엔비디아(NVDA)", str(ctx.exception))

    def test_sources_are_recorded(self) -> None:
        def fake_one(ticker, name="", **kw):
            return _entry(ticker, name)

        def fake_second(t, d):   # 진짜 second_series처럼 원천표(official_series)가 고른 원천을 남긴다
            fetch_us._SOURCE[t] = "fred" if t == "^DJI" else "nasdaq"
            return {} if t.startswith("GC") else {d: 100.0}
        with mock.patch.object(fetch_us, "_fetch_one", side_effect=fake_one), \
             mock.patch.object(fetch_us.yaml, "safe_load", return_value=self.CONFIG), \
             mock.patch.object(fetch_us, "second_series", side_effect=fake_second), \
             mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-09-03": 99.0, "2026-09-04": 100.0}), \
             mock.patch.object(fetch_us, "cnbc_settle", return_value=None), \
             mock.patch.object(fetch_us, "_fetch_dynamic_tier", return_value={}):
            data = fetch_us.fetch_all()
        self.assertEqual(data["watchlist"]["NVDA"]["close_sources"], ["yahoo", "nasdaq"])
        self.assertEqual(data["macro"]["^DJI"]["close_sources"], ["yahoo", "fred"])
        self.assertEqual(data["macro"]["GC=F"]["close_sources"], ["naver", "yahoo"])   # 금은 결제가 셋 중 둘(2026-10-05)

    def test_required_index_failure_still_raises(self) -> None:
        """지수까지 없으면 그날 글은 성립하지 않습니다."""
        with self.assertRaises(ValueError):
            self._run({"^DJI"})

    def test_all_stocks_failing_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._run({"NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "META",
                       "MU", "INTC", "COIN", "MRNA"})

    def test_every_missing_name_is_listed(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run({"TSLA", "AAPL", "MSFT"})
        for name in ("테슬라(TSLA)", "애플(AAPL)", "마이크로소프트(MSFT)"):
            self.assertIn(name, str(ctx.exception))

    def test_nothing_missing_reports_empty(self) -> None:
        data = self._run(set())
        self.assertEqual(data["missing"], [])
        self.assertEqual(len(data["watchlist"]), 10)


class KrPartialFetchTest(unittest.TestCase):
    CONFIG = {
        "macro": [
            {"ticker": "KS11", "name": "코스피"},
            {"ticker": "KQ11", "name": "코스닥"},
            {"ticker": "USD/KRW", "name": "원/달러 환율"},
        ],
        "watchlist": [
            {"ticker": t, "name": n, "sector": sec} for t, n, sec in (
                ("005930", "삼성전자", "반도체"), ("000660", "SK하이닉스", "반도체"),
                ("005490", "POSCO홀딩스", "철강"), ("035420", "네이버", "플랫폼"),
                ("035720", "카카오", "플랫폼"), ("051910", "LG화학", "화학"),
                ("006400", "삼성SDI", "2차전지"), ("105560", "KB금융", "금융"),
                ("055550", "신한지주", "금융"), ("005380", "현대차", "자동차"),
            )
        ],
    }

    def _run(self, failing: set[str]):
        def fake_one(ticker, name="", **kw):
            if ticker in failing:
                raise ValueError(f"{ticker}: 시세 데이터에 결측값(NaN)이 있습니다.")
            return _entry(ticker, name)

        def fake_fx(ticker="USD/KRW", name="", **kw):
            if ticker in failing:
                raise ValueError("USD/KRW: 시세 데이터에 결측값(NaN)이 있습니다.")
            return _entry(ticker, name)

        with mock.patch.object(fetch_kr, "_fetch_one", side_effect=fake_one), \
             mock.patch.object(fetch_kr, "_fetch_stock", side_effect=fake_one), \
             mock.patch.object(fetch_kr, "_fetch_index", side_effect=fake_one), \
             mock.patch.object(fetch_kr, "_fetch_usdkrw_reference", side_effect=fake_fx), \
             mock.patch.object(fetch_kr, "_fetch_naver_index_quotes", return_value={}), \
             mock.patch.object(fetch_kr, "_apply_final_index_quote",
                               side_effect=lambda entry, *a, **k: entry), \
             mock.patch.object(fetch_kr.yaml, "safe_load", return_value=self.CONFIG), \
             mock.patch.object(fetch_kr, "_fetch_dynamic_tier", return_value={}), \
             mock.patch.object(fetch_kr.fetch_foreign_flows, "attach_foreign_flows",
                               side_effect=lambda w, *a, **k: None):
            return fetch_kr.fetch_all()

    def test_usdkrw_is_retried_then_stops_instead_of_dropping(self) -> None:
        """2026-10-05: 환율도 빼지 않는다 — 네 번(바로·10·30·60초 뒤) 묻고, 그래도 안 되면 이름을 적고 멈춘다."""
        with mock.patch.object(fetch_kr.time, "sleep"):
            with self.assertRaises(ValueError) as ctx:
                self._run({"USD/KRW"})
        self.assertIn("원/달러 환율(USD/KRW)", str(ctx.exception))

    def test_everything_present_reports_nothing_missing(self) -> None:
        data = self._run(set())
        self.assertEqual(data["missing"], [])
        self.assertEqual(len(data["watchlist"]), 10)
        self.assertEqual(data["trading_date"], "2026-09-04")

    def test_one_core_stock_failure_stops_instead_of_dropping(self) -> None:
        """2026-10-05: 한국장 코어는 하나도 빼지 않는다 — 전에는 80%까지 빠져도 글을 냈다. 못 받은 종목 이름을 적고 멈춘다."""
        with self.assertRaises(ValueError) as ctx:
            self._run({"000660"})
        self.assertIn("SK하이닉스(000660)", str(ctx.exception))

    def test_required_index_failure_still_raises(self) -> None:
        with self.assertRaises(ValueError):
            self._run({"KS11"})

    def test_sector_is_carried(self) -> None:
        data = self._run(set())
        self.assertEqual(data["watchlist"]["005930"]["sector"], "반도체")


class KrDynamicTierNoDropTest(unittest.TestCase):
    """2026-10-05: 그날 거래대금 상위(편입 종목)도 빼지 않는다 — 전에는 조회 실패·기준일 차이면 조용히 뺐다."""
    CONFIG = {"dynamic": {"enabled": True, "count": 2}, "name_en_map": {"편입A": "A", "편입B": "B"}}
    MOVERS = [{"ticker": "111111", "name": "편입A", "market": "KOSPI", "trading_value": 10},
              {"ticker": "222222", "name": "편입B", "market": "KOSDAQ", "trading_value": 9}]

    def test_ranking_failure_retries_then_stops(self) -> None:
        with mock.patch.object(fetch_kr.fetch_movers, "fetch_top_turnover", side_effect=RuntimeError("down")) as top, \
                mock.patch.object(fetch_kr.time, "sleep"):
            with self.assertRaises(ValueError):
                fetch_kr._fetch_dynamic_tier(self.CONFIG, {}, "2026-10-06")
        self.assertEqual(top.call_count, 3)

    def test_one_mover_failure_stops(self) -> None:
        def fake(ticker, name="", **kw):
            if ticker == "222222":
                raise ValueError("다음 실패")
            return _entry(ticker, name, "2026-10-05")
        with mock.patch.object(fetch_kr.fetch_movers, "fetch_top_turnover", return_value=self.MOVERS), \
                mock.patch.object(fetch_kr, "_fetch_stock", side_effect=fake):
            with self.assertRaises(ValueError) as ctx:
                fetch_kr._fetch_dynamic_tier(self.CONFIG, {}, "2026-10-06")
        self.assertIn("편입B(222222)", str(ctx.exception))

    def test_a_day_late_daily_list_is_kept_for_the_close_step(self) -> None:
        """다음 일별 시세에 오늘 줄이 아직 없어도 버리지 않는다 — 오늘 값은 _apply_krx_closes가 두 원천으로 덧붙인다."""
        with mock.patch.object(fetch_kr.fetch_movers, "fetch_top_turnover", return_value=self.MOVERS), \
                mock.patch.object(fetch_kr, "_fetch_stock", side_effect=lambda ticker, name="", **kw: _entry(ticker, name, "2026-10-05")):
            added = fetch_kr._fetch_dynamic_tier(self.CONFIG, {}, "2026-10-06")
        self.assertEqual(set(added), {"111111", "222222"})

class UsSecondSourcesTest(unittest.TestCase):
    """금·원유 결제가 셋 중 둘, Cboe 공식 종가(2026-10-05)."""

    def _gold(self, yahoo=4172.1):
        return {"GC=F": {"name": "국제 금", "price": round(yahoo, 2), "change_pct": 0.0, "trading_date": "2026-10-02",
                         "series": [4202.3, yahoo], "history": {"dates": ["2026-10-01", "2026-10-02"], "close": [4202.3, yahoo]}}}

    def test_yahoo_alone_is_replaced_by_the_settlement(self):
        """10/2 실측: 야후 4,172.1(결제 전 값) · 네이버 4,162.3 · CNBC 결제가 4,162.30 → 4,162.3, -0.95%."""
        entries = self._gold()
        with mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-10-01": 4202.3, "2026-10-02": 4162.3}), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-10-02", 4162.3)), mock.patch("builtins.print"):
            self.assertEqual(fetch_us._settle_futures(entries), [])
        e = entries["GC=F"]
        self.assertEqual((e["price"], e["change_pct"], e["series"][-1], e["history"]["close"][-1]), (4162.3, -0.95, 4162.3, 4162.3))
        self.assertEqual(e["close_sources"], ["cnbc_settle", "naver"])

    def test_agreeing_yahoo_is_kept(self):
        entries = self._gold(4162.3)
        with mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-10-01": 4202.3, "2026-10-02": 4162.3}), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=None):
            self.assertEqual(fetch_us._settle_futures(entries), [])
        self.assertEqual(entries["GC=F"]["close_sources"], ["naver", "yahoo"])

    def test_yahoo_rolled_early_is_checked_against_the_same_contract(self):
        """2026-12-01 실측: 야후 GC=F 11/30 줄이 이미 2월물(3,665.8)인데 네이버·CNBC는 12월물 — 전일 네이버 3,637.7을 야후 12월물이 확인한다."""
        entries = {"GC=F": {"name": "국제 금", "price": 3601.1, "change_pct": -1.76, "trading_date": "2026-12-01",
                            "series": [3639.6, 3665.8, 3601.1],
                            "history": {"dates": ["2026-11-27", "2026-11-30", "2026-12-01"], "close": [3639.6, 3665.8, 3601.1]}}}
        naver = {"2026-11-27": 3639.6, "2026-11-30": 3637.7, "2026-12-01": 3600.4}
        with mock.patch.object(fetch_us, "naver_future_closes", return_value=naver), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-12-01", 3600.4, "Dec'26")), \
                mock.patch.object(fetch_us, "contract_closes", return_value={"2026-11-30": 3637.7, "2026-12-01": 3603.5}) as got, \
                mock.patch("builtins.print"):
            self.assertEqual(fetch_us._settle_futures(entries), [])
        got.assert_called_with("GC=F", "Dec'26")
        self.assertEqual((entries["GC=F"]["price"], entries["GC=F"]["change_pct"]), (3600.4, -1.03))

    def test_same_contract_that_disagrees_still_stops(self):
        entries = {"GC=F": {"name": "국제 금", "price": 3601.1, "change_pct": -1.76, "trading_date": "2026-12-01",
                            "series": [3665.8, 3601.1], "history": {"dates": ["2026-11-30", "2026-12-01"], "close": [3665.8, 3601.1]}}}
        naver = {"2026-11-30": 3637.7, "2026-12-01": 3600.4}
        for contract in ({"2026-11-30": 3650.0}, {}):
            with mock.patch.object(fetch_us, "naver_future_closes", return_value=naver), \
                    mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-12-01", 3600.4, "Dec'26")), \
                    mock.patch.object(fetch_us, "contract_closes", return_value=contract):
                self.assertEqual(len(fetch_us._settle_futures(entries)), 1)

    def _roll_day(self, cnbc_prev):
        """2026-12-08 실측: 네이버 연결물이 이날 12월물→2월물로 넘어가 12/7 줄(3,758.4)은 12월물, 12/8 줄(3,797.1)은 2월물.
        야후 연결물은 이미 2월물(12/7 3,784.8), CNBC 2월물 결제가 3,797.1."""
        entries = {"GC=F": {"name": "국제 금", "price": 3800.0, "change_pct": 0.0, "trading_date": "2026-12-08",
                            "series": [3784.8, 3800.0],
                            "history": {"dates": ["2026-12-07", "2026-12-08"], "close": [3784.8, 3800.0]}}}
        with mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-12-07": 3758.4, "2026-12-08": 3797.1}), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-12-08", 3797.1, "Feb'27", cnbc_prev)), \
                mock.patch.object(fetch_us, "contract_closes", return_value={"2026-12-07": 3784.8}), \
                mock.patch("builtins.print"):
            return fetch_us._settle_futures(entries), entries["GC=F"]

    def test_naver_rolling_that_day_uses_cnbc_previous_close_confirmed_by_yahoo(self):
        problems, e = self._roll_day(3784.8)
        self.assertEqual(problems, [])
        self.assertEqual((e["price"], e["change_pct"], e["close_sources"]), (3797.1, 0.32, ["cnbc_settle", "naver"]))

    def test_naver_rolling_still_stops_when_cnbc_previous_close_disagrees(self):
        for prev in (3797.1, None):     # 다음 장이 열려 전일 칸이 당일 결제가로 바뀐 뒤 / 칸이 없음
            self.assertEqual(len(self._roll_day(prev)[0]), 1, prev)

    def _feb_gold(self, yahoo=3758.8):
        return {"GC=F": {"name": "국제 금", "price": yahoo, "change_pct": 0.0, "trading_date": "2026-12-03",
                         "series": [3627.7, 3679.5, yahoo],
                         "history": {"dates": ["2026-12-01", "2026-12-02", "2026-12-03"], "close": [3627.7, 3679.5, yahoo]}}}

    def _across(self, entries, cnbc=3770.9, naver_month="2026-12", contract_prev=3679.5):
        naver = {"2026-12-01": 3600.4, "2026-12-02": 3651.9, "2026-12-03": 3743.8}
        with mock.patch.object(fetch_us, "naver_future_closes", return_value=naver), \
                mock.patch.object(fetch_us, "naver_future_month", return_value=naver_month), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-12-03", cnbc, "Feb'27")), \
                mock.patch.object(fetch_us, "contract_closes", return_value={"2026-12-02": contract_prev}), \
                mock.patch("builtins.print"):
            return fetch_us._settle_futures(entries)

    def test_naver_on_the_delivery_month_confirms_cnbc_by_its_own_move(self):
        """2026-12-03 실측: 네이버 12월물 3,743.8 · CNBC 2월물 결제가 3,770.9 · 야후 2월물 3,758.8(결제 전) — 셋이 다 달라 멈췄다.
        야후 전일 3,679.5 × 네이버 등락(3,651.9→3,743.8) = 3,772.1 ≈ 3,770.9(0.03%) → 3,770.9, +2.48%."""
        entries = self._feb_gold()
        self.assertEqual(self._across(entries), [])
        e = entries["GC=F"]
        self.assertEqual((e["price"], e["change_pct"], e["series"][-1], e["close_sources"]),
                         (3770.9, 2.48, 3770.9, ["cnbc_settle", "naver_move"]))

    def test_cross_contract_check_still_stops_when_it_does_not_hold(self):
        for kwargs in ({"cnbc": 3790.0},               # 네이버 등락과 0.1% 넘게 어긋남
                       {"naver_month": "2027-02"},     # 같은 월물인데 셋이 다르면 종전대로 멈춤
                       {"contract_prev": 3651.9}):     # 야후 연결물이 CNBC 월물이 아님
            self.assertEqual(len(self._across(self._feb_gold(), **kwargs)), 1, kwargs)

    def test_month_names_from_both_sources(self):
        self.assertEqual(fetch_us._contract_month("Feb'27"), "2027-02")
        self.assertIsNone(fetch_us._contract_month(None))
        reply = mock.Mock(); reply.json.return_value = {"month": "26.12."}
        with mock.patch.object(fetch_us.requests, "get", return_value=reply):
            self.assertEqual(fetch_us.naver_future_month("GC=F"), "2026-12")

    def test_contract_symbol_is_built_from_the_cnbc_month(self):
        frame = mock.Mock()
        frame.history.return_value = {"Close": {}}
        with mock.patch.object(fetch_us.yf, "Ticker", return_value=frame) as tk:
            fetch_us.contract_closes("GC=F", "Dec'26")
            fetch_us.contract_closes("CL=F", "Jan'27")
        self.assertEqual([c.args[0] for c in tk.call_args_list], ["GCZ26.CMX", "CLF27.NYM"])
        self.assertEqual(fetch_us.contract_closes("GC=F", None), {})

    def test_no_agreement_is_a_problem(self):
        for naver, cnbc in (({}, None), ({"2026-10-02": 4150.0}, ("2026-10-02", 4160.0))):
            with mock.patch.object(fetch_us, "naver_future_closes", return_value=naver), \
                    mock.patch.object(fetch_us, "cnbc_settle", return_value=cnbc):
                self.assertEqual(len(fetch_us._settle_futures(self._gold())), 1)

    def test_futures_bar_after_the_index_day_is_brought_back(self):
        """미국 휴장일 저녁: 지수 기준일은 금요일인데 야후 선물 마지막 줄이 다음 거래일 장이면 기준일 값으로 맞춘다."""
        entries = {"GC=F": {"ticker": "GC=F", "name": "국제 금", "price": 4450.0, "change_pct": -0.6, "trading_date": "2026-09-08",
                            "series": [4476.6, 4450.0], "history": {"dates": ["2026-09-03", "2026-09-04", "2026-09-08"],
                                                                    "close": [4440.0, 4476.6, 4450.0]}}}
        with mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-09-03": 4440.0, "2026-09-04": 4476.6}), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-09-04", 4476.6)), mock.patch("builtins.print"):
            self.assertEqual(fetch_us._settle_futures(entries, "2026-09-04"), [])
        e = entries["GC=F"]
        self.assertEqual((e["trading_date"], e["price"], e["change_pct"], e["history"]["dates"][-1]), ("2026-09-04", 4476.6, 0.82, "2026-09-04"))
        self.assertEqual(e["close_sources"], ["cnbc_settle", "naver", "yahoo"])

    def test_missing_official_value_stops(self):
        """공식 원천에 그날 값이 없으면 '야후 하나'로 넘기지 않는다(2026-10-05 재검증: 8/28·8/31 알파벳이 그렇게 통과했다)."""
        entry = {"name": "알파벳", "price": 339.13, "change_pct": -2.09, "trading_date": "2026-08-31"}
        with mock.patch.object(fetch_us, "second_series", return_value={}):
            problems = fetch_us._verify_second_source({"GOOGL": entry})
        self.assertEqual(len(problems), 1); self.assertIn("확인하지 못했습니다", problems[0])
        self.assertNotIn("close_sources", entry)

    def test_a_difference_of_exactly_the_tolerance_passes(self):
        """2026-10-28 실측: 30년물 야후 5.3·Cboe 5.311 — 차이가 딱 0.011인데 부동소수점으로 넘는다고 막혔다. 0.012는 여전히 막는다."""
        for yahoo, ok in ((5.3, True), (5.299, False)):
            entry = {"name": "美 30년물 금리", "price": yahoo, "change_pct": 0.0, "trading_date": "2026-10-27"}
            with mock.patch.object(fetch_us, "second_series", return_value={"2026-10-27": 5.311}), \
                    mock.patch.object(fetch_us, "_check_change", return_value=None):
                problems = fetch_us._verify_second_source({"^TYX": entry})
            self.assertEqual(problems == [], ok, (yahoo, problems))

    def _quote(self, price, stamp):
        resp = mock.Mock(); resp.json.return_value = {"data": {"current_price": price, "close": price, "last_trade_time": stamp}}
        return resp

    def test_cboe_quote_close_only_for_that_day_after_the_close(self):
        """Cboe 당일 시세: 마지막 체결일이 그날이고 지금이 16:00 ET 뒤일 때만 값(10으로 나눈 금리). 장중·다른 날·못 받음은 None."""
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
        after = dt.datetime(2026, 11, 12, 17, 20, tzinfo=et)
        with mock.patch.object(fetch_us.requests, "get", return_value=self._quote(51.03, "2026-11-12T13:59:54.097000-06:00")):
            self.assertEqual(fetch_us.cboe_quote_close("^TNX", "2026-11-12", now=after), 5.103)
            self.assertIsNone(fetch_us.cboe_quote_close("^TNX", "2026-11-13", now=after))                                    # 다른 날
            self.assertIsNone(fetch_us.cboe_quote_close("^TNX", "2026-11-12", now=dt.datetime(2026, 11, 12, 15, 30, tzinfo=et)))   # 장중
        with mock.patch.object(fetch_us.requests, "get", side_effect=fetch_us.requests.ConnectionError("down")):
            self.assertIsNone(fetch_us.cboe_quote_close("^TNX", "2026-11-12", now=after))
        with mock.patch.object(fetch_us.requests, "get", return_value=self._quote(None, None)):
            self.assertIsNone(fetch_us.cboe_quote_close("^TNX", "2026-11-12", now=after))

    def test_yields_prefer_cboe_quote_over_cnbc_and_stay_strict(self):
        """2026-11-12 실측: 이력에 그날 줄이 없는 아침 10년물 야후 5.1·CNBC 5.133(3.3bp)로 수집이 멈췄다 — 같은 지수인 Cboe 당일 시세(5.103)를
        먼저 본다. 그때 허용 오차는 0.011 그대로이고 꼬리표는 cboe_quote. 당일 시세가 없으면 종전대로 CNBC·3bp. 금리가 아닌 것은 CNBC 그대로."""
        prior = {"2026-11-11": 4.998}
        def run(yahoo, quote, cnbc=5.133, ticker="^TNX"):
            entry = {"name": "美 10년물 금리", "price": yahoo, "change_pct": 0.0, "trading_date": "2026-11-12"}
            with mock.patch.object(fetch_us, "_official_series", return_value=dict(prior)), \
                    mock.patch.object(fetch_us, "cboe_quote_close", return_value=quote) as q, \
                    mock.patch.object(fetch_us, "treasury_yield", return_value=None), \
                    mock.patch.object(fetch_us, "cnbc_close", return_value=cnbc) as c, \
                    mock.patch.object(fetch_us, "_check_change", return_value=None):
                problems = fetch_us._verify_second_source({ticker: entry})
            return problems, entry.get("close_sources"), q.called, c.called
        self.assertEqual(run(5.1, 5.103), ([], ["yahoo", "cboe_quote"], True, False))       # 11/12 그대로: 통과, CNBC는 묻지도 않는다
        problems, sources, _, _ = run(5.1, 5.133)
        self.assertEqual((len(problems), sources), (1, None))                                # 당일 시세와는 0.011 — 3.3bp는 막는다
        self.assertEqual(run(5.1, None, cnbc=5.12), ([], ["yahoo", "cnbc"], True, True))    # 당일 시세가 없으면 CNBC·3bp
        self.assertEqual(len(run(5.1, None, cnbc=5.133)[0]), 1)
        problems, sources, asked_quote, asked_cnbc = run(20.5, 99.0, cnbc=20.5, ticker="^VIX")
        self.assertEqual((problems, sources, asked_quote, asked_cnbc), ([], ["yahoo", "cnbc"], False, True))

    def test_yields_checked_against_cnbc_get_three_basis_points(self):
        """2026-11-04 실측: Cboe 줄이 없는 아침 10년물 야후 4.95·CNBC 4.966 — CNBC로 임시 대조할 때만 0.03까지 받는다. Cboe와는 그대로 0.011."""
        def run(cnbc):
            entry = {"name": "美 10년물 금리", "price": 4.95, "change_pct": 0.0, "trading_date": "2026-11-03"}
            fetch_us._CNBC_USED.discard("^TNX")
            if cnbc:
                fetch_us._CNBC_USED.add("^TNX")
            with mock.patch.object(fetch_us, "second_series", return_value={"2026-11-03": 4.966}), \
                    mock.patch.object(fetch_us, "_check_change", return_value=None):
                out = fetch_us._verify_second_source({"^TNX": entry})
            fetch_us._CNBC_USED.discard("^TNX")
            return out
        self.assertEqual(run(cnbc=True), [])
        self.assertEqual(len(run(cnbc=False)), 1)

    def test_change_is_checked_against_the_official_previous_close(self):
        """2026-09-23 실측: 야후 이력에 9/22 줄이 빠져 다우 등락률이 9/21 대비(-1.03%)로 나갔다 — 공식은 -0.68%.
        공식 전일 종가를 우리가 그날 커밋한 파일이 확인해 주면 고치고, 아니면 멈춘다."""
        entry = {"name": "다우존스", "price": 51511.59, "change_pct": -1.03, "trading_date": "2026-09-23"}
        series = {"2026-09-21": 52048.83, "2026-09-22": 51862.87, "2026-09-23": 51511.59}
        with mock.patch.object(fetch_us, "_committed_close", return_value=51862.87), mock.patch("builtins.print"):
            self.assertIsNone(fetch_us._check_change("^DJI", entry, series, "2026-09-23"))
        self.assertEqual(entry["change_pct"], -0.68)
        entry["change_pct"] = -1.03
        with mock.patch.object(fetch_us, "_committed_close", return_value=None), \
                mock.patch.object(fetch_us, "cnbc_previous_close", return_value=None):
            self.assertIn("등락률", fetch_us._check_change("^DJI", entry, series, "2026-09-23"))

    def test_cnbc_previous_close_stands_in_when_our_previous_file_is_missing(self):
        """2026-12-03 샌디스크: 12/2 파일이 없었고(금 월물 문제로 수집이 멈춘 날) 러너의 야후는 직전 종가 94.40으로 +7.12% —
        나스닥 공식 90.07 → +12.27%. CNBC 직전 종가 90.07이 공식 전일 종가를 확인하면 고치고, 다르면 멈춘다."""
        series = {"2026-12-02": 90.07, "2026-12-03": 101.12}
        entry = {"name": "샌디스크", "price": 101.12, "change_pct": 7.12, "trading_date": "2026-12-03"}
        with mock.patch.object(fetch_us, "_committed_close", return_value=None), \
                mock.patch.object(fetch_us, "cnbc_previous_close", return_value=90.07), mock.patch("builtins.print"):
            self.assertIsNone(fetch_us._check_change("SNDK", entry, series, "2026-12-03"))
        self.assertEqual(entry["change_pct"], 12.27)
        entry["change_pct"] = 7.12
        with mock.patch.object(fetch_us, "_committed_close", return_value=None), \
                mock.patch.object(fetch_us, "cnbc_previous_close", return_value=94.40):
            self.assertIn("CNBC 직전 94.4", fetch_us._check_change("SNDK", entry, series, "2026-12-03"))
        self.assertEqual(entry["change_pct"], 7.12)

    def test_cnbc_previous_close_reads_only_after_the_close(self):
        def quote(when):
            r = mock.Mock(); r.json.return_value = {"FormattedQuoteResult": {"FormattedQuote": [
                {"last": "101.12", "previous_day_closing": "90.07", "last_time": when}]}}
            return r
        with mock.patch.object(fetch_us.requests, "get", return_value=quote("2026-12-03T16:00:00.000-0500")):
            self.assertEqual(fetch_us.cnbc_previous_close("SNDK", "2026-12-03"), 90.07)
        with mock.patch.object(fetch_us.requests, "get", return_value=quote("2026-12-03T11:00:00.000-0500")):
            self.assertIsNone(fetch_us.cnbc_previous_close("SNDK", "2026-12-03"))

    def test_futures_need_the_previous_settlement_from_two_places(self):
        entries = self._gold(4162.3)
        with mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-10-01": 4190.0, "2026-10-02": 4162.3}), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=None):
            self.assertEqual(len(fetch_us._settle_futures(entries)), 1)    # 네이버 전일 4,190 ≠ 야후 이력 4,202.3

    def test_cnbc_fills_the_day_only_after_the_close(self):
        """2026-10-06: 수집 시각엔 Cboe·FRED·나스닥 공식 일별에 그날 줄이 없다 — CNBC의 그날 종가(16:00 ET 이후 시각)로 채운다."""
        def quote(last, when):
            r = mock.Mock(); r.json.return_value = {"FormattedQuoteResult": {"FormattedQuote": [{"last": last, "last_time": when}]}}
            return r
        with mock.patch.object(fetch_us, "_official_series", return_value={"2026-10-02": 7722.72}), \
                mock.patch.object(fetch_us.requests, "get", return_value=quote("7,773.95", "2026-10-05T16:48:30.000-0400")):
            self.assertEqual(fetch_us.second_series("^GSPC", "2026-10-05"), {"2026-10-02": 7722.72, "2026-10-05": 7773.95})
        with mock.patch.object(fetch_us, "_official_series", return_value={"2026-10-02": 7722.72}), \
                mock.patch.object(fetch_us.requests, "get", return_value=quote("7,760.00", "2026-10-05T14:10:00.000-0400")):
            self.assertNotIn("2026-10-05", fetch_us.second_series("^GSPC", "2026-10-05"))   # 장중 값은 쓰지 않는다

    def test_cboe_indexes_go_to_cboe(self):
        with mock.patch.object(fetch_us, "cboe_closes", return_value={"2026-10-02": 5.277}) as cboe:
            self.assertEqual(fetch_us.second_close("^TNX", "2026-10-02"), 5.277)
        cboe.assert_called_once_with("^TNX")
        self.assertIsNone(fetch_us.second_close("GC=F", "2026-10-02"))



class NaverFuturesLoginTest(unittest.TestCase):
    """2026-12-18: 네이버 선물 일별 시세가 401 오류 dict를 돌려주자 수집이 AttributeError로 멈췄다 — 이제 '못 받음'(빈 dict)."""

    def test_error_body_is_not_rows(self):
        from unittest import mock
        fake = mock.Mock(status_code=401)
        fake.json.return_value = {"code": "AuthenticationFail", "message": "로그인이 필요합니다."}
        with mock.patch.object(fetch_us.requests, "get", return_value=fake), \
                mock.patch.object(fetch_us, "_naver_futures_kept", return_value={}):
            self.assertEqual(fetch_us.naver_future_closes("GC=F"), {})
        # 맥이 로그인 세션으로 받아 커밋한 값이 있으면 그것이 네이버 값이다
        import json as _json, tempfile
        from pathlib import Path as _Path
        kept = _Path(tempfile.mkdtemp()) / "naver_futures.json"
        kept.write_text(_json.dumps({"rows": {"metals/GCcv1": {"2026-12-17": 3734.6, "2026-12-16": 3638.8}}}), encoding="utf-8")
        with mock.patch.object(fetch_us.requests, "get", return_value=fake), mock.patch.object(fetch_us, "NAVER_FUTURES_FILE", kept):
            self.assertEqual(fetch_us.naver_future_closes("GC=F"), {"2026-12-17": 3734.6, "2026-12-16": 3638.8})
            self.assertEqual(fetch_us.naver_future_closes("CL=F"), {})
        fake.json.return_value = [{"localTradedAt": "2026-12-17T00:00:00", "closePrice": "4,202.3"}, "x"]
        with mock.patch.object(fetch_us.requests, "get", return_value=fake):
            self.assertEqual(fetch_us.naver_future_closes("GC=F"), {"2026-12-17": 4202.3})


class UnverifiedFuturesTest(unittest.TestCase):
    """2026-12-18 결정: 금·원유를 두 곳에서 확인하지 못한 날은 그 항목만 빼고 쓴다 — 수집 전체를 멈추지 않는다."""

    def test_unsettled_future_is_dropped_and_named(self):
        entries = {"GC=F": {"name": "국제 금", "price": 3708.4}, "^GSPC": {"name": "S&P 500", "price": 6800.0}}
        with mock.patch.object(fetch_us, "_settle_futures",
                               return_value=["국제 금(GC=F): 2026-12-17 결제가를 확인할 수 없습니다 — yahoo 3708.4, cnbc_settle 3734.6"]):
            dropped = fetch_us._drop_unsettled(entries, "2026-12-17")
        self.assertNotIn("GC=F", entries)
        self.assertIn("^GSPC", entries)
        self.assertEqual([d["ticker"] for d in dropped], ["GC=F"])

    def test_gate_blocks_a_dropped_value(self):
        from src import editorial_facts
        price = {"macro": {}, "watchlist": {}, "unverified": [{"ticker": "GC=F", "name": "국제 금"}, {"ticker": "CL=F", "name": "WTI 원유"}]}
        bad = {"narrative": [{"heading": "h", "body": "금값은 1.2% 올랐고 WTI는 배럴당 80.38달러였습니다."}]}
        self.assertEqual(len(editorial_facts.level_issues(bad, price)), 2)
        ok = {"narrative": [{"heading": "h", "body": "금과 원유 값은 오늘 두 곳에서 확인되지 않아 싣지 않습니다."}]}
        self.assertEqual(editorial_facts.level_issues(ok, price), [])

if __name__ == "__main__":
    unittest.main()


class UsAuditFixesTest(unittest.TestCase):
    """2026-10-06 감사 F-021·F-046·F-061·F-178."""

    def test_stale_entry_stops_the_collection(self) -> None:
        def fake_one(ticker, name="", **kw):
            return _entry(ticker, name, "2026-09-03" if ticker == "MU" else "2026-09-04")
        cfg = UsPartialFetchTest.CONFIG
        with mock.patch.object(fetch_us, "_fetch_one", side_effect=fake_one), \
             mock.patch.object(fetch_us.yaml, "safe_load", return_value=cfg), \
             mock.patch.object(fetch_us, "second_series", side_effect=lambda t, d: {d: 100.0}), \
             mock.patch.object(fetch_us, "naver_future_closes", return_value={"2026-09-03": 99.0, "2026-09-04": 100.0}), \
             mock.patch.object(fetch_us, "cnbc_settle", return_value=None), \
             mock.patch.object(fetch_us, "_fetch_dynamic_tier", return_value={}), mock.patch("builtins.print"):
            with self.assertRaises(ValueError) as ctx:
                fetch_us.fetch_all()
        self.assertIn("기준일이 2026-09-03", str(ctx.exception))

    def test_official_series_missing_the_previous_session_is_not_used(self) -> None:
        entry = {"name": "다우존스", "price": 51511.59, "change_pct": -0.68, "trading_date": "2026-09-23"}
        series = {"2026-09-21": 52048.83, "2026-09-23": 51511.59}            # 9/22 줄이 빠졌다
        with mock.patch.object(fetch_us, "_committed_close", return_value=None):
            problem = fetch_us._check_change("^DJI", entry, series, "2026-09-23")
        self.assertIn("전 거래일은 2026-09-22", problem)
        self.assertEqual(entry["change_pct"], -0.68)                        # 이틀치로 덮어쓰지 않는다

    def test_missing_previous_session_is_checked_against_our_verified_file(self) -> None:
        """2026-12-01: 나스닥 공식 이력이 조기 마감일(11/27) 줄을 늦게 올렸다 — 우리가 두 원천으로 확인해 커밋한 11/27 값으로 등락률을 맞춘다.
        맞으면 통과(공식 값으로 덮어쓰지 않는다), 다르면 멈춘다."""
        entry = {"name": "엔비디아", "price": 152.55, "change_pct": 1.37, "trading_date": "2026-11-30"}
        series = {"2026-11-25": 149.3, "2026-11-30": 152.55}                 # 11/27 줄이 아직 없다
        with mock.patch.object(fetch_us, "_committed_close", return_value=150.49), mock.patch("builtins.print"):
            self.assertIsNone(fetch_us._check_change("NVDA", entry, series, "2026-11-30"))
        self.assertEqual(entry["change_pct"], 1.37)
        entry["change_pct"] = 2.18                                           # 11/25 대비 이틀치
        with mock.patch.object(fetch_us, "_committed_close", return_value=150.49):
            self.assertIn("다릅니다", fetch_us._check_change("NVDA", entry, series, "2026-11-30"))

    def test_early_close_day_takes_the_one_pm_close(self) -> None:
        """2026-11-27(추수감사절 다음 날) 13:00 ET 마감 — 16:00 뒤 체결만 종가로 치면 그날을 통째로 잃는다. 보통 날 13:00은 여전히 장중 값."""
        def quote(when):
            r = mock.Mock(); r.json.return_value = {"FormattedQuoteResult": {"FormattedQuote": [{"last": "150.49", "last_time": when, "change_pct": "0.80%"}]}}
            return r
        with mock.patch.object(fetch_us.requests, "get", return_value=quote("2026-11-27T13:00:00.000-0500")):
            self.assertEqual(fetch_us.cnbc_close("NVDA", "2026-11-27"), 150.49)
        with mock.patch.object(fetch_us.requests, "get", return_value=quote("2026-11-30T13:00:00.000-0500")):
            self.assertIsNone(fetch_us.cnbc_close("NVDA", "2026-11-30"))
        self.assertEqual(fetch_us.us_close_time("2026-12-24"), fetch_us.dt.time(13, 0))
        self.assertEqual(fetch_us.us_close_time("2026-12-23"), fetch_us.dt.time(16, 0))

    def test_previous_session_skips_weekends_and_holidays(self) -> None:
        self.assertEqual(fetch_us.previous_us_session("2026-09-08"), "2026-09-04")   # 노동절 월요일 건너뜀

    def test_bond_holiday_keeps_yields_flat(self) -> None:
        entries = {"^TNX": {"name": "10년물", "price": 5.33, "change_pct": 0.4, "trading_date": "2026-10-12"}}
        with mock.patch.object(fetch_us, "cboe_closes", return_value={"2026-10-09": 5.31}), mock.patch("builtins.print"):
            fetch_us._bond_holiday(entries, "2026-10-12")
        e = entries["^TNX"]
        self.assertEqual((e["price"], e["change_pct"], e["bond_market_closed"]), (5.31, 0.0, True))

    def test_roll_day_uses_the_change_both_sources_agree_on(self) -> None:
        """월물 교체기: 전일 값이 달라도 각자 월물 기준 등락률이 같으면 그 등락률을 쓴다(전에는 미국장 전체가 멈췄다)."""
        entries = {"CL=F": {"name": "WTI", "price": 90.0, "change_pct": 0.0, "trading_date": "2026-10-02",
                            "series": [88.0, 90.0], "history": {"dates": ["2026-10-01", "2026-10-02"], "close": [88.0, 90.0]}}}
        naver = {"2026-10-01": 89.0, "2026-10-02": 91.0227}   # 다른 월물이지만 등락률은 같다(+2.27%)
        with mock.patch.object(fetch_us, "naver_future_closes", return_value=naver), \
                mock.patch.object(fetch_us, "cnbc_settle", return_value=("2026-10-02", 90.0)), mock.patch("builtins.print"):
            self.assertEqual(fetch_us._settle_futures(entries), [])
        self.assertEqual(entries["CL=F"]["change_pct"], 2.27)


class UsDynamicEdgeTest(unittest.TestCase):
    """2026-11-20: 상장 첫날 종목(일봉 하나)과 비어 있는 그날 종가 때문에 미국장 수집이 다섯 번 멈췄다."""

    CONFIG = {"dynamic": {"enabled": True, "count": 3}, "name_ko_map": {}}

    def _movers(self, *tickers):
        return [{"ticker": t, "name": t, "trading_value": 1, "sector": "x"} for t in tickers]

    def test_first_day_listing_is_left_out_not_stopped(self) -> None:
        def fake_one(ticker, **_):
            if ticker == "ANT":
                raise fetch_us.NewListing("ANT: 일봉이 하나뿐입니다")
            return {"ticker": ticker, "name": ticker, "price": 1.0, "trading_date": "2026-11-19"}
        with mock.patch.object(fetch_us.fetch_movers, "fetch_top_dollar_volume_us", return_value=self._movers("AMD", "ANT")), \
             mock.patch.object(fetch_us, "_fetch_one", side_effect=fake_one):
            added = fetch_us._fetch_dynamic_tier(self.CONFIG, {"NVDA": {"price": 1.0}}, "2026-11-19")
        self.assertEqual(list(added), ["AMD"])

    def test_other_failures_still_stop(self) -> None:
        with mock.patch.object(fetch_us.fetch_movers, "fetch_top_dollar_volume_us", return_value=self._movers("PANW")), \
             mock.patch.object(fetch_us, "_fetch_one", side_effect=ValueError("PANW: 시세 데이터를 가져오지 못했습니다.")):
            with self.assertRaises(ValueError):
                fetch_us._fetch_dynamic_tier(self.CONFIG, {}, "2026-11-19")

    def _hist(self, last):
        import pandas as pd
        index = pd.to_datetime(["2026-11-18", "2026-11-19"]).tz_localize("America/New_York")
        return pd.DataFrame({"Close": [143.5, last]}, index=index)

    def test_empty_close_after_the_bell_is_filled(self) -> None:
        import pandas as pd
        meta = {"regularMarketPrice": 138.43, "regularMarketTime": pd.Timestamp("2026-11-19 16:00:01", tz="America/New_York")}
        filled = fetch_us._fill_closed_session(self._hist(float("nan")), meta, "SPCX")
        self.assertEqual(float(filled["Close"].iloc[-1]), 138.43)

    def test_empty_close_is_left_alone_during_the_session_or_other_day(self) -> None:
        import math
        import pandas as pd
        for when in (pd.Timestamp("2026-11-19 14:00", tz="America/New_York"),
                     pd.Timestamp("2026-11-18 16:00:01", tz="America/New_York")):
            out = fetch_us._fill_closed_session(self._hist(float("nan")), {"regularMarketPrice": 1.0, "regularMarketTime": when}, "X")
            self.assertTrue(math.isnan(float(out["Close"].iloc[-1])))
        out = fetch_us._fill_closed_session(self._hist(150.0), {"regularMarketPrice": 1.0,
                                            "regularMarketTime": int(pd.Timestamp("2026-11-19 21:01", tz="UTC").timestamp())}, "X")
        self.assertEqual(float(out["Close"].iloc[-1]), 150.0)


class TreasuryYieldTest(unittest.TestCase):
    """2026-11-21: Cboe가 막힌 날 금리는 CNBC보다 재무부 공식 수익률로 먼저 맞춘다."""

    CSV = 'Date,"10 Yr","30 Yr"\n11/20/2026,4.92,5.31\n11/19/2026,5.04,5.40\n'

    def test_treasury_value_is_read_for_the_day(self) -> None:
        response = mock.Mock(text=self.CSV)
        with mock.patch.object(fetch_us.requests, "get", return_value=response):
            self.assertEqual(fetch_us.treasury_yield("^TNX", "2026-11-20"), 4.92)
            self.assertEqual(fetch_us.treasury_yield("^TYX", "2026-11-20"), 5.31)
            self.assertIsNone(fetch_us.treasury_yield("^TNX", "2026-11-21"))
            self.assertIsNone(fetch_us.treasury_yield("^GSPC", "2026-11-20"))

    def test_treasury_comes_before_cnbc_when_cboe_is_blocked(self) -> None:
        with mock.patch.object(fetch_us, "_official_series", return_value={}), \
             mock.patch.object(fetch_us, "cboe_quote_close", return_value=None), \
             mock.patch.object(fetch_us, "treasury_yield", return_value=4.92), \
             mock.patch.object(fetch_us, "cnbc_close", return_value=4.95) as cnbc:
            self.assertEqual(fetch_us.second_series("^TNX", "2026-11-20"), {"2026-11-20": 4.92})
        cnbc.assert_not_called()
        self.assertIn("^TNX", fetch_us._TREASURY_USED)
