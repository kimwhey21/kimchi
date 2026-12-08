"""본문에 들어갈 데이터 그래픽을 그날 시세로 만듭니다.

왜 필요한가
-----------
2026-09-04에 벤치마크 채널(재테크농부) 116편·70만 자를 뜯어보니 편당 이미지가
9장이었고, 본문 블록 3개마다 그림이 하나씩 들어갔습니다. 10분짜리 긴 글을 끝까지
읽히게 만드는 장치가 그림 밀도였습니다.

다만 그쪽 그림의 상당수는 시세 위젯 스크린샷입니다. 우리는 같은 것을 **실제
데이터로 그릴 수 있습니다.** 스크린샷은 틀린 값이 박제될 위험이 있지만, 여기서
그리는 그림은 원고에 쓰는 price_data와 같은 출처에서 나오므로 어긋날 수 없습니다.
`featured_image.py`가 대표 이미지에 쓰는 원칙(데이터에서 텍스트를 그린다)을 본문
그래픽으로 넓힌 것입니다.

만드는 것 (2026-09-08에 넷을 더했습니다 — 사용자가 시안 A~D를 고름).
- index_card:   지수·환율 3분할 카드 + 최근 흐름 스파크라인
- sector_bars:  업종별 평균 등락률 가로 막대
- flow_chart:   외국인 순매수·순매도 상위 종목 막대
- price_history: 지수·종목 최근 3개월 종가 흐름(시세 파일 history)
- investor_flows: 외국인·기관·개인 순매수 큰 숫자(조사 값 + 출처)
- number_cards:  지수·환율·유가 숫자 카드 2~4개

사진과 달리 이 그림들은 "틀린 그림이 붙을 위험"이 없어 사람 검수 없이 나가는
경로에서도 안전합니다.
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# 대표 이미지(featured_image)는 영어 전용이라 한글이 두부(□)로 찍힙니다.
# 이 그래픽들은 본문에 들어가고 종목명·업종명이 한글이므로 한글 폰트가 필요합니다.
# GitHub Actions(우분투)에서도 돌아야 하므로 나눔고딕 경로를 함께 둡니다
# (워크플로에서 fonts-nanum 설치).
# 맨 앞은 저장소에 둔 나눔고딕(구글 폰트판, OFL — assets/fonts/OFL.txt)이다(2026-12-08).
# 한국어 가이드를 맥에서 쓰기 시작하자 맥(애플SD고딕)에서 잰 표 칸 폭과 러너(우분투 fonts-nanum)에서 잰 폭이
# 약 8% 달라, 맥 관문을 통과한 표가 러너 발행 단계에서 막혔다. 어느 기계든 같은 파일로 재고 그리게 한다.
_REPO_FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_KO_REGULAR = (
    str(_REPO_FONTS / "NanumGothic-Regular.ttf"),
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
)
_KO_BOLD = (
    str(_REPO_FONTS / "NanumGothic-Bold.ttf"),
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
)


def ensure_korean_font() -> str:
    """한글 폰트가 없으면 그림을 만들지 않습니다.

    2026-09-04에 실제로 겪었습니다. 로컬 맥에서는 AppleSDGothicNeo로 잘 나왔는데
    GitHub Actions 러너(우분투)에는 한글 폰트가 없어 종목명이 전부 두부(□□□)로
    찍힌 그림이 사이트에 올라갔습니다. 대표 이미지에서 같은 문제를 한 번 겪고도
    본문 그래픽에서 되풀이했습니다.

    깨진 그림을 내보내는 것보다 그림 없이 나가는 편이 낫습니다. 워크플로에
    fonts-nanum을 설치해 두었고, 그래도 없으면 여기서 멈춥니다.
    """
    for path in _KO_REGULAR:
        if Path(path).exists():
            return path
    raise ValueError(
        "한글 폰트를 찾지 못해 데이터 그래픽을 만들지 않습니다. "
        "우분투라면 fonts-nanum을 설치하세요."
    )


def korean_font(size: int, bold: bool = False):
    """한글이 그려지는 폰트. featured_image도 같은 목록을 씁니다.

    폰트 목록을 두 곳에 두면 한쪽만 고쳐져 한쪽 그림만 두부(□)로 나갑니다.
    실제로 대표 이미지에서 한 번, 본문 그래픽에서 또 한 번 겪은 문제라
    목록을 여기 한 곳에만 둡니다.
    """
    for path in _KO_BOLD if bold else _KO_REGULAR:
        if Path(path).exists():
            try:
                # .ttc는 굵기별 인덱스가 따로 있습니다 (AppleSDGothicNeo: 0 얇음 … 6 굵음)
                index = 6 if (bold and path.endswith(".ttc")) else 2 if path.endswith(".ttc") else 0
                return ImageFont.truetype(path, size=size, index=index)
            except Exception:  # 무시: 다음 글꼴 후보를 시도한다 — 다 실패하면 아래에서 소리를 낸다
                continue
    # 여기까지 왔다면 한글 폰트가 없습니다. 기본 폰트로 그리면 한글이 두부(□)로
    # 찍히는데 **예외가 안 나서 테스트도 통과합니다.** 2026-09-06에 이 구멍을
    # 찾았습니다 — `ensure_korean_font()`를 안 부르고 렌더러를 직접 호출하면
    # 조용히 깨진 그림이 나옵니다. 그래서 여기서 소리를 냅니다.
    print("[경고] 한글 폰트를 찾지 못했습니다. 이 그림의 한글은 □로 찍힙니다. "
          "우분투라면 fonts-nanum을 설치하세요.", file=sys.stderr)
    return ImageFont.load_default(size=size)


def has_korean_font() -> bool:
    """한글 폰트가 있는지 — 없으면 대표 이미지는 영문 표기로 물러섭니다."""
    return any(Path(path).exists() for path in _KO_REGULAR)


def _font(size: int, bold: bool = False):
    return korean_font(size, bold)

# featured_image와 같은 색을 씁니다 — 글 전체가 한 벌로 보이게.
BG = "#F5F1EA"
INK = "#16202C"
SUB = "#6B7785"
UP = "#D4483B"
DOWN = "#2B6CB0"
FLAT = "#8A94A0"
PANEL = "#FFFFFF"
LINE = "#E3DED5"
W = 1000


def _color(change: float) -> str:
    if change > 0.05:
        return UP
    if change < -0.05:
        return DOWN
    return FLAT


# 영어판 그림(2026-09-26). 영어 시황에도 그림을 넣으면서, 그림 속 고정 글자·종목명·업종명을 영어로 바꾼다.
# 빌더마다 언어 인자를 달지 않고 `build(lang="en")`이 그리는 동안만 `_LANG`을 켠다 — 제목·설명은 원고의 영어 명세가 준다.
_LANG = "ko"
_EN = {
    "오늘의 지수": "Today's indexes", "업종별 등락": "Moves by sector",
    "외국인 순매매 상·하위": "Foreign net buying, top and bottom", "주": " sh",
    "어제와 오늘, 같은 종목의 등락": "Previous session vs today", "어제": "Prev. session", "오늘": "Today",
    "오늘 많이 움직인 종목": "Today's biggest movers", "이번 주 많이 움직인 종목": "This week's biggest movers",
    "종목": "Stock", "종가": "Close", "5거래일": "5 sessions",
    "외국인과 기관, 같은 종목에서 반대로": "Foreigners vs institutions, opposite sides",
    "외국인": "Foreigners", "기관": "Institutions", "개인": "Retail", "기타법인": "Other corporates",
    "3개월 최고 대비": "vs 3-month high", "3개월 최저 대비": "vs 3-month low",
    "투자자별 순매수": "Net buying by investor type", "억원": "KRW 100M",
    "항목": "Item", "발표": "Actual", "예상": "Forecast", "차이": "Surprise", "발표값과 예상값": "Actual vs forecast",
    "원": " won", "주간 ": "Week ", "오늘 시장을 정한 숫자": "Today's key numbers",
}
# 카드·막대에 들어가기엔 긴 영어 지수 이름을 짧게(한국어 "다우존스"와 같은 길이로).
_SHORT_EN = {"Dow Jones Industrial Average": "Dow Jones", "Nasdaq Composite": "Nasdaq",
             "US 10-Year Treasury Yield": "US 10Y yield", "US 30-Year Treasury Yield": "US 30Y yield"}
_SECTOR_EN = {
    "2차전지": "Batteries", "금융": "Financials", "로봇": "Robotics", "바이오": "Biotech", "반도체": "Semiconductors",
    "발전·원전": "Power & nuclear", "소비재": "Consumer", "자동차": "Autos", "조선·방산": "Shipbuilding & defense",
    "플랫폼": "Internet platforms", "건설": "Construction", "통신": "Telecom", "화학": "Chemicals", "철강": "Steel",
    "게임": "Games", "엔터": "Entertainment", "유통": "Retail", "보험": "Insurance", "증권": "Brokers", "에너지": "Energy",
}
_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _t(text: str) -> str:
    """그림 속 고정 글자 — 영어 모드면 번역표로, 표에 없으면 그대로(원고의 영어 명세가 준 글자)."""
    return _EN.get(text, text) if _LANG == "en" else text


def _has_hangul(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" for ch in str(text or ""))


def localized(price_data: dict | None, lang: str) -> dict | None:
    """영어 그림용 시세 사본 — 종목명은 `name_en`, 업종은 영어, 한국 종목 단위는 won. 원본은 건드리지 않는다."""
    if lang != "en" or not price_data:
        return price_data
    import copy
    out = copy.deepcopy(price_data)
    for group in ("macro", "watchlist"):
        for entry in (out.get(group) or {}).values():
            name_en = entry.get("name_en") or ""
            if name_en and not _has_hangul(name_en):
                entry["name"] = _SHORT_EN.get(name_en, name_en)
            elif _has_hangul(entry.get("name")) and entry.get("ticker"):
                # 영어 이름을 못 찾은 편입 종목(`name_en`이 한글) — 영어 그림에는 종목 코드로(2026-09-26).
                entry["name"] = str(entry["ticker"])
            sector = entry.get("sector")
            if sector and _has_hangul(sector):
                entry["sector"] = _SECTOR_EN.get(sector, "Other")
            ticker = str(entry.get("ticker", ""))
            if entry.get("unit") == "원" or (not entry.get("unit") and ticker.isdigit() and len(ticker) == 6):
                entry["unit"] = " won"
            elif entry.get("unit") == "달러":
                entry["unit"] = " USD"
    return out


def signed(value: float, digits: int = 2) -> str:
    """부호 붙인 숫자. 반올림해 0이면 부호 없이 '0.00' — 전에는 '-0.00%'·'+-0.0%'가 나갔다(2026-10-06, 감사 F-043)."""
    rounded = round(float(value), digits)
    if rounded == 0:
        return f"{0:.{digits}f}"
    return f"{rounded:+.{digits}f}"


def change_label(entry: dict, change: float | None = None) -> str:
    """등락 표기. 값 자체가 %인 항목(금리)은 %p 변동으로 — '5.11% 금리가 3.04% 올랐다'는 독자가 3%포인트로 읽는다(2026-10-06,
    감사 F-035: 23편). %p = 오늘 값 − 오늘 값 ÷ (1 + 등락률)."""
    pct = float(entry.get("change_pct") or 0) if change is None else float(change)
    if str(entry.get("unit") or "").strip() == "%" and entry.get("price") is not None:
        price = float(entry["price"])
        pp = price - price / (1 + pct / 100)
        return f"{signed(pp, 2)} pp" if _LANG == "en" else f"{signed(pp, 2)}%p"
    return f"{signed(pct, 2)}%"


def _fmt(value: float, unit: str = "") -> str:
    if abs(value) >= 1000:
        return f"{value:,.0f}{unit}"
    return f"{value:,.2f}{unit}"


def _stock_unit(entry: dict) -> str:
    """종목 주가에 붙일 단위. 한국 종목코드는 여섯 자리 숫자입니다.

    시세 파일에 시장 표시가 따로 없어 종목코드로 봅니다. 단위 없이 "22,500"만
    적으면 달러인지 원인지 읽는 사람이 알 수 없습니다.
    """
    if entry.get("unit"):
        return str(entry["unit"])
    ticker = str(entry.get("ticker", ""))
    return "원" if ticker.isdigit() and len(ticker) == 6 else ""


def _sparkline(draw: ImageDraw.ImageDraw, series, box, color: str) -> None:
    """최근 종가 흐름을 얇은 선으로."""
    x0, y0, x1, y1 = box
    pts = [float(v) for v in (series or []) if v is not None]
    if len(pts) < 2:
        return
    lo, hi = min(pts), max(pts)
    span = (hi - lo) or 1.0
    step = (x1 - x0) / (len(pts) - 1)
    coords = [
        (x0 + i * step, y1 - (v - lo) / span * (y1 - y0))
        for i, v in enumerate(pts)
    ]
    draw.line(coords, fill=color, width=2, joint="curve")
    draw.ellipse(
        [coords[-1][0] - 3, coords[-1][1] - 3, coords[-1][0] + 3, coords[-1][1] + 3],
        fill=color,
    )


def index_card(price_data: dict, output_path: Path, title: str = "오늘의 지수") -> Path:
    """지수·환율 3분할 카드."""
    ensure_korean_font()   # 폰트 없으면 두부(□) 그림 대신 여기서 멈춥니다
    macro = list((price_data.get("macro") or {}).values())[:3]
    h = 250
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(21, True), fill=SUB)

    pad, gap = 32, 18
    cw = (W - pad * 2 - gap * (len(macro) - 1)) // max(1, len(macro))
    for i, entry in enumerate(macro):
        x = pad + i * (cw + gap)
        d.rounded_rectangle([x, 66, x + cw, h - 28], 14, fill=PANEL, outline=LINE)
        color = _color(entry["change_pct"])
        d.text((x + 22, 84), entry["name"], font=_font(19), fill=SUB)
        unit = _t("원") if entry.get("unit") in ("원", " won") else ""
        d.text((x + 22, 112), _fmt(entry["price"], unit), font=_font(33, True), fill=INK)
        d.text(
            (x + 22, 158),
            change_label(entry),
            font=_font(22, True),
            fill=color,
        )
        _sparkline(d, entry.get("series"), (x + cw - 150, 100, x + cw - 24, 165), color)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def sector_rows(price_data: dict) -> list[tuple[str, float, list[dict]]]:
    """sector_bars가 그리는 행 — (업종, 평균 등락률, 소속 종목)을 평균 내림차순으로.

    렌더러와 검사(`graphic_checks`)가 **같은 함수**로 행을 만든다(2026-09-25). 2026-09-25 감사에서
    "제목은 한 업종만 올랐다는데 막대는 여럿이 빨갛다"가 눈으로만 잡혔는데, 검사가 행을 따로 세면
    렌더러와 어긋난 채로 통과할 수 있어 한 곳에 둔다.
    """
    groups: dict[str, list[dict]] = {}
    for entry in (price_data.get("watchlist") or {}).values():
        sector = entry.get("sector")
        if sector:
            groups.setdefault(sector, []).append(entry)
    return sorted(
        ((s, sum(e["change_pct"] for e in v) / len(v), v) for s, v in groups.items()),
        key=lambda r: r[1],
        reverse=True,
    )


def sector_bars(price_data: dict, output_path: Path, title: str = "업종별 등락") -> Path:
    """업종 평균 등락률 가로 막대. sector가 붙은 코어 종목만 씁니다."""
    ensure_korean_font()   # 폰트 없으면 두부(□) 그림 대신 여기서 멈춥니다
    rows = sector_rows(price_data)
    if not rows:
        # 그릴 게 없으면 없는 경로를 돌려주지 않고 분명히 알립니다.
        # 조용히 넘기면 호출한 쪽이 존재하지 않는 파일을 업로드하려다
        # FileNotFoundError로 끝납니다(2026-09-04에 실제로 그랬습니다).
        raise ValueError("sector_bars: sector가 붙은 종목이 없습니다")

    row_h, top = 46, 78
    h = top + row_h * len(rows) + 30
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(21, True), fill=SUB)

    span = max(abs(r[1]) for r in rows) or 1.0
    mid, half = 360, 250      # 오른쪽에 대표 종목 이름이 들어갈 자리를 남깁니다
    d.line([mid, top - 6, mid, h - 20], fill=LINE, width=1)
    for i, (sector, avg, members) in enumerate(rows):
        y = top + i * row_h
        color = _color(avg)
        width = abs(avg) / span * half
        if avg >= 0:
            d.rounded_rectangle([mid, y + 8, mid + width, y + 34], 5, fill=color)
        else:
            d.rounded_rectangle([mid - width, y + 8, mid, y + 34], 5, fill=color)
        d.text((32, y + 12), sector, font=_font(19, True), fill=INK)
        # 값 라벨은 항상 막대 오른쪽 바깥 한 자리에 고정해 서로 겹치지 않게 합니다.
        d.text((mid + half + 16, y + 12), f"{signed(avg, 2)}%", font=_font(19, True), fill=color)
        lead = max(members, key=lambda e: abs(e["change_pct"]))
        d.text((mid + half + 110, y + 14),
               f"{lead['name']} {signed(lead['change_pct'], 2)}%", font=_font(16), fill=SUB)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def flow_chart(price_data: dict, output_path: Path, top_n: int = 5,
               title: str = "외국인 순매매 상·하위") -> Path:
    """외국인 순매수·순매도 상위 종목 막대."""
    ensure_korean_font()   # 폰트 없으면 두부(□) 그림 대신 여기서 멈춥니다
    rows = [
        e for e in (price_data.get("watchlist") or {}).values()
        if e.get("foreign_net") is not None
    ]
    if not rows:
        raise ValueError("flow_chart: 외국인 순매매 데이터가 없습니다")
    rows.sort(key=lambda e: e["foreign_net"], reverse=True)
    picked = rows[:top_n] + rows[-top_n:]

    row_h, top = 42, 78
    h = top + row_h * len(picked) + 30
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(21, True), fill=SUB)

    span = max(abs(e["foreign_net"]) for e in picked) or 1
    # 종목명은 왼쪽 고정. 막대가 이름을 덮지 않도록 0축을 충분히 오른쪽에 둡니다.
    mid, half = 430, 240
    d.line([mid, top - 6, mid, h - 20], fill=LINE, width=1)
    for i, e in enumerate(picked):
        y = top + i * row_h
        net = e["foreign_net"]
        color = UP if net >= 0 else DOWN
        width = abs(net) / span * half
        if net >= 0:
            d.rounded_rectangle([mid, y + 7, mid + width, y + 31], 5, fill=color)
        else:
            d.rounded_rectangle([mid - width, y + 7, mid, y + 31], 5, fill=color)
        d.text((32, y + 10), e["name"][:12], font=_font(18, True), fill=INK)
        # 라벨은 캔버스 밖으로 나가지 않도록 오른쪽 끝에 정렬합니다.
        label = f"{net:+,}" + _t("주")
        d.text((W - 32 - d.textlength(label, font=_font(17)), y + 11), label,
               font=_font(17), fill=color)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def two_day_compare(price_data: dict, output_path: Path, previous: dict | None = None,
                    tickers: list[str] | None = None,
                    title: str = "어제와 오늘, 같은 종목의 등락") -> Path:
    """같은 종목의 전 거래일 대비 오늘 등락률을 나란히 놓습니다.

    하루 등락률만 보여주면 "그래서 어제와 뭐가 달라졌나"가 안 보입니다.
    업종이 자리를 바꾼 날에는 이 그림 하나가 본문 몇 문단을 대신합니다.
    """
    ensure_korean_font()   # 폰트 없으면 두부(□) 그림 대신 여기서 멈춥니다
    prev = (previous or {}).get("watchlist") or {}
    today = price_data.get("watchlist") or {}
    picks = [t for t in (tickers or []) if t in today and t in prev]
    if not picks:
        raise ValueError("two_day_compare: 비교할 종목이 없습니다")

    row_h, top = 56, 86
    h = top + row_h * len(picks) + 34
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(21, True), fill=SUB)
    # 머리글은 실제 날짜로(월요일에도 '어제'라고 찍혔다), 두 칸은 겹치지 않게 떨어뜨린다 — 전에는 오늘 칸의 음수 막대가 어제 숫자를
    # 덮었다(2026-10-06, 감사 F-108: 21장 중 6장)
    def _day(doc: dict | None, fallback: str) -> str:
        try:
            day = dt.date.fromisoformat(str((doc or {}).get("trading_date")))
        except (TypeError, ValueError):
            return _t(fallback)
        return f"{_MONTHS_EN[day.month - 1]} {day.day}" if _LANG == "en" else f"{day.month}월 {day.day}일"
    d.text((360, 56), _day(previous, "어제"), font=_font(15), fill=SUB)
    d.text((740, 56), _day(price_data, "오늘"), font=_font(15), fill=SUB)

    span = max(
        max(abs(prev[t]["change_pct"]), abs(today[t]["change_pct"])) for t in picks
    ) or 1.0
    for i, t in enumerate(picks):
        y = top + i * row_h
        name = str(today[t]["name"])
        d.text((32, y + 14), name, font=_font(19 if len(name) <= 9 else 15, True), fill=INK)   # 자르지 않고 글자를 줄인다
        for k, (src, x0) in enumerate(((prev[t], 400), (today[t], 780))):
            change = src["change_pct"]
            color = _color(change)
            width = abs(change) / span * 130
            if change >= 0:
                d.rounded_rectangle([x0, y + 8, x0 + width, y + 30], 4, fill=color)
            else:
                d.rounded_rectangle([x0 - width, y + 8, x0, y + 30], 4, fill=color)
            label = f"{signed(change, 2)}%"
            d.text((x0 + 136, y + 10), label, font=_font(17, True), fill=color)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def _closes(entry: dict) -> list[float]:
    """3개월 종가(history)가 있으면 그것, 없으면 8거래일 series."""
    closes = list(((entry.get("history") or {}).get("close")) or [])
    return closes if len(closes) >= 2 else [float(v) for v in (entry.get("series") or []) if v is not None]


def _pct_over(entry: dict, days: int) -> float | None:
    closes = _closes(entry)
    if len(closes) <= days:
        return None
    return (closes[-1] / closes[-1 - days] - 1) * 100


def _date_ordinal(price_data: dict) -> int:
    try:
        return dt.date.fromisoformat(str(price_data.get("trading_date"))).toordinal()
    except (TypeError, ValueError):
        return 0


MOVERS_STYLES = ("bars", "tiles", "table")


def _movers_style(picked: list[dict], price_data: dict) -> str:
    """상황에 맞게 고른다(2026-09-09).
    오르고 내린 종목이 섞인 날은 막대(방향이 보인다), 한쪽으로만 움직인 날은 타일과 표를
    날짜로 번갈아 쓴다. 같은 날 다시 그리면 같은 그림이 나온다."""
    ups = sum(1 for e in picked if float(e["change_pct"]) > 0)
    if 0 < ups < len(picked):
        return "bars"
    return "tiles" if _date_ordinal(price_data) % 2 == 0 else "table"


def _pct_week(entry: dict, trading_date: str) -> float | None:
    """달력 기준 주간 등락 — 그 주 월요일 전 마지막 종가 대비 마지막 종가.

    `_pct_over(entry, 5)`는 '5거래일 전' 대비라 휴장이 낀 주(2026-09-07 노동절 → 미국장 4거래일)에는
    전주 목요일과 비교하게 된다. 첫 주간 결산(2026-09-12)에서 루틴이 이것을 알아채고 미국 지수는
    숫자를 손으로 적었다. 주간은 날짜로 센다 — `scripts/weekly_stats`와 같은 정의다.
    """
    history = entry.get("history") or {}
    dates = [str(d) for d in (history.get("dates") or [])]
    closes = history.get("close") or []
    if len(dates) != len(closes) or not dates:
        return None
    try:
        day = dt.date.fromisoformat(str(trading_date))
    except (TypeError, ValueError):
        return None
    monday = (day - dt.timedelta(days=day.weekday())).isoformat()
    before = [float(c) for d, c in zip(dates, closes) if d < monday and c is not None]
    inside = [float(c) for d, c in zip(dates, closes) if monday <= d <= day.isoformat() and c is not None]
    if not before or not inside or not before[-1]:
        return None
    return (inside[-1] / before[-1] - 1) * 100


def _period_pct(entry: dict, price_data: dict, period_days: int | None, period: str | None) -> float | None:
    if period == "week":
        return _pct_week(entry, str(price_data.get("trading_date") or ""))
    if period_days:
        return _pct_over(entry, int(period_days))
    return None


def _period_rows(price_data: dict, period_days: int | None = None, period: str | None = None) -> list[dict]:
    """종목마다 `change_pct`를 하루가 아니라 기간 등락으로 바꾼 사본 — `period="week"`(달력 주간, 권장)
    또는 `period_days`(N거래일).

    주간 결산(2026-09-12)이 쓴다 — 시세 파일의 3개월 이력(`history`)에서 계산하므로 숫자는
    여전히 전부 시세에서 나온다. 이력이 짧은 종목(그날 편입된 동적 종목 등)은 뺀다.
    """
    rows = []
    for entry in (price_data.get("watchlist") or {}).values():
        pct = _period_pct(entry, price_data, period_days, period)
        if pct is None:
            continue
        copy = dict(entry)
        copy["change_pct"] = round(pct, 2)
        rows.append(copy)
    return rows


def movers_picked(price_data: dict, top_n: int = 6,
                  period_days: int | None = None, period: str | None = None) -> list[dict]:
    """movers_list가 실제로 그리는 종목 — 등락 폭 상위 `top_n`을 등락률 내림차순으로.

    렌더러와 검사(`graphic_checks`)가 같은 함수를 쓴다(2026-09-25). 2026-09-25 감사에서 그림은 상위
    여섯인데 본문은 다른 종목을 말하는 절이 눈으로만 잡혔다 — 검사가 "무엇을 그렸나"를 따로 계산하면
    렌더러와 어긋날 수 있어 고르는 규칙을 한 곳에 둔다.
    """
    if period == "week" or period_days:
        rows = _period_rows(price_data, period_days, period)
    else:
        rows = [e for e in (price_data.get("watchlist") or {}).values() if e.get("change_pct") is not None]
    if not rows:
        raise ValueError("movers_list: 등락률이 있는 종목이 없습니다")
    rows.sort(key=lambda e: abs(float(e["change_pct"])), reverse=True)
    return sorted(rows[:int(top_n)], key=lambda e: float(e["change_pct"]), reverse=True)


def movers_list(price_data: dict, output_path: Path, top_n: int = 6,
                title: str = "오늘 많이 움직인 종목", style: str | None = None,
                period_days: int | None = None, period: str | None = None) -> Path:
    """등락 폭 상위 종목 목록 — 세 가지 모양(막대·타일·표) 중 하나.

    2026-09-09 사용자가 작은 추이선이 붙은 옛 목록을 "마음에 안 든다"고 해 네 안을 그려
    보였고, 이 셋을 골랐다("상황에 맞게 능동적으로 번갈아 쓰면 좋겠다"). `style`을 주면
    그 모양, 주지 않으면 `_movers_style`이 그날 상황으로 고른다. 그리는 것은 전부 시세
    파일에서 나오므로 틀린 그림이 붙을 수 없다.

    `period="week"`(달력 주간 — 휴장 주에도 전주 마지막 종가 대비, 권장)나 `period_days`(N거래일)를
    주면 하루 등락 대신 그 기간 등락으로 고르고 그린다. 이때 표 모양은 열 이름("오늘")이 거짓말이
    되므로 쓰지 않는다 — 막대나 타일로 간다.
    """
    ensure_korean_font()   # 폰트 없으면 두부(□) 그림 대신 여기서 멈춥니다
    if (period == "week" or period_days) and title == "오늘 많이 움직인 종목":
        title = ("이번 주 많이 움직인 종목" if period == "week" or int(period_days or 0) == 5
                 else (f"Top movers over {period_days} sessions" if _LANG == "en" else f"{period_days}거래일 등락 상위"))
    picked = movers_picked(price_data, top_n, period_days, period)
    if style and style not in MOVERS_STYLES:
        # 틀린 이름으로 발행이 죽거나 그림이 빠지지 않게 — 상황으로 고른 모양으로 그리고 알린다
        # (2026-09-09).
        # 관문(editorial_gate)은 같은 경우를 막아서 커밋 전에 고치게 한다.
        print(f"[안내] movers_list: 모르는 style {style!r} — {MOVERS_STYLES} 중 상황에 맞는 것으로 그립니다.", file=sys.stderr)
        style = None
    style = style or _movers_style(picked, price_data)
    if (period_days or period == "week") and style == "table":
        style = "bars" if _movers_style(picked, price_data) == "bars" else "tiles"
    if style == "bars":
        return _movers_bars(picked, output_path, title)
    if style == "tiles":
        return _movers_tiles(picked, output_path, title)
    return _movers_table(picked, output_path, title)


def _movers_bars(picked: list[dict], output_path: Path, title: str) -> Path:
    row_h, top = 52, 90
    h = top + row_h * len(picked) + 30
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((48, 36), _t(title), font=_font(22, True), fill=INK)
    mx = max(abs(float(e["change_pct"])) for e in picked) or 1.0
    has_down = any(float(e["change_pct"]) < 0 for e in picked)
    zx = 330 if not has_down else 520
    span = (W - 110 - zx) if not has_down else (W - 110 - zx)
    left_span = zx - 340 if has_down else 0
    d.line([(zx, top - 10), (zx, h - 24)], fill=LINE, width=1)
    for i, e in enumerate(picked):
        y = top + i * row_h
        v = float(e["change_pct"]); c = _color(v)
        d.text((48, y + 6), str(e["name"])[:14], font=_font(20, True), fill=INK)
        label = f"{signed(v, 2)}%"; lf = _font(20, True)
        if v >= 0:
            bl = span * v / mx
            d.rounded_rectangle([zx, y, zx + max(bl, 4), y + 34], 6, fill=c)
            d.text((zx + bl + 10, y + 6), label, font=lf, fill=c)
        else:
            bl = (left_span or span) * abs(v) / mx
            d.rounded_rectangle([zx - max(bl, 4), y, zx, y + 34], 6, fill=c)
            d.text((zx - bl - 10 - d.textlength(label, font=lf), y + 6), label, font=lf, fill=c)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def _movers_tiles(picked: list[dict], output_path: Path, title: str) -> Path:
    cols = 3
    rows_n = (len(picked) + cols - 1) // cols
    h = 84 + rows_n * 160 + 20
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((48, 36), _t(title), font=_font(22, True), fill=INK)
    for i, e in enumerate(picked):
        x = 48 + (i % cols) * 308; y = 84 + (i // cols) * 160
        v = float(e["change_pct"]); c = _color(v)
        d.rounded_rectangle([x, y, x + 290, y + 140], 14, fill=PANEL, outline=LINE)
        d.text((x + 20, y + 18), str(e["name"])[:14], font=_font(20, True), fill=INK)
        d.text((x + 20, y + 52), f"{signed(v, 2)}%", font=_font(40, True), fill=c)
        d.text((x + 20, y + 106), _fmt(float(e["price"]), _stock_unit(e)), font=_font(15), fill=SUB)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def _movers_table(picked: list[dict], output_path: Path, title: str) -> Path:
    h = 122 + 46 * len(picked) + 30
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((48, 36), _t(title), font=_font(22, True), fill=INK)
    for key, x in ((_t("종목"), 48), (_t("종가"), 420), (_t("오늘"), 600), (_t("5거래일"), 760)):
        d.text((x, 84), key, font=_font(15), fill=SUB)
    d.line([(48, 108), (W - 48, 108)], fill=LINE, width=1)
    for i, e in enumerate(picked):
        y = 122 + i * 46
        v = float(e["change_pct"]); p5 = _pct_over(e, 5)
        d.text((48, y), str(e["name"])[:14], font=_font(20, True), fill=INK)
        d.text((420, y), _fmt(float(e["price"]), _stock_unit(e)), font=_font(19), fill=INK)
        d.text((600, y), f"{signed(v, 2)}%", font=_font(20, True), fill=_color(v))
        if p5 is None:
            d.text((760, y), "—", font=_font(19), fill=SUB)
        else:
            d.text((760, y), f"{signed(p5, 1)}%", font=_font(19), fill=_color(p5))
        d.line([(48, y + 38), (W - 48, y + 38)], fill=LINE, width=1)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def flow_compare(price_data: dict, output_path: Path, top_n: int = 5,
                 title: str = "외국인과 기관, 같은 종목에서 반대로") -> Path:
    """같은 종목의 외국인·기관 순매매를 나란히 놓습니다.

    `institution_net`은 시세 파일에 늘 들어 있었는데 어디에도 그려지지 않았습니다.
    외국인만 보면 "무엇을 팔았다"까지만 보이고, 기관을 나란히 놓아야 그 매도를
    누가 받았는지가 보입니다(2026-09-04: 외국인이 판 신한지주·KB금융을 기관이
    받았습니다).

    **실제로 방향이 갈린 종목만 담습니다.** 전에는 외국인 순매수 상위와 순매도
    상위를 그냥 잘라 왔는데, 그러면 둘 다 순매수인 종목이 맨 위에 올라와 제목
    ("같은 종목에서 반대로")과 그림이 어긋났습니다. 2026-09-06에 실제로 상위 다섯
    줄이 전부 양쪽 순매수였습니다. 제목이 사실이 아닌 그림은 틀린 그림입니다.
    """
    ensure_korean_font()   # 폰트 없으면 두부(□) 그림 대신 여기서 멈춥니다
    rows = [
        e for e in (price_data.get("watchlist") or {}).values()
        if e.get("foreign_net") is not None and e.get("institution_net") is not None
        and e["foreign_net"] != 0 and e["institution_net"] != 0
    ]
    if not rows:
        raise ValueError("flow_compare: 외국인·기관 순매매가 함께 있는 종목이 없습니다")
    opposed = [e for e in rows if (e["foreign_net"] > 0) != (e["institution_net"] > 0)]
    if not opposed:
        raise ValueError("flow_compare: 그날 외국인과 기관이 반대로 간 종목이 없습니다")
    # 겹치는 물량이 클수록 "한쪽이 판 것을 다른 쪽이 받았다"가 뚜렷합니다.
    opposed.sort(key=lambda e: -min(abs(e["foreign_net"]), abs(e["institution_net"])))
    picked = opposed[:top_n * 2]

    row_h, top, bar_h = 54, 100, 18
    h = top + row_h * len(picked) + 30
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(21, True), fill=SUB)
    # 범례
    d.rounded_rectangle([32, 62, 56, 62 + 14], 4, fill=INK)
    d.text((64, 60), _t("외국인"), font=_font(16), fill=SUB)
    d.rounded_rectangle([132, 62, 156, 62 + 14], 4, fill=FLAT)
    d.text((164, 60), _t("기관"), font=_font(16), fill=SUB)

    span = max(max(abs(e["foreign_net"]), abs(e["institution_net"])) for e in picked) or 1
    mid, half = 430, 230
    d.line([mid, top - 8, mid, h - 20], fill=LINE, width=1)
    for i, e in enumerate(picked):
        y = top + i * row_h
        d.text((32, y + 12), str(e["name"])[:12], font=_font(18, True), fill=INK)
        for j, (key, fill) in enumerate((("foreign_net", INK), ("institution_net", FLAT))):
            net = e[key]
            width = abs(net) / span * half
            by = y + 4 + j * (bar_h + 4)
            if net >= 0:
                d.rounded_rectangle([mid, by, mid + width, by + bar_h], 4, fill=fill)
            else:
                d.rounded_rectangle([mid - width, by, mid, by + bar_h], 4, fill=fill)
            label = f"{net:+,}"
            d.text((W - 32 - d.textlength(label, font=_font(15)), by + 1), label,
                   font=_font(15), fill=SUB)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


SPOTLIGHT_STYLES = ("numbers", "history", "daily_bars")


def _spotlight_style(picked: dict, price_data: dict) -> str:
    """오늘 움직임이 최근 8거래일 중 가장 크면 일별 막대(오늘이 예외임이 보인다), 아니면
    3개월 선과 숫자 넷을 날짜로 번갈아. 3개월 이력이 없으면 일별 막대."""
    closes = _closes(picked)
    if len(closes) < 6:
        return "daily_bars"
    daily = [abs(closes[i] / closes[i - 1] - 1) for i in range(max(1, len(closes) - 8), len(closes))]
    if daily and daily[-1] >= max(daily):
        return "daily_bars"
    if len(closes) < 20:
        return "daily_bars"
    return "history" if _date_ordinal(price_data) % 2 == 0 else "numbers"


def stock_spotlight(price_data: dict, output_path: Path, ticker: str | None = None,
                    title: str = "", style: str | None = None) -> Path:
    """한 종목만 크게 세웁니다 — 이름·등락률에 오른쪽은 세 가지 모양 중 하나.

    numbers(종가·5거래일·3개월 최고·최저 대비), history(3개월 선), daily_bars(최근 8거래일
    일별 막대, 오늘 진하게). 2026-09-09에 옛 8거래일 꺾은선을
    바꿨고, `style`이 없으면 `_spotlight_style`이 상황으로 고른다.
    """
    ensure_korean_font()
    rows = [e for e in (price_data.get("watchlist") or {}).values() if e.get("change_pct") is not None]
    if not rows:
        raise ValueError("stock_spotlight: 등락률이 있는 종목이 없습니다")
    if ticker:
        picked = next((e for e in rows if str(e.get("ticker")) == str(ticker)), None)
        if picked is None:
            raise ValueError(f"stock_spotlight: {ticker}는 그날 시세에 없습니다")
    else:
        picked = max(rows, key=lambda e: abs(float(e["change_pct"])))
    if style and style not in SPOTLIGHT_STYLES:
        print(f"[안내] stock_spotlight: 모르는 style {style!r} — {SPOTLIGHT_STYLES} 중 상황에 맞는 것으로 그립니다.", file=sys.stderr)
        style = None
    style = style or _spotlight_style(picked, price_data)

    change = float(picked["change_pct"]); color = _color(change)
    h = 300
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([32, 24, W - 32, h - 24], 16, fill=PANEL, outline=LINE)
    if title:
        d.text((60, 48), _t(title), font=_font(19, True), fill=SUB)
    name = str(picked["name"]); nf = _font(48, True)
    while d.textlength(name, font=nf) > 420 and nf.size > 26:
        nf = _font(nf.size - 4, True)
    d.text((60, 88), name, font=nf, fill=INK)
    d.text((60, 158), f"{signed(change, 2)}%", font=_font(68, True), fill=color)
    price = _fmt(float(picked["price"]), _stock_unit(picked))
    d.text((60, 240), price, font=_font(20), fill=SUB)

    closes = _closes(picked)
    x0, y0, x1, y1 = 520, 92, W - 60, 236
    if style == "numbers":
        p5 = _pct_over(picked, 5); hi, lo, cur = max(closes), min(closes), closes[-1]
        stats = [(_t("종가"), price, INK), (_t("5거래일"), p5, None),
                 (_t("3개월 최고 대비"), (cur / hi - 1) * 100, None), (_t("3개월 최저 대비"), (cur / lo - 1) * 100, None)]
        for i, (key, value, fixed) in enumerate(stats):
            x = x0 + (i % 2) * 210; y = 92 + (i // 2) * 84
            d.text((x, y), key, font=_font(15), fill=SUB)
            if value is None:
                d.text((x, y + 24), "—", font=_font(28, True), fill=SUB)
            elif fixed:
                d.text((x, y + 24), str(value), font=_font(28, True), fill=fixed)
            else:
                d.text((x, y + 24), f"{signed(value, 1)}%", font=_font(28, True), fill=_color(float(value)))
    elif style == "history":
        lo, hi = min(closes), max(closes)
        pts = [(x0 + (x1 - x0) * i / (len(closes) - 1), y1 - (y1 - y0) * (c - lo) / (hi - lo or 1))
               for i, c in enumerate(closes)]
        d.polygon(pts + [(x1, y1), (x0, y1)], fill="#F6E4E0" if change >= 0 else "#E0EAF6")
        d.line(pts, fill=color, width=3)
        d.ellipse([pts[-1][0] - 5, pts[-1][1] - 5, pts[-1][0] + 5, pts[-1][1] + 5], fill=color)
        d.text((x0, y1 + 8), (f"Last 3 months · low {lo:,.2f} · high {hi:,.2f}" if _LANG == "en" else f"최근 3개월 · 최저 {lo:,.2f} · 최고 {hi:,.2f}"), font=_font(15), fill=SUB)
    else:
        daily = [(closes[i] / closes[i - 1] - 1) * 100 for i in range(max(1, len(closes) - 8), len(closes))]
        mid = (y0 + y1) // 2; mx = max(abs(v) for v in daily) or 1.0; bw = (x1 - x0) / len(daily)
        d.line([(x0, mid), (x1, mid)], fill=LINE, width=1)
        for i, v in enumerate(daily):
            bx = x0 + i * bw + 6; bh = (mid - y0 - 10) * abs(v) / mx
            c = _color(v) if i == len(daily) - 1 else ("#E9B3AA" if v >= 0 else "#B3C8E6")
            d.rectangle([bx, mid - bh if v >= 0 else mid, bx + bw - 12, mid if v >= 0 else mid + bh], fill=c)
        d.text((x0, y1 + 8), (f"Daily moves, last {len(daily)} sessions (today in bold)" if _LANG == "en" else f"최근 {len(daily)}거래일 일별 등락률 (오늘 진하게)"), font=_font(15), fill=SUB)
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def _entry_for(price_data: dict, ticker: str) -> dict:
    """macro → watchlist 순서로 지수·종목 항목을 찾습니다. 없으면 예외(다른 것을 그리지 않음)."""
    for group in ("macro", "watchlist"):
        for key, entry in (price_data.get(group) or {}).items():
            if str(key) == str(ticker) or str(entry.get("ticker")) == str(ticker):
                return {**entry, "ticker": entry.get("ticker") or key, "_group": group}
    raise ValueError(f"{ticker}는 그날 시세에 없습니다")


def _unit_for(entry: dict) -> str:
    return _stock_unit(entry) if entry.get("_group") == "watchlist" else str(entry.get("unit") or "")


def _footer(d: ImageDraw.ImageDraw, h: int, text: str) -> None:
    d.text((32, h - 34), text, font=_font(14), fill=SUB)


# 그림 각주는 글의 언어를 따라간다(2026-09-15). 그전에는 영어 가이드의 표에도 `자료: … · Fermata 작성`이
# 한글로 찍혔다 — 관문은 제목·본문만 보고 그림 속 글자는 못 본다. 눈으로 보고서야 찾았다.
CREDIT = {"ko": "자료: {source} · Fermata 작성", "en": "Source: {source} · Fermata"}


def _wrap(text: str, font, max_width: int) -> list[str]:
    """글자가 들어갈 만큼만 한 줄에 담고 나머지를 다음 줄로. 잘라 버리지 않는다."""
    words, lines, cur = str(text or "").split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if cur and font.getlength(trial) > max_width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def _credit(source: str, lang: str = "ko") -> str:
    return CREDIT.get(lang, CREDIT["ko"]).format(source=source)


def price_history(price_data: dict, output_path: Path, ticker: str, title: str = "",
                  subtitle: str = "", guide: float | None = None, guide_label: str = "", lang: str = "ko") -> Path:
    """한 지수·종목의 최근 3개월 종가 흐름 (2026-09-08, 사용자가 고른 시안 A·B).

    벤치마크(재테크농부) 이미지의 큰 몫이 이런 기간 차트 스크린샷입니다. 우리는
    시세 파일의 `history`(최근 70거래일, `src/price_history.py`)로 직접 그립니다 —
    8거래일 스파크라인은 "흐름"을 못 보여준다는 지적이 있었습니다.
    `guide`는 7,000선 같은 기준선, `title`은 그 그림이 하는 말입니다
    ("코스피, 7,000선을 넘지 못했습니다"). 이력이 없는 시세 파일(2026-09-08 이전)
    에서는 예외를 올립니다 — 조용히 스파크라인으로 바꾸지 않습니다.
    """
    ensure_korean_font()
    entry = _entry_for(price_data, ticker)
    history = entry.get("history") or {}
    dates = [str(v) for v in (history.get("dates") or [])]
    closes = [float(v) for v in (history.get("close") or [])]
    if len(closes) < 10 or len(dates) != len(closes):
        raise ValueError(
            f"price_history: {ticker}의 종가 이력이 부족합니다({len(closes)}개). "
            "시세 파일에 history가 없으면(2026-09-08 이전 수집기) 이 그래픽은 쓸 수 없습니다.")
    # 부제의 날짜·종가·등락률은 모두 이력에서 — 일봉이 하루 늦는 날 어제 날짜·종가 옆에 오늘 등락률이 붙었다(2026-10-06, 감사 F-109).
    # 이력의 마지막이 그날 종가면 그날 등락률과 같고, 아니면 이력 날짜의 등락률이 나온다(그림 안에서 날짜와 숫자가 어긋나지 않는다).
    day = str(entry.get("trading_date") or price_data.get("trading_date") or "")
    price = entry.get("price")
    same_day = day == dates[-1] and (price is None or abs(closes[-1] - float(price)) <= max(abs(float(price)) * 0.001, 0.006))
    change = float(entry.get("change_pct") or 0) if same_day or not closes[-2] else (closes[-1] / closes[-2] - 1) * 100
    color = _color(change)
    unit = _unit_for(entry)
    fmt = "{:,.0f}" if abs(closes[-1]) >= 10000 else "{:,.2f}"
    name = str(entry.get("name"))
    title = title or (f"{name}, last 3 months" if _LANG == "en" else f"{name}, 최근 3개월")
    subtitle = subtitle or (f"{dates[-1]} close {fmt.format(closes[-1])}{unit} ({signed(change, 2)}%)" if _LANG == "en"
                            else f"{dates[-1]} 종가 {fmt.format(closes[-1])}{unit} ({signed(change, 2)}%)")

    h = 600
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(26, True), fill=INK)
    d.text((32, 66), subtitle, font=_font(16), fill=SUB)
    x0, y0, x1, y1 = 118, 112, W - 48, h - 82
    lo, hi = min(closes), max(closes)
    if guide is not None:
        lo, hi = min(lo, float(guide)), max(hi, float(guide))
    pad = (hi - lo) * 0.12 or 1.0
    lo, hi = lo - pad, hi + pad
    def X(i: int) -> float:
        return x0 + (x1 - x0) * i / (len(closes) - 1)
    def Y(v: float) -> float:
        return y1 - (y1 - y0) * (v - lo) / (hi - lo)
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        d.line([(x0, Y(v)), (x1, Y(v))], fill=LINE, width=1)
        d.text((x0 - 12, Y(v)), fmt.format(v), font=_font(13), fill=SUB, anchor="rm")
    pts = [(X(i), Y(v)) for i, v in enumerate(closes)]
    overlay = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).polygon([(x0, y1)] + pts + [(x1, y1)], fill=color + "22")
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)
    d.line(pts, fill=color, width=4, joint="curve")
    if guide is not None:
        gy = Y(float(guide))
        for x in range(int(x0), int(x1), 14):
            d.line([(x, gy), (x + 7, gy)], fill=INK, width=2)
        d.text((x0 + 8, gy - 6), guide_label or fmt.format(float(guide)), font=_font(15, True),
               fill=INK, anchor="ld")
    seen: set[str] = set()
    for i, day in enumerate(dates):
        month = day[:7]
        if month not in seen and i > 0 and dates[i - 1][:7] != month:
            seen.add(month)
            d.text((X(i), y1 + 10), (_MONTHS_EN[int(day[5:7]) - 1] if _LANG == "en" else f"{int(day[5:7])}월"), font=_font(14), fill=SUB, anchor="ma")
    lx, ly = pts[-1]
    d.ellipse([lx - 7, ly - 7, lx + 7, ly + 7], fill=color, outline=BG, width=3)
    d.text((lx - 12, ly - 10), fmt.format(closes[-1]) + unit, font=_font(20, True),
           fill=color, anchor="rd")
    _footer(d, h, _credit(f"{dates[0]}~{dates[-1]}" if lang == "en" else f"마감 종가 {dates[0]}~{dates[-1]}", lang))
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def investor_flows(price_data: dict, output_path: Path, values: dict, source: str,
                   title: str = "투자자별 순매수", subtitle: str = "", unit: str = "억원", lang: str = "ko") -> Path:
    """외국인·기관·개인 순매수를 큰 숫자 셋으로 (2026-09-08, 시안 C).

    이 숫자는 시세 파일이 아니라 **조사에서** 옵니다(마감 집계 기사). 그래서
    `source`(어느 매체의 집계인지)를 반드시 받아 그림 바닥에 찍습니다 — 출처 없는
    수급 그림은 쓰지 않습니다. 본문 문장의 숫자와 같은 값을 넣으십시오.
    """
    ensure_korean_font()
    if not values or not isinstance(values, dict):
        raise ValueError("investor_flows: values에 {'외국인': 6482, '기관': 6428, '개인': -13333}처럼 순매수를 주십시오")
    if not str(source or "").strip():
        raise ValueError("investor_flows: source(집계 출처)를 적으십시오 — 이 숫자는 시세 파일에 없습니다")
    rows = [(str(k), float(v)) for k, v in values.items()]
    row_h, top = 96, 120
    h = top + row_h * len(rows) + 70
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(26, True), fill=INK)
    d.text((32, 66), subtitle or (f"Net buying ({_t(unit)})" if _LANG == "en" else f"순매수 ({unit})"), font=_font(16), fill=SUB)
    span = max(abs(v) for _, v in rows) or 1.0
    cx, half = 560, 330
    d.line([(cx, top - 10), (cx, h - 60)], fill=LINE, width=2)
    for i, (name, v) in enumerate(rows):
        y = top + i * row_h
        d.text((48, y + 22), _t(name), font=_font(24, True), fill=INK, anchor="lm")
        width = max(6, abs(v) / span * half)
        color = UP if v > 0 else (DOWN if v < 0 else FLAT)
        label = f"{v:+,.0f}" if _LANG == "en" else f"{v:+,.0f}{unit if unit != '억원' else '억'}"
        lf = _font(26, True)
        if v >= 0:
            d.rounded_rectangle([cx, y, cx + width, y + 44], 8, fill=color)
            # 막대가 캔버스 오른쪽 끝에 가까우면 라벨을 막대 안쪽으로 넣습니다 — 그렇지
            # 않으면 순매수 값이 span(최댓값)에 가까운 날 라벨이 캔버스 밖으로 잘립니다
            # (2026-09-11 실측: "+24,259억"의 "억"이 잘려 나갔습니다).
            if cx + width + 14 + d.textlength(label, font=lf) > W - 12:
                if width > d.textlength(label, font=lf) + 24:
                    d.text((cx + width - 12, y + 22), label, font=lf, fill=PANEL, anchor="rm")
                else:
                    d.text((W - 12, y + 22), label, font=lf, fill=color, anchor="rm")
            else:
                d.text((cx + width + 14, y + 22), label, font=lf, fill=color, anchor="lm")
        else:
            d.rounded_rectangle([cx - width, y, cx, y + 44], 8, fill=color)
            if width > d.textlength(label, font=lf) + 24:
                d.text((cx - 12, y + 22), label, font=lf, fill=PANEL, anchor="rm")
            else:
                d.text((cx - width - 14, y + 22), label, font=lf, fill=color, anchor="rm")
    _footer(d, h, _credit(source, lang))
    img.save(output_path, format="PNG", optimize=True)
    return output_path


def number_cards(price_data: dict, output_path: Path, tickers: list[str] | None = None,
                 items: list[dict] | None = None, title: str = "오늘 시장을 정한 숫자",
                 subtitle: str = "", note: str = "", period_days: int | None = None,
                 period: str | None = None, lang: str = "ko") -> Path:
    """지수·환율·유가 같은 숫자 2~4개를 카드로 (2026-09-08, 시안 D).

    `tickers`는 시세 파일의 지수·종목(값이 시세에서 나옵니다), `items`는 시세 파일에
    없는 숫자(WTI·금리 등)를 `{"label": "WTI", "value": "93.10달러", "change": "+1.8%"}`
    로 직접 적는 것입니다. 직접 적은 숫자는 본문에서 출처와 함께 설명해야 합니다.
    `note`는 카드 아래 한 줄 — "장중 7,171까지 올랐다가 밀렸습니다".
    `period="week"`(달력 주간 — 휴장이 낀 주에도 전주 마지막 종가 대비, 권장)나 `period_days`(N거래일)를
    주면 하루 등락 대신 그 기간 등락을 "주간 +1.2%"로 적습니다(시세 파일의 3개월 이력에서 계산).
    이력이 모자라면 예외로 멈춥니다 — 하루 등락을 주간처럼 보이게 두지 않습니다.
    """
    ensure_korean_font()
    cards: list[tuple[str, str, str, str]] = []
    for ticker in tickers or []:
        entry = _entry_for(price_data, ticker)
        if period == "week" or period_days:
            over = _period_pct(entry, price_data, period_days, period)
            if over is None:
                raise ValueError(f"number_cards: {ticker}의 이력이 짧아 주간(기간) 등락을 셀 수 없습니다")
            change = float(over)
            change_text = (_t("주간 ") if period == "week" or int(period_days or 0) == 5
                           else (f"{period_days}d " if _LANG == "en" else f"{period_days}일 ")) + change_label(entry, change)
        else:
            change = float(entry.get("change_pct") or 0)
            change_text = change_label(entry)
        price = float(entry["price"])
        # 지수는 소수점 둘째 자리까지가 관행(6,954.52)이고, 주가·환율은 정수로 읽는다.
        value = (f"{price:,.2f}" if entry.get("_group") == "macro" and not entry.get("unit")
                 else _fmt(price, _unit_for(entry)))
        cards.append((str(entry.get("name")), value, change_text, _color(change)))
    for item in items or []:
        change_text = str(item.get("change", "")).strip()
        color = UP if change_text.startswith("+") else (DOWN if change_text.startswith("-") else FLAT)
        cards.append((str(item.get("label", "")), str(item.get("value", "")), change_text, color))
    if not cards:
        macro = list((price_data.get("macro") or {}).values())[:3]
        cards = [(str(e.get("name")), _fmt(float(e["price"]), str(e.get("unit") or "")),
                  change_label(e), _color(float(e.get("change_pct") or 0)))
                 for e in macro if e.get("price") is not None]
    if not 2 <= len(cards) <= 4:
        raise ValueError(f"number_cards: 카드는 2~4개입니다 (지금 {len(cards)}개)")
    h = 400 + (56 if note else 0)
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(26, True), fill=INK)
    if subtitle:
        d.text((32, 66), subtitle, font=_font(16), fill=SUB)
    gap, left, top, bottom = 18, 32, 104, 300
    cw = (W - left * 2 - gap * (len(cards) - 1)) / len(cards)
    for i, (label, value, change, color) in enumerate(cards):
        x = left + i * (cw + gap)
        d.rounded_rectangle([x, top, x + cw, bottom], 14, fill=PANEL, outline=LINE)
        d.text((x + 22, top + 22), label if _LANG == "en" and d.textlength(label, font=_font(16)) <= cw - 44 else label[:14],
               font=_font(16), fill=SUB)
        vf = _font(30, True)
        while d.textlength(value, font=vf) > cw - 44 and vf.size > 18:
            vf = _font(vf.size - 2, True)
        d.text((x + 22, top + 74), value, font=vf, fill=INK)
        d.text((x + 22, top + 140), change, font=_font(24, True), fill=color)
    if note:
        d.text((32, bottom + 26), note, font=_font(19), fill=INK)
    _footer(d, h, _credit("closing prices; figures in the article are sourced in the text" if lang == "en"
                          else "마감 시세 · 직접 적은 숫자는 본문 출처 참조", lang))
    img.save(output_path, format="PNG", optimize=True)
    return output_path


# fact_table의 기하(2026-09-25). 렌더러와 검사(`graphic_checks`)가 **이 상수와 함수**를 같이 쓴다 —
# 검사가 폭을 따로 적어 두면 한쪽만 고쳐져 어긋난다. 2026-09-25 감사에서 프리뷰 세 편(9/22·23·24)의
# 표가 연속으로 셀 글자가 열 폭을 넘어 이웃 셀과 겹친 채 나갔는데, 코드는 셀 폭을 한 번도 재지 않았다.
FACT_TABLE_FIRST_W = 380            # 첫 열(항목) 폭
FACT_TABLE_PAD = 12                 # 셀 안쪽 여백 — 첫 열은 왼쪽 정렬이라 왼쪽에, 나머지는 오른쪽 정렬이라 오른쪽에
FACT_TABLE_SIZES = (19, 17, 15)     # 셀 글꼴 — 넘치면 이 순서로 줄인다(number_cards의 값 축소 루프와 같은 방식)
FACT_TABLE_HEADER_SIZE = 15         # 머리글 글꼴은 고정(줄이지 않는다)


def fact_table_shape(rows: list, columns: list | None = None) -> tuple[int, list[str]]:
    """(열 수, 머리글 목록) — 렌더러가 쓰는 기본 머리글까지 같은 규칙으로."""
    ncol = max(len(r) for r in rows)
    columns = list(columns or ([_t("항목"), _t("발표"), _t("예상"), _t("차이")][:ncol] + [""] * max(0, ncol - 4)))
    return ncol, [str(c) for c in columns[:ncol]]


def fact_table_widths(ncol: int) -> tuple[float, float]:
    """(첫 열 폭, 나머지 열 폭). 열은 캔버스 양쪽 32px 안쪽을 첫 열 380 + 나머지 균등으로 나눈다."""
    return FACT_TABLE_FIRST_W, (W - 64 - FACT_TABLE_FIRST_W) / max(1, ncol - 1)


def fact_table_x(j: int, ncol: int) -> float:
    """j번째 열의 왼쪽 x."""
    first_w, other_w = fact_table_widths(ncol)
    return 32 + (0 if j == 0 else first_w + (j - 1) * other_w)


def fact_table_overflows(rows: list, columns: list | None = None, size: int = FACT_TABLE_SIZES[0]) -> list[str]:
    """열 안쪽 폭(열 폭 - 여백 2)을 넘는 셀. 넘으면 그 글자는 이웃 열의 자리로 들어가 겹친다.

    글자 폭은 렌더러와 같은 폰트(`_font(size, j != 0)`)의 `getlength`로 잰다. 머리글은 고정 크기
    (`FACT_TABLE_HEADER_SIZE`)로 따로 본다 — 글꼴을 줄여도 머리글은 안 줄어드니 넘치면 열을 줄여야 한다.
    **폰트 주의**: 이 맥은 AppleSDGothicNeo로 재고, 러너(우분투)는 나눔고딕으로 그린다. 2026-09-25 감사
    메모에 나눔고딕이 더 넓다고 적혀 있다(이 맥에 나눔이 없어 여기서 재보지는 못했다) — 그러니 맥에서
    턱걸이로 통과한 셀은 러너에서 넘칠 수 있다. 여백(`FACT_TABLE_PAD`)을 줄여 통과시키지 말 것.
    """
    ncol, headers = fact_table_shape(rows, columns)
    first_w, other_w = fact_table_widths(ncol)
    inner = [first_w - 2 * FACT_TABLE_PAD] + [other_w - 2 * FACT_TABLE_PAD] * (ncol - 1)
    over: list[str] = []
    for j, name in enumerate(headers):
        width = _font(FACT_TABLE_HEADER_SIZE).getlength(name)
        if width > inner[j]:
            over.append(f"머리글 {j + 1}열 '{name}' {width:.0f}px > {inner[j]:.0f}px")
    for i, row in enumerate(rows):
        for j in range(ncol):
            cell = str(row[j]) if j < len(row) else ""
            width = _font(size, j != 0).getlength(cell)
            if width > inner[j]:
                over.append(f"{i + 1}행 {j + 1}열 '{cell}' {width:.0f}px > {inner[j]:.0f}px")
    return over


def fact_table_fit_size(rows: list, columns: list | None = None) -> int | None:
    """넘치는 셀이 없는 첫 글꼴 크기(19 → 17 → 15). 15에서도 넘치면 None — 렌더러는 15로 그리고 알리며,
    검사(`graphic_checks.collect_spec_issues`)가 막는다."""
    for size in FACT_TABLE_SIZES:
        if not fact_table_overflows(rows, columns, size):
            return size
    return None


def fact_table(price_data: dict, output_path: Path, rows: list, source: str,
               title: str = "발표값과 예상값", subtitle: str = "", columns: list | None = None,
               note: str = "", lang: str = "ko") -> Path:
    """지표 발표값 대 예상값, 실적 대 컨센서스 같은 "실제 표"를 그림으로 (2026-09-08, 제안 9번).

    재테크농부 이미지의 상당수가 이런 표다. `rows`는 `[["8월 비농업 고용", "16.2만", "5.3만",
    "+10.9만"], ...]`처럼 문자열 행이고, 마지막 열이 '+'로 시작하면 빨강, '-'면 파랑으로
    칠한다. 숫자는 시세 파일이 아니라 조사에서 오므로 `source`(매체)가 필수다.

    셀 글꼴은 19에서 시작해 열 폭을 넘는 셀이 있으면 17·15로 줄인다(2026-09-25, `fact_table_fit_size`).
    15에서도 넘치면 15로 그리고 stderr에 알린다 — 조용히 겹친 그림을 내지 않는다.
    """
    ensure_korean_font()
    if not rows or not all(isinstance(r, (list, tuple)) and len(r) >= 2 for r in rows):
        raise ValueError("fact_table: rows는 문자열 행(2칸 이상)의 목록이어야 합니다")
    if not str(source or "").strip():
        raise ValueError("fact_table: source(출처 매체)를 적으십시오 — 이 숫자는 시세 파일에 없습니다")
    ncol, columns = fact_table_shape(rows, columns)
    cell_size = fact_table_fit_size(rows, columns)
    if cell_size is None:
        cell_size = FACT_TABLE_SIZES[-1]
        over = fact_table_overflows(rows, columns, cell_size)
        print(f"[경고] fact_table: 글꼴 {cell_size}에서도 열 폭을 넘는 셀이 {len(over)}개 있어 겹친 채 그립니다 — "
              f"{'; '.join(over[:3])}. 셀을 줄이거나 열을 줄이십시오.", file=sys.stderr)
    row_h, top = 54, 120
    # 각주가 길면 오른쪽에서 **조용히 잘렸다**(2026-09-15 실측: "…USD at 1,359.80 on Septemb"에서 끊겼다).
    # 글쓴이에게 글자 수를 세게 하는 대신 여기서 줄로 접는다. 접은 줄 수만큼 그림을 키운다.
    note_lines = _wrap(note, _font(17), W - 64) if note else []
    h = top + row_h * (len(rows) + 1) + 40 + (26 * len(note_lines) + 14 if note_lines else 0)
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    d.text((32, 26), _t(title), font=_font(26, True), fill=INK)
    if subtitle:
        d.text((32, 66), subtitle, font=_font(16), fill=SUB)
    _, other_w = fact_table_widths(ncol)
    pad = FACT_TABLE_PAD
    def x_of(j: int) -> float:
        return fact_table_x(j, ncol)
    y = top
    for j, name in enumerate(columns):
        d.text((x_of(j) + (pad if j == 0 else other_w - pad), y + 14), name, font=_font(FACT_TABLE_HEADER_SIZE),
               fill=SUB, anchor="lm" if j == 0 else "rm")
    y += 40
    d.line([(32, y), (W - 32, y)], fill=INK, width=2)
    for i, row in enumerate(rows):
        y_top = y + i * row_h
        if i % 2 == 1:
            d.rectangle([32, y_top, W - 32, y_top + row_h], fill=PANEL)
        for j in range(ncol):
            cell = str(row[j]) if j < len(row) else ""
            color = INK
            if j == ncol - 1 and cell.startswith("+"):
                color = UP
            elif j == ncol - 1 and cell.startswith(("-", "−")):
                color = DOWN
            d.text((x_of(j) + (pad if j == 0 else other_w - pad), y_top + row_h / 2), cell,
                   font=_font(cell_size, j != 0), fill=color, anchor="lm" if j == 0 else "rm")
        d.line([(32, y_top + row_h), (W - 32, y_top + row_h)], fill=LINE, width=1)
    for k, line in enumerate(note_lines):
        d.text((32, y + len(rows) * row_h + 18 + 26 * k), line, font=_font(17), fill=INK)
    _footer(d, h, _credit(source, lang))
    img.save(output_path, format="PNG", optimize=True)
    return output_path


# 시세 파일이 필요 없는 그래픽 — 기준표·프리뷰에서 price_file 없이 쓸 수 있다.
PRICELESS_KINDS = {"fact_table", "investor_flows"}

BUILDERS = {"index_card": index_card, "sector_bars": sector_bars,
            "flow_chart": flow_chart, "two_day_compare": two_day_compare,
            "movers_list": movers_list, "flow_compare": flow_compare,
            "stock_spotlight": stock_spotlight,
            "price_history": price_history, "investor_flows": investor_flows,
            "number_cards": number_cards, "fact_table": fact_table}


# 전 거래일 시세로 그릴 수 있는 그림(2026-09-26). 종목별 외국인·기관 수급은 그날 마감 직후에는 아직 없고 다음 날 아침에야
# 채워지므로(`scripts/fill_kr_flows.py`), 한국장 글은 확정된 전 거래일 수급을 '어제'로 그린다 — 명세에 `"day": "previous"`.
PREVIOUS_DAY_KINDS = ("flow_chart", "flow_compare")


def graphic_inputs(spec: dict, price_data: dict, previous: dict | None) -> tuple[dict, dict]:
    """원고의 graphic 명세 → (그릴 시세, 빌더 인자). 발행(`publish_editorial`)과 관문(`editorial_gate`)이 같이 쓴다."""
    kind = spec["kind"]
    options = {k: v for k, v in spec.items() if k not in ("kind", "url", "alt", "lang", "day")}
    if kind == "two_day_compare":
        options["previous"] = previous
    if spec.get("day") == "previous":
        if kind not in PREVIOUS_DAY_KINDS:
            raise ValueError(f"\"day\": \"previous\"는 {', '.join(PREVIOUS_DAY_KINDS)}에만 씁니다({kind})")
        if not previous:
            raise ValueError("전 거래일 시세 파일이 없어 어제 수급을 그릴 수 없습니다")
        return previous, options
    return price_data, options


def build(kind: str, price_data: dict, output_path: Path, lang: str = "ko", **kwargs) -> dict:
    """원고의 graphic 지정을 그림 파일로 만들고 렌더러가 쓸 정보를 돌려줍니다.

    `lang`은 그림 각주("자료:" / "Source:")에만 쓴다 — 받지 않는 빌더에는 넘기지 않는다.
    """
    import inspect as _inspect
    if lang != "ko" and kind in BUILDERS and "lang" in _inspect.signature(BUILDERS[kind]).parameters:
        kwargs["lang"] = lang
    # output/은 저장소에 없습니다(gitignore). 러너에서 처음 그릴 때 만듭니다 —
    # 2026-09-04 첫 실행이 이 디렉터리가 없어 FileNotFoundError로 끝났습니다.
    ensure_korean_font()
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    if kind not in BUILDERS:
        raise ValueError(f"모르는 그래픽 종류 {kind!r} — 쓸 수 있는 것: {', '.join(sorted(BUILDERS))}")
    builder = BUILDERS[kind]
    global _LANG
    before = _LANG
    _LANG = "en" if lang == "en" else "ko"
    try:
        if lang == "en" and isinstance(kwargs.get("previous"), dict):
            kwargs["previous"] = localized(kwargs["previous"], lang)
        builder(localized(price_data, lang), output_path, **kwargs)
    finally:
        _LANG = before
    return {"local_path": str(output_path), "kind": kind}
