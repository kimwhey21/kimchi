"""한국장·미국장 시황을 무료 생성해 HTML과 워드프레스 초안으로 저장합니다.

사용법:
    python -m src.main --market us
    python -m src.main --market kr --en

외부 생성형 AI API는 호출하지 않습니다. 한국장 ``--en`` 옵션은 동일한 시세
데이터에서 영어판을 별도로 작성하고 한국어판과 함께 검증한 뒤 업로드합니다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from src import (
    editorial_quality,
    editorial_quality_en,
    data_quality,
    fetch_news,
    featured_image,
    generate_free,
    generate_free_en,
    history,
    publish_wordpress,
    render_html,
    render_text,
)

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
# 클라우드 루틴이 읽을 시세 파일을 두는 곳. output/과 달리 저장소에 커밋합니다.
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE_VERSION = 7


def _meta_description(generated: dict, limit: int = 300) -> str:
    body = (generated.get("narrative") or [{}])[0].get("body", "").replace("\n\n", " ")
    if len(body) <= limit:
        return body.strip()
    return body[:limit].rsplit(" ", 1)[0].strip() + "…"


def _focus_keyword(market: str, lang: str = "ko") -> str:
    """시황 글의 Rank Math 포커스 키워드.

    키워드를 안 넣으면 글 목록에 "키워드 미설정"으로 남고 Rank Math의 SEO
    분석이 동작하지 않습니다. 시황은 매일 같은 형식이라 시장·언어별 고정
    문구로 충분합니다.
    """
    if lang == "en":
        return "Kospi close" if market == "kr" else "US stocks close"
    return "코스피 마감 시황" if market == "kr" else "뉴욕증시 마감"


def _derive_tags(
    generated: dict, price_data: dict, lang: str = "ko", limit: int = 12
) -> list[str]:
    names: list[str] = []
    stock_section = generated.get("stock_section") or {}
    for ticker in stock_section.get("featured_tickers", []):
        entry = price_data.get("watchlist", {}).get(ticker)
        if entry:
            names.append(
                (entry.get("name_en") or entry["name"]) if lang == "en" else entry["name"]
            )

    for highlight in (generated.get("theme_section") or {}).get("highlights", []):
        if highlight.get("label"):
            names.append(highlight["label"])

    unique: list[str] = []
    for name in names:
        if name and name not in unique:
            unique.append(name)
    return unique[:limit]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: dict) -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_current_cache(path: Path) -> dict | None:
    if not path.exists():
        return None
    cached = _read_json(path)
    if cached.get("_generator_version") != CACHE_VERSION:
        print(f"[안내] 생성 규칙이 바뀌어 이전 캐시를 새로 만듭니다 ({path}).")
        return None
    return cached


def _fetch_news_safely(market: str) -> list[dict]:
    try:
        return fetch_news.fetch_headlines(market)
    except Exception as exc:  # noqa: BLE001 - RSS 장애가 종가 초안을 막지 않게 함
        print(f"[경고] 언론사 RSS 조회 실패, 뉴스 링크 없이 계속합니다: {exc}")
        return []


def _draft_slug(market: str, date_str: str, lang: str) -> str:
    return f"market-brief-{market}-{date_str}-{lang}"


def _fetch_price_data(fetcher, market: str) -> dict:
    attempts = 3 if market == "kr" else 1
    for attempt in range(1, attempts + 1):
        price_data = fetcher.fetch_all()
        try:
            data_quality.validate_trading_dates(market, price_data)
            return price_data
        except data_quality.MarketDataNotReadyError:
            if attempt >= attempts:
                raise
            print(
                f"[대기] 장마감 데이터 기준일이 아직 섞여 있어 45초 뒤 재확인합니다 "
                f"({attempt}/{attempts})."
            )
            time.sleep(45)
    raise RuntimeError("시세 수집 재시도 흐름이 비정상적으로 종료됐습니다.")



# 이미 커밋된 거래일 파일에서 다시 쓰지 않는 값들(2026-09-25). 가격·등락률·이력은 그날 확정된 것이고,
# 재수집(같은 날 :27/:34, 다음 날 휴장 실행)이 이 값을 바꾸면 발행된 글과 파일이 어긋난다 —
# 9/24 휴장 재수집이 9/23 파일의 삼성전자를 2.70→3.24%, 코스피를 0.90→0.09%로 덮어썼다.
_KEEP_ONCE_WRITTEN = ("price", "change_pct", "series", "history", "trading_date", "prev_close_krx", "data_source", "unit")
_FILL_IF_EMPTY = ("foreign_net", "institution_net", "foreign_ratio")


# 새 수집의 '확인' 꼬리표 — 저장된 옛 숫자에 붙으면 확인하지 않은 값이 확인한 것처럼 보인다(2026-10-06, 감사 F-097)
_VERIFY_TAGS = {"close_sources", "data_source", "history_source", "prev_close_krx", "base_adjusted", "prev_close", "series", "history"}


def _complete_kr_file_today(now: dt.datetime | None = None) -> Path | None:
    """오늘(KST) 거래일의 한국장 시세 파일이 이미 커밋돼 있고 읽히면 그 경로 — 재시도의 보강 실패를 수집 실패와 가른다."""
    now = now or dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    path = DATA_DIR / f"price_kr_{now.date().isoformat()}.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if str(doc.get("trading_date")) != now.date().isoformat() or not doc.get("watchlist") or doc.get("missing"):
        return None
    return path


def _merge_price_file(existing: dict, fresh: dict) -> dict:
    """같은 거래일 파일이 이미 있으면 가격은 그대로 두고 빈 칸만 채운다.

    - macro(지수·환율): 기존 값을 지킨다. 기존에 없는 항목만 새로 넣는다.
    - watchlist: 기존 종목은 가격 계열을 지키고, 수급(foreign_net·institution_net·foreign_ratio)이 비어 있으면
      새 값으로 채운다. 같은 날 수집은 0/27이다 — 네이버가 마감 직후 전날 줄만 준다. 2026-09-25의 '다음 날 재수집이
      27/27을 채운다'는 추석 연휴(거래일이 안 바뀌는 날)에만 맞았고, 평일에는 새 파일을 써서 이 병합이 돌지 않았다.
      그래서 전 거래일 파일은 다음 날 아침 `scripts/fill_kr_flows.py`가 채운다(2026-09-26).
      새로 편입된 종목은 더한다. 기존 종목을 빼지는 않는다.
    """
    if str(existing.get("trading_date")) != str(fresh.get("trading_date")):
        return fresh
    merged = {**fresh, "trading_date": existing["trading_date"]}
    macro = dict(existing.get("macro") or {})
    for ticker, entry in (fresh.get("macro") or {}).items():
        if ticker not in macro:
            macro[ticker] = entry
    merged["macro"] = macro
    watchlist = {}
    fresh_wl = fresh.get("watchlist") or {}
    for ticker, old in (existing.get("watchlist") or {}).items():
        new = fresh_wl.get(ticker) or {}
        entry = dict(old)                                   # 기존 값은 전부 지킨다
        same = (old.get("price") is not None and new.get("price") is not None
                and abs(float(old["price"]) - float(new["price"])) < 0.005
                and abs(float(old.get("change_pct") or 0) - float(new.get("change_pct") or 0)) < 0.005)
        if new and not same:
            print(f"[경고] {ticker}: 이미 있는 파일의 값({old.get('price')}, {old.get('change_pct')}%)과 새로 받은 값({new.get('price')}, "
                  f"{new.get('change_pct')}%)이 다릅니다 — 저장값을 지키고 새 원천 꼬리표는 붙이지 않습니다")
        for key, value in new.items():
            if key not in entry and (same or key not in _VERIFY_TAGS):   # 기존에 없던 칸만 — 확인 꼬리표는 값이 같을 때만(감사 F-097)
                entry[key] = value
        for key in _FILL_IF_EMPTY:                          # 수급은 비어 있을 때만 채운다
            if old.get(key) in (None, 0, 0.0, "") and new.get(key) not in (None, ""):
                entry[key] = new[key]
        watchlist[ticker] = entry
    for ticker, entry in fresh_wl.items():
        if ticker in watchlist:
            continue
        # 한국 종목은 KRX 정규장 확정 종가로 덮어쓴 것만 더한다(2026-09-26). 휴장일 재수집은 거래일이 오늘이 아니라
        # `_apply_krx_close`를 건너뛰므로, 그때 새로 잡힌 종목은 NXT가 섞인 값이다 — 이미 나간 글의 파일에 끼우지 않는다.
        if str(ticker).isdigit() and len(str(ticker)) == 6 and "prev_close_krx" not in entry:
            print(f"[안내] {ticker}: KRX 확정 종가가 아닌 값이라 이미 있는 거래일 파일에 더하지 않습니다.")
            continue
        watchlist[ticker] = entry
    merged["watchlist"] = watchlist
    merged["missing"] = list(existing.get("missing") or fresh.get("missing") or [])
    return merged


def _krx_closed_or_say_why(late_close_only: bool, now: dt.datetime | None = None) -> bool:
    """한국장 수집을 지금 해도 되나. 정규장 중에는 받지 않는다 — 장중 가격이 종가로 나간다(2026-10-05: 수능일은 16:30에 닫는데
    16:20 예약이 그대로 돌면 장중 값을 받았다). `late_close_only`(16:50 예약)는 마감이 늦은 날(`KRX_LATE_CLOSE`)에만 일한다."""
    from src.stock_db import KRX_HOLIDAYS, KRX_LATE_CLOSE, close_window, krx_hours
    now = now or dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
    today = now.date()
    # 휴장일 실행은 막지 않는다(2026-10-06 검토, 감사 F-125): 결과는 무해하고(그날 데이터의 거래일이 전 거래일이라 이미 있는 파일을
    # 건드리지 않는다), 앞 거래일 수집이 실패한 날 휴장일에 손으로 다시 받는 복구 길이 된다.
    if late_close_only and today.isoformat() not in KRX_LATE_CLOSE:
        print("[안내] 오늘은 정규장이 15:30에 끝나 16:20 실행이 맡습니다 — 마감이 늦은 날(수능일)용 예약이라 아무것도 하지 않습니다.")
        return False
    if now.weekday() < 5 and today.isoformat() not in KRX_HOLIDAYS and krx_hours(today)[0] <= now.time() < close_window(today)[0]:
        print(f"[안내] 정규장이 아직 끝나지 않았습니다({krx_hours(today)[1]:%H:%M} 마감) — 장중 값을 종가로 받지 않게 아무것도 하지 않습니다."
              + (" 16:50 예약이 받습니다." if today.isoformat() in KRX_LATE_CLOSE else ""))
        return False
    return True


def run(
    market: str,
    with_english: bool = False,
    publish: bool = True,
    publish_live: bool = False,
    fetch_only: bool = False,
    late_close_only: bool = False,
) -> Path | None:
    """publish_live는 이 경로에서 쓸 수 없습니다. 값을 켜면 예외로 멈춥니다.

    fetch_only는 시세를 받아 `data/price_<market>_<거래일>.json`으로 떨어뜨린 뒤
    **바로 끝냅니다.** 초안 생성·렌더·워드프레스 업로드를 전부 건너뜁니다.
    자동 실행(market_brief.yml)은 2026-09-07부터 이 모드만 씁니다 — 규칙 기반
    초안은 규칙상 공개되지 않는 부산물인데 매일 워드프레스 draft로 쌓여
    "데이터만 나열한 글"로 오인됐고, 초안 검사가 죽으면 시세 커밋까지 같이
    죽었습니다(2026-09-04). 초안이 필요하면 이 플래그 없이 손으로 돌리십시오.

    **이 함수가 만드는 원고는 발행물이 아니라 초안입니다.** generate_free.py는
    외부 API 없이 시세 숫자와 RSS 제목을 고정 문장 틀에 끼워 넣습니다. 그래서
    구조적으로 불가능한 것이 있습니다 — 그날 왜 그렇게 움직였는지 설명하지
    못하고, 가져온 뉴스가 그날 장세와 관련 있는지 판단하지 못합니다.

    2026-09-02에 예약 실행을 바로 공개하도록 켰다가 하루 만에 되돌렸습니다.
    실제로 공개된 글은 카드에 있는 숫자 8개를 바로 아래 문단에서 문장으로 다시
    나열했고, 나스닥이 1% 넘게 빠진 날 멕시코 증시·드롭박스 주가 기사를 붙였고,
    마무리 문단은 다른 날 글과 한 글자도 다르지 않았습니다.

    editorial_quality 검사는 이런 문제를 걸러내지 못합니다. 문장 길이나 금지
    표현 같은 형식을 보는 검사이지, 내용이 그날 장세를 설명하는지 판단하지
    않기 때문입니다. 그래서 "검사를 통과했으니 공개해도 된다"는 논리가 이
    경로에서는 성립하지 않습니다.

    바로 공개해도 되는 것은 조사·집필이 끝난 editorial/*.json 원고이며, 그건
    src/publish_editorial.py가 담당합니다. 이 경로의 결과물은 사람이 다시 쓰기
    위한 재료로만 쓰세요.
    """
    if publish_live:
        raise ValueError(
            "규칙 기반 자동 생성 결과는 바로 공개하지 않습니다. "
            "이 경로는 검수용 초안까지만 만듭니다 — 조사와 집필을 거친 원고는 "
            "editorial/*.json으로 커밋해 src/publish_editorial.py로 발행하세요. "
            "(2026-09-02에 한 번 공개했다가 되돌린 이력이 있습니다.)"
        )
    if market == "us":
        from src import fetch_us as fetcher
    elif market == "kr":
        from src import fetch_kr as fetcher
    else:
        raise ValueError("market은 'us' 또는 'kr' 이어야 합니다.")
    if with_english and market != "kr":
        raise ValueError("영어판 자동 생성은 한국장(--market kr)에서만 지원합니다.")

    if market == "kr" and not _krx_closed_or_say_why(late_close_only):
        return None
    if market == "us" and fetch_only:
        # 미국 휴장일 다음 날 아침: 받을 새 거래일이 없다 — 전 거래일 파일이 이미 있으면 수집·대조를 돌리지 않는다(2026-10-06, 감사 F-146:
        # 전에는 끝까지 돈 뒤에야 '이미 발행됨'으로 건너뛰어, 그사이 대조가 멈추면 발행할 것도 없는데 ❌ 알림이 갔다)
        from src.check_publication import last_collected_us_day
        last_day = last_collected_us_day(closed_after=dt.time(16, 0))   # 받을 거래일 — 마감(뉴욕 16:00) 뒤면 그날(2026-10-09)
        if (Path(__file__).resolve().parent.parent / "data" / f"price_us_{last_day}.json").exists():
            print(f"[안내] 미국장 마지막 거래일({last_day}) 시세 파일이 이미 있습니다 — 새로 받을 거래일이 없습니다.")
            return None

    print(f"[1/4] {market} 시세 수집 중...")
    try:
        price_data = _fetch_price_data(fetcher, market)
    except Exception as exc:
        kept = _complete_kr_file_today() if (market == "kr" and fetch_only) else None
        if kept is None:
            raise
        # 오늘 파일은 이미 두 원천 확인을 거쳐 커밋됐다 — 재시도의 다시 받기는 빈 칸(같은 날 수급은 원래 비고 다음 날 아침
        # fill_kr_flows가 채운다)·새 편입 종목만 보탠다. 그 보강을 못 했다고 수집 실패(❌)로 치지 않는다(2026-12-15:
        # 16:20 파일 커밋 뒤 16:34 재시도가 다음 금융 시간 초과로 멈춰 ❌). 파일은 한 글자도 바꾸지 않는다.
        print(f"[안내] {kept.name}는 이미 있어 그대로 둡니다 — 보강용 다시 받기는 실패했습니다: {str(exc)[:300]}")
        return kept
    trading_date = price_data.get("trading_date")
    date_str = trading_date or dt.date.today().isoformat()

    # 시세를 저장소에 커밋할 수 있는 위치에 남깁니다.
    #
    # 왜 필요한가: 조사·집필을 맡는 클라우드 루틴은 샌드박스 네트워크 정책 때문에
    # 네이버·야후·KRX에 접속하지 못합니다(2026-09-02 실측: CONNECT 403). 그래서
    # 루틴이 직접 fetch_kr/fetch_us를 부르면 매일 같은 지점에서 멈춥니다.
    # 반면 GitHub Actions 러너에서는 정상적으로 받아집니다. 그 차이를 메우려고
    # 여기서 파일로 떨어뜨리고, 워크플로가 커밋해 루틴이 읽어가게 합니다.
    # (루틴의 WebSearch는 막혀 있지 않으므로 '왜 움직였는지' 조사는 루틴이 합니다.)
    DATA_DIR.mkdir(exist_ok=True)
    price_path = DATA_DIR / f"price_{market}_{date_str}.json"
    if price_path.exists():
        # 같은 거래일 파일이 이미 있다 — 가격은 한 번 쓴 그대로, 빈 칸만 보강한다(2026-09-25).
        try:
            existing = json.loads(price_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = None
        if existing:
            before = json.dumps(existing, ensure_ascii=False, sort_keys=True)
            price_data = _merge_price_file(existing, price_data)
            if json.dumps(price_data, ensure_ascii=False, sort_keys=True) == before:
                print(f"[안내] {price_path.name}는 이미 있고 보강할 빈 칸이 없어 다시 쓰지 않습니다.")
                if fetch_only:
                    return price_path
            else:
                filled = sum(1 for e in price_data["watchlist"].values() if e.get("foreign_net") not in (None, 0))
                print(f"[안내] {price_path.name}는 이미 있어 가격은 두고 빈 칸만 보강했습니다(수급 있는 종목 {filled}개).")
    price_path.write_text(
        json.dumps(price_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"완료(시세 파일): {price_path}")
    if fetch_only:
        print("[--fetch-only] 시세 파일까지만 만들고 끝냅니다 (초안·업로드 없음).")
        return price_path

    ko_cache = OUTPUT_DIR / f"{market}_{date_str}_generated_free.json"
    en_cache = OUTPUT_DIR / f"kr_{date_str}_generated_free_en.json"
    generated_ko = _read_current_cache(ko_cache)
    generated_en = _read_current_cache(en_cache) if with_english else None
    if (
        trading_date
        and history.already_published(market, trading_date)
        and generated_ko is not None
        and (not with_english or generated_en is not None)
    ):
        print(
            f"[중단] {trading_date} 거래일 결과가 이미 생성·처리되어 추가 작업 없이 건너뜁니다."
        )
        return None

    needs_news = generated_ko is None or (with_english and generated_en is None)
    recent_news = _fetch_news_safely(market) if needs_news else []

    if generated_ko is not None:
        print(f"[2/4] 한국어 생성 결과 재사용 ({ko_cache}).")
    else:
        print("[2/4] 시세·RSS 기반 한국어 시황 생성 중...")
        generated_ko = generate_free.generate(
            market, date_str, price_data, recent_news=recent_news
        )
        generated_ko["_generator_version"] = CACHE_VERSION
        _write_json(ko_cache, generated_ko)

    if with_english:
        if generated_en is not None:
            print(f"[2/4] 영어 생성 결과 재사용 ({en_cache}).")
        else:
            print("[2/4] 같은 시세에서 영어 시황 직접 작성 중...")
            generated_en = generate_free_en.generate(
                date_str, price_data, recent_news=recent_news
            )
            generated_en["_generator_version"] = CACHE_VERSION
            _write_json(en_cache, generated_en)

    # 어느 한 언어라도 검사에 실패하면 워드프레스 업로드 전에 중단합니다.
    editorial_quality.validate_generated(generated_ko)
    if generated_en:
        editorial_quality_en.validate_generated(generated_en)

    print("[3/4] 한국어·영어 결과 렌더링 중..." if generated_en else "[3/4] 결과 렌더링 중...")
    subscribe_form_action = os.environ.get("SUBSCRIBE_FORM_ACTION")
    html_ko = render_html.render(
        market,
        date_str,
        price_data,
        generated_ko,
        subscribe_form_action=subscribe_form_action,
    )
    text_ko = render_text.render(market, date_str, price_data, generated_ko)
    OUTPUT_DIR.mkdir(exist_ok=True)
    out_path = OUTPUT_DIR / f"{market}_{date_str}.html"
    out_path.write_text(html_ko, encoding="utf-8")
    (OUTPUT_DIR / f"{market}_{date_str}.txt").write_text(text_ko, encoding="utf-8")

    html_en: str | None = None
    if generated_en:
        html_en = render_html.render(
            "kr",
            date_str,
            price_data,
            generated_en,
            lang="en",
            market_label="Korea Market Close",
            subscribe_form_action=subscribe_form_action,
        )
        (OUTPUT_DIR / f"kr_{date_str}_en.html").write_text(html_en, encoding="utf-8")
        (OUTPUT_DIR / f"kr_{date_str}_en.txt").write_text(
            render_text.render("kr", date_str, price_data, generated_en, lang="en"),
            encoding="utf-8",
        )

    print(f"완료: {out_path}")
    if html_en:
        print(f"완료(영어): {OUTPUT_DIR / f'kr_{date_str}_en.html'}")

    image_path = OUTPUT_DIR / f"{market}_{date_str}_featured.png"
    image = featured_image.create(market, date_str, price_data, image_path)
    print(f"완료(대표 이미지): {image_path}")

    status = "publish" if publish_live else "draft"
    if publish and publish_wordpress.is_configured():
        print(f"[4/4] 워드프레스 업로드 중... (상태: {status})")
        ko_result = publish_wordpress.publish_draft(
            generated_ko["title"],
            html_ko,
            excerpt=_meta_description(generated_ko),
            tags=_derive_tags(generated_ko, price_data),
            category="Daily",
            image=image,
            slug=_draft_slug(market, date_str, "ko"),
            focus_keyword=_focus_keyword(market, "ko"),
            status=status,
        )
        print(f"완료(한국어 {status}): id={ko_result.get('id')} {ko_result.get('link', '')}")

        if generated_en and html_en:
            en_result = publish_wordpress.publish_draft(
                generated_en["title"],
                html_en,
                lang="en",
                excerpt=_meta_description(generated_en),
                tags=_derive_tags(generated_en, price_data, lang="en"),
                category="Daily",
                image=image if not ko_result.get("featured_media") else None,
                featured_media_id=ko_result.get("featured_media") or None,
                slug=_draft_slug("kr", date_str, "en"),
                focus_keyword=_focus_keyword("kr", "en"),
                status=status,
            )
            print(f"완료(영어 {status}): id={en_result.get('id')} {en_result.get('link', '')}")
    elif publish:
        print("[4/4] 워드프레스 설정이 없어 파일 생성까지만 완료했습니다.")
    else:
        print("[4/4] 시험 실행이라 워드프레스 업로드를 건너뛰었습니다.")

    if publish:
        history.append(market, date_str, generated_ko, trading_date=trading_date)
    return out_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="시황 블로그 초안 자동 생성")
    parser.add_argument("--market", choices=["us", "kr"], required=True)
    parser.add_argument(
        "--en",
        action="store_true",
        help="한국장 시황의 영어판도 같은 데이터에서 무료로 생성합니다.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="파일 생성과 품질 검사만 하고 워드프레스에는 올리지 않습니다.",
    )
    parser.add_argument(
        "--publish-live",
        action="store_true",
        help="쓰지 마세요. 이 경로는 검수용 초안까지만 만듭니다 (켜면 예외로 멈춥니다).",
    )
    parser.add_argument(
        "--fetch-only",
        action="store_true",
        help="시세만 받아 data/에 저장하고 끝냅니다. 자동 실행(market_brief.yml)이 쓰는 모드.",
    )
    parser.add_argument(
        "--late-close-only",
        action="store_true",
        help="마감이 늦은 날(수능일, stock_db.KRX_LATE_CLOSE)에만 받습니다 — 16:50 예약용.",
    )
    args = parser.parse_args()
    run(
        args.market,
        with_english=args.en,
        publish=not args.dry_run,
        publish_live=args.publish_live,
        fetch_only=args.fetch_only,
        late_close_only=args.late_close_only,
    )
