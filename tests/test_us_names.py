"""미국 편입 종목 이름 — 설립지 표기가 붙은 이름도 표의 한글 이름과 맞아야 한다(2026-12-29 시스코)."""
import unittest
from pathlib import Path

import yaml

from src.fetch_movers import clean_us_name


class UsNames(unittest.TestCase):
    def test_real_screener_names_reach_the_korean_table(self):
        table = yaml.safe_load((Path(__file__).resolve().parents[1] / "config" / "watchlist_us.yaml").read_text(encoding="utf-8"))
        ko = {clean_us_name(k).lower(): v for k, v in table["name_ko_map"].items()}
        for raw, want in {
            "Cisco Systems Inc. Common Stock (DE)": "시스코",
            "UnitedHealth Group Incorporated Common Stock (DE)": "유나이티드헬스",
            "Seagate Technology Holdings PLC Ordinary Shares (Ireland)": "시게이트",
            "Medtronic plc. Ordinary Shares": "메드트로닉",
            "The Boeing Company Common Stock": "보잉",
            "Strategy Inc Class A Common Stock": "스트래티지",
        }.items():
            self.assertEqual(ko.get(clean_us_name(raw).lower()), want, raw)


if __name__ == "__main__":
    unittest.main()
