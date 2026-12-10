"""시황은 그날 이야기 하나다(2026-12-10) — 종목 나열·헤드라인 인용·인사이트에만 둔 초보자 설명을 관문이 막는다."""
import unittest

from src import editorial_judgment, editorial_title

PRICE = {"watchlist": {
    "MU": {"name": "마이크론", "name_en": "Micron Technology"},
    "AVGO": {"name": "브로드컴", "name_en": "Broadcom"},
    "MSFT": {"name": "마이크로소프트", "name_en": "Microsoft"},
    "TSLA": {"name": "테슬라", "name_en": "Tesla"},
    "DE": {"name": "디어", "name_en": "Deere & Company"},
    "CL=F": {"name": "WTI 원유", "name_en": "WTI Crude Oil"},
}}


def sections(*headings):
    return [{"heading": h, "body": "본문입니다."} for h in headings]


class RoundupTest(unittest.TestCase):
    def test_four_stocks_in_headings_is_a_roundup(self):
        issues = editorial_title.roundup_issues(sections(
            "마이크론은 11.11% 급등했습니다", "브로드컴은 마감 뒤에 실적을 냈습니다",
            "마이크로소프트가 3.98% 하락했습니다", "테슬라는 3거래일 연속 하락했습니다"), PRICE)
        self.assertEqual(len(issues), 1)
        self.assertIn("4개", issues[0])

    def test_one_story_with_three_names_passes(self):
        self.assertEqual(editorial_title.roundup_issues(sections(
            "연준이 금리를 올렸습니다", "마이크론은 왜 11% 올랐나", "마이크론 실적까지 남은 숫자",
            "브로드컴 시간외와 한국 반도체", "그 밖에 움직인 종목", "WTI 원유와 금리",
            "테슬라는 사흘째 밀렸습니다"), PRICE), [])

    def test_name_inside_another_word_and_commodities_do_not_count(self):
        # '미디어'의 '디어'는 디어(Deere)가 아니고, WTI 원유는 종목이 아니다
        self.assertEqual(editorial_title.roundup_issues(sections(
            "미디어 업종이 밀렸습니다", "WTI 원유가 올랐습니다", "마이크론", "브로드컴", "테슬라"), PRICE), [])

    def test_floor_is_six_sections_for_market_briefs(self):
        self.assertEqual(editorial_title.SECTION_FLOORS["시황"], 6)
        issues = editorial_title.collect_heading_issues(sections("가", "나", "다", "라", "마"), kind="시황")
        self.assertTrue(any("6개 이상" in i for i in issues))

    def test_collect_issues_applies_roundup_only_to_market_briefs(self):
        doc = {"title": "", "narrative": sections(
            "마이크론은 올랐습니다", "브로드컴은 실적을 냈습니다", "마이크로소프트는 내렸습니다",
            "테슬라는 밀렸습니다", "어제 확인 지점", "다음 거래일")}
        market = editorial_title.collect_issues(doc, PRICE, kind="시황")
        other = editorial_title.collect_issues(doc, PRICE, kind="기준표")
        self.assertTrue(any("종목 나열" in i for i in market))
        self.assertFalse(any("종목 나열" in i for i in other))


class JudgmentShapeTest(unittest.TestCase):
    def doc(self, narrative_body: str, insight_body: str = ""):
        return {"market": "us", "date": "2026-12-10", "ko": {
            "narrative": [{"heading": "연준이 금리를 올렸습니다", "body": narrative_body}],
            "insight_section": {"stories": [{"body": insight_body}]} if insight_body else {},
            "closing": {"body": "우리는 이렇게 봅니다. 근거는 이것입니다. 12월 11일에 확인합니다.",
                        "check": {"due": "2026-12-11", "what": "S&P500이 6,800 위에서 끝나는지"}}}}

    def test_headline_sourced_sentence_is_blocked(self):
        issues, _ = editorial_judgment.collect_issues(
            self.doc("JP모건은 인상을 예상했습니다. 로이터 헤드라인에 따르면 추가 인상을 예상했습니다."))
        self.assertTrue(any("헤드라인만 보고" in i for i in issues))

    def test_beginner_box_only_in_insight_is_blocked(self):
        body = "JP모건은 HBM과 D램 가격, PER을 근거로 들었습니다."
        issues, _ = editorial_judgment.collect_issues(
            self.doc(body, insight_body="초보자 설명: PER은 주가를 이익으로 나눈 값입니다."))
        self.assertTrue(any("본문 절에 없습니다" in i for i in issues))
        issues, _ = editorial_judgment.collect_issues(
            self.doc(body + " 초보자 설명: PER은 주가를 이익으로 나눈 값입니다."))
        self.assertFalse(any("본문 절에 없습니다" in i for i in issues))


if __name__ == "__main__":
    unittest.main()
