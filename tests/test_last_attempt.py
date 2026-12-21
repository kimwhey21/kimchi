"""재시도가 남은 실패는 ❌를 미루고, 마지막 시도의 실패만 알린다(2026-12-14) — scripts/last_attempt.py."""
import datetime as dt
import unittest
from pathlib import Path

from scripts import last_attempt as la

ROOT = Path(__file__).resolve().parents[1]
UTC = dt.timezone.utc


def at(day: str, hhmm: str) -> dt.datetime:
    h, m = map(int, hhmm.split(":"))
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(h, m), tzinfo=UTC)


class LastAttemptTest(unittest.TestCase):
    MON = "2026-12-14"   # 월요일

    def test_stock_db_chain_17_05_then_17_50_then_18_40(self):
        self.assertEqual(la.next_attempt("stock_db.yml", {}, at(self.MON, "08:40")), at(self.MON, "08:50"))
        self.assertEqual(la.next_attempt("stock_db.yml", {"retry": "true"}, at(self.MON, "09:25")), at(self.MON, "09:40"))
        self.assertIsNone(la.next_attempt("stock_db.yml", {"retry": "true"}, at(self.MON, "10:15")))   # 18:40 실패 → ❌

    def test_morning_stock_db_has_no_retry(self):
        self.assertIsNone(la.next_attempt("stock_db.yml", {}, at(self.MON, "23:10")))

    def test_market_brief_retries_within_the_same_market(self):
        self.assertEqual(la.next_attempt("market_brief.yml", {"market": "us"}, at(self.MON, "22:22")), at(self.MON, "22:27"))
        self.assertIsNone(la.next_attempt("market_brief.yml", {"market": "us"}, at(self.MON, "22:52")))   # 맥 07:50도 지난 뒤
        self.assertEqual(la.next_attempt("market_brief.yml", {"market": "kr", "late_close_only": "false"}, at(self.MON, "07:28")),
                         at(self.MON, "07:34"))

    def test_us_last_runner_failure_waits_for_the_mac_fallback(self):
        """07:34 깃허브 마지막 시도가 실패해도 07:50 맥 대신 수집이 남았다 — ❌를 미룬다(2026-12-21). 토요일 아침(UTC 금)도."""
        self.assertEqual(la.next_attempt("market_brief.yml", {"market": "us"}, at(self.MON, "22:36")), at(self.MON, "22:50"))
        self.assertEqual(la.next_attempt("market_brief.yml", {"market": "us"}, at("2026-12-18", "22:36")), at("2026-12-18", "22:50"))
        self.assertIsNone(la.next_attempt("market_brief.yml", {"market": "us"}, at("2026-12-19", "22:36")))   # 토요일 UTC — 맥도 안 돈다
        self.assertIsNone(la.next_attempt("market_brief.yml", {"market": "kr", "late_close_only": "false"}, at(self.MON, "07:36")))

    def test_mac_fallback_time_matches_the_launchd_job_in_ops(self):
        ops = (ROOT / "docs" / "ops.md").read_text(encoding="utf-8")
        self.assertIn("kr.it.fermata.usfallback`, 화~토 07:50", ops)
        self.assertEqual(la.MAC_ATTEMPTS[0]["utc"], ["22:50"])

    def test_late_close_presses_do_not_count_as_a_retry_for_the_normal_close(self):
        """16:50·16:57·17:04 누름은 수능일에만 일한다 — 16:34 한국장 실패를 그 누름이 메워 주지 않으니 ❌를 미루지 않는다."""
        self.assertIsNone(la.next_attempt("market_brief.yml", {"market": "kr", "late_close_only": "false"}, at(self.MON, "07:36")))

    def test_weekend_has_no_weekday_retry(self):
        self.assertIsNone(la.next_attempt("stock_db.yml", {}, at("2026-12-12", "08:40")))   # 토요일

    def test_unknown_market_alerts(self):
        """시장을 정하기 전에 죽은 실행은 사슬을 못 찾는다 — 알린다(미루지 않는다)."""
        self.assertIsNone(la.next_attempt("market_brief.yml", {"market": ""}, at(self.MON, "22:22")))

    def test_workflows_use_it_and_alert_when_unsure(self):
        for name in ("market_brief.yml", "stock_db.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            with self.subTest(workflow=name):
                self.assertIn("python3 -m scripts.last_attempt", text)
                self.assertIn("2>/dev/null || echo last)", text)   # 판단을 못 하면 보낸다


if __name__ == "__main__":
    unittest.main()
