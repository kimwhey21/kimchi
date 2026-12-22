"""미국장 등락률의 분모(직전 종가) 고르기 (2026-09-26).

메타데이터 previousClose는 일봉에서 직전 거래일이 빠진 날을 메워 주지만, 그 사이 장이 없었던 날(채권만 쉬는 날,
휴장 뒤 재실행)에는 마지막 종가와 같은 값을 줘서 등락률을 0.00%로 만든다. 9/04 파일의 ^TNX가 그 예다.
"""
import unittest

from src import fetch_us


class PreviousCloseTest(unittest.TestCase):
    def test_metadata_fills_a_missing_daily_row(self) -> None:
        # 2026-08-31: 일봉에 8/28이 빠져 8/27(=historical)과 비교될 뻔했다. 메타데이터가 실제 8/28 종가를 준다.
        meta = {"regularMarketPrice": 100.0, "previousClose": 99.0}
        self.assertEqual(fetch_us.previous_close(97.0, 100.0, meta), 99.0)

    def test_no_session_day_keeps_the_daily_history(self) -> None:
        # 9/04 ^TNX: 일봉 4.762→4.784인데 메타데이터 직전 종가가 4.784라 0.00%가 찍혔다.
        meta = {"regularMarketPrice": 4.784, "previousClose": 4.784}
        prev = fetch_us.previous_close(4.762, 4.784, meta)
        self.assertEqual(prev, 4.762)
        self.assertAlmostEqual((4.784 - prev) / prev * 100, 0.46, places=2)

    def test_truly_flat_day_stays_flat(self) -> None:
        meta = {"regularMarketPrice": 50.0, "previousClose": 50.0}
        self.assertEqual(fetch_us.previous_close(50.0, 50.0, meta), 50.0)

    def test_metadata_for_another_price_is_ignored(self) -> None:
        # 메타데이터 가격이 마지막 일봉과 다르면(장중 값 등) 일봉을 쓴다.
        meta = {"regularMarketPrice": 105.0, "previousClose": 99.0}
        self.assertEqual(fetch_us.previous_close(97.0, 100.0, meta), 97.0)

    def test_missing_metadata_falls_back(self) -> None:
        self.assertEqual(fetch_us.previous_close(97.0, 100.0, {}), 97.0)
        self.assertEqual(fetch_us.previous_close(97.0, 100.0, None), 97.0)


class RequiredTradingDateTest(unittest.TestCase):
    """미국장 기준일은 필수 지수 셋에서 — 서로 다르면 무작위로 하나를 고르지 않고 멈춘다(2026-09-26)."""

    def test_agreeing_indexes_give_the_date(self) -> None:
        macro = {t: {"trading_date": "2026-09-25"} for t in ("^DJI", "^GSPC", "^IXIC")}
        self.assertEqual(fetch_us.required_trading_date(macro), "2026-09-25")

    def test_a_lagging_index_stops_the_run(self) -> None:
        macro = {"^DJI": {"trading_date": "2026-09-25"}, "^GSPC": {"trading_date": "2026-09-25"},
                 "^IXIC": {"trading_date": "2026-09-24"}}
        with self.assertRaises(ValueError):
            fetch_us.required_trading_date(macro)


if __name__ == "__main__":
    unittest.main()


class UsRecheckTest(unittest.TestCase):
    """밤 증명서가 미국장 값 전부를 공식 원천으로 다시 맞춘다(2026-10-06, 감사 F-147·F-177)."""

    def test_every_value_goes_to_its_official_source(self) -> None:
        from unittest import mock
        from src import close_check, fetch_us
        doc = {"trading_date": "2026-10-05",
               "macro": {"^GSPC": {"ticker": "^GSPC", "name": "S&P500", "price": 7773.95},
                         "^VIX": {"ticker": "^VIX", "name": "VIX", "price": 15.52},
                         "^TNX": {"ticker": "^TNX", "name": "10년물", "price": 5.31, "unit": "%"},
                         "GC=F": {"ticker": "GC=F", "name": "금", "price": 4156.8}},
               "watchlist": {"NVDA": {"ticker": "NVDA", "name": "엔비디아", "price": 190.0, "close_sources": ["yahoo", "cnbc"]},
                             "AAPL": {"ticker": "AAPL", "name": "애플", "price": 250.0}}}
        cboe = {"^GSPC": {"2026-10-05": 7773.95}, "^VIX": {"2026-10-05": 15.52}, "^TNX": {"2026-10-05": 5.312}}
        with mock.patch.object(fetch_us, "cboe_closes", side_effect=lambda t: cboe[t]), \
                mock.patch.object(fetch_us, "nasdaq_closes", side_effect=lambda t, d: {"NVDA": {d: 191.0}}.get(t, {})):
            wrong, checked, missing, pending = close_check.us_recheck(doc)
        self.assertEqual(checked, 4)                       # S&P·VIX(전에는 FRED에 없어 건너뛰며 셌다)·10년물·엔비디아
        self.assertEqual(missing, ["애플"])                 # 공식 값을 못 받으면 '못 맞춤'
        self.assertEqual(len(wrong), 1)                    # CNBC로만 확인했던 엔비디아 190 / 공식 191
        self.assertIn("엔비디아", wrong[0])

    def test_when_cboe_is_blocked_fred_and_treasury_stand_in(self):
        """2026-11-20~ Cboe가 막혀 밤 증명서가 다섯 값을 '못 맞춤'으로 띄웠다 — S&P500·VIX는 FRED, 금리는 재무부(3bp).
        러셀은 규칙의 예외(2026-11-26 사장님 결정) — 수집 때 야후·CNBC 두 곳으로 맞췄고 다시 맞출 공식 원천이 없어 세지도 알리지도 않는다."""
        from unittest import mock
        from src import close_check, fetch_us
        doc = {"trading_date": "2026-11-20",
               "macro": {"^GSPC": {"ticker": "^GSPC", "name": "S&P500", "price": 6910.39},
                         "^VIX": {"ticker": "^VIX", "name": "VIX", "price": 35.89},
                         "^RUT": {"ticker": "^RUT", "name": "러셀2000", "price": 2581.79},
                         "^TNX": {"ticker": "^TNX", "name": "10년물", "price": 4.91, "unit": "%"},
                         "^TYX": {"ticker": "^TYX", "name": "30년물", "price": 5.30, "unit": "%"}}}
        fred = {"^GSPC": {"2026-11-20": 6910.39}, "^VIX": {"2026-11-20": 35.89}}
        treasury = {"^TNX": {"2026-11-20": 4.92}, "^TYX": {"2026-11-20": 5.36}}
        with mock.patch.object(fetch_us, "cboe_closes", return_value={}), \
                mock.patch.object(fetch_us, "fred_closes", side_effect=lambda t, d: fred[t]), \
                mock.patch.object(fetch_us, "treasury_series", side_effect=lambda t, d: treasury[t]):
            wrong, checked, missing, pending = close_check.us_recheck(doc)
        self.assertEqual(checked, 4)
        self.assertEqual(missing, [])
        self.assertEqual(pending, [])
        self.assertEqual(len(wrong), 1)                    # 30년물 5.30 / 재무부 5.36 — 3bp를 넘으면 틀린 값
        self.assertIn("30년물", wrong[0])

    def test_only_russell_is_the_two_source_exception(self):
        from src import fetch_us
        self.assertEqual(fetch_us.TWO_SOURCE_ONLY, {"^RUT"})   # 넓히려면 사장님께 묻는다
        from unittest import mock
        with mock.patch.object(fetch_us, "cboe_closes", return_value={}):
            self.assertEqual(fetch_us.official_series("^RUT", "2026-11-25"), ({}, fetch_us.TWO_SOURCE))
        with mock.patch.object(fetch_us, "cboe_closes", return_value={"2026-11-25": 2704.06}):   # Cboe가 열리면 공식 값이 먼저
            self.assertEqual(fetch_us.official_series("^RUT", "2026-11-25")[1], "cboe")

    def test_russell_close_and_change_must_match_cnbc(self):
        """예외라도 종가와 등락률을 둘 다 CNBC와 맞춘다 — 다르면 멈추고(재시도), 같으면 두 원천을 적는다."""
        from unittest import mock
        from src import fetch_us

        def run(cnbc_change):
            entry = {"name": "러셀2000", "trading_date": "2026-11-25", "price": 2704.06, "change_pct": 0.71}
            def fake_cnbc(ticker, day):
                fetch_us._CNBC_CHANGE[ticker] = cnbc_change
                return 2704.061
            with mock.patch.object(fetch_us, "cboe_closes", return_value={}), \
                    mock.patch.object(fetch_us, "cnbc_close", side_effect=fake_cnbc):
                problems = fetch_us._verify_second_source({"^RUT": entry})
            return problems, entry

        problems, entry = run(0.71)
        self.assertEqual(problems, [])
        self.assertEqual(entry["close_sources"], ["yahoo", "cnbc"])
        problems, entry = run(0.95)
        self.assertEqual(len(problems), 1)
        self.assertIn("등락률 야후 0.71% / CNBC 0.95%", problems[0])
        self.assertNotIn("close_sources", entry)

    def test_stale_metadata_previous_close_loses_to_the_daily_bar(self):
        """2026-12-22 러셀: 야후 previousClose가 12/18 값이라 -0.38%로 나왔다(실제 -0.70%, 일봉에는 12/21 줄이 있었다)."""
        from src import fetch_us
        meta = {"regularMarketPrice": 2676.866, "previousClose": 2687.17}
        self.assertEqual(fetch_us.previous_close(2695.66, 2676.87, meta, 2687.1699), 2695.66)
        # 일봉에 전일 줄이 빠진 날(2026-08-31)은 그대로 메타데이터가 이긴다 — 전전 줄과 같지 않다
        meta = {"regularMarketPrice": 2676.866, "previousClose": 2695.66}
        self.assertEqual(fetch_us.previous_close(2687.17, 2676.87, meta, 2667.86), 2695.66)

    def test_stock_change_is_checked_with_cnbc_when_nasdaq_is_down(self):
        """2026-12-23: 나스닥 공식이 시간 초과면 종목 등락률이 확인 없이 지나갔다."""
        from unittest import mock
        from src import fetch_us

        def run(mine, cnbc_change, ours):
            entry = {"name": "엔비디아", "trading_date": "2026-12-22", "price": 134.93, "change_pct": mine}
            def fake_cnbc(ticker, day):
                fetch_us._CNBC_CHANGE[ticker] = cnbc_change
                return 134.93
            with mock.patch.object(fetch_us, "_official_series", return_value={}), \
                    mock.patch.object(fetch_us, "_committed_close", return_value=ours), \
                    mock.patch.object(fetch_us, "cnbc_close", side_effect=fake_cnbc):
                return fetch_us._verify_second_source({"NVDA": entry}), entry

        self.assertEqual(run(-4.6, -4.6, None)[0], [])
        problems, entry = run(-4.45, -4.6, 141.44)          # 우리 전일 파일이 CNBC 편 — 고친다
        self.assertEqual((problems, entry["change_pct"]), ([], -4.6))
        self.assertEqual(len(run(-4.45, -4.6, None)[0]), 1)   # 확인할 셋째가 없으면 멈춘다
        self.assertEqual(run(-4.45, None, None)[0], [])       # CNBC도 등락률을 안 주면 '확인 못 함'으로 센다

    def test_not_yet_published_is_told_apart_from_missing(self):
        """2026-11-25: FRED가 S&P500을 다음 날 09:26 CT에 올려 밤 증명서(23:30 KST)가 늘 '못 맞춤'이라 했다 — 원천의 마지막 날짜가
        그날보다 앞이면 '아직 안 올림'(다음 밤 다시), 뒷날 줄은 있는데 그날 줄만 없으면 '못 맞춤'. 시계로 짐작하지 않는다."""
        from unittest import mock
        from src import close_check, fetch_us
        doc = {"trading_date": "2026-11-24",
               "macro": {"^GSPC": {"ticker": "^GSPC", "name": "S&P500", "price": 7201.09},
                         "^VIX": {"ticker": "^VIX", "name": "VIX", "price": 26.36},
                         "^DJI": {"ticker": "^DJI", "name": "다우", "price": 47000.0}}}
        fred = {"^GSPC": {"2026-11-23": 7237.17},                          # 아직 11/24를 안 올림
                "^VIX": {"2026-11-23": 26.62, "2026-11-25": 28.29},         # 11/24만 빠짐
                "^DJI": {"2026-11-24": 47000.0}}
        with mock.patch.object(fetch_us, "cboe_closes", return_value={}), \
                mock.patch.object(fetch_us, "fred_closes", side_effect=lambda t, d: fred[t]):
            wrong, checked, missing, pending = close_check.us_recheck(doc)
        self.assertEqual((wrong, checked), ([], 1))
        self.assertEqual(pending, ["S&P500"])
        self.assertEqual(missing, ["VIX"])

    def test_collection_and_recheck_share_one_source_map(self):
        """수집과 밤 증명서가 원천을 따로 정해 어긋났다(2026-11-26) — 둘 다 official_series를 부른다."""
        import inspect
        from src import close_check, fetch_us
        self.assertIn("official_series(", inspect.getsource(close_check.us_recheck))
        self.assertIn("official_series(", inspect.getsource(fetch_us._official_series))
        self.assertIn("official_series(", inspect.getsource(fetch_us._bond_holiday))
        self.assertNotIn("cboe_closes(", inspect.getsource(close_check))

    def test_recheck_skips_yields_on_bond_holiday(self):
        """채권만 쉰 날의 금리는 전 거래일 공식값·등락 0으로 일부러 적는다 — Cboe 그날 줄(2026-11-11: 4.998)과 달라도 알리지 않는다."""
        from unittest import mock
        from src import close_check, fetch_us
        doc = {"trading_date": "2026-11-11",
               "macro": {"^TNX": {"ticker": "^TNX", "name": "10년물", "price": 4.983, "change_pct": 0.0, "bond_market_closed": True},
                         "^VIX": {"ticker": "^VIX", "name": "VIX", "price": 15.52}}}
        cboe = {"^TNX": {"2026-11-11": 4.998}, "^VIX": {"2026-11-11": 15.52}}
        with mock.patch.object(fetch_us, "cboe_closes", side_effect=lambda t: cboe[t]):
            wrong, checked, missing, pending = close_check.us_recheck(doc)
        self.assertEqual((wrong, checked, missing, pending), ([], 1, [], []))
