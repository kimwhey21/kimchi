"""시황 인사이트(「이날 새로 알게 된 것」)가 정말 새것인지 본다(2026-12-17).

규칙은 이미 문서에 있었다 — "시세로는 안 보이고 조사해야 알 수 있는 것, 그날 새로 알게 된 것. 채우려고 넣지 않는다"
(`docs/routine_common.md`·`docs/editorial-style.md` 「인사이트 편수는 그날이 정한다」). 검사가 없어서 지켜지지 않았다.
10~12월 시황 174편의 인사이트를 재 보니 **절반(88편 중 42, 86편 중 46)이 앞 열 편 안의 같은 이야기**였다 —
날마다 새로 받는 밸류에이션 재료(내년 이익 기준 PER·목표가까지)를 숫자만 바꿔 "마이크론은 내년 이익 기준 3.6배입니다"로
거의 매일 다시 냈고, 분기에 한 번 나오는 13F를 몇 주 동안 되풀이했다. 본문에 이미 쓴 숫자를 표로 다시 옮긴 날도 있었다
(12/16 미국장: 숫자 11개 중 9개가 본문에 있었다).

두 가지를 막는다.

- `overlap_issues` — 한 편의 숫자 가운데 셋 이상이면서 절반 이상이 본문(절·다음 확인 지점·Take)에 이미 있다.
- `recurring_issues` — 같은 시장 앞 `WINDOW`편(두 주)의 인사이트와 같은 이야기다. 같은 이야기란 숫자를 뺀 소제목이
  `HEADING_SAME` 이상 같거나(글자 두 개씩 묶어 겹침), 표 항목 이름이 둘 이상이고 `LABELS_SAME` 이상 같은 것이다.
  "엔비디아 FWD PER"·"마이크론 목표가까지" 같은 항목 이름은 날마다 같아서 숫자가 바뀌어도 잡힌다.

빼는 것이 답인 날이 많다 — 인사이트는 0편이어도 된다. 오늘 새로 나온 사실(새 등급 변경·새 공시·실적 발표)로 같은
종목을 다시 다룰 때는 소제목과 표가 그 새 사실을 말하게 쓴다. 관문(`editorial_gate`)이 막는다.
"""
from __future__ import annotations

import re

WINDOW = 10          # 같은 시장 앞 열 편 — 평일 두 주
HEADING_SAME = 0.6
LABELS_SAME = 0.5
OVERLAP_MIN = 3

# 숫자 하나 — 단위가 붙으면 단위까지(3.9배와 3.9%는 다른 사실이다). 두 자리 이하 맨숫자와 연도는 날짜·순서에 흔해서 뺀다.
# "621억 6천만달러"는 숫자 하나다 — 큰 단위 뒤의 띄어쓰기를 먼저 붙인다(_join_units).
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?(?:조|억|천만|백만|만)?(?:\d[\d,]*(?:\.\d+)?(?:천만|백만|만))?"
                  r"(?:\s?(?:%p|%|배|달러|원|포인트|bp|주))?")
_JOIN = re.compile(r"(\d)\s?(조|억)\s(\d)")
# 이름 속 숫자는 사실이 아니다 — 'S&P 500'·'나스닥 100'·'코스피 200'·'러셀 2000'·'52주 고점'.
_NAMES = re.compile(r"(?:S&P|나스닥|Nasdaq|코스피|KOSPI|코스닥|러셀|Russell|다우)\s?\d+|\d+주\s?(?:최고|최저|고점|저점|신고가|신저가)")
_STRIP = re.compile(r"[\d.,%+\-·:/()]+")


def _numbers(text: str) -> set[str]:
    out: set[str] = set()
    for match in _NUM.finditer(_JOIN.sub(r"\1\2\3", _NAMES.sub(" ", text or ""))):
        token = match.group().replace(" ", "")
        if re.fullmatch(r"\d{1,2}", token) or re.fullmatch(r"(19|20)\d\d", token):
            continue
        out.add(token)
    return out


def _stories(ko: dict) -> list[dict]:
    return [s for s in (ko.get("insight_section") or {}).get("stories") or [] if isinstance(s, dict)]


def _story_text(story: dict) -> str:
    parts = [str(story.get("body", ""))]
    parts += [f"{row.get('label', '')} {row.get('value', '')}" for row in story.get("table") or [] if isinstance(row, dict)]
    chart = story.get("chart") or {}
    if isinstance(chart, dict):
        parts += [str(v) for v in chart.get("data") or []]
    return " ".join(parts)


def _body_text(ko: dict) -> str:
    parts = [str(s.get("body", "")) for s in ko.get("narrative") or [] if isinstance(s, dict)]
    parts += [str((ko.get("outlook") or {}).get("body", "")), str((ko.get("closing") or {}).get("body", ""))]
    return " ".join(parts)


def _grams(text: str) -> set[str]:
    s = re.sub(r"\s+", "", _STRIP.sub(" ", text or ""))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _labels(story: dict) -> set[str]:
    return {re.sub(r"\s+", "", _STRIP.sub(" ", str(row.get("label", ""))))
            for row in story.get("table") or [] if isinstance(row, dict) and row.get("label")} - {""}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def overlap_issues(ko: dict) -> list[str]:
    body = _numbers(_body_text(ko))
    issues = []
    for index, story in enumerate(_stories(ko), start=1):
        mine = _numbers(_story_text(story))
        repeated = sorted(mine & body)
        if len(repeated) >= OVERLAP_MIN and len(repeated) * 2 >= len(mine):
            issues.append(
                f"인사이트 {index}「{story.get('heading', '')}」 — 숫자 {len(mine)}개 중 {len(repeated)}개"
                f"({', '.join(repeated[:6])})가 본문에 이미 있습니다. 인사이트는 본문에 없는, 조사해서 새로 안 것만 씁니다 — "
                "새 사실이 없으면 이 편을 빼십시오(0편이어도 됩니다).")
    return issues


def same_story(story: dict, earlier: dict) -> bool:
    if _jaccard(_grams(str(story.get("heading", ""))), _grams(str(earlier.get("heading", "")))) >= HEADING_SAME:
        return True
    mine = _labels(story)
    return len(mine) >= 2 and _jaccard(mine, _labels(earlier)) >= LABELS_SAME


def recurring_issues(ko: dict, previous_docs: list[dict]) -> list[str]:
    """previous_docs: 같은 시장의 앞 원고(오래된 순이든 최신순이든) — 날짜를 함께 적으려고 원고째 받는다."""
    earlier = [(str(doc.get("date", "")), s) for doc in previous_docs
               for s in _stories(doc.get("ko") or {})]
    issues = []
    for index, story in enumerate(_stories(ko), start=1):
        hits = sorted({day for day, old in earlier if same_story(story, old)})
        if hits:
            issues.append(
                f"인사이트 {index}「{story.get('heading', '')}」 — {', '.join(hits[-3:])} 글의 인사이트와 같은 이야기입니다"
                f"(앞 {WINDOW}편 안). 「이날 새로 알게 된 것」은 그날 새로 나온 사실만 씁니다 — 같은 종목의 PER·목표가·13F를 "
                "숫자만 바꿔 다시 내지 않습니다. 오늘 새 사실(새 등급 변경·새 공시·실적)이면 소제목과 표가 그 새 사실을 말하게 "
                "쓰고, 아니면 이 편을 빼십시오(0편이어도 됩니다).")
    return issues
