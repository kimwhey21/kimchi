"""인사이트는 새것만 — 본문 숫자를 다시 옮긴 편·앞 두 주와 같은 이야기를 관문이 막는다(2026-12-17, src/editorial_insight.py)."""
import json
import unittest
from pathlib import Path

from src import editorial_insight as ei

ROOT = Path(__file__).resolve().parents[1]


def story(heading, body="", table=None):
    return {"heading": heading, "body": body, "table": table or []}


def ko_with(stories, body="", outlook="", closing=""):
    return {"narrative": [{"heading": "h", "body": body}], "outlook": {"body": outlook}, "closing": {"body": closing},
            "insight_section": {"heading": "이날 새로 알게 된 것", "stories": stories}}


class NumbersTest(unittest.TestCase):
    def test_korean_large_amount_is_one_number(self):
        self.assertEqual(ei._numbers("예상 매출 약 621억 6천만달러 (1년 전 136억 4천만달러)"),
                         {"621억6천만달러", "136억4천만달러"})

    def test_numbers_inside_names_are_not_facts(self):
        self.assertEqual(ei._numbers("S&P 500 편입과 나스닥 100, 코스피 200 선물, 52주 고점보다 51.0% 낮다"), {"51.0%"})

    def test_units_keep_facts_apart(self):
        self.assertEqual(ei._numbers("3.9배와 3.9%"), {"3.9배", "3.9%"})


class OverlapTest(unittest.TestCase):
    BODY = "예상 매출은 약 621억 6천만달러, 예상 주당순이익은 38.44달러, PER은 3.9배, 옵션은 8% 안팎, 목표가까지 73.9%입니다."

    def test_story_that_retabulates_the_body_is_blocked(self):
        s = story("실적 전날 시장이 가격에 넣은 것", "자사주 매입 한도는 351억 6천만달러입니다.",
                  [{"label": "예상 매출", "value": "약 621억 6천만달러"}, {"label": "예상 EPS", "value": "38.44달러"},
                   {"label": "PER", "value": "3.9배"}, {"label": "옵션", "value": "8%"}])
        issues = ei.overlap_issues(ko_with([s], body=self.BODY))
        self.assertEqual(len(issues), 1)
        self.assertIn("0편이어도 됩니다", issues[0])

    def test_story_with_new_numbers_passes(self):
        s = story("자사주 매입 제한이 풀렸습니다", "CHIPS법 조건이 풀려 한도를 351억 6천만달러로 늘렸습니다. 2년 동안 0달러였습니다.",
                  [{"label": "새 한도", "value": "351억 6천만달러"}, {"label": "이전 분기 매입", "value": "0달러"},
                   {"label": "실적 발표", "value": "8% 안팎 등락 예상"}])
        self.assertEqual(ei.overlap_issues(ko_with([s], body=self.BODY)), [])


class RecurringTest(unittest.TestCase):
    def prev(self, date, *stories):
        return {"date": date, "ko": ko_with(list(stories))}

    def test_same_valuation_story_with_new_numbers_is_blocked(self):
        old = self.prev("2026-12-11", story("마이크론은 내년 이익 기준 3.7배입니다"))
        issues = ei.recurring_issues(ko_with([story("마이크론은 내년 이익 기준 3.6배입니다")]), [old])
        self.assertEqual(len(issues), 1)
        self.assertIn("2026-12-11", issues[0])

    def test_same_table_under_a_new_heading_is_blocked(self):
        table = [{"label": "SK하이닉스 예상 PER · 목표가까지", "value": "3.3배 · +148.4%"},
                 {"label": "삼성전자 예상 PER · 목표가까지", "value": "3.8배 · +164.4%"}]
        old = self.prev("2026-12-15", story("싸 보이는 값도 오늘은 하락을 막지 못했습니다", table=table))
        new = ko_with([story("반도체 두 종목은 이익 대비 값이 아주 낮게 매겨져 있습니다", table=table)])
        self.assertEqual(len(ei.recurring_issues(new, [old])), 1)

    def test_same_frame_about_another_company_passes(self):
        old = self.prev("2026-12-01", story("마이크론은 내년 이익 기준 3.6배입니다",
                                           table=[{"label": "마이크론 FWD PER", "value": "3.6배"},
                                                  {"label": "엔비디아 FWD PER", "value": "7.5배"}]))
        new = ko_with([story("테슬라는 내년 이익 기준 170.5배입니다",
                             table=[{"label": "테슬라 FWD PER", "value": "170.5배"},
                                    {"label": "테슬라 목표가까지", "value": "-12%"}])])
        self.assertEqual(ei.recurring_issues(new, [old]), [])

    def test_no_stories_passes(self):
        self.assertEqual(ei.recurring_issues({"insight_section": {"stories": []}}, []), [])
        self.assertEqual(ei.overlap_issues({}), [])


class RealManuscriptsTest(unittest.TestCase):
    """사장님이 본 글(12/16 미국장)과 같은 날 한국장 — 이 검사가 있었으면 관문에서 막혔다."""

    def load(self, name):
        return json.loads((ROOT / "editorial" / name).read_text(encoding="utf-8"))

    def test_us_2026_12_16_insight_repeats_the_body(self):
        self.assertTrue(ei.overlap_issues(self.load("us_2026-12-16.json")["ko"]))

    def test_kr_2026_12_16_insight_repeats_the_day_before(self):
        doc = self.load("kr_2026-12-16.json")
        self.assertTrue(ei.recurring_issues(doc["ko"], [self.load("kr_2026-12-15.json")]))

    def test_gate_runs_both_checks(self):
        text = (ROOT / "src" / "editorial_gate.py").read_text(encoding="utf-8")
        self.assertIn("editorial_insight.overlap_issues(ko)", text)
        self.assertIn("editorial_insight.recurring_issues(", text)
        self.assertIn("count=editorial_insight.WINDOW", text)


class EmptySectionTest(unittest.TestCase):
    """0편이면 소제목도 나가지 않는다 — 본진과 네이버 모두."""

    def test_site_drops_heading_without_stories(self):
        from src import render_html
        self.assertIsNone(render_html._prep_insight_section({"heading": "이날 새로 알게 된 것", "stories": []}))

    def test_naver_drops_heading_without_stories(self):
        from scripts import naver_post
        self.assertEqual(naver_post._story_blocks({"insight_section": {"heading": "이날 새로 알게 된 것", "stories": []}}, None), [])


if __name__ == "__main__":
    unittest.main()
