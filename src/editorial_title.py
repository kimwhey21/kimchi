"""제목·소제목 규칙 — **블로그에 올라가는 모든 글**(시황·기준표·프리뷰·가이드)이 같은 것을 씁니다.

한 곳에 두는 이유 (2026-09-08)
------------------------------
제목과 소제목 규칙은 블로그에 올라가는 모든 글에 같다 — 따로
나뉘어 있으면 고칠 때마다 한쪽이 빠진다. 전에는 후킹 장치·절 수·소제목 길이가
feature_checks(기준표·프리뷰)와 editorial_quality(시황)에 따로 있었고 문서도 셋이었다.
이제 이 모듈 하나가 제목과 소제목을 다 보고, 시황(publish_editorial·editorial_gate)·
기준표·프리뷰(feature_gate)·가이드(publish_guide)가 같은 `collect_issues`를 부른다.
글 종류에 따라 다른 것은 **절 수 하한(SECTION_FLOORS)뿐**이다. 규칙은 여기와
docs/editorial-style.md 「제목 문법」·「소제목」 절에서만 고친다.


왜 필요한가
-----------
2026-09-04에 제목 규칙을 정하고 `docs/editorial-style.md`에 적었지만, 그날 재보니
규칙을 전부 어긴 제목 네 개가 기존 검사를 그대로 통과했다 — 꼬리표를 단 제목,
29.91%를 30%로 반올림한 제목, 벤치마크가 한 번도 쓰지 않은 말을 지어낸 제목,
`왜 ~했을까?`로 되묻는 제목. 이 경로는 사람 검수 없이 바로 공개되므로, 문서에만
적힌 규칙은 지켜지리라는 근거가 "모델이 문서를 읽는다"뿐이었다.

기준의 출처
-----------
벤치마크(재테크농부) 제목 1,089개 중 **시황 계열 199개**를 세었다. 전체로 세면
종목 분석·자료 공지가 섞여 시황의 문법이 묻힌다.

  이유 144회(1위) 중 110회가 "~한 이유" 단정형
  첫 절에 숫자% 41% · 급등/급락 43% · 느낌표 32% · 물음표 34%
  길이 중앙값 48자(p25 38 · p75 56 · p90 64) · 존댓말 어미 4%
  "왜 ~했을까" 식 과거 되묻기는 199개 중 1개
  코앞 0회 · 문턱 0회 · 상한가 0회 · 폭등 7회(급등은 94회)

무엇을 일부러 보지 않는가
-------------------------
- 뼈대(`[종목 N% 급등!] + [~한 이유]`)를 강제하지 않는다. 벤치마크 제목의
  59%는 다른 모양이고, 좋은 제목을 한 형태로 몰면 매일 같은 제목이 나온다.
- 물음표·느낌표·숫자를 요구하지 않는다. 셋 다 절반이 안 된다.
- 영어판 제목은 보지 않는다. 이 문법은 한국어 블로그의 것이다.

즉 **하지 말라고 정한 것만** 막는다. 잘 쓰는 것은 문서와 사람의 몫이다.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


class EditorialTitleError(ValueError):
    """제목이 시황 제목 문법에 어긋날 때 발생합니다."""


# 제목 끝의 꼬리표. 시장과 날짜는 제목 윗줄과 글 주소에 이미 있다.
_TRAILING_TAG = re.compile(r"[\[(][^\])]*(?:시황|브리핑|마감|\d+/\d+|\d+월\s*\d+일)[^\])]*[\])]\s*$")

# 과거를 되묻는 물음표. 설명해 주겠다는 약속이 아니라 퀴즈가 된다.
# 앞을 보는 질문(`반등할 수 있을까?`)은 막지 않는다.
_PAST_QUIZ = re.compile(r"왜\s*[^?]{0,25}?(?:했|았|었|졌|랐|렸|겼|onder)(?:을|나|는지)?까[요?]|왜\s*[^?]{0,25}?(?:했|았|었|졌|랐|렸)(?:나|는가)\s*\?")

# 존댓말 종결. 시황 제목의 4%뿐이라 기본값으로 삼지 않는다.
# 하십시오체 종결은 전부 `니다`로 끝납니다. **이 검사는 막지 않습니다.**
#
# 전에는 "시황 제목의 존댓말 어미는 4%뿐"이라는 옛 표본을 근거로 차단했습니다.
# 2026-09-06에 최근 시황 46편을 다시 세니 15%가 존댓말로 끝났습니다 —
# `미국 주식 급등 이유, 오늘이 매우 중요합니다`, `내일 고용보고서가 결정합니다`.
# 벤치마크가 실제로 쓰는 어법을 우리만 금지하고 있었습니다. 드문 것과 틀린 것은
# 다르므로 상수는 남기되(다른 검사가 참고합니다) 차단은 하지 않습니다.
_POLITE_ENDING = re.compile(r"니다\s*[.!?]?\s*$")

# 벤치마크가 한 번도 쓰지 않은 말. 2026-09-04에 셋 다 지어내 썼다.
_INVENTED = {
    "코앞": "벤치마크 제목 1,089개에 0회입니다.",
    "문턱": "벤치마크 제목 1,089개에 0회입니다.",
    # "상한가"는 2026-11-06 풀었다(사장님 결정) — 한국 독자가 실제로 검색하는 말이고, 한국 시장에는 있는 제도다.
}

# 기간을 가리키는 '이 주'·'이주'(2026-09-26 — 예: `9월 이 주, 목표주가가 두 번 바뀌었습니다`). 둘째 주·2주·이번 주 세 가지로 읽히고, 글은 발행일 뒤에도 읽힌다.
# 벤치마크 155편에 0회('이번 주'는 200회). 며칠에 걸친 일이면 날짜(`9월 15일과 23일`)로, 한 주 안이면 `이번 주`로 쓴다.
# 앞에 한글이 붙은 것('외국인이 주도')은 조사 '이'라 제외한다.
_AMBIGUOUS_WEEK = re.compile(r"(?<![가-힣])이\s?주(?=[,\s]|$)")
_AMBIGUOUS_WEEK_WHY = ("'이 주'는 둘째 주·2주 동안·이번 주 세 가지로 읽힙니다(벤치마크 0회). 며칠에 걸친 일이면 "
                       "날짜로(`9월 15일과 23일`), 한 주 안이면 `이번 주`로 쓰세요.")

# 제목 속 등락률. 벤치마크 최근 104편(2026-08-06~09-05)에서 등락률이 둘 이상인
# 제목은 0개, 하나인 제목도 12개뿐이다(88%는 숫자% 없음). 우리는 9/7·9/8 이틀 연속
# "A 8.47% 급등, B 5.78% 급락. 코스피가 0.58% 하락한 이유."처럼 셋을 나열했고,
# 재테크농부처럼 쓴다(2026-09-08). 숫자 나열은
# 이야기가 아니라 시세표다.
_PCT = re.compile(r"[+\-−]?\d+(?:\.\d+)?\s*%")

_ROUND_HINT = re.compile(r"^(?:대\b|대\s|가까이|안팎|남짓|넘게|이상|미만|가량|쯤)")
# 이름과 등락률 사이에 올 수 있는 것: 조사·부호·공백뿐입니다. 사이에 다른 낱말이
# 끼면 그 숫자는 남의 것입니다("테슬라 -6%, 나스닥 -2%"에서 -2%는 나스닥의 것).
_NAME_TO_PCT = re.compile(r"^[은는이가도의을를,\s]*[+\-−]?\s*(\d+(?:\.\d+)?)\s*%")


def _rounded_from_actual(title: str, price_data: dict) -> list[str]:
    """제목에 적은 종목의 등락률을 어림수로 쓴 경우를 잡습니다.

    `editorial_facts`는 소수점 없는 비율을 일부러 건너뜁니다 — 본문의 "5%대 상승"
    같은 어림수는 정상이기 때문입니다. 그래서 제목에 "30% 급등"이라고 쓰면
    실제가 29.91%여도 대조를 빠져나갑니다. 제목은 그 예외를 두지 않습니다.

    **이름 바로 뒤에 붙은 숫자만** 봅니다. 시세에서 비슷한 값을 찾아 붙이면
    제목에 없는 종목의 숫자를 끌어옵니다 — "인텔 7% 급등"에 (워치리스트에 있는)
    S-Oil의 6.36%가 붙는 식입니다. 실측으로 확인한 오탐입니다.

    `5%대`, `10% 가까이`처럼 어림수임을 밝힌 표현은 그대로 둡니다.
    """
    entries = list((price_data.get("watchlist") or {}).values())
    entries += list((price_data.get("macro") or {}).values())
    names = sorted(
        ((str(e.get("name") or ""), e) for e in entries if e.get("name")),
        key=lambda p: len(p[0]),
        reverse=True,
    )

    issues: list[str] = []
    claimed: list[tuple[int, int]] = []
    for name, entry in names:
        at = title.find(name)
        if at < 0 or any(s <= at < e for s, e in claimed):
            continue
        end = at + len(name)
        claimed.append((at, end))
        match = _NAME_TO_PCT.match(title[end:])
        if not match:
            continue
        raw = match.group(1)
        if "." in raw:
            continue  # 소수점이 있으면 editorial_facts가 시세와 대조합니다
        if _ROUND_HINT.match(title[end + match.end() :].lstrip()):
            continue  # "5%대", "10% 가까이"는 어림수임을 밝힌 표현입니다
        actual = abs(float(entry["change_pct"]))
        if round(actual, 2) == float(raw):
            continue  # 마침 딱 떨어지는 값입니다
        issues.append(
            f"제목의 '{name} {raw}%'는 어림수입니다. 실제 등락률 {actual:.2f}%를 "
            "그대로 쓰세요 — 반올림하면 시세 대조 검사가 그 숫자를 건너뜁니다."
        )
    return issues


# ── 제목의 꼴 — 사장님이 고른 예문집 (2026-09-09, 규칙을 없애고 새로 시작) ────────────
# 옛 규칙을 모두 없애고 대안을 많이 뽑아 고르고, 그 스타일을 분석해 상황에 맞게 쓴다. 실제 상황 아홉 가지로 제목 88개를 뽑았고
# 사장님이 35개를 골랐다. 아래가 그 예문집이다 — 루틴 지시문도 규칙 문장이 아니라 이 예문을
# 싣는다. 재테크농부 통계로 만든 옛 규칙(후킹 일곱 유형, 과거형 질문 금지, 지표 용어 주의,
# 결론 감추기, Checkpoint 날짜 권고)은 전부 버렸다. 남긴 것은 취향이 아니라 사실·화면에
# 관한 장치뿐이다(등락률 둘 이상 금지, 반올림 금지, 꼬리표 금지, 길이, 금지 낱말).
OWNER_PICKS = (
    "하루 만에 4.61%, 이 상승은 어디까지 갈까?",
    "외국인 5조 매수: 7,000선을 앞두고 알아야 할 것",
    "코스피는 왜 오늘 300포인트나 올랐을까",
    "코스피 3.99% 급락, 원인은 전날 미국 채권시장에 있었습니다",
    "외국인과 기관이 4조원을 던졌다. 코스피 6,562",
    "6,562까지 밀린 코스피, 여기서 더 내려갈까?",
    "미국 금리가 흔든 코스피, 하루 낙폭 3.99%",
    "반도체가 무너지자 코스피 전체가 흔들렸습니다",
    "인텔 9% 급등, 이유는 등급 상향과 가격 인상",
    "뉴욕증시 하락, 그런데 AI 인프라 종목은 올랐습니다",
    "지수만 보면 하락장, 종목을 보면 다른 이야기",
    "뉴욕증시 반등. 다음 확인 지점은 금요일 고용보고서",
    "반등의 이유와 반등이 이어지려면 필요한 것",
    "미국 증시 반등 시작? 고용보고서가 결정합니다",
    "금리 하나가 바꾼 하루",
    "내일 밤 9시 30분, 이 숫자가 다음 주 금리를 정합니다",
    "9월 11일 물가지표 앞두고 알아둘 것 세 가지",
    "물가 발표 하루 전, 외국인은 무엇을 샀나",
    "반도체 랠리 사흘째, 오늘 밤도 이어질까",
    "오늘 밤 미국장, 이 종목 셋만 보세요",
    "외국인 매수 재개: 반도체 두 종목에만 몰렸습니다",
    "외국인 수급 체크포인트: 9월 30일까지 볼 것",
    "PER 3.5배 SK하이닉스, 싼 데는 이유가 있습니다",
    "SK하이닉스 밸류에이션 점검: 10월 27일 실적 전에 볼 다섯 가지",
    "마이크론은 6.6배인데 SK하이닉스는 3.5배, 왜 두 배 차이가 날까",
    "SK하이닉스, 7주 뒤 실적이 답한다",
    "메모리 사이클 정점에서 PER이 가장 낮아 보이는 이유",
    "SK하이닉스 지금 사면 안 되는 사람, 사도 되는 사람",
    "목표주가 두 배의 SK하이닉스, 시장이 안 믿는 이유",
    "인텔 CEO의 매수는 진짜일까, 10월 실적 전에 볼 것 세 가지",
    "인텔 CEO의 매수, 믿어도 될까? 판단 기준은 이것입니다",
    "인텔 내부자 매수, 3주 동안 마이너스였던 이유",
    "인텔 CEO 매수 신호: 좋은 신호와 나쁜 신호가 같은 날 나왔습니다",
    "인텔을 CEO 따라 사면 안 되는 이유",
    "인텔: CEO 매수 vs 유상증자, 어느 쪽이 맞을까",
    "디어 사상 최고가, 11월 25일 실적이 답한다",   # 사장님이 직접 고쳐 준 제목(2026-09-09)
    "주 3일 근무 예언: 아마존 3만 명 감원 뒤에 볼 것 세 가지",   # 잡지 견본 제목 후보에서 사장님이 고름(2026-10-12)
    "베이조스의 주 3일 근무, 믿어도 될까? 판단 기준은 이것입니다",   # 같은 날 고름
)
# 사장님이 버린 것 가운데 규칙으로 굳힌 꼴(같은 계열이 두 번 이상 버려진 것만).
OWNER_REJECTS = (
    "5조원이 들어온 코스피, 7,000선 앞에서 멈췄습니다",          # 긴 서술형 존댓말(사실 나열)
    "유가 급등에 다우가 밀린 날, 반도체는 승자가 바뀌었습니다",    # 같은 계열
    "금리 인상 확률이 내려오자 뉴욕증시는 3거래일 만에 반등했다",  # 같은 계열(반말)
    "4개월 만에 돌아온 외국인, 9월 30일까지 이어질까?",           # '돌아온 외국인' 세 번 버림
    "SK하이닉스 지금 사도 될까? 10월 27일에 갈린다",              # 'N월 N일에 갈린다' 날짜 판정 꼴
    "CEO가 자기 돈으로 산 인텔, 10월 22일이 시험대",              # '시험대' 같은 계열
    "오늘 밤 미국장 프리뷰 — 실적은 없고 유가만 있습니다",        # 줄표(—) 제목 두 번 버림
    "코스피 4.61% 급등, 외국인이 하루에 5조원을 샀습니다",        # 숫자 둘(등락률+금액)
    "루멘텀 11%, 인텔 9%: 엔비디아 밖에서 오른 종목들",           # 등락률 둘
)

# ── 2026-09-17: 상위 블로그 제목 450개를 읽고 더한 여섯 축 ─────────────────────────
# 재테크농부 132·김무무 90·경제현미경 90·피우스 90·해외 4곳 40·우리 50개를 같은 잣대로 쟀다.
# 우리 시황 28개 중 11개(40%)가 `A 3.2% 등락, 이유는 B입니다` 한 틀이었다 — 9/9 예문집 35개 가운데
# 가장 쉬운 하나(`인텔 9% 급등, 이유는 등급 상향과 가격 인상`)만 골라 쓴 것이다. 질문 4%·시간 4%·
# 1인칭 0%. 상위 블로그는 주어가 '나'(재테크농부: 매도합니다, 제가 버텼던 이유) 또는 '독자'
# (김무무 99%·경제현미경 67%가 따옴표 인용으로 시작)이고, 시제가 '지금·오늘 밤·40분 뒤'이며,
# 답을 감춘다(재테크농부 "이유" 27% 가운데 다섯에 넷이 `…하락한 이유`로 답을 안 준다).
# 예문집에 여섯 축을 더하고, 관문은 낱개 제목이 아니라
# **최근 다섯 편에 축이 고루 있는지**를 본다(axis_issues). 예문은 이 조사에서 뽑은 것이다.
AXIS_PICKS = {
    "시간": ("반도체 반등, 진짜 방향은 새벽 3시에 정해집니다",
           "오늘 밤 FOMC 전에 확인할 것은 딱 둘입니다",
           "내일 외국인이 답합니다, 코스피 6,700"),
    "질문": ("이 반등, 내일도 이어질까?",
           "지금 반도체 사도 될까? 판단 기준은 이것입니다",
           "코스피 7,000 재돌파할까? 이번 주 확인할 것"),
    "감춤 이유": ("반도체가 오늘 가장 크게 빠진 이유",
              "지수가 오르는데 불안한 이유",
              "코스피가 7,000선 앞에서 멈춘 이유"),
    "독자": ("내일 아침 이것 하나만 보세요",
           "물타기 전에 볼 것 세 가지",
           "지금 확인할 것은 딱 두 가지"),
    "내 돈": ("250만원 넘으면 165만원 냅니다: 미국주식 양도세",
            "1억을 넣으면 월 얼마: 커버드콜 ETF 계산",
            "26만원이 67만원이 되려면 필요한 것"),
    "1인칭": ("우리가 오늘 반도체를 사지 않는 이유",
            "우리가 FOMC 전에 현금을 남기는 이유",
            "우리는 이 반등을 따라가지 않습니다"),
    "인용": ("\"이렇게 싸다고?\" 삼성전자 PER 3.6배, 시장이 안 믿는 이유",
           "\"FOMC만 넘기면 끝인 줄 알았죠\" 네 마녀의 날 앞둔 미국장"),
}

# 고른 35개를 꼴로 나누면 이렇다. 제목은 이 중 하나의 꼴이어야 한다(관문이 본다).
HOOKS = {
    "질문": r"\?|까요?$|까\s*$|[았었였했]나\s*$|일까|될까|갈까|볼까|날까|맞을까|샀나|었나|였나|있었나",   # '하나'는 질문이 아니다(2026-09-18)
    "콜론": r"^[^:：]{2,24}[:：]\s",                                   # `외국인 5조 매수: …알아야 할 것`
    "이유·원인": r"이유|원인은|답한다|답합니다|때문|정합니다|정해집니다|결정합니다|판단 기준",
    "독자에게 주는 것": r"볼 것|알아야 할 것|알아둘 것|확인할 것|필요한 것|보세요|마세요|보면 됩니다|[한두세네]?\s*가지|딱 [둘셋하]|셋만|둘만|하나만|사람|이것입니다|보기 전에|전에 볼",
    "대비·인과": r"그런데|그러나|오히려|만 보면|지자 |하자 |자 [가-힣]+가 ",   # `지수만 보면 하락장, 종목을 보면 다른 이야기`
    "기록·움직임": r"급등|급락|폭락|반등|무너|흔들|던졌|최고|최저|사상|째|만에|\d+(?:\.\d+)?%|\d,\d{3}",
    "시한": r"오늘 밤|오늘|내일|지금|새벽|\d+시|\d+분 뒤|이번 ?주|다음 ?주|\d+월 \d+일|\d+주 뒤|하루 전|앞두고|점검|체크포인트",
    # 2026-09-17 더한 축(AXIS_PICKS) — 1인칭 원칙은 추천이 아니다(「판단」 절).
    "1인칭": r"우리가|우리는|저희가|저희는",
    "내 돈": r"\d[\d,.]*\s*(?:만원|억|조|달러|원)[^,:]*(?:넣으면|넘으면|되려면|얼마|냅니다|받습니다|드는)",
    "인용": r"^[“\"']",
}
_SHORT_TITLE = 22   # `금리 하나가 바꾼 하루`처럼 짧은 단정은 장치 없이도 제목이다

# 버린 꼴 — 관문이 막는다.
_REJECTED_SHAPES = (
    (re.compile(r"돌아온 외국인|외국인이 돌아왔|돌아온 (?:기관|개인)"), "'돌아온 외국인' 계열은 사장님이 세 번 버렸습니다. `외국인 매수 재개: …`, `외국인이 다시 사기 시작했다`."),
    (re.compile(r"\d+일에 (?:갈린다|가른다|갈립니다|정해진다)|시험대|판가름"), "'N월 N일에 갈린다'·'시험대' 같은 날짜 판정 꼴은 버렸습니다. 날짜는 `…전에 볼 것 세 가지`, `…까지 볼 것`처럼 독자가 할 일과 함께."),
    (re.compile(r"[—–]"), "줄표(—)가 든 제목은 버렸습니다. 쉼표·마침표·콜론으로 잇습니다."),
    (re.compile(r"(?=.*\d+(?:\.\d+)?%)(?=.*\d[\d,.]*\s*(?:조원|억원|억달러|만달러|포인트))"), "등락률과 금액(또는 포인트)을 한 제목에 같이 쓴 것은 버렸습니다. 숫자는 하나면 충분합니다."),
)


_NARRATIVE_END = re.compile(r"(?:습니다|했다|였다|었다|갔다|왔다)\s*$")
_PROMISE = re.compile(r"이유|원인|때문|그런데|그러나|오히려|\?|까\s*$|나\s*$|[:：]\s|정합니다|결정|답한다|판단")


# 답을 제목에서 다 말하는 꼴 — `…, 이유는 B입니다`, `…의 이유, B`. 다섯 편에 한 번만(axis_issues).
_REVEALED = re.compile(r"(?:이유|원인)(?:는|은)\s*\S|이유[,:]\s")
# 분포를 보는 세 축. 낱개 제목은 어느 축이어도 되지만, 최근 다섯 편에 셋이 다 있어야 한다.
_AXIS = {
    "시간": re.compile(r"오늘|내일|지금|새벽|\d+시\b|\d+분 뒤|이번 ?주|다음 ?주|앞두고|하루 전|밤"),
    "질문": re.compile(HOOKS["질문"]),
    "독자": re.compile(r"보세요|마세요|볼 것|알아야 할 것|알아둘 것|확인할 것|하나만|둘만|셋만|가지|사람|이것입니다|기준은|보기 전에|전에 볼"),
}
_AXIS_KINDS = ("시황", "프리뷰")   # 상시 글(가이드·기준표)에는 '시간' 축이 억지라 분포 검사를 걸지 않는다


def title_axes(title: str) -> list[str]:
    return [name for name, pattern in _AXIS.items() if pattern.search(str(title or ""))]


def revealed_reason(title: str) -> bool:
    return bool(_REVEALED.search(str(title or "")))


def axis_issues(title: str, recent_titles: list[str] | None, kind: str | None = None) -> list[str]:
    """축 분포(2026-09-17). 최근 네 편 + 이 제목 = 다섯 편 안에서 본다.

    ① `…, 이유는 B입니다` 답 노출형은 다섯 편에 한 번 — 우리 시황 28편 중 11편이 이 꼴이었다.
    ② 시황·프리뷰: 최근 네 편에 없는 축(시간·질문·독자)이 있으면 이 제목이 그중 하나여야 한다.
       한 편이 한 축씩 메우면 다섯 편 안에 세 축이 다 들어온다.
    """
    recent = [str(r) for r in (recent_titles or []) if str(r).strip()][-4:]
    if not title:
        return []
    issues: list[str] = []
    if kind == "프리뷰" and not ({"시간", "독자"} & set(title_axes(title))):
        issues.append(
            f"프리뷰 제목은 오늘 밤을 가리켜야 합니다 — {title!r}은 어젯밤 요약입니다. 시간 축이나 독자 축을 넣으세요: "
            "`반도체 랠리 사흘째, 오늘 밤도 이어질까`, `오늘 밤 미국장, 이 종목 셋만 보세요`(사장님 예문), "
            f"`{AXIS_PICKS['시간'][0]}`.")
    if not recent:
        return issues
    if revealed_reason(title):
        twins = [r for r in recent if revealed_reason(r)]
        if twins:
            issues.append(
                f"답을 제목에서 다 말하는 꼴('…, 이유는 B입니다')이 최근 글에 이미 있습니다: '{twins[-1]}'. "
                "다섯 편에 한 번만 — 우리 시황 28편 중 11편이 이 꼴이었습니다(2026-09-17). 답을 감추거나"
                f"(`{AXIS_PICKS['감춤 이유'][0]}`), 시간·질문·독자 축으로 쓰세요.")
    if re.match(HOOKS["인용"], title):
        # 인용꼴(`"이렇게 싸다고?" …`)도 다섯 편에 한 번 — 문서(「더한 축 여섯」 7)가 그렇게 약속한다.
        quoted = [r for r in recent if re.match(HOOKS["인용"], r)]
        if quoted:
            issues.append(f"따옴표 인용으로 시작하는 제목이 최근 글에 이미 있습니다: '{quoted[-1]}'. "
                          "다섯 편에 한 번을 넘기면 낚시로 읽힙니다 — 다른 축으로 쓰세요.")
    if kind in _AXIS_KINDS:
        missing = [a for a in _AXIS if not any(_AXIS[a].search(r) for r in recent)]
        if missing and not (set(title_axes(title)) & set(missing)):
            examples = " / ".join(f"{a}: `{AXIS_PICKS[a][0]}`" for a in missing)
            issues.append(
                f"최근 네 편에 {'·'.join(missing)} 축이 없는데 이 제목도 그 축이 아닙니다. 이번 제목은 그중 하나로 — "
                f"{examples}. (상위 블로그 제목 450개 조사, 2026-09-17: 재테크농부는 시간 30%·질문 26%, "
                "김무무는 질문 72%인데 우리 시황은 시간 4%·질문 4%였습니다.)")
    return issues


def _plain_narrative(title: str) -> bool:
    """26자를 넘는 서술형 문장인데 약속·질문·콜론이 하나도 없는 것 — 사장님이 버린 계열."""
    bare = title.strip()
    return len(bare) > 26 and bool(_NARRATIVE_END.search(bare)) and not _PROMISE.search(bare)


def hook_names(title: str) -> list[str]:
    names = [name for name, pattern in HOOKS.items() if re.search(pattern, title)]
    if not names and 0 < len(title.strip()) <= _SHORT_TITLE:
        names.append("짧은 단정")
    return names


# ── 소제목·절 수 (모든 글) ─────────────────────────────────────────────────────
# 벤치마크 최근 104편의 번호 소제목 556개: 길이 중앙값 23자, p75 32자, 4~8자 명사 토막은
# 4%뿐. 편당 개수 중앙값 14(p25 12). 우리 9/8 한국장은 6절, 소제목 30~35자였다.
HEADING_MAX_CHARS = 32
HEADING_MIN_CHARS = 6      # "1. 지금 숫자"(5자) 같은 슬라이드 라벨 — 드문 것이라 알려만 준다
SECTION_FLOORS = {"시황": 6,   # 시황 6: 2026-12-10 이야기 하나로 묶는 구조(벤치마크 시황 60편 소제목 중앙값 7·p25 6)
                  "기준표": 5, "프리뷰": 10, "가이드": 5,   # 프리뷰 10: 2026-09-17 메인 글로 확대
                  "주간 결산": 5, "다음 주 일정": 4,   # 주말 편성(2026-09-12)
                  "Guide": 5, "이벤트": 4,             # 유입 편성(2026-09-12): 영어 가이드·이벤트 글
                  "매거진": 4,                       # 두 번째 네이버 블로그(2026-09-13)
                  "칼럼": 5}                         # 오늘의 한 편(2026-10-13): 도입 + 소제목 절 넷 이상
_HEADING_NUMBER = re.compile(r"^\s*\d{1,2}\.\s*")

# 소제목의 "꼴" (2026-09-08 — 재테크농부의 표현과 말투를 배운다.
# 사람이 쓴 것처럼 보여야 하고 AI 같은 표현은 쓰지 않는다)
#
# 재테크농부 소제목 462개를 꼴로 나누면 — 완전한 문장(~습니다) 46% · 짧은 이름표(`오늘
# 투자심리`, `프리장 주요 종목`) 33% · 질문 8% · 반말 문장 4% · "수식절+명사" 6%(그것도
# `반도체주가 다시 흔들린 이유`처럼 이유·방법·영향으로 끝남) · "…한 것" 0.6%.
# 우리 최근 66개는 "수식절+명사"가 24%(`가속으로 답한 스노우플레이크`, `예상을 넘고도
# 하락한 브로드컴`), "…한 것" 4%(`엔비디아가 산 것`), "…고, …고" 4%(`메모리는 오르고,
# 설계는 내리고`)였다. 이 셋이 기계가 뽑은 헤드라인처럼 읽히는 지점이다.
# 회사 이름으로 끝나는 헤드라인 꼴만 **막고**, 보통 명사(`너무 강했던 고용`)는 알려만 준다 —
# 벤치마크에도 후자는 있다. 회사 이름은 두 시장의 워치리스트 설정(코어·한글 표기표)과
# 그날 시세(편입 종목)에서 온다.
_HEADLINE_TAIL = re.compile(
    r"[가-힣]{1,8}(?:한|된|린|른|난|온|본|친|든|산|던|운|긴|킨|쓴|준|센|낸|깬)\s+([A-Za-z가-힣()·]+)$")
_SENTENCE_END = re.compile(r"(?:습니다|입니다|합니다|됩니다|다|요|까|나|\?|!)\s*$")
_NOMINAL_END = re.compile(r"([가-힣]+)\s?것\s*$")


@functools.lru_cache(maxsize=1)
def _configured_names() -> frozenset[str]:
    names: set[str] = set()
    for market in ("kr", "us"):
        path = ROOT / "config" / f"watchlist_{market}.yaml"
        if not path.exists():
            continue
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for row in config.get("watchlist") or []:
            for key in ("name", "name_en"):
                if row.get(key):
                    names.add(str(row[key]).strip())
        for value in (config.get("name_ko_map") or {}).values():
            names.add(str(value).strip())
    return frozenset(n for n in names if n)


def _headline_shape(bare: str, names: frozenset[str] | set[str]) -> tuple[bool, str] | None:
    """`가속으로 답한 스노우플레이크`처럼 [수식절]+[이름]으로 끝나는 헤드라인 꼴.

    (막는가, 안내문)을 돌려준다. 끝 낱말이 회사 이름이면 막고, 보통 명사면 알려만 준다.
    """
    if _SENTENCE_END.search(bare):
        return None
    match = _HEADLINE_TAIL.search(bare)
    if not match:
        return None
    tail = match.group(1).strip("()·")
    company = any(tail == n or tail.endswith(n) for n in names if len(n) >= 2)
    text = ("수식절로 꾸민 이름으로 끝나는 헤드라인 꼴입니다(우리 24%, 벤치마크 6%뿐이고 그마저 "
            "`~한 이유`·`~하는 방법`). 사람이 말하듯 문장으로 쓰세요 — "
            "`예상을 넘고도 하락한 브로드컴` → `브로드컴은 예상을 넘기고도 하락했습니다`, "
            "짧게 가려면 이름표로 — `브로드컴 실적`.")
    return company, text




# `초보자 설명: 순매수는 …`처럼 본문 블록의 라벨을 소제목에 올린 것(2026-09-08, 기준표
# 시험 실행). `라벨: 내용` 꼴 자체는 재테크농부도 쓴다(`실적 성적표: 무엇이 예상을 넘었나`) —
# 막는 것은 초보자 설명·요약·참고처럼 **문단 첫머리에 다는 라벨**이 소제목이 된 경우다.
# 그것은 기계가 표에 붙인 제목처럼 읽힌다. 콜론 뒤에 띄어쓰기가 있을 때만 잡는다.
_BLOCK_LABEL_HEADING = re.compile(
    r"^(?:초보자(?:용)?(?:\s*설명)?|요약|한\s*줄\s*요약|참고|주의|정리|핵심\s*정리|팁|TIP)\s*[:：]\s+\S", re.I)


# 기준표(Checkpoint) 제목은 확인 날짜를 넣는 것이 기본이다(2026-09-09, 사용자 결정). 라벨을 제목에
# 넣는 대신 날짜가 "확인 지점이 있는 글"이라는 성격을 드러낸다. 재테크농부도 "이번주"로 시작하는
# 제목을 8편 쓴다. 막지는 않고 알려만 준다 — 날짜 없이도 좋은 제목이 있다.
_DATE_HOOK = re.compile(r"\d{1,2}월|\d{1,2}일|이번\s*주|다음\s*주|까지|월말|분기")


# ── 같은 틀 반복 (2026-09-09) ──
# 낱개 규칙(길이·후킹·꼬리표)은 다 지키면서도 매일 같은 틀이 나왔다. 제목은 "A는 …했는데
# B는 오히려 …"(대비) 아니면 "…, N월 N일에 갈린다"였고 — Checkpoint 목록 일곱 편 중 다섯이
# '갈린다'로 끝났다(사람이 그렇게 지었다) — 소제목은 열에 아홉이 '~습니다' 문장이었다.
# 벤치마크: 대비형 제목 104편 중 4편, 소제목은 절반 안팎이 문장이고 나머지는 짧은 이름표와
# 질문. 규칙이 "틀을 바꿔라"고만 적혀 있으면 사람도 기계도 안 바꾼다 — 그래서 최근 글과
# 대조해 관문이 막는다.
_CONTRAST = re.compile(r"는데|지만|그런데|오히려|반대로|홀로|정반대|만 [가-힣]{1,6}(?:했|올|내|무너|뛰|빠|오른|내린)")
_LAST_WORD_SYNONYMS = {
    "갈린다": "갈린다", "가른다": "갈린다", "갈립니다": "갈린다", "갈릴까": "갈린다", "정한다": "갈린다",
    "결정한다": "갈린다", "판가름": "갈린다", "있다": "있다", "있습니다": "있다",
}
_NAME_COMMA = re.compile(r"^[A-Za-z가-힣·&]{2,12},\s")


def last_word(text: str) -> str:
    """제목·소제목의 마지막 낱말(문장부호 제외). 비슷한 말은 하나로 본다(갈린다=가른다=정한다)."""
    words = re.sub(r"[?!.,\s]+$", "", str(text or "")).split()
    word = words[-1] if words else ""
    return _LAST_WORD_SYNONYMS.get(word, word)


def title_frame(title: str) -> dict:
    return {"contrast": bool(_CONTRAST.search(title)), "date": bool(_DATE_HOOK.search(title)),
            "ending": heading_shape(title), "last": last_word(title),
            "axes": title_axes(title), "revealed": revealed_reason(title)}


def heading_shape(text: str) -> str:
    """소제목의 꼴 — 질문·존댓말 문장·반말 문장·이름표(명사구)."""
    bare = _HEADING_NUMBER.sub("", str(text or "")).strip()
    if bare.endswith("?") or re.search(r"(까|[았었였했]나|일까요|을까요)$", bare):   # '확인할 것 하나'는 이름표
        return "질문"
    if re.search(r"(습니다|니다)$", bare):
        return "존댓말 문장"
    if re.search(r"(다|었다|였다|했다|린다|른다|졌다)$", bare):
        return "반말 문장"
    return "이름표"


# ── 같은 주인공·같은 어구 (2026-09-18) ─────────────
# 독자 피드 다섯 편에서 '은행주'가 셋, '3년 2개월 만의 금리 인상'이 둘이었다. 목록별 검사는 전부 통과했다 —
# 그래서 이제 `recent_titles`는 독자가 보는 한 줄(`title_feed`)이고, 뼈대뿐 아니라 **주인공과 어구**도 본다.
# 주인공 = 워치리스트 종목 이름 + 아래 시장 낱말. 다섯 편에 둘까지(최근 네 편에 이미 둘이면 막는다).
_SUBJECTS = ("은행주", "금융주", "반도체", "국채금리", "금리", "FOMC", "연준", "유가", "환율", "외국인", "기관",
             "코스피", "코스닥", "나스닥", "다우", "S&P", "뉴욕증시", "미국장", "한국장", "물가", "CPI", "고용",
             "실적", "관세", "달러", "비트코인", "AI", "메모리")
_PHRASE_MIN = 7      # 공백·문장부호·숫자를 뺀 글자 수. `오늘 밤 미국장`(6)·`코스피 7,000`(3)은 되고 `3년 2개월 만의 금리 인상`(9)은 막힌다.
_STRIP = re.compile(r"[\s,.:;?!\"'“”‘’·()\[\]]")


def title_subjects(title: str) -> list[str]:
    """제목에 나온 주인공(종목·지수·업종·사건) — 긴 이름에 포함된 짧은 이름('국채금리' 안의 '금리')은 뺀다."""
    text = str(title or "")
    found: list[str] = []
    for name in sorted(_configured_names() | set(_SUBJECTS), key=len, reverse=True):
        if len(name) < 2:
            continue   # '델' 한 글자는 '모델'에도 걸린다
        if name.isascii():
            if re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text):
                found.append(name)
        elif name in text:
            found.append(name)
    kept = [n for n in found if not any(n != m and n in m for m in found)]
    return sorted(set(kept), key=text.find)


def shared_phrase(a: str, b: str) -> str:
    """두 제목이 공유하는 가장 긴 연속 어구 — 공백·문장부호를 빼고 재고, 결과는 `a`의 원문 그대로."""
    xa = [(ch, i) for i, ch in enumerate(str(a or "")) if not _STRIP.match(ch)]
    xb = [ch for ch in str(b or "") if not _STRIP.match(ch)]
    best = (0, 0)   # (길이, a에서 끝나는 자리)
    prev = [0] * (len(xb) + 1)
    for i in range(1, len(xa) + 1):
        cur = [0] * (len(xb) + 1)
        for j in range(1, len(xb) + 1):
            if xa[i - 1][0] == xb[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best[0]:
                    best = (cur[j], i)
        prev = cur
    if not best[0]:
        return ""
    start, end = xa[best[1] - best[0]][1], xa[best[1] - 1][1]
    return str(a)[start:end + 1]


def subject_issues(title: str, recent_titles: list[str] | None) -> list[str]:
    """같은 주인공은 다섯 편에 둘까지, 같은 어구(7자 이상)는 다섯 편에 한 번."""
    recent = [str(r) for r in (recent_titles or []) if str(r).strip()][-4:]
    if not title or not recent:
        return []
    issues: list[str] = []
    for name in title_subjects(title):
        hits = [r for r in recent if name in r]
        if len(hits) >= 2:
            issues.append(
                f"'{name}'이(가) 독자가 보는 최근 네 편 중 {len(hits)}편의 제목에 이미 있습니다('{hits[-1]}') — "
                "이 글까지 다섯 편에 셋이면 같은 글로 읽힙니다(2026-09-18 '은행주' 셋). 다른 이름으로 부르거나"
                "(은행주→JP모건·금융주, 반도체→마이크론) 그날의 다른 주인공을 앞세우세요.")
    for r in recent:
        phrase = shared_phrase(title, r)
        if len(re.sub(r"[\d,.%]", "", _STRIP.sub("", phrase))) >= _PHRASE_MIN:   # 이름+숫자(`코스피 7,000`)는 어구가 아니다
            issues.append(f"'{phrase}' — 최근 글 '{r}'에 이미 쓴 어구입니다. 같은 말은 다섯 편 안에서 두 번 쓰지 않습니다"
                          "(2026-09-18 '3년 2개월 만의 금리 인상' 둘).")
            break
    return issues


def frame_issues(title: str, recent_titles: list[str] | None) -> list[str]:
    """독자가 보는 최근 다섯 편(`title_feed` — 한국장·미국장·프리뷰·기준표·주간 한 줄; 가이드는 같은 시리즈)과
    뼈대·주인공·어구가 겹치면 막는다. 2026-09-18까지는 같은 목록만 봤다."""
    recent = [str(r) for r in (recent_titles or []) if str(r).strip()][-5:]
    if not title or not recent:
        return []
    issues: list[str] = []
    mine = title_frame(title)
    if mine["contrast"]:
        twins = [r for r in recent if _CONTRAST.search(r)]
        if twins:
            issues.append(f"'A는 …했는데 B는 오히려 …' 대비 꼴이 최근 글과 겹칩니다: '{twins[-1]}'. 벤치마크 104편 중 "
                          "대비형은 4편뿐입니다 — 다섯 편에 한 번만. 이유형·질문형·이름표형·기록형 중 다른 틀로 쓰세요.")
    if mine["last"] and last_word(recent[-1]) == mine["last"]:
        issues.append(f"바로 앞 글과 같은 말('{mine['last']}')로 끝납니다: '{recent[-1]}'. 목록에서 나란히 보이면 같은 글로 읽힙니다.")
    same = [r for r in recent if last_word(r) == mine["last"]]
    if mine["last"] and len(same) >= 2 and not (last_word(recent[-1]) == mine["last"]):
        issues.append(f"최근 다섯 편 중 {len(same)}편이 같은 말('{mine['last']}')로 끝납니다 — 이 글까지 셋입니다. 다른 어미로 쓰세요.")
    issues += subject_issues(title, recent)
    return issues


# ── 후보 셋에서 가장 먼 것을 고른다 (2026-09-18) ────────────────────────────────
# 지적 다섯 번(9/4·9/6·9/8·9/9·9/18)의 공통 원인: 관문은 "안 되는 것"을 거르는 문인데, 쓰는 쪽은 그 문을 넘는
# **최소**를 찾는다 — 9/17에 예문 35개 중 가장 쉬운 하나가 시황 28편 중 11편, 축 규칙 뒤에는 `…까?`가 7편 중 5편.
# 금지 규칙으로는 다양성이 나오지 않는다. 그래서 문을 **고르는 문**으로 바꾼다: 원고에 후보 셋 이상을 축을
# 달리해 적고(`ko.title_candidates`), 관문이 후보마다 독자 피드와의 **거리 점수**를 매겨 가장 먼 것을 제목으로
# 요구한다. 후보는 셋 다 나가도 되는 제목이어야 한다 — 점수는 '다름'을 재지 '좋음'을 재지 않는다.
CANDIDATE_KINDS = ("시황", "프리뷰", "기준표", "주간 결산", "다음 주 일정", "이벤트", "매거진", "칼럼")   # 독자 피드 글 + 잡지(2026-10-12) + 칼럼(2026-10-13)
MAGAZINE_CANDIDATES_FROM = "2026-10-13"   # 잡지 제목 후보는 이 날짜 원고부터(그전 원고는 후보 없이 쓰였다)
CANDIDATE_MIN = 3
RARE_AXES = ("1인칭", "내 돈", "인용", "감춤 이유")   # 예문집에 있지만 거의 안 쓰는 축 — 최근 열 편에 없으면 +1


def title_axes_all(title: str) -> set[str]:
    """일곱 축 전부 — 분포 검사의 셋(시간·질문·독자)에 1인칭·내 돈·인용·감춤 이유를 더한 것."""
    text = str(title or "")
    axes = set(title_axes(text))
    for name in ("1인칭", "내 돈", "인용"):
        if re.search(HOOKS[name], text):
            axes.add(name)
    if "이유" in text and not revealed_reason(text):
        axes.add("감춤 이유")
    return axes


# 잡지 제목 점수(2026-10-22): 축마다 가산하니 두 마디를 이어 축을 여럿 담은 긴 제목이 늘 이겼고(10/13~22 평균 35자,
# 견본 꼬리 '볼 것 세 가지·이것입니다'가 30편 중 11편), 앞 글과 꼴을 바꾸면 주는 가산이 세 편 중 한 편을 억지 꼴로 밀었다.
# 잡지만 길이·두 마디·견본 꼬리를 감점하고 꼴 바꾸기 가감은 하지 않는다.
MAGAZINE_TITLE_MAX = 32
_MAGAZINE_TAIL = re.compile(r"이것입니다|세 가지|볼 것|읽는 법|알아 둘 것")
_TWO_CLAUSE = re.compile(r"\S[:?]\s+\S")


def magazine_title_score(title: str, recent_titles: list[str] | None) -> tuple[int, list[str]]:
    text = str(title or "").strip()
    score, why = 0, []
    if len(text) > MAGAZINE_TITLE_MAX:
        score -= 2; why.append(f"-2 {len(text)}자(잡지 제목은 {MAGAZINE_TITLE_MAX}자 안)")
    if _TWO_CLAUSE.search(text):
        score -= 2; why.append("-2 콜론·물음표로 두 마디를 이음")
    tail = _MAGAZINE_TAIL.search(text)
    if tail and any(_MAGAZINE_TAIL.search(str(r)) for r in (recent_titles or [])[-5:]):
        score -= 3; why.append(f"-3 '{tail.group(0)}' 꼬리가 최근 다섯 편에 있음")
    return score, why


def title_distance(title: str, recent_titles: list[str] | None, kind: str | None = None) -> tuple[int, list[str]]:
    """독자 피드와 얼마나 다른가 — (점수, 이유). 높을수록 멀다. 최근 네 편과 재고, 드문 축은 열 편과 잰다."""
    recent = [str(r) for r in (recent_titles or []) if str(r).strip()][-10:]
    near = recent[-4:]
    text = str(title or "")
    score, why = 0, []
    mine = title_axes_all(text)
    near_axes: set[str] = set().union(*(title_axes_all(r) for r in near)) if near else set()
    for axis in _AXIS:
        if axis in mine and axis not in near_axes:
            score += 2; why.append(f"+2 {axis} 축(최근 네 편에 없음)")
    for axis in RARE_AXES:
        if axis in mine and not any(axis in title_axes_all(r) for r in recent):
            score += 1; why.append(f"+1 {axis} 축(최근 열 편에 없음)")
    subjects = title_subjects(text)
    hits = [s for s in subjects if any(s in r for r in near)]
    if subjects and not hits:
        score += 1; why.append("+1 최근 네 편에 없던 주인공")
    for s in hits:
        score -= 1; why.append(f"-1 '{s}'가 최근 네 편에 있음")
    if near and kind != "매거진":
        prev = near[-1]
        if heading_shape(text) != heading_shape(prev):
            score += 1; why.append(f"+1 바로 앞 글({heading_shape(prev)})과 다른 꼴({heading_shape(text)})")
        else:
            score -= 1; why.append(f"-1 바로 앞 글과 같은 꼴({heading_shape(text)})")
        if set(hook_names(text)) == set(hook_names(prev)):
            score -= 1; why.append("-1 바로 앞 글과 같은 훅 묶음")
    if _CONTRAST.search(text) and any(_CONTRAST.search(r) for r in near):
        score -= 2; why.append("-2 대비 꼴이 최근 네 편에 있음")
    if revealed_reason(text) and any(revealed_reason(r) for r in near):
        score -= 2; why.append("-2 답 노출형이 최근 네 편에 있음")
    if kind == "매거진":
        extra, more = magazine_title_score(text, recent)
        score += extra; why += more
    return score, why


def rank_candidates(candidates: list[str], recent_titles: list[str] | None,
                    price_data: dict | None = None, kind: str | None = None) -> list[dict]:
    """후보마다 {title, ok, issues, score, why} — 점수 높은 순, 관문에 막히는 후보는 맨 뒤."""
    rows = []
    for raw in candidates:
        c = str(raw or "").strip()
        if not c:
            continue
        issues = collect_title_issues(c, price_data, recent_titles=recent_titles, kind=kind)
        score, why = title_distance(c, recent_titles, kind)
        rows.append({"title": c, "ok": not issues, "issues": issues, "score": score, "why": why})
    rows.sort(key=lambda r: (not r["ok"], -r["score"]))
    return rows


def candidate_issues(ko: dict, recent_titles: list[str] | None, price_data: dict | None = None,
                     kind: str | None = None, date: str | None = None) -> list[str]:
    """후보 셋 이상·축 둘 이상, 후보는 셋 다 낱개 규칙을 지키고, 제목은 후보 가운데 점수가 가장 높은 것."""
    if kind not in CANDIDATE_KINDS:
        return []
    if kind == "매거진" and str(date or "") < MAGAZINE_CANDIDATES_FROM:
        return []
    title = str(ko.get("title") or "").strip()
    raw = ko.get("title_candidates")
    candidates = [str(c).strip() for c in raw if str(c or "").strip()] if isinstance(raw, list) else []
    if not candidates:
        return ["제목 후보가 없습니다 — `ko.title_candidates`에 셋 이상을 축을 달리해 적고 "
                "`python -m scripts.title_pick`으로 점수를 본 뒤 가장 높은 것을 `ko.title`로 삼으세요"
                "(관문은 거르는 문이 아니라 고르는 문입니다)."]
    uniq = list(dict.fromkeys(candidates))
    issues: list[str] = []
    if len(uniq) < CANDIDATE_MIN:
        issues.append(f"제목 후보가 {len(uniq)}개입니다 — 셋 이상, 서로 다른 축으로 쓰세요.")
    if len(uniq) >= 2 and len({frozenset(title_axes_all(c)) for c in uniq}) < 2:
        issues.append("후보의 축이 모두 같습니다 — 시간·질문·독자·1인칭·내 돈·인용·감춤 이유 가운데 둘 이상으로 나눠 쓰세요.")
    for c in uniq:
        bad = collect_title_issues(c, price_data, kind=kind)   # 피드와 무관한 낱개 규칙 — 후보는 셋 다 나갈 수 있어야 한다
        if bad:
            issues.append(f"후보 {c!r}는 제목 규칙에 걸립니다: {bad[0][:90]}")
    if title not in uniq:
        issues.append(f"제목 {title!r}이 후보에 없습니다 — `ko.title`은 `ko.title_candidates` 가운데 하나여야 합니다.")
        return issues
    ranked = rank_candidates(uniq, recent_titles, price_data, kind)
    passing = [r for r in ranked if r["ok"]]
    mine = next(r for r in ranked if r["title"] == title)
    if passing and mine["ok"] and mine["score"] < passing[0]["score"]:
        best = passing[0]
        issues.append(f"가장 먼 후보는 {best['title']!r}(점수 {best['score']}: {', '.join(best['why'])})인데 "
                      f"제목은 {title!r}(점수 {mine['score']})입니다 — 점수가 가장 높은 후보를 제목으로 삼으세요.")
    return issues


def collect_heading_issues(sections: list, kind: str | None = None,
                           min_sections: int | None = None,
                           notes_out: list[str] | None = None,
                           names: set[str] | frozenset[str] | None = None) -> list[str]:
    """절 수·소제목 길이·꼴. 글 종류(kind)는 절 수 하한만 정합니다.

    `names`는 헤드라인 꼴 판정에 쓰는 회사 이름(없으면 워치리스트 설정에서).
    """
    issues: list[str] = []
    names = _configured_names() | set(names or ())
    floor = min_sections if min_sections is not None else SECTION_FLOORS.get(str(kind or ""))
    if floor and len(sections) < floor:
        hint = (" 그날 이야기 하나를 무슨 일·왜·숫자로 본 뜻·내 돈과 한국장으로 나눠 절마다 하나만 말하고, "
                "어제 확인·그 밖에 움직인 종목·금리와 유가·다음 거래일 절을 더하세요(벤치마크 시황 60편 소제목 중앙값 7개)."
                if kind == "시황" else "")
        issues.append(f"절이 {len(sections)}개입니다 — {kind or '이 글'}은 {floor}개 이상 씁니다.{hint}")
    for index, section in enumerate(sections, start=1):
        bare = _HEADING_NUMBER.sub("", str(section.get("heading", ""))).strip()
        if len(bare) > HEADING_MAX_CHARS:
            issues.append(
                f"소제목 {index} '{bare}'이(가) {len(bare)}자입니다 — {HEADING_MAX_CHARS}자 이하로 "
                "줄이세요(벤치마크 중앙값 23자). 절반쯤은 명사구로 끊습니다 — `오늘 투자심리`, "
                "`움직이는 주요 종목`, `케빈 워시 의장은 무슨 말을 했나`.")
        if _BLOCK_LABEL_HEADING.match(bare):
            issues.append(f"소제목 {index} '{bare}': 본문 블록의 라벨('초보자 설명:' 등)을 소제목에 올렸습니다 — "
                          "기계가 표에 붙인 제목처럼 읽힙니다. 라벨은 본문 문단 첫머리에 두고, 소제목은 "
                          "그 절이 하는 말로 쓰세요(`순매수는 지수를 이렇게 움직입니다`).")
        for pattern, why in _REJECTED_SHAPES:
            # 사장님이 제목에서 버린 꼴은 소제목에서도 같다(2026-09-18 — 9/18 한국장 소제목
            # 「외국인이 돌아왔습니다」가 제목 관문은 피해 나갔다). 445개 소제목 중 이 하나뿐이라 부담은 없다.
            # 줄표(—)만 예외 — 제목에서 버린 것은 꼴이 아니라 부호였고, 벤치마크는 소제목에 줄표를 쓴다
            # (`리스크 체크리스트 — 다음 분기에 확인할 것`, tests/test_heading_shapes.py).
            if "줄표" in why:
                continue
            if pattern.search(bare):
                issues.append(f"소제목 {index} '{bare}': 버린 꼴입니다 — {why} 제목과 소제목은 같은 규칙입니다.")
        if _AMBIGUOUS_WEEK.search(bare):
            issues.append(f"소제목 {index} '{bare}': {_AMBIGUOUS_WEEK_WHY}")
        if re.search(r"[고,]\s*$", bare):
            issues.append(f"소제목 {index} '{bare}': '…고, …고'로 끝나는 대구(對句)입니다. 벤치마크 "
                          "소제목 462개에 0개 — 한 문장으로 말하세요(`메모리는 올랐고 설계주는 하락했습니다`).")
        nominal = _NOMINAL_END.search(bare)
        if nominal and not nominal.group(1).endswith(("할", "볼", "일")):
            issues.append(f"소제목 {index} '{bare}': '…한 것'으로 끝나는 명사절입니다(벤치마크 0.6%). "
                          "무엇인지 문장으로 말하세요 — `엔비디아가 산 것` → `엔비디아는 전력 회사를 샀습니다`.")
        shape = _headline_shape(bare, names)
        if shape:
            blocking, text = shape
            if blocking:
                issues.append(f"소제목 {index} '{bare}': {text}")
            elif notes_out is not None:
                notes_out.append(f"소제목 {index} '{bare}': {text}")
        if 0 < len(bare) < HEADING_MIN_CHARS and notes_out is not None:
            notes_out.append(f"소제목 {index} '{bare}'은(는) {len(bare)}자 명사 토막입니다 — "
                             "슬라이드 라벨처럼 읽힙니다(벤치마크 4%). 그 절이 무슨 말을 하는지 드러나게 쓰십시오.")
    issues += heading_mix_issues(sections)   # 시황·Checkpoint 공통(2026-09-09 통합)
    return issues


# 시황 한 편은 그날 이야기 하나다(2026-12-10). 종목마다 한 절씩 `○○는 N% 올랐습니다`로 이어 가면 날마다 같은
# 종목 나열이 된다 — 소제목에 이름이 나오는 종목은 셋까지(주인공과 그 이야기에 필요한 종목), 나머지는 한 절에 묶는다.
MAX_HEADING_STOCKS = 3
_NAME_EDGE = r"(?<![가-힣A-Za-z0-9])"


def roundup_issues(sections: list, price_data: dict | None) -> list[str]:
    """시황 전용: 소제목에 이름이 나오는 종목(지수·원자재 제외)이 MAX_HEADING_STOCKS를 넘으면 막는다."""
    stocks: dict[str, set[str]] = {}
    for ticker, entry in ((price_data or {}).get("watchlist") or {}).items():
        if any(c in str(ticker) for c in "=^"):
            continue
        names = {str(entry.get(k)).strip() for k in ("name", "name_en") if entry.get(k)}
        names = {n for n in names if len(n) >= 2}
        if names:
            stocks[str(ticker)] = names
    found: dict[str, str] = {}
    for section in sections:
        bare = _HEADING_NUMBER.sub("", str(section.get("heading", ""))).strip()
        for ticker, names in stocks.items():
            if ticker not in found and any(re.search(_NAME_EDGE + re.escape(n), bare) for n in names):
                found[ticker] = bare
    if len(found) <= MAX_HEADING_STOCKS:
        return []
    shown = " / ".join(list(found.values())[:6])
    return [f"소제목에 이름이 나오는 종목이 {len(found)}개입니다({shown}) — 종목 나열입니다. 시황 한 편은 그날 이야기 하나입니다: "
            f"주인공 이야기를 앞 절 서넛에 걸쳐 풀고(무슨 일·왜·숫자로 본 뜻·내 돈과 한국장), 소제목에 이름을 거는 종목은 "
            f"{MAX_HEADING_STOCKS}개까지. 나머지 종목은 `그 밖에 움직인 종목` 같은 한 절에 묶고 movers_list 표 한 장으로 "
            "보여 주세요(docs/editorial-style.md 「시황의 뼈대」)."]


def heading_mix_issues(sections: list) -> list[str]:
    """한 글 안에서 같은 틀이 되풀이되면 막는다 — 시황·Checkpoint 공통(2026-09-09 통합).

    사장님이 시황에는 이름표와 짧은 문장을 섞은 세트(S-A6)를, Checkpoint에는 문장이 흐르는
    세트(S-C1)를 골랐다. 둘 다 "어느 글에서든" 쓸 수 있는 어법이므로 문장·이름표 비율은
    강요하지 않는다. 막는 것은 되풀이뿐 — 같은 말로 끝나는 문장 셋 이상, `이름, …` 꼴 셋 이상.
    (문장만으로 이어져도 어미가 다르면 된다: 고르신 Checkpoint 세트가 그렇다.)
    """
    bares = [_HEADING_NUMBER.sub("", str(s.get("heading", ""))).strip() for s in sections]
    bares = [b for b in bares if b]
    if len(bares) < 5:
        return []
    issues: list[str] = []
    named = [b for b in bares if _NAME_COMMA.match(b)]
    if len(named) >= 3:
        issues.append(f"'이름, …' 꼴 소제목이 {len(named)}개입니다({' / '.join(named[:3])}) — 같은 틀의 반복입니다. "
                      "둘까지만. 나머지는 문장·이름표·질문으로 바꾸세요.")
    ends = {}
    for b in bares:
        w = last_word(b)
        if w and heading_shape(b).endswith("문장"):   # `…올랐습니다` ×3 — 이름표가 같은 명사로 끝나는 건 틀이 아니다
            ends.setdefault(w, []).append(b)
    for word, group in ends.items():
        if len(group) >= 3:
            issues.append(f"같은 말('{word}')로 끝나는 소제목이 {len(group)}개입니다 — 셋부터는 운율이 아니라 틀입니다. "
                          "둘까지만.")
    return issues


def collect_title_issues(title: str, price_data: dict | None = None,
                         notes_out: list[str] | None = None,
                         recent_titles: list[str] | None = None,
                         kind: str | None = None) -> list[str]:
    """제목 하나의 규칙 위반 목록. `recent_titles`는 독자가 보는 최근 제목(`title_feed`; 뼈대·주인공·어구·축 분포 검사)."""
    title = str(title or "").strip()
    if not title:
        return []
    issues: list[str] = frame_issues(title, recent_titles) + axis_issues(title, recent_titles, kind)

    if _TRAILING_TAG.search(title):
        issues.append(
            "제목 끝의 꼬리표를 빼세요. 시장과 날짜는 제목 바로 윗줄과 글 주소에 "
            "이미 있어, 목록에서도 검색 결과에서도 같은 말이 두 번 보입니다.")

    if len(_PCT.findall(title)) >= 2:
        issues.append(
            "제목에 등락률이 둘 이상입니다. 벤치마크 최근 104편 중 등락률이 둘 이상인 "
            "제목은 0개이고 하나인 제목도 12개뿐입니다. 숫자를 나열하지 말고 그날의 "
            "이야기 하나로 쓰세요 — `반도체 주식 급락, 고점 신호일까?`, "
            "`다시 커지는 이란 위험, 반도체만 상승한 이유`, "
            "`미국 증시 사상 최고치, 그런데 AMD와 스페이스X는 급락했습니다`.")

    for word, why in _INVENTED.items():
        if word in title:
            issues.append(f"제목의 '{word}'는 지어낸 말입니다 — {why}")
    if _AMBIGUOUS_WEEK.search(title):
        issues.append(f"제목 {title!r}: {_AMBIGUOUS_WEEK_WHY}")

    if not hook_names(title):
        issues.append(
            f"제목의 꼴이 예문집에 없습니다: {title!r} — 사장님이 고른 꼴은 질문·콜론(`주제: 독자에게 주는 것`)·"
            "이유·독자에게 주는 것(`볼 것 세 가지`, `사면 안 되는 사람`)·대비·기록·시한·1인칭(`우리가 … 않는 이유`)·"
            "내 돈(`1억을 넣으면 월 얼마`)·인용(`\"이렇게 싸다고?\" …`), 아니면 22자 이하의 짧은 단정입니다. "
            "docs/editorial-style.md 「제목 문법」의 예문집을 보고 그 어법으로 다시 쓰세요.")
    for pattern, why in _REJECTED_SHAPES:
        if pattern.search(title):
            issues.append(f"버린 꼴입니다: {title!r} — {why}")
    if _plain_narrative(title):
        issues.append(f"버린 꼴입니다: {title!r} — 무슨 일이 있었는지 서술만 하는 긴 문장(`…한 코스피, …에서 멈췄습니다`)은 "
                      "사장님이 세 번 버렸습니다. 짧게 끊거나(22자 이하), 원인·이유·질문·콜론 중 하나를 넣으세요.")

    if notes_out is not None and len(title) > 35:
        notes_out.append(f"제목이 {len(title)}자입니다 — 벤치마크 최근 104편 중앙값은 25자이고 35자 안쪽이 보통입니다.")
    if price_data:
        issues += _rounded_from_actual(title, price_data)
    return issues




def collect_issues(doc: dict, price_data: dict | None = None, *,
                   kind: str | None = None, min_sections: int | None = None,
                   notes_out: list[str] | None = None,
                   recent_titles: list[str] | None = None, date: str | None = None) -> list[str]:
    """제목 + 소제목 규칙을 한 번에. 모든 발행 경로가 이 함수를 부릅니다.

    `doc`은 `{"title", "narrative", ...}`(시황의 ko) 또는 `{"ko": {...}}`(기준표·프리뷰)
    둘 다 받습니다. `kind`는 절 수 하한(SECTION_FLOORS)·축 분포·제목 후보(CANDIDATE_KINDS)에 쓰입니다.
    """
    ko = doc.get("ko") if isinstance(doc.get("ko"), dict) else doc
    issues = collect_title_issues(ko.get("title", ""), price_data, notes_out=notes_out,
                                  recent_titles=recent_titles, kind=kind)
    issues += candidate_issues(ko, recent_titles, price_data, kind, date)   # 후보 셋에서 가장 먼 것(2026-09-18)
    names: set[str] = set()
    for entry in (price_data or {}).get("watchlist", {}).values():
        for key in ("name", "name_en"):
            if entry.get(key):
                names.add(str(entry[key]).strip())
    issues += collect_heading_issues(ko.get("narrative") or [], kind=kind,
                                     min_sections=min_sections, notes_out=notes_out, names=names)
    if kind == "시황":
        issues += roundup_issues(ko.get("narrative") or [], price_data)
    return issues


def validate(doc: dict, price_data: dict | None = None, **kwargs) -> None:
    """제목·소제목 규칙에 어긋나면 예외 — 루틴 관문에서 씁니다(발행 단계는 경고만)."""
    issues = collect_issues(doc, price_data, **kwargs)
    if issues:
        ko = doc.get("ko") if isinstance(doc.get("ko"), dict) else doc
        raise EditorialTitleError(
            f"제목·소제목 검사 실패 — {ko.get('title')!r}\n- " + "\n- ".join(issues))
