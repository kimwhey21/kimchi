"""글감을 만드는 엔진들입니다. 원고를 쓰지 않고 **재료만** 내놓습니다.

왜 필요한가
-----------
2026-09-05에 벤치마크(재테크농부) 100편(8/6~9/5)을 받아 소재별로 세어 보니
우리와 이렇게 달랐습니다.

    증권사 목표주가·투자의견   73%      우리 없음
    실적 캘린더·가이던스      73%      우리 없음
    밸류에이션(FWD PER)      67%      우리 없음
    거시 지표(CPI·고용·금리)   62%      우리 있음  ← 우리가 쓰는 유일한 소재
    기관 수급(13F)           46%      우리 없음
    내부자 자사주 매수         29%      우리 없음

저쪽은 하루 3.3편이 나오고 우리는 1편에서 막혔는데, 원인은 분량이 아니라
**재료가 하나뿐인 것**이었습니다. 저쪽은 매번 새 소재를 찾는 게 아니라 같은
데이터 소스를 같은 틀로 반복해서 돌립니다 — 13F가 나오면 「기관 매매 분석」,
Form 4가 쌓이면 「CEO가 매수한 3개 종목」, 조정이 오면 「FWD PER 8개 비교」.
소스 하나가 시리즈 하나입니다.

무엇을 하지 않는가
------------------
**문장을 만들지 않습니다.** 이 파일은 숫자와 사실만 모아 돌려주고, 그것으로
글을 쓸지 말지는 사람이 정합니다. 규칙 기반 생성물을 그대로 공개하지 않는다는
저장소 원칙(CLAUDE.md)이 여기에도 그대로 적용됩니다.

**빈손도 결과입니다.** 그날 내부자 매수가 없으면 없다고 돌려줍니다. 채우려고
기준을 낮추면 "그날 할 말이 약한 것까지 들어간다"는 인사이트 절의 실수를
그대로 반복하게 됩니다.

소스 확인 기록 (2026-09-05 실측)
--------------------------------
    SEC EDGAR Form 4 / 13F     OK  (키 불필요, User-Agent에 연락처만)
    yfinance 등급·목표주가 변경  OK  (MU 880행)
    yfinance FWD PER·목표주가   OK  (한국 종목도 됨: 000660.KS)
    yfinance 실적 캘린더        OK
    DART OpenAPI               키 필요 — 무료 발급 후 DART_API_KEY로
    KRX 공매도(data.krx)       막힘 — 로그인 요구(pykrx가 막힌 것과 같은 벽)

사용법
------
    python -m src.story_engines valuation --market kr
    python -m src.story_engines ratings --market us --days 7
    python -m src.story_engines earnings --market us --days 21
    python -m src.story_engines insiders --days 14
    python -m src.story_engines flows --date 2026-09-04
    python -m src.story_engines seasonality --market kr
    python -m src.story_engines all --market us        # 되는 엔진 전부
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv

# 이 모듈은 단독으로 실행됩니다(`python -m src.story_engines fred`). main.py가
# 대신 불러 주지 않으므로 여기서 .env를 읽습니다 — 키를 넣어 두고도 "키가 없다"는
# 답을 받는 일이 실제로 있었습니다.
load_dotenv()

# ETF·선물에는 재무 데이터가 없어 yfinance가 404를 stderr로 찍습니다. 종목별
# 실패는 이미 건너뛰고 있으므로 로그만 조용히 시킵니다.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {"kr": ROOT / "config" / "watchlist_kr.yaml",
          "us": ROOT / "config" / "watchlist_us.yaml"}
DATA = ROOT / "data"

# SEC는 연락처가 없는 요청을 차단합니다. 저장소 소유자 주소를 씁니다.
SEC_UA = {"User-Agent": "market-brief research kimwhey21@gmail.com"}


def core_watchlist(market: str) -> list[dict]:
    """코어(고정) 종목만 돌려줍니다.

    그날 편입된 dynamic 종목은 뺍니다. 이름도 모르는 종목 하나가 발행 전체를
    멈추게 하면 안 된다는 기존 가드와 같은 이유입니다.
    """
    config = yaml.safe_load(CONFIG[market].read_text(encoding="utf-8"))
    entries = []
    for row in config.get("watchlist") or []:
        ticker = row["ticker"]
        # 한국 종목 코드는 야후에서 `.KS`(유가증권)/`.KQ`(코스닥)를 붙여야 합니다.
        yahoo = ticker if market == "us" else None
        entries.append({**row, "yahoo": yahoo})
    return entries


def _kr_yahoo_candidates(code: str) -> list[str]:
    return [f"{code}.KS", f"{code}.KQ"]


def _resolve_yahoo(entry: dict, market: str):
    """야후 티커를 정하고 Ticker 객체를 돌려줍니다. 실패하면 None."""
    import yfinance as yf

    if market == "us":
        return entry["ticker"], yf.Ticker(entry["ticker"])
    for candidate in _kr_yahoo_candidates(entry["ticker"]):
        ticker = yf.Ticker(candidate)
        try:
            info = ticker.info
        except Exception:  # 무시: 다음 야후 코드 후보(.KS·.KQ)를 시도하고, 다 안 되면 None — 부른 쪽이 실패로 센다
            continue
        if info.get("regularMarketPrice") or info.get("currentPrice"):
            return candidate, ticker
    return None, None


# ── 엔진 1. 밸류에이션 비교표 ──────────────────────────────────────────
def valuation(market: str) -> dict:
    """FWD PER과 목표주가 괴리를 한 표로 모읍니다.

    벤치마크의 「저평가 반도체 주식은? 8개 FWD PER 분석」이 이 자리입니다.
    그 글의 결론이 중요합니다 — **낮은 PER이 곧 저평가가 아닙니다.** 사이클
    업종은 이익이 정점일 때 예상 이익이 크게 잡혀 PER이 가장 낮아 보입니다.
    그래서 이 엔진은 판단을 내리지 않고 숫자만 나란히 둡니다.
    """
    rows, failed = [], 0
    for entry in core_watchlist(market):
        symbol, ticker = _resolve_yahoo(entry, market)
        if ticker is None:
            failed += 1
            continue
        try:
            info = ticker.info
        except Exception:
            failed += 1
            continue
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        target = info.get("targetMeanPrice")
        rows.append({
            "name": entry["name"], "ticker": entry["ticker"], "symbol": symbol,
            "sector": entry.get("sector"),
            "price": price,
            "forward_pe": info.get("forwardPE"),
            "trailing_pe": info.get("trailingPE"),
            "target_mean": target,
            "upside_pct": round(100 * (target / price - 1), 1) if price and target else None,
            "analysts": info.get("numberOfAnalystOpinions"),
            "off_52w_high_pct": round(100 * (price / info["fiftyTwoWeekHigh"] - 1), 1)
            if price and info.get("fiftyTwoWeekHigh") else None,
        })
    # 한국 종목은 네이버 컨센서스도 붙인다(2026-10-06, 감사 F-016): 야후 FWD PER은 기준 연도가 달라(삼성전자 야후 3.8배 / 네이버
    # 추정PER 5.8배) 한국 독자가 증권 앱에서 보는 숫자와 다르다. 두 값을 나란히 두고 글에는 네이버 값을 쓴다.
    naver_failed = []
    if market == "kr":
        for row in rows:
            try:
                body = requests.get(f"https://m.stock.naver.com/api/stock/{row['ticker']}/integration",
                                    headers={"User-Agent": "Mozilla/5.0"}, timeout=20).json()
                infos = {i.get("key"): i.get("value") for i in body.get("totalInfos") or []}
                cons = body.get("consensusInfo") or {}
                fpe = str(infos.get("추정PER") or "").replace("배", "").replace(",", "").strip()
                target = str(cons.get("priceTargetMean") or "").replace(",", "").strip()
                row["naver_forward_pe"] = float(fpe) if fpe not in ("", "-", "N/A") else None
                row["naver_target"] = float(target) if target not in ("", "-") else None
                row["naver_target_date"] = cons.get("createDate")
            except (requests.RequestException, ValueError) as exc:
                naver_failed.append(f"{row['name']}({exc.__class__.__name__})")
            time.sleep(0.3)
    # FWD PER이 음수면 내년에 적자가 예상된다는 뜻입니다. 그대로 정렬하면 "가장
    # 싼 종목"으로 맨 위에 올라오므로 따로 뺍니다.
    priced = [r for r in rows if r["forward_pe"] and r["forward_pe"] > 0]
    loss_making = [r for r in rows if r["forward_pe"] and r["forward_pe"] < 0]
    return {
        "engine": "valuation", "market": market,
        "asof": dt.date.today().isoformat(),
        "rows": sorted(priced, key=lambda r: r["forward_pe"]),
        "loss_making": [r["name"] for r in loss_making],
        "no_estimate": [r["name"] for r in rows if not r["forward_pe"]],
        "median_forward_pe": round(statistics.median([r["forward_pe"] for r in priced]), 1)
        if priced else None,
        "fetch_failed": failed,
        "naver_failed": naver_failed,
    }


# ── 엔진 2. 애널리스트 등급·목표주가 변경 ──────────────────────────────
RATINGS_STALE_DAYS = 5   # 워치리스트 의견 이력의 가장 최근 줄이 이보다 오래되면 원천이 멈춘 것(대형주 16종목 — 평소 하루 이틀)


def ratings(market: str, days: int = 7) -> dict:
    """최근 N일 안에 바뀐 투자의견과 목표주가만 추립니다.

    벤치마크가 가장 자주 쓰는 소재입니다(100편 중 73%). 중요한 것은 현재
    의견이 아니라 **바뀌었다는 사실**이므로, 변경 이력만 봅니다.
    """
    cutoff = dt.datetime.now() - dt.timedelta(days=days)
    changes, failed, asked, empty = [], 0, 0, 0
    newest = ""                                 # 받은 이력 전체에서 가장 최근 날짜 — 원천이 멈췄는지 본다
    for entry in core_watchlist(market):
        symbol, ticker = _resolve_yahoo(entry, market)
        if ticker is None:
            failed += 1
            continue
        try:
            frame = ticker.upgrades_downgrades
        except Exception:
            failed += 1
            continue
        asked += 1
        if frame is None or len(frame) == 0:
            empty += 1                          # 이 종목만이면 진짜 0건(ETF·원자재) — 전부면 아래에서 실패로 센다
            continue
        try:
            recent = frame[frame.index >= cutoff.strftime("%Y-%m-%d")]
            newest = max(newest, str(frame.index.max())[:10]) if newest else str(frame.index.max())[:10]
        except Exception:
            failed += 1
            continue
        for when, row in recent.iterrows():
            changes.append({
                "name": entry["name"], "symbol": symbol,
                "date": str(when)[:10],
                "firm": row.get("Firm"),
                "from_grade": row.get("FromGrade") or None,
                "to_grade": row.get("ToGrade"),
                "action": row.get("Action"),
            })
    # 의견 이력은 몇 년치가 쌓여 있어 대형주는 늘 수백 줄이고, 워치리스트 전체로는 며칠에 한 번은 새 줄(유지 포함)이 붙는다 —
    # **모든 종목이 빈 표**이거나 **가장 최근 줄이 RATINGS_STALE_DAYS일보다 오래됐으면** '변경 없음'이 아니라 '못 받음'이다
    # (2026-12-01: 깃허브 실행에서 11/20부터 의견 유지까지 0건이 열흘 넘게 이어졌고 엔진은 "의견 변경이 없었다"고 찍었다 —
    # 같은 판본이 다른 곳에서는 그 사이 변경 넷·유지 여덟을 받았다). 한국은 원래 자료가 거의 없어 따로 알린다(아래 note).
    all_empty = market != "kr" and asked > 0 and empty == asked
    stale = (market != "kr" and bool(newest)
             and (dt.date.today() - dt.date.fromisoformat(newest)).days > RATINGS_STALE_DAYS)
    if all_empty or stale:
        failed += asked
    changes.sort(key=lambda c: c["date"], reverse=True)
    # 야후는 '유지(reiterate)'까지 같은 표에 담습니다. 한 주에 스무 건이 나오는데
    # 대부분이 `Buy → Buy`라 이야기가 되지 않습니다. 실제로 등급이 바뀐 것과
    # 새로 분석을 시작한 것만 남기고, 유지는 개수만 셉니다.
    moved = [c for c in changes if c["action"] in {"up", "down", "init"}]
    upgrades = [c for c in moved if c["action"] == "up"]
    downgrades = [c for c in moved if c["action"] == "down"]
    return {
        "engine": "ratings", "market": market, "days": days,
        "asof": dt.date.today().isoformat(),
        "changes": moved,
        "reiterations": len(changes) - len(moved),
        "upgrade_count": len(upgrades), "downgrade_count": len(downgrades),
        "newest": newest or None,
        "note": ("야후가 모든 종목의 의견 이력을 빈 표로 보냈습니다 — 0건은 '변경이 없었다'가 아니라 '자료를 못 받았다'입니다. "
                 "의견 변경을 쓰려면 뉴스에서 직접 찾고 출처를 적으십시오." if all_empty else
                 f"야후 의견 이력이 {newest}에 멈춰 있습니다 — 그 뒤 변경은 받지 못했습니다(0건은 '변경이 없었다'가 아닙니다). "
                 "의견 변경을 쓰려면 뉴스에서 직접 찾고 출처를 적으십시오." if stale else
                 "빈 결과도 결과입니다 — 그 주에 의견 변경이 없었다는 뜻입니다. 날짜는 야후가 기록한 날로, 보도일과 하루 다를 수 있습니다"
                 "(감사 F-188: 웰스파고 코인베이스 건 엔진 10/2, 보도 10/1) — '같은 날'이라고 쓰기 전에 출처에서 날짜를 확인하십시오."
                 if market != "kr" else
                 "야후는 한국 증권사 의견을 거의 주지 않습니다 — 0건은 '변경이 없었다'가 아니라 '자료가 없다'입니다(감사 F-106). "
                 "한국 목표가 변경은 뉴스·증권사 리포트에서 찾으십시오."),
        "fetch_failed": failed,
    }


# ── 엔진 2b. 월가 리포트 — 시장 전체 (2026-09-17) ────────────────────────────────
# 재테크농부 시황의 절반은 「오늘 나온 월가리포트」 18건이다(증권사·의견·목표가·핵심). 우리 `ratings`는
# 야후로 **워치리스트 16종목**만 보므로 하루 1~2건이었다(2026-09-12~16 실측). 월가 의견 밀도를
# 재테크농부만큼 올리려고 시장 전체를 보는 무료 원천을 쓴다 — MarketBeat의 오늘 페이지(50행/쪽, 등급
# 전→후와 목표주가 전→후가 함께 있다). 막히면 야후로 대형주 목록을 돌려 같은 꼴을 만든다(목표가 없음).
# 원문의 '핵심 내용'(재테크농부의 넷째 줄)은 여기 없다 — 루틴이 상위 몇 건만 WebSearch로 붙인다.
STREET_URL = "https://www.marketbeat.com/ratings/"
STREET_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
STREET_ACTIONS = {          # MarketBeat의 행동 문구 → 우리 분류, 우선순위(작을수록 앞)
    "Upgraded by": ("up", 0), "Downgraded by": ("down", 0), "Initiated by": ("init", 1),
    "Target Raised by": ("pt_up", 2), "Target Lowered by": ("pt_down", 2), "Target Set by": ("pt_set", 3),
    "Reiterated by": ("reiterate", 4),
}
STREET_MAX = 30
_STREET_FALLBACK_URL = "https://datahub.io/core/s-and-p-500-companies/r/constituents.csv"
_STREET_FALLBACK_FILE = ROOT / "data" / "universe_us.txt"


def _street_rows(page_html: str) -> list[dict]:
    """MarketBeat 오늘 표의 행을 읽는다. 달러 표시가 없는 것(런던 GBX 등)은 뺀다."""
    import html as html_mod
    table = re.search(r"<table.*?</table>", page_html, re.S)
    if not table:
        return []
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(), re.S):
        cells = [re.sub(r"\s+", " ", html_mod.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 7:
            continue
        company, action, firm, _analyst, price, target, rating = cells[:7]
        if action not in STREET_ACTIONS or not price.startswith("$"):
            continue
        parts = company.split(" ", 1)
        ticker, name = parts[0], (parts[1] if len(parts) > 1 else parts[0])
        firm = firm.split(" Subscribe")[0].strip()
        kind, rank = STREET_ACTIONS[action]
        if kind == "reiterate" and not target:
            continue                       # 목표가 없는 '유지'는 이야기가 없다
        grades = [g.strip() for g in re.split(r"➝|→|->", rating)] if rating else []
        targets = [t.strip() for t in re.split(r"➝|→|->", target)] if target else []
        out.append({
            "ticker": ticker, "name": name, "firm": firm, "action": kind, "rank": rank,
            "from_grade": grades[0] if len(grades) > 1 else None,
            "to_grade": grades[-1] if grades else None,
            "target_from": targets[0] if len(targets) > 1 else None,
            "target_to": targets[-1] if targets else None,
            "price": price.split(" ")[0],
        })
    return out


def _street_fallback(days: int) -> tuple[list[dict], int]:
    """MarketBeat가 막히면 야후로 대형주 목록(S&P 500)을 돈다 — 목표가는 없다. 200종목 안팎, 90초.

    (행, 못 받은 종목 수)를 돌려준다. 2026-09-26: 전에는 `yf`를 이 함수에서 불러오지 않아 매번 NameError가 났고,
    그걸 세지 않고 삼켜 "오늘 등급 변경 없음"처럼 보였다 — 예비 경로가 한 번도 돈 적이 없었다.
    """
    import yfinance as yf
    tickers: list[str] = []
    failed = 0
    try:
        text = requests.get(_STREET_FALLBACK_URL, timeout=30).text
        tickers = [line.split(",")[0].strip() for line in text.splitlines()[1:] if line.strip()]
        new = "\n".join(tickers)
        if tickers and (not _STREET_FALLBACK_FILE.exists() or _STREET_FALLBACK_FILE.read_text(encoding="utf-8") != new):
            _STREET_FALLBACK_FILE.write_text(new, encoding="utf-8")
    except Exception:  # noqa: BLE001 — 목록을 못 받으면 저장해 둔 목록으로, 그것도 없으면 실패로 센다
        failed += 1
        if _STREET_FALLBACK_FILE.exists():
            tickers = _STREET_FALLBACK_FILE.read_text(encoding="utf-8").split()
    cutoff = dt.datetime.now() - dt.timedelta(days=days)
    out: list[dict] = []
    asked = empty = 0
    newest = ""
    for symbol in tickers[:200]:
        try:
            frame = yf.Ticker(symbol).upgrades_downgrades
        except Exception:  # noqa: BLE001 — 센다(조용한 실패 금지)
            failed += 1
            continue
        asked += 1
        if frame is None or len(frame) == 0:
            empty += 1
            continue
        index = frame.index.tz_localize(None) if getattr(frame.index, "tz", None) is not None else frame.index
        newest = max(newest, str(index.max())[:10])
        for when, row in frame[index >= cutoff].iterrows():
            action = {"up": "up", "down": "down", "init": "init"}.get(str(row.get("Action")))
            if not action:
                continue
            out.append({"ticker": symbol, "name": symbol, "firm": row.get("Firm"), "action": action,
                        "rank": 0 if action != "init" else 1, "from_grade": row.get("FromGrade") or None,
                        "to_grade": row.get("ToGrade"), "target_from": None, "target_to": None,
                        "price": None, "date": str(when)[:10]})
    # S&P 500 종목이 모두 빈 의견 이력이거나 가장 최근 줄이 RATINGS_STALE_DAYS일보다 오래됐으면 — '오늘 변경 없음'이 아니라
    # 못 받은 것(ratings와 같은 까닭). 200종목이면 평소 날마다 새 줄이 붙는다.
    if asked and (empty == asked or (newest and (dt.date.today() - dt.date.fromisoformat(newest)).days > RATINGS_STALE_DAYS)):
        failed += asked
        print(f"[안내] 월가 리포트 야후 대체 경로: 의견 이력 마지막 날짜 {newest or '없음'} — 원천이 멈춘 것으로 셉니다", file=sys.stderr)
    return out, failed


def street(days: int = 1) -> dict:
    """[월가 리포트] 오늘 시장 전체의 의견·목표가 변경. `ratings`(워치리스트)와 다른 엔진이다."""
    rows: list[dict] = []
    source, failed = "marketbeat", 0
    for page in (1, 2):
        url = STREET_URL if page == 1 else f"{STREET_URL}?page={page}"
        try:
            response = requests.get(url, headers={"User-Agent": STREET_UA}, timeout=40)
            response.raise_for_status()
            got = _street_rows(response.text)
        except Exception:
            failed += 1
            got = []
        if not got:
            if page == 1 and not failed:
                failed += 1      # 200인데 표가 비었다 — 화면 구조가 바뀐 것일 수 있다("0건"과 구분해 알린다)
            break
        rows += got
    pages_failed, fallback_failed = failed, 0
    if not rows:
        source = "yahoo-fallback"
        rows, fallback_failed = _street_fallback(days)
        failed += fallback_failed
    seen, unique = set(), []
    for row in rows:
        key = (row["ticker"], row["firm"], row["action"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    unique.sort(key=lambda r: (r["rank"], r["ticker"]))
    picked = unique[:STREET_MAX]
    counts = {k: sum(1 for r in unique if r["action"] == k) for k in ("up", "down", "init", "pt_up", "pt_down", "pt_set", "reiterate")}
    return {"engine": "street", "market": "us", "days": days, "asof": dt.date.today().isoformat(),
            "source": source, "rows": picked, "total": len(unique), "counts": counts, "fetch_failed": failed,
            "pages_failed": pages_failed, "fallback_failed": fallback_failed,
            "note": "핵심 내용은 여기 없습니다 — 루틴이 상위 몇 건만 출처를 열어 한 줄로 붙입니다. "
                    "야후 대체 경로면 목표주가가 없습니다."}


# ── 엔진 3. 실적 캘린더 ────────────────────────────────────────────────
def earnings(market: str, days: int = 21) -> dict:
    """앞으로 N일 안에 실적을 내는 종목을 모읍니다.

    벤치마크의 「9월 30일 실적에서 확인할 5가지」가 이 소재입니다. 글의 수명이
    하루가 아니라 그 실적일까지 갑니다 — 우리 글에 없는 성질입니다.
    """
    from zoneinfo import ZoneInfo
    today = dt.datetime.now(ZoneInfo("Asia/Seoul" if market == "kr" else "America/New_York")).date()   # 거래소 날짜 기준
    limit = today + dt.timedelta(days=days)
    upcoming, failed = [], 0
    for entry in core_watchlist(market):
        symbol, ticker = _resolve_yahoo(entry, market)
        if ticker is None:
            failed += 1
            continue
        try:
            calendar = ticker.calendar or {}
        except Exception:
            failed += 1
            continue
        # 날짜는 거래소 시간대로(2026-10-06, 감사 F-130): `calendar`의 날짜는 돌리는 컴퓨터의 시간대로 바뀐다 — 이 맥(KST)에서는
        # 엔비디아 11/17(뉴욕) 장 마감 뒤 발표가 11/18로 나왔다. 시간대가 붙은 `get_earnings_dates`를 먼저 쓴다.
        exchange_tz = "Asia/Seoul" if market == "kr" else "America/New_York"
        dates = []
        try:
            frame = ticker.get_earnings_dates(limit=6)
            for stamp in (sorted(frame.index) if frame is not None else []):
                local = stamp.tz_convert(exchange_tz) if getattr(stamp, "tzinfo", None) else stamp
                dates.append((local.date(), local.strftime("%H:%M")))
        except Exception:  # noqa: BLE001  # 무시: 시간대 붙은 값이 없으면 calendar 날짜로 대신하고 출력에 '시각 미정'으로 남는다
            raw = calendar.get("Earnings Date") or []
            dates = [(d, None) for d in (raw if isinstance(raw, (list, tuple)) else [raw]) if isinstance(d, dt.date)]
        for when, at in dates:
            if today <= when <= limit:
                upcoming.append({
                    "name": entry["name"], "symbol": symbol,
                    "date": when.isoformat(),
                    "time_local": at,
                    "days_away": (when - today).days,
                    "eps_estimate": calendar.get("Earnings Average"),
                    "revenue_estimate": calendar.get("Revenue Average"),
                })
                break
    upcoming.sort(key=lambda r: r["date"])
    return {"engine": "earnings", "market": market, "days": days,
            "asof": today.isoformat(), "upcoming": upcoming, "fetch_failed": failed}


# ── 엔진 4. 내부자 매수 (SEC Form 4) ───────────────────────────────────
_FORM4_OWNER = re.compile(r"<rptOwnerName>([^<]+)</rptOwnerName>")
_FORM4_TITLE = re.compile(r"<officerTitle>([^<]+)</officerTitle>")


_FORM4_TXN = re.compile(r"<nonDerivativeTransaction>(.*?)</nonDerivativeTransaction>", re.S)


def form4_purchases(raw: str) -> list[tuple[float, float]]:
    """신고서의 공개시장 매수(코드 P) 거래들 (주식 수, 단가). 거래가 여럿이면 거래마다 코드·수량·단가를 묶어 읽는다 —
    전에는 P가 있는지만 보고 수량·단가는 첫 거래에서 읽어, 앞에 증여·매도가 있으면 그 값이 '매수'로 나갔다(감사 F-065)."""
    out = []
    for block in _FORM4_TXN.findall(raw):
        code = re.search(r"<transactionCode>\s*([A-Z])\s*</transactionCode>", block)
        shares = re.search(r"<transactionShares>\s*<value>\s*([\d.]+)", block)
        price = re.search(r"<transactionPricePerShare>\s*<value>\s*([\d.]+)", block)
        if code and code.group(1) == "P" and shares and price and float(price.group(1)) > 0:
            out.append((float(shares.group(1)), float(price.group(1))))
    return out


def insiders(days: int = 14, limit_per_ticker: int = 10) -> dict:
    """미국 코어 종목의 최근 내부자 **공개시장 매수**(거래코드 P)만 추립니다.

    벤치마크의 「CEO가 직접 매수한 3개 주식, 그러나 전부 호재는 아니다」가 이
    자리입니다. 그 글의 요지가 이 엔진의 설계를 정합니다 — 내부자 매수는 그
    자체로 신호가 아니라 **누가·얼마를** 샀는지가 신호입니다. 나녹스 CEO는
    4만 달러를 샀고 화이자 임원 셋은 열흘 새 300만 달러를 샀습니다. 그래서
    금액과 직위를 반드시 함께 돌려줍니다.

    매도(코드 S)는 넣지 않습니다. 세금·자산배분 등 개인 사정이 섞여 있어
    그대로는 신호가 되지 않기 때문입니다.
    """
    cutoff = dt.date.today() - dt.timedelta(days=days)
    found, failed = [], 0
    for entry in core_watchlist("us"):
        symbol = entry["ticker"]
        # ETF·선물은 내부자 신고(Form 4)가 없다 — 매일 '받지 못함 2건'이 찍혀 규칙상 결과를 한 번도 쓸 수 없었다(2026-10-06, 감사 F-065)
        if "=" in symbol or symbol.startswith("^") or "ETF" in f"{entry.get('name', '')} {entry.get('name_en', '')}":
            continue
        try:
            listing = requests.get(
                "https://www.sec.gov/cgi-bin/browse-edgar",
                # `company=`는 회사 이름 검색이라 티커로는 0건이 나옵니다. EDGAR는
                # `CIK=`에 티커를 넣으면 알아서 회사를 찾아 줍니다(실측).
                params={"action": "getcompany", "CIK": symbol, "type": "4",
                        "dateb": "", "owner": "include", "count": str(limit_per_ticker),
                        "output": "atom"},
                headers=SEC_UA, timeout=20)
            listing.raise_for_status()
            root = ET.fromstring(listing.text)
        except Exception:
            failed += 1
            continue
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for item in root.findall("a:entry", ns):
            updated = (item.findtext("a:updated", default="", namespaces=ns) or "")[:10]
            if not updated or dt.date.fromisoformat(updated) < cutoff:
                continue
            href = item.find("a:link", ns)
            url = href.get("href") if href is not None else None
            if not url:
                continue
            try:
                doc = requests.get(url, headers=SEC_UA, timeout=20).text
                # 신고서 페이지에는 .xml이 둘 있습니다. 앞의 `xslF345X0*/`는 사람이
                # 보라고 HTML로 변환해 주는 경로라 태그가 안 나옵니다. 원본만 씁니다.
                candidates = [href for href in re.findall(r'href="([^"]+\.xml)"', doc)
                              if "/xsl" not in href]
                if not candidates:
                    continue
                raw = requests.get("https://www.sec.gov" + candidates[0],
                                   headers=SEC_UA, timeout=20).text
            except Exception:
                failed += 1
                continue
            buys = form4_purchases(raw)
            if not buys:
                continue                       # 공개시장 매수(P)가 없는 신고서
            bought = sum(n for n, _ in buys)
            value = sum(n * p for n, p in buys)
            owner = _FORM4_OWNER.search(raw)
            title = _FORM4_TITLE.search(raw)
            found.append({
                "name": entry["name"], "symbol": symbol, "date": updated,
                "owner": owner.group(1) if owner else None,
                "title": title.group(1) if title else None,
                "shares": bought,
                "price": round(value / bought, 4) if bought else None,
                "value_usd": round(value),
                "filing": url,
            })
    found.sort(key=lambda f: f["value_usd"], reverse=True)
    return {"engine": "insiders", "days": days, "asof": dt.date.today().isoformat(),
            "buys": found,
            "note": "금액과 직위를 함께 보십시오. 같은 '내부자 매수'라도 4만 달러와 "
                    "300만 달러는 다른 신호입니다.",
            "fetch_failed": failed}


# ── 엔진 5. 외국인 vs 기관 반대 매매 ───────────────────────────────────
def flows(date: str | None = None) -> dict:
    """같은 종목을 외국인은 팔고 기관은 산(또는 그 반대) 날을 찾습니다.

    새 수집이 필요 없습니다 — `data/price_kr_<날짜>.json`에 이미 들어 있는
    값입니다. "외국인이 팔았다"만 보면 악재 같지만 받아 준 쪽이 있으면 주가는
    덜 흔들립니다. 그 대비가 하루의 성격을 가릅니다.
    """
    if date is None:
        files = sorted(DATA.glob("price_kr_*.json"))
        if not files:
            return {"engine": "flows", "error": "price_kr_*.json이 없습니다."}
        path = files[-1]
        date = path.stem.replace("price_kr_", "")
    else:
        path = DATA / f"price_kr_{date}.json"
        if not path.exists():
            return {"engine": "flows", "date": date, "error": f"{path.name}이 없습니다."}

    price_data = json.loads(path.read_text(encoding="utf-8"))
    opposed, aligned = [], []
    for entry in (price_data.get("watchlist") or {}).values():
        foreign = entry.get("foreign_net")
        institution = entry.get("institution_net")
        if foreign is None or institution is None or foreign == 0 or institution == 0:
            continue
        row = {"name": entry.get("name"), "ticker": entry.get("ticker"),
               "change_pct": entry.get("change_pct"),
               "foreign_net": foreign, "institution_net": institution,
               "source": entry.get("source")}
        (opposed if (foreign > 0) != (institution > 0) else aligned).append(row)
    opposed.sort(key=lambda r: -min(abs(r["foreign_net"]), abs(r["institution_net"])))
    return {"engine": "flows", "date": date, "opposed": opposed, "aligned": aligned,
            "note": "opposed = 외국인과 기관이 반대로 간 종목. 겹치는 물량이 큰 순."}


# ── 엔진 6. 계절성 ─────────────────────────────────────────────────────
def seasonality(market: str, years: int = 20) -> dict:
    """지수의 월별 평균 등락을 셉니다.

    벤치마크가 「8월, 주식 투자 가장 위험한 달입니다」 같은 글에 쓰는 소재이고,
    100편 중 21%가 이런 통계를 인용합니다. 우리 시세 이력은 며칠뿐이라
    야후에서 장기 이력을 따로 받습니다.
    """
    import yfinance as yf

    index = {"kr": "^KS11", "us": "^GSPC"}[market]
    frame = yf.Ticker(index).history(period=f"{years}y", interval="1mo")
    if frame is None or len(frame) == 0:
        return {"engine": "seasonality", "market": market, "error": "이력을 받지 못했습니다."}
    frame = frame[frame["Close"] > 0]
    # 월봉의 마지막 줄이 진행 중인 이번 달이면 버린다 — 며칠짜리 부분 수익률이 20년 표본에 섞여 '20년 평균'이 날마다 바뀌었고
    # 시황 두 편이 서로 다른 값을 냈다(2026-10-06, 감사 F-067).
    today = dt.date.today()
    if len(frame) and frame.index[-1].year == today.year and frame.index[-1].month == today.month:
        frame = frame.iloc[:-1]
    monthly = frame["Close"].pct_change().dropna() * 100
    by_month = {}
    for when, value in monthly.items():
        by_month.setdefault(when.month, []).append(float(value))
    months = []
    for month in range(1, 13):
        values = by_month.get(month) or []
        if not values:
            continue
        months.append({
            "month": month, "samples": len(values),
            "mean_pct": round(statistics.mean(values), 2),
            "median_pct": round(statistics.median(values), 2),
            "win_rate_pct": round(100 * sum(1 for v in values if v > 0) / len(values)),
        })
    this_month = next((m for m in months if m["month"] == dt.date.today().month), None)
    return {"engine": "seasonality", "market": market, "index": index,
            "years": years, "months": months, "this_month": this_month}



# ── 엔진 7. 한국 내부자 매수 (DART 임원·주요주주 소유상황보고서) ─────────
_DART_SEARCH = "https://dart.fss.or.kr/dsab007/detailSearch.ax"
_DART_MAIN = "https://dart.fss.or.kr/dsaf001/main.do"
_DART_VIEWER = "https://dart.fss.or.kr/report/viewer.do"
_DART_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"}
_DART_ROW = re.compile(
    r"openCorpInfoNew\('\d+'.*?>\s*([^<]+?)\s*</a>.*?"
    r"rcpNo=(\d+)\".*?<td class=\"tL ellipsis\" title=\"([^\"]*)\">.*?"
    r"<td>(\d{4}\.\d{2}\.\d{2})</td>", re.S)
_DART_NODE = re.compile(r"node\d+\['(\w+)'\]\s*=\s*\"([^\"]*)\";")
_DART_TAGS = re.compile(r"<[^>]+>")


def _dart_get(session, url, *, params=None, data=None, tries: int = 3):
    """DART는 연속 요청에 연결을 끊습니다. 끊기면 쉬었다가 다시 겁니다."""
    last = None
    for attempt in range(tries):
        try:
            response = (session.post(url, data=data, timeout=25) if data is not None
                        else session.get(url, params=params, timeout=25))
            response.raise_for_status()
            return response
        except Exception as exc:               # 연결 끊김·5xx 모두 같은 처리
            last = exc
            time.sleep(2 * (attempt + 1))
    raise last


def _dart_cells(html: str) -> list[str]:
    text = _DART_TAGS.sub("|", html).replace("&nbsp;", " ")
    return [c.strip() for c in text.split("|")]


def kr_insiders(days: int = 7, scan: int = 40) -> dict:
    """한국 상장사 임원·주요주주의 **장내매수**만 추립니다.

    DART OpenAPI는 키가 필요하지만 공시검색 화면은 키 없이 열립니다(2026-09-06
    실측). 미국 Form 4 엔진과 같은 원칙을 씁니다 — 매도는 넣지 않고, 금액과
    직위를 함께 돌려줍니다. 사유가 `장내매수`가 아닌 것(상속·증여·대여주식상환·
    스톡옵션 행사)은 본인 판단으로 산 것이 아니라 신호가 되지 않습니다.

    `scan`편만 열어 봅니다. 이 공시는 하루 수십 건이 올라오는데 전부 열면
    수백 번을 두드리게 되고, 그중 대부분은 우리가 이름도 모르는 회사입니다.
    """
    session = requests.Session()
    session.headers.update(_DART_UA)
    today = dt.date.today()
    start = (today - dt.timedelta(days=days)).strftime("%Y%m%d")
    try:
        listing = _dart_get(session, _DART_SEARCH, data={
            "currentPage": "1", "maxResults": str(scan), "reportNamePopYn": "Y",
            "reportName": "임원ㆍ주요주주특정증권등소유상황보고서",
            "startDate": start, "endDate": today.strftime("%Y%m%d"),
            "finalReport": "recent"})
    except Exception as exc:
        return {"engine": "kr_insiders", "error": f"공시 목록을 받지 못했습니다: {exc}"}

    core = {row["name"] for row in core_watchlist("kr")}
    buys = []
    failed = 0
    rows = _DART_ROW.findall(listing.text)[:scan]
    for company, rcp_no, filer, filed in rows:
        try:
            page = _dart_get(session, _DART_MAIN, params={"rcpNo": rcp_no}).text
            nodes = _DART_NODE.findall(page)
            node, section = {}, None
            for key, value in nodes:
                if key == "text":
                    if node.get("dcmNo") and "소유상황" in (node.get("text") or ""):
                        section = dict(node)
                    node = {"text": value}
                else:
                    node[key] = value
            if node.get("dcmNo") and "소유상황" in (node.get("text") or ""):
                section = dict(node)
            if not section:
                continue
            body = _dart_get(session, _DART_VIEWER, params={
                "rcpNo": rcp_no, "dcmNo": section["dcmNo"], "eleId": section["eleId"],
                "offset": section["offset"], "length": section["length"],
                "dtd": section["dtd"]})
            body.encoding = body.apparent_encoding
            cells = _dart_cells(body.text)
        except Exception:
            # 여기를 조용히 넘기면 "매수가 없었다"와 "서버가 끊었다"가 같은 0건으로
            # 보입니다. DART는 빠르게 두드리면 연결을 끊습니다(실측). 세어서 알립니다.
            failed += 1
            continue

        # 세부변동내역 행: 보고사유 · 변동일 · 종류 · 변동전 · 증감 · 변동후 · 단가
        #
        # 빈 칸을 **먼저** 걸러야 합니다. `cells[i:i+12]`처럼 자르면 표 사이의 빈
        # 칸이 자릿수를 잡아먹어 단가가 창 밖으로 밀려나고, 그러면 매수가 있는데도
        # 없는 것으로 지나갑니다.
        filled = [c for c in cells if c]
        for i, cell in enumerate(filled):
            if "장내매수" not in cell:
                continue
            window = filled[i:i + 12]
            numbers = [c for c in window if re.fullmatch(r"[+\-]?[\d,]+", c)]
            if len(numbers) < 4:
                continue
            change = int(numbers[1].replace(",", ""))
            price = int(numbers[3].replace(",", ""))
            if change <= 0 or price <= 0:
                continue
            when = next((c for c in window if re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", c)), filed)
            buys.append({
                "company": company, "is_core": company in core,
                "filer": filer, "date": when.replace(".", "-"), "filed": str(filed).replace(".", "-"),
                "shares": change, "price": price, "value_krw": change * price,
                "filing": f"{_DART_MAIN}?rcpNo={rcp_no}",
            })
        time.sleep(1.0)                       # DART는 빠르게 두드리면 연결을 끊습니다

    buys.sort(key=lambda b: b["value_krw"], reverse=True)
    # 공시는 최근이어도 매수(변동일)는 두 달 전일 수 있다(감사 F-184: '최근 7일' 아래 8/11 거래). 기간 밖 매수는 따로 둔다.
    cutoff = (today - dt.timedelta(days=days)).isoformat()
    old = [b for b in buys if b["date"] < cutoff]
    buys = [b for b in buys if b["date"] >= cutoff]
    return {"engine": "kr_insiders", "days": days, "scanned": len(rows), "requested": scan, "old_buys": old,
            "failed": failed, "fetch_failed": failed, "asof": today.isoformat(), "buys": buys,
            "core_hits": [b for b in buys if b["is_core"]],
            "note": "장내매수만 담았습니다. 상속·증여·대여주식상환·스톡옵션 행사는 "
                    "본인이 값을 치르고 산 것이 아니라 신호가 되지 않습니다."}



# ── 엔진 8. 기관 보유 변동 (SEC 13F) ──────────────────────────────────
# CIK는 2026-09-06에 EDGAR 회사 검색으로 하나씩 확인했습니다. 이름이 비슷한
# 법인이 여럿이라 추측해서 넣으면 다른 펀드의 매매를 그 사람 것으로 쓰게 됩니다.
FUNDS = [
    ("0001536411", "듀케인(드러켄밀러)"),
    ("0001350694", "브리지워터(달리오)"),
    ("0001037389", "르네상스 테크놀로지"),
    ("0001336528", "퍼싱스퀘어(애크먼)"),
    ("0001067983", "버크셔 해서웨이(버핏)"),
    ("0001135730", "코튜 매니지먼트"),
    ("0001167483", "타이거 글로벌"),
    ("0001649339", "사이언(버리)"),
]
_INFO_NS = {"i": "http://www.sec.gov/edgar/document/thirteenf/informationtable"}


def _13f_holdings(raw: str) -> dict:
    """정보표를 CUSIP별로 합칩니다.

    같은 종목이 매니저·재량권별로 여러 줄에 나뉘어 나옵니다(버크셔의 ALLY는
    다섯 줄). 합치지 않으면 보유량이 실제의 몇 분의 일로 잡힙니다.
    """
    root = ET.fromstring(raw)
    holdings: dict[str, dict] = {}
    for item in root.findall(".//i:infoTable", _INFO_NS):
        cusip = item.findtext("i:cusip", default="", namespaces=_INFO_NS)
        shares = item.findtext("i:shrsOrPrnAmt/i:sshPrnamt", default="0",
                               namespaces=_INFO_NS)
        value = item.findtext("i:value", default="0", namespaces=_INFO_NS)
        if not cusip:
            continue
        # 알파벳처럼 종류주가 있는 회사는 이름이 같고 CUSIP이 다릅니다. 이름만
        # 찍으면 같은 줄이 두 번 나온 것처럼 보이므로 종류를 함께 답니다.
        row = holdings.setdefault(cusip, {
            "name": item.findtext("i:nameOfIssuer", default="", namespaces=_INFO_NS),
            "klass": item.findtext("i:titleOfClass", default="", namespaces=_INFO_NS),
            "shares": 0, "value": 0})
        row["shares"] += int(float(shares or 0))
        row["value"] += int(float(value or 0))
    return holdings


def _13f_latest_two(cik: str) -> list[tuple[str, str]]:
    """가장 최근 13F-HR 두 건의 (기준일, 정보표 URL)."""
    meta = requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json",
                        headers=SEC_UA, timeout=25).json()
    recent = meta["filings"]["recent"]
    found = []
    for i, form in enumerate(recent["form"]):
        if form != "13F-HR":
            continue
        accession = recent["accessionNumber"][i].replace("-", "")
        base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession}"
        listing = requests.get(base + "/", headers=SEC_UA, timeout=25).text
        # primary_doc.xml은 표지입니다. 보유 내역은 다른 xml에 있습니다.
        tables = [href for href in re.findall(r'href="([^"]+\.xml)"', listing)
                  if "primary_doc" not in href]
        if tables:
            found.append((recent["reportDate"][i], "https://www.sec.gov" + tables[0]))
        if len(found) == 2:
            break
    return found


def institutions(top: int = 12) -> dict:
    """유명 기관들이 지난 분기에 무엇을 늘리고 무엇을 줄였는지 셉니다.

    벤치마크의 「기관 매매 분석 — 메모리를 팔고 아마존·엔비디아·TSMC를 산 이유」가
    이 소재입니다. 그 글의 요지가 설계를 정합니다 — **이름만 보면 절반만 보는
    것입니다.** 같은 매수라도 바닥에서 산 것과 네 배 오른 뒤 산 것은 뜻이 다르고,
    같은 매도라도 손절과 차익 실현은 다릅니다. 그래서 증감과 함께 직전 분기
    보유량을 같이 돌려줍니다.

    13F는 분기에 한 번, 기준일로부터 45일 뒤에 나옵니다. **지난 분기의 흔적이지
    지금의 포지션이 아닙니다.**
    """
    moves, failed = [], []
    for cik, label in FUNDS:
        try:
            filings = _13f_latest_two(cik)
            if len(filings) < 2:
                failed.append(label)
                continue
            (new_date, new_url), (old_date, old_url) = filings
            new = _13f_holdings(requests.get(new_url, headers=SEC_UA, timeout=30).text)
            time.sleep(0.4)
            old = _13f_holdings(requests.get(old_url, headers=SEC_UA, timeout=30).text)
        except Exception:
            failed.append(label)
            continue

        for cusip, row in new.items():
            before = old.get(cusip, {}).get("shares", 0)
            change = row["shares"] - before
            if before == 0 and change == 0:
                continue
            moves.append({
                "fund": label, "issuer": row["name"], "klass": row.get("klass"),
                "cusip": cusip,
                "quarter": new_date, "prev_quarter": old_date,
                "shares_before": before, "shares_after": row["shares"],
                "change": change, "value_usd": row["value"],
                "is_new": before == 0,
                "change_pct": round(100 * change / before, 1) if before else None,
            })
        for cusip, row in old.items():
            if cusip not in new:
                moves.append({
                    "fund": label, "issuer": row["name"], "klass": row.get("klass"),
                    "cusip": cusip,
                    "quarter": new_date, "prev_quarter": old_date,
                    "shares_before": row["shares"], "shares_after": 0,
                    "change": -row["shares"], "value_usd": 0,
                    "is_new": False, "is_exit": True, "change_pct": -100.0,
                })
        time.sleep(0.4)

    # 펀드마다 최신 보고 분기가 다르다 — 6/30 보고를 늦게 낸(13F-NT) 퍼싱스퀘어의 3/31 보고가 6/30 표에 섞여 원고 7편이
    # '6월 말 신규 편입'으로 썼다(2026-10-06, 감사). 가장 최근 분기를 기준으로 삼고, 그보다 오래된 보고만 있는 펀드는 표에서 빼
    # '지연 공시'로 따로 보여 준다.
    latest = max((m["quarter"] for m in moves), default="")
    stale = sorted({(m["fund"], m["quarter"]) for m in moves if m["quarter"] < latest})
    moves = [m for m in moves if m["quarter"] == latest]
    added = sorted([m for m in moves if m["change"] > 0],
                   key=lambda m: -m["value_usd"])[:top]
    trimmed = sorted([m for m in moves if m["change"] < 0],
                     key=lambda m: m["change"])[:top]
    return {"engine": "institutions", "asof": dt.date.today().isoformat(),
            "funds": len(FUNDS) - len(failed), "failed": failed,
            "fetch_failed": len(failed),
            "added": added, "trimmed": trimmed, "quarter": latest,
            "stale": [{"fund": f, "quarter": q} for f, q in stale],
            "note": "13F는 기준일로부터 45일 뒤에 공개됩니다. 지난 분기의 흔적이지 "
                    "지금의 포지션이 아닙니다."}



# ── 엔진 9. 업종별 등락 (네이버 금융, 키 불필요) ───────────────────────
# 2026-10-06: 옛 업종 페이지(finance.naver.com/sise/sise_group.naver)가 화면을 바꿔 9/10부터 25일 연속 한 줄도 못 읽었다(감사).
# 네이버 모바일 업종 JSON으로 바꾼다 — 업종 이름·등락률·오른/내린/보합 종목 수가 그대로 온다.
_UPJONG_URL = "https://m.stock.naver.com/api/stocks/industry"


def sectors(top: int = 8) -> dict:
    """한국 시장의 업종별 등락과 그 안의 상승·하락 종목 수를 가져옵니다.

    벤치마크가 `섹터별 흐름`으로 쓰는 자료입니다. 우리 워치리스트는 37종목뿐이라
    "오늘 어느 업종이 움직였나"를 시장 전체로 볼 수 없었습니다. 이 엔진이 그
    구멍을 메웁니다.

    같은 등락률이라도 **업종 안에서 몇 종목이 올랐는지**가 다릅니다. 한 종목이
    끌어올린 업종과 열 종목이 함께 오른 업종은 다른 이야기라, 종목 수도 같이
    돌려줍니다.

    키가 필요 없습니다. 다만 공식 API가 아니라 페이지 파싱이라 네이버가 화면을
    바꾸면 깨집니다 — `fetch_foreign_flows`와 같은 성격입니다.
    """
    try:
        response = requests.get(_UPJONG_URL, params={"page": 1, "pageSize": 100},
                                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}, timeout=20)
        response.raise_for_status()
        groups = response.json().get("groups") or []
    except Exception as exc:
        return {"engine": "sectors", "error": f"업종 시세를 받지 못했습니다: {exc}"}

    rows = []
    for g in groups:
        try:
            rows.append({"name": str(g["name"]).strip(), "change_pct": float(g["changeRate"]),
                         "stocks": int(g["totalCount"]), "up": int(g["riseCount"]),
                         "flat": int(g.get("steadyCount") or 0), "down": int(g["fallCount"])})
        except (KeyError, TypeError, ValueError) as exc:
            return {"engine": "sectors", "error": f"업종 응답 형식이 바뀌었습니다: {exc} — {str(g)[:120]}"}
    if not rows:
        return {"engine": "sectors",
                "error": "업종 행을 하나도 읽지 못했습니다 — 페이지 구조가 바뀌었을 수 있습니다."}
    rows.sort(key=lambda r: -r["change_pct"])
    return {"engine": "sectors", "asof": dt.date.today().isoformat(),
            "count": len(rows), "gainers": rows[:top], "losers": rows[-top:][::-1],
            "note": "업종 등락률만 보지 말고 그 안에서 몇 종목이 올랐는지 함께 보십시오. "
                    "한 종목이 끌어올린 업종과 여럿이 함께 오른 업종은 다릅니다."}



# ── 엔진 10·11. 키가 필요한 거시 소스 ─────────────────────────────────
# 무료지만 발급이 필요합니다. 키가 없으면 **조용히 빈손을 돌려주지 않고** 왜
# 못 가져왔는지 말합니다 — "데이터가 없다"와 "키가 없다"를 섞으면 안 됩니다.
#
#   FRED   https://fredaccount.stlouisfed.org/apikeys
#   ECOS   https://ecos.bok.or.kr/api/  (오픈API > 인증키 신청)
FRED_SERIES = {
    "DGS10": "미 10년물 국채금리",
    "DGS2": "미 2년물 국채금리",
    "T10Y2Y": "장단기 금리차(10년-2년)",
    "FEDFUNDS": "연방기금금리",
    "CPIAUCSL": "미 소비자물가지수",
}


def fred(days: int = 90) -> dict:
    """미 거시 시계열의 현재값과 기간 내 변화를 가져옵니다.

    벤치마크가 `2년물이 8bp 급등하며 2025년 1월 이후 최고치` 같은 문장에 쓰는
    자료입니다. 우리 시세 파일에는 그날 값만 있어 "언제 이후 최고"를 말할 수
    없었습니다.
    """
    key = os.environ.get("FRED_API_KEY")
    if not key:
        return {"engine": "fred",
                "error": "FRED_API_KEY가 없습니다. https://fredaccount.stlouisfed.org/apikeys "
                         "에서 무료 발급 후 .env에 넣으십시오."}
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    rows, failed = [], 0
    for series_id, label in FRED_SERIES.items():
        try:
            response = requests.get(
                "https://api.stlouisfed.org/fred/series/observations", timeout=25,
                params={"series_id": series_id, "api_key": key, "file_type": "json",
                        "observation_start": start})
            response.raise_for_status()
            points = [(o["date"], float(o["value"]))
                      for o in response.json().get("observations", [])
                      if o.get("value") not in (".", "", None)]
        except Exception:
            failed += 1
            continue
        if not points:
            continue
        latest_date, latest = points[-1]
        lowest = min(points, key=lambda p: p[1])
        highest = max(points, key=lambda p: p[1])
        rows.append({
            "series": series_id, "name": label,
            "date": latest_date, "value": latest,
            "change": round(latest - points[0][1], 3),
            "period_low": lowest[1], "period_low_date": lowest[0],
            "period_high": highest[1], "period_high_date": highest[0],
        })
        time.sleep(0.2)
    return {"engine": "fred", "days": days, "asof": dt.date.today().isoformat(),
            "rows": rows, "fetch_failed": failed}


# ECOS 통계표 코드는 목록 API(StatisticTableList)로 확인한 것만 씁니다.
# 추측해서 부르지 않습니다 — 저장소가 REST 액션 이름을 추측했다가 위험한
# 엔드포인트를 두드린 적이 있습니다(CLAUDE.md).
#
# 주기가 표마다 다릅니다. `D`로 못 박으면 월별 표는 빈손으로 돌아옵니다.
ECOS_TABLES = {
    "policy_rate": ("722Y001", "D", "한국은행 기준금리"),
    "market_rate": ("817Y002", "D", "시장금리(일별)"),
    "trade": ("901Y118", "M", "통관 수출입 총괄"),
    "cpi": ("901Y009", "M", "소비자물가지수"),
    "ppi": ("404Y014", "M", "생산자물가지수"),
}


def ecos(table: str = "market_rate", months: int | None = None) -> dict:
    """한국은행 ECOS 통계를 가져옵니다.

    벤치마크가 `한국 수출 데이터도 같은 방향을 가리킵니다`처럼 쓰는 자료입니다.
    우리 시세 파일에는 없는 종류라 그런 문장을 쓸 수 없었습니다.
    """
    key = os.environ.get("ECOS_API_KEY")
    if not key:
        return {"engine": "ecos",
                "error": "ECOS_API_KEY가 없습니다. https://ecos.bok.or.kr/api/ 에서 "
                         "무료 발급 후 .env에 넣으십시오."}
    if table not in ECOS_TABLES:
        return {"engine": "ecos",
                "error": f"모르는 표 이름입니다: {table}. "
                         f"쓸 수 있는 것: {', '.join(ECOS_TABLES)}"}
    code, cycle, label = ECOS_TABLES[table]
    today = dt.date.today()
    # ECOS는 오래된 것부터 돌려주고 요청한 건수에서 자릅니다. 일별 표는 항목이
    # 스무 개 넘어서 6개월을 달라고 하면 300건이 3월에서 끊깁니다 — 최신 값을
    # 보러 왔는데 반년 전 값이 나옵니다. 그래서 주기별로 창을 다르게 잡고
    # 건수도 넉넉히 요청합니다.
    if months is None:
        months = 2 if cycle == "D" else 14
    since = today - dt.timedelta(days=31 * months)
    fmt = "%Y%m%d" if cycle == "D" else "%Y%m"
    url = (f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/9000/"
           f"{code}/{cycle}/{since.strftime(fmt)}/{today.strftime(fmt)}")
    try:
        payload = requests.get(url, timeout=25).json()
    except Exception as exc:
        return {"engine": "ecos", "error": f"조회 실패: {exc}"}
    if "RESULT" in payload:                    # 인증 실패·자료 없음이 여기로 옵니다
        return {"engine": "ecos", "table": table,
                "error": payload["RESULT"].get("MESSAGE", "알 수 없는 오류")}

    rows = (payload.get("StatisticSearch") or {}).get("row") or []
    # 항목별로 가장 최근 값과 그 직전 값을 짝지어 변화를 함께 돌려줍니다. 마지막
    # 몇 줄만 잘라 보여주면 같은 날짜의 다른 항목들만 보입니다.
    by_item: dict[str, list[dict]] = {}
    for row in rows:
        by_item.setdefault(row.get("ITEM_NAME1") or "?", []).append(row)
    items = []
    for name, series in by_item.items():
        series.sort(key=lambda r: r.get("TIME") or "")
        latest = series[-1]
        previous = series[-2] if len(series) > 1 else None
        try:
            change = (round(float(latest["DATA_VALUE"]) - float(previous["DATA_VALUE"]), 3)
                      if previous else None)
        except (TypeError, ValueError):
            change = None
        items.append({"name": name, "date": latest.get("TIME"),
                      "value": latest.get("DATA_VALUE"),
                      "unit": latest.get("UNIT_NAME"), "change": change,
                      "points": len(series)})
    items.sort(key=lambda i: i["name"])
    return {"engine": "ecos", "table": table, "code": code, "label": label,
            "cycle": cycle, "items": items}


# ── 출력 ───────────────────────────────────────────────────────────────
def _warn_failures(result: dict) -> None:
    """받지 못한 건수를 **결과보다 먼저** 보여줍니다.

    2026-09-06에 DART 엔진이 `매수 0건`이라고 보고했습니다. 실제로는 서버가
    연결을 끊고 있었고(빠르게 두드려 IP가 막혔습니다), 0건은 "그런 일이
    없었다"가 아니라 "못 봤다"였습니다. 그 둘이 같은 화면으로 나오면 없는
    사실을 글에 씁니다.

    그래서 엔진은 예외를 삼킬 때마다 `fetch_failed`를 세고, 여기서 결과보다
    먼저 알립니다 — 숫자를 읽기 전에 이 줄이 눈에 들어와야 합니다.
    """
    failed = result.get("fetch_failed") or 0
    if isinstance(failed, list):
        failed = len(failed)
    if failed:
        print(f"  ⚠ {failed}건을 받지 못했습니다. 아래 결과는 **일부입니다** — "
              f"`0건`을 '그런 일이 없었다'로 읽지 마십시오.")


def _print(result: dict) -> None:
    engine = result.get("engine")
    if result.get("error"):
        print(f"[{engine}] {result['error']}")
        return
    _warn_failures(result)
    if engine == "valuation":
        print(f"[밸류에이션] {result['market'].upper()} · {result['asof']} · "
              f"FWD PER 중앙값 {result['median_forward_pe']}")
        # '목표가까지 +73%'는 목표주가가 주가보다 73% 높다는 뜻이다. 이것을 '주가가 목표가보다 73% 낮다'로 옮기면 틀린다(실제 42%) —
        # 9/8~10/2 33편 83곳이 그렇게 나갔다(2026-10-06). 그래서 두 숫자를 다 찍는다.
        print("  (목표가까지 = 목표주가가 지금 주가보다 몇 % 높은가 · 주가 위치 = 지금 주가가 목표주가보다 몇 % 낮은가 — 둘은 다른 숫자)")
        if result["market"] == "kr":
            print("  (FWD PER·목표가는 야후 — 기준 연도가 달라 한국 증권 앱과 다르다. 글에는 오른쪽 네이버 추정PER(올해 예상 이익)·네이버 "
                  "컨센서스 목표가를 쓰고 출처를 '네이버 금융 컨센서스'로 밝힌다)")
        print(f"  {'종목':<12}{'FWD PER':>9}{'목표가까지':>11}{'주가 위치':>11}{'52주고점 대비':>13}{'애널':>6}"
              + (f"{'네이버추정PER':>9}{'네이버목표가까지':>11}" if result["market"] == "kr" else ""))
        for row in result["rows"]:
            # f-string 안에 같은 따옴표를 중첩하는 것은 파이썬 3.12부터입니다.
            # 워크플로는 3.11로 돌아서 로컬(3.14)에서만 통과하는 문법이 됩니다.
            upside = ("-" if row["upside_pct"] is None
                      else f"{row['upside_pct']:+.1f}%")
            below = ("-" if row["upside_pct"] is None or row["upside_pct"] <= -100
                     else f"{(100 / (1 + row['upside_pct'] / 100) - 100):+.1f}%")
            off_high = ("-" if row["off_52w_high_pct"] is None
                        else f"{row['off_52w_high_pct']:+.1f}%")
            name = row["name"][:11]
            naver = ""
            if result["market"] == "kr":
                n_pe, n_target = row.get("naver_forward_pe"), row.get("naver_target")
                n_up = f"{(n_target / row['price'] - 1) * 100:+.1f}%" if n_target and row.get("price") else "-"
                naver = f"{(f'{n_pe:.1f}' if n_pe else '-'):>9}{n_up:>11}"
            print(f"  {name:<12}{row['forward_pe']:>9.1f}{upside:>11}{below:>11}"
                  f"{off_high:>13}{row['analysts'] or '-':>6}{naver}")
        if result.get("loss_making"):
            print(f"  (내년 적자 예상: {', '.join(result['loss_making'])})")
        if result["no_estimate"]:
            print(f"  (추정치 없음: {', '.join(result['no_estimate'])})")
        if result.get("naver_failed"):
            print(f"  (네이버 컨센서스를 못 받은 종목 {len(result['naver_failed'])}개: {', '.join(result['naver_failed'][:8])} — 그 줄의 네이버 칸은 비었다)")
    elif engine == "ratings":
        print(f"[의견 변경] {result['market'].upper()} · 최근 {result['days']}일 · "
              f"상향 {result['upgrade_count']} 하향 {result['downgrade_count']} "
              f"(의견 유지 {result['reiterations']}건은 뺐습니다)"
              + (f" · 야후 이력 마지막 {result['newest']}" if result.get("newest") else ""))
        for change in result["changes"]:
            arrow = {"up": "▲", "down": "▼"}.get(change["action"], "·")
            print(f"  {change['date']} {arrow} {change['name']:<12} {change['firm']}: "
                  f"{change['from_grade'] or '?'} → {change['to_grade']}")
        if not result["changes"]:
            print("  " + result["note"])
    elif engine == "street":
        c = result["counts"]
        print(f"[월가 리포트] US · 오늘 · {result['total']}건 (상향 {c['up']} 하향 {c['down']} 신규 {c['init']} "
              f"목표가 상향 {c['pt_up']} 하향 {c['pt_down']}) · 출처 {result['source']}")
        label = {"up": "▲ 상향", "down": "▼ 하향", "init": "· 신규", "pt_up": "▲ 목표가↑", "pt_down": "▼ 목표가↓",
                 "pt_set": "· 목표가", "reiterate": "· 유지"}
        for row in result["rows"]:
            grade = f"{row['from_grade']} → {row['to_grade']}" if row.get("from_grade") else (row.get("to_grade") or "")
            target = f"{row['target_from']} → {row['target_to']}" if row.get("target_from") else (row.get("target_to") or "")
            print(f"  {row['ticker']:<6} {label[row['action']]:<8} {str(row['firm'])[:24]:<25} {grade:<24} {target}")
        if result.get("pages_failed"):
            print(f"  ⚠ MarketBeat 페이지 {result['pages_failed']}장을 받지 못했습니다"
                  + (" — 야후 대체 경로로 돌렸습니다." if result["source"] == "yahoo-fallback" else " — 위 목록은 일부일 수 있습니다."))
        if result.get("fallback_failed"):
            print(f"  ⚠ 야후 대체 경로에서 {result['fallback_failed']}종목을 받지 못했습니다"
                  + (" — 0건은 '오늘 변경 없음'이 아니라 '자료 없음'입니다. 월가 의견은 뉴스에서 찾고 출처를 적으십시오."
                     if not result["rows"] else "."))
        print("  " + result["note"])
    elif engine == "earnings":
        print(f"[실적 일정] {result['market'].upper()} · 앞으로 {result['days']}일")
        for row in result["upcoming"]:
            at = row.get("time_local")
            print(f"  D-{row['days_away']:<3} {row['date']}  {row['name']}"
                  + ("  (시각 미정)" if not at or at in ("00:00", "15:00")
                     else f"  ({'뉴욕' if result['market'] == 'us' else '서울'} {at})"))
        if not result["upcoming"]:
            print("  해당 기간에 예정된 코어 종목 실적이 없습니다.")
    elif engine == "insiders":
        print(f"[내부자 매수] 최근 {result['days']}일 · {len(result['buys'])}건")
        for buy in result["buys"]:
            print(f"  {buy['date']} {buy['name']:<10} ${buy['value_usd']:>12,}  "
                  f"{buy['owner']} ({buy['title'] or '직위 미상'})")
        print("  " + result["note"])
    elif engine == "fred":
        print(f"[미 거시] 최근 {result['days']}일")
        for row in result["rows"]:
            print(f"  {row['name']:<18}{row['value']:>8.2f}  [{row.get('date', '?')} 기준]  ({row['change']:+.2f}) "
                  f"기간 최저 {row['period_low']:.2f}({row['period_low_date']}) "
                  f"최고 {row['period_high']:.2f}({row['period_high_date']})")
    elif engine == "ecos":
        print(f"[한국은행 ECOS] {result['label']} ({result['code']}, 주기 {result['cycle']})")
        for item in result["items"][:14]:
            change = "" if item["change"] is None else f"  ({item['change']:+})"
            print(f"  {item['date']}  {item['name'][:26]:<27}"
                  f"{item['value']:>10} {item['unit'] or ''}{change}")
    elif engine == "sectors":
        print(f"[업종 등락] {result['asof']} · 업종 {result['count']}개")
        for label, rows in (("오른 쪽", result["gainers"]), ("내린 쪽", result["losers"])):
            print(f"  {label}")
            for row in rows:
                print(f"    {row['name'][:14]:<15}{row['change_pct']:>+7.2f}%  "
                      f"{row['stocks']:>3}종목 중 상승 {row['up']:>3} / 하락 {row['down']:>3}")
        print("  " + result["note"])
    elif engine == "institutions":
        print(f"[기관 보유 변동] 펀드 {result['funds']}곳 · 13F {result.get('quarter') or '?'} 기준 "
              f"(직전 분기 대비 — 모든 줄이 이 분기 보고다)")
        if result.get("stale"):
            print("  ※ 지연 공시(이 분기 보고가 아직 없어 표에서 뺐다 — 이 펀드의 숫자를 위 분기 것처럼 쓰지 마십시오): "
                  + ", ".join(f"{s['fund']}(최신 {s['quarter']})" for s in result["stale"]))
        if result["failed"]:
            print(f"  ※ 받지 못한 곳: {', '.join(result['failed'])}")
        print("  늘린 쪽")
        for move in result["added"]:
            tag = "신규" if move["is_new"] else f"{move['change_pct']:+.0f}%"
            label = f"{move['issuer']} {move.get('klass') or ''}".strip()
            print(f"    {move['fund'][:14]:<15}{label[:26]:<28}"
                  f"{move['change']:>+12,}주 ({tag})")
        print("  줄인 쪽")
        for move in result["trimmed"]:
            tag = "전량매도" if move.get("is_exit") else f"{move['change_pct']:+.0f}%"
            label = f"{move['issuer']} {move.get('klass') or ''}".strip()
            print(f"    {move['fund'][:14]:<15}{label[:26]:<28}"
                  f"{move['change']:>+12,}주 ({tag})")
        print("  " + result["note"])
    elif engine == "kr_insiders":
        print(f"[한국 내부자 매수] 최근 {result['days']}일 · 공시 {result['scanned']}건을 열어 "
              f"장내매수 {len(result['buys'])}건")
        if result.get("failed"):
            print(f"  ※ {result['failed']}건은 열지 못했습니다 — 이 결과는 그만큼 덜 셌습니다.")
        if result.get("requested") and result["scanned"] < result["requested"]:
            print(f"  ※ 목록에서 {result['scanned']}건만 나왔습니다(요청 {result['requested']}건) — 그 기간 공시가 그만큼이거나 목록 형식이 바뀐 것입니다.")
        for buy in result["buys"][:15]:
            mark = "★" if buy["is_core"] else " "
            print(f" {mark}변동 {buy['date']} (공시 {buy.get('filed', '?')}) {buy['company'][:12]:<13}{buy['value_krw']:>14,}원  "
                  f"{buy['filer']} ({buy['shares']:,}주 @ {buy['price']:,})")
        if result.get("old_buys"):
            print(f"  ※ 공시는 최근이지만 매수일이 {result['days']}일보다 오래된 것 {len(result['old_buys'])}건 — '최근 매수'로 쓰지 마십시오: "
                  + ", ".join(f"{b['company']} {b['date']}" for b in result["old_buys"][:6]))
        print("  ★ = 우리 코어 워치리스트 종목")
        print("  " + result["note"])
    elif engine == "flows":
        print(f"[수급 엇갈림] {result['date']} · 반대 {len(result['opposed'])}종목 "
              f"/ 같은 방향 {len(result['aligned'])}종목")
        for row in result["opposed"]:
            print(f"  {row['name']:<12} {row['change_pct']:+6.2f}%  "
                  f"외국인 {row['foreign_net']:>+12,}  기관 {row['institution_net']:>+12,}")
    elif engine == "seasonality":
        current = result.get("this_month")
        print(f"[계절성] {result['index']} · 최근 {result['years']}년")
        for row in result["months"]:
            mark = "  ←이번 달" if current and row["month"] == current["month"] else ""
            print(f"  {row['month']:>2}월  평균 {row['mean_pct']:+6.2f}%  "
                  f"중앙 {row['median_pct']:+6.2f}%  상승확률 {row['win_rate_pct']:>3}%  "
                  f"(n={row['samples']}){mark}")


def main() -> int:
    parser = argparse.ArgumentParser(description="글감 엔진 — 재료만 만들고 문장은 쓰지 않습니다.")
    parser.add_argument("engine", choices=["valuation", "ratings", "street", "earnings",
                                           "insiders", "kr_insiders", "institutions", "flows", "sectors", "fred", "ecos",
                                           "seasonality", "all"])
    parser.add_argument("--market", choices=["kr", "us"], default="us")
    parser.add_argument("--days", type=int)
    parser.add_argument("--date")
    parser.add_argument("--table", help=f"ECOS 표 이름: {', '.join(ECOS_TABLES)}")
    parser.add_argument("--json", action="store_true", help="사람이 읽는 표 대신 JSON")
    args = parser.parse_args()

    runners = {
        "valuation": lambda: valuation(args.market),
        "ratings": lambda: ratings(args.market, args.days or 7),
        "street": lambda: street(args.days or 1),
        "earnings": lambda: earnings(args.market, args.days or 21),
        "insiders": lambda: insiders(args.days or 14),
        "kr_insiders": lambda: kr_insiders(args.days or 7),
        "institutions": lambda: institutions(),
        "sectors": lambda: sectors(),
        "fred": lambda: fred(args.days or 90),
        "ecos": lambda: ecos(args.table or "market_rate"),
        "flows": lambda: flows(args.date),
        "seasonality": lambda: seasonality(args.market),
    }
    names = list(runners) if args.engine == "all" else [args.engine]
    if args.engine == "all" and args.market == "us":
        for name in ("flows", "kr_insiders", "sectors", "ecos"):
            names.remove(name)                 # 한국장 전용
    elif args.engine == "all":
        for name in ("insiders", "institutions", "street"):
            names.remove(name)                 # SEC·월가 리포트는 미국 종목 전용

    for name in names:
        result = runners[name]()
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        else:
            _print(result)
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
