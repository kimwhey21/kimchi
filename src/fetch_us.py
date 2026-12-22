"""미국 시장 시세 수집 스크립트.

yfinance로 주요 지수/금리와 관심 종목의 종가, 등락률, 최근 며칠간의
종가 흐름(스파크라인용 시계열)을 가져옵니다.

주의:
    이 스크립트는 Yahoo Finance 서버에 접속해야 동작합니다.
    외부 인터넷 접속이 막힌 환경(일부 샌드박스 등)에서는 실행되지 않으니,
    실제로는 여러분의 컴퓨터나 GitHub Actions처럼 접속이 자유로운 곳에서 돌리세요.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import yaml
import yfinance as yf

from src import fetch_movers, price_history

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "watchlist_us.yaml"

# 결측값(NaN) 재시도. 전에는 5초 간격 3회, 즉 재시도 창이 총 15초뿐이었습니다.
# 그런데 실제로 관측된 지연은 분 단위입니다 — 2026-08-31~09-01에 정각 실행이
# USD/KRW 결측으로 3회 연속 죽었고, **7분 뒤** 수동 실행은 성공했습니다.
# 15초 창으로는 애초에 닿지 않는 지연이었습니다. 지수 백오프로 창을 4분으로
# 넓힙니다(10 + 30 + 60 + 120초).
_NAN_RETRY_DELAYS = (10, 30, 60, 120)
_NAN_RETRY_ATTEMPTS = len(_NAN_RETRY_DELAYS) + 1


def previous_close(historical_prev: float, last_close: float, quote_metadata: dict | None,
                   earlier_close: float | None = None) -> float:
    """등락률의 분모가 될 직전 종가.

    Yahoo 일봉 이력에는 드물게 직전 거래일 한 줄이 빠집니다. 2026-08-31에는 주요 지수와 DE의 8/28 값이 누락돼
    8/27 대비 등락률이 계산됐습니다. 메타데이터의 previousClose는 이 경우에도 실제 직전 종가를 주므로,
    regularMarketPrice가 마지막 일봉과 일치할 때 우선 씁니다.

    **예외(2026-09-26): 그 사이에 장이 없었던 날.** 채권만 쉬는 날(콜럼버스 데이·재향군인의 날)이나 휴장 뒤 재실행에서는
    메타데이터의 previousClose가 마지막 종가와 같게 나와 등락률이 0.00%가 됩니다 — 9/04 파일의 ^TNX가 -0.0으로 찍혔는데
    일봉으로는 4.762→4.784(+0.46%)였습니다. 메타데이터 직전 종가가 마지막 종가와 같은데 일봉으로는 움직임이 있으면,
    메타데이터가 '오늘 장이 없었다'는 뜻이므로 일봉을 믿습니다. 진짜 보합인 날은 둘 다 같아서 어느 쪽이든 0입니다.

    **예외(2026-12-23): 메타데이터가 하루 묵은 날.** 러셀2000의 previousClose가 12/21(2695.66)이 아니라 12/18(2687.17)이라
    -0.70%가 -0.38%로 계산돼 미국장 수집이 멈췄습니다. 일봉에는 12/21 줄이 있었습니다. 메타데이터 값이 일봉의 전전 거래일
    종가(`earlier_close`)와 같고 전일 종가와는 다르면 묵은 값이므로 일봉을 믿습니다(일봉에 전일 줄이 빠진 날은 전전 줄과 같지 않다).
    """
    try:
        metadata_last = float((quote_metadata or {}).get("regularMarketPrice"))
        metadata_prev = float((quote_metadata or {}).get("previousClose"))
    except (TypeError, ValueError, KeyError):
        # 메타데이터가 없는 종목은 기존 일봉 계산으로 안전하게 폴백합니다.
        return historical_prev
    tolerance = max(0.02, abs(last_close) * 0.001)
    if not (math.isfinite(metadata_last) and math.isfinite(metadata_prev) and metadata_prev != 0):
        return historical_prev
    if abs(metadata_last - last_close) > tolerance:
        return historical_prev
    exact = max(0.006, abs(last_close) * 0.000005)
    if earlier_close is not None and abs(metadata_prev - earlier_close) <= exact < abs(metadata_prev - historical_prev):
        return historical_prev
    no_session = abs(metadata_prev - last_close) <= tolerance < abs(historical_prev - last_close)
    return historical_prev if no_session else metadata_prev


def required_trading_date(macro: dict) -> str:
    """필수 지수(다우·S&P·나스닥)의 기준일 — 셋이 다르면 멈춘다(2026-09-26).

    전에는 집합(set)에서 `next()`로 하나를 골라, 실행마다 어느 지수의 날짜를 쓸지가 바뀌었다(파이썬 해시가 실행마다
    달라진다). 한 지수 일봉이 하루 늦으면 파일 날짜가 무작위로 틀어지고, 늦은 지수의 등락률이 오늘 파일에 경고 없이
    들어갈 수 있었다. 한국장은 `data_quality`가 이미 이렇게 막는다. 멈추면 main이 다시 시도하고, 예약 재시도(:27/:34)가 있다.
    """
    dates = {t: str(macro[t]["trading_date"]) for t in sorted(_REQUIRED) if t in macro}
    if not dates:
        raise ValueError("필수 지수(다우·S&P·나스닥)를 하나도 받지 못했습니다.")
    if len(set(dates.values())) > 1:
        raise ValueError(f"필수 지수의 기준일이 서로 다릅니다: {dates} — 늦은 지수가 따라올 때까지 기다립니다.")
    return next(iter(dates.values()))


class NewListing(ValueError):
    """상장 첫날이라 일봉이 하나뿐인 종목 — 전일 종가가 없어 등락률을 낼 수 없다."""


def us_close_time(day: str) -> dt.time:
    """그날 뉴욕증시 정규장 마감 시각(ET) — 보통 16:00, 조기 마감일(`daily_proof.US_EARLY_CLOSE`)은 13:00."""
    from src.daily_proof import US_EARLY_CLOSE
    return dt.time(13, 0) if day in US_EARLY_CLOSE else dt.time(16, 0)


def _fill_closed_session(hist, quote_metadata: dict, ticker: str):
    """마지막 일봉 종가가 비었는데(NaN) 그날 정규장이 끝난 뒤의 regularMarketPrice가 있으면 그 값으로 채웁니다.

    2026-11-20: 장 마감 열 시간 뒤에도 야후가 SPCX·PANW의 11/19 종가 칸을 비워 둬, 하루 전(11/18) 값이 남아
    미국장 수집이 다섯 번 멈췄다. 같은 시각 메타데이터에는 16:00 ET 기준 정규장 가격이 있었다. 채운 값은 뒤에서
    공식 원천(_verify_second_source)과 종가·등락률을 그대로 대조하므로, 틀린 값이면 거기서 멈춘다.
    """
    if hist.empty or not math.isnan(float(hist["Close"].iloc[-1])):
        return hist
    price, when = (quote_metadata or {}).get("regularMarketPrice"), (quote_metadata or {}).get("regularMarketTime")
    if price is None or when is None:
        return hist
    try:
        import pandas as pd
        stamp = pd.Timestamp(when, unit="s", tz="UTC") if isinstance(when, (int, float)) else pd.Timestamp(when)
        stamp = (stamp if stamp.tzinfo else stamp.tz_localize("UTC")).tz_convert("America/New_York")
        price = float(price)
    except (TypeError, ValueError):
        return hist
    last_day = hist.index[-1].date()
    if stamp.date() != last_day or stamp.time() < us_close_time(last_day.isoformat()) or not math.isfinite(price):
        return hist
    print(f"[안내] {ticker}: 야후 일봉의 {last_day} 종가가 비어 정규장 마감 가격 {price}로 채웁니다(공식 원천과 뒤에서 대조)")
    hist = hist.copy()
    hist.iloc[-1, hist.columns.get_loc("Close")] = price
    return hist


def _fetch_one(ticker: str, name: str, name_en: str = "", lookback: int = 7, is_yield: bool = False,
               unit: str = "", fill_closed_nan: bool = False, **_ignore) -> dict:
    """종목/지수 하나의 최근 시세를 가져와 카드에 필요한 형태로 정리합니다."""
    closes: list[float] | None = None
    ticker_client = yf.Ticker(ticker)
    try:
        quote_metadata = ticker_client.get_history_metadata()
    except Exception as exc:  # noqa: BLE001 - 메타데이터 실패 시 일봉으로 폴백(종가는 second_close가 공식 원천과 따로 맞춘다)
        print(f"[안내] {ticker}: 야후 메타데이터를 못 받아 직전 종가를 일봉에서 씁니다 — {type(exc).__name__}: {exc}")
        quote_metadata = {}
    for attempt in range(1, _NAN_RETRY_ATTEMPTS + 1):
        # 최근 3개월 이력(history)까지 한 번에 받습니다 — 본문 기간 차트용(2026-09-08).
        # 등락률·스파크라인은 여전히 마지막 lookback+1개만 씁니다.
        # 조정하지 않은 실제 종가(2026-10-06) — 기본값(auto_adjust=True)은 배당을 뺀 조정 종가라 지난 값이 공식 종가와 달랐다
        # (석 달 대조: 머크 66일 중 52일·월마트 36일 다름, 실제 종가는 0일). 주간 등락·3개월 차트가 이 이력을 쓴다.
        hist = ticker_client.history(period="4mo", auto_adjust=False)
        if len(hist) == 1:
            raise NewListing(f"{ticker}: 일봉이 하나뿐입니다(상장 첫날로 보임, {hist.index[-1].date()}).")
        if hist.empty or len(hist) < 2:
            raise ValueError(f"{ticker}: 시세 데이터를 가져오지 못했습니다.")
        if fill_closed_nan:
            hist = _fill_closed_session(hist, quote_metadata, ticker)

        # 최신 행이나 중간 거래일에 빈 종가가 섞여도, 실제 원고에 사용하는
        # 유효 종가가 두 개 이상이면 안전하게 최근 흐름과 등락률을 계산합니다.
        valid_closes = hist["Close"].dropna().tail(lookback + 1)
        candidate = [float(value) for value in valid_closes.tolist()]
        if len(candidate) >= 2 and all(math.isfinite(value) for value in candidate):
            closes = candidate
            last_trading_date = valid_closes.index[-1].date().isoformat()
            break
        # Yahoo Finance가 일시적으로 결측치(NaN)를 줄 때가 있습니다 (몇 초 후
        # 재조회하면 채워져 있는 경우가 많음). "숫자는 절대 지어내지 않는다"는
        # 원칙상 nan을 그대로 쓸 수는 없으니, 몇 번 재시도해보고 그래도 안 되면
        # 최종적으로 실패시킵니다 (파이프라인이 멈추고 발행 없이 다음 스케줄을 기다림).
        print(
            f"[경고] {ticker}: 유효한 종가가 부족하거나 비정상 값이 있어 재시도 "
            f"{attempt}/{_NAN_RETRY_ATTEMPTS}"
        )
        if attempt < _NAN_RETRY_ATTEMPTS:
            time.sleep(_NAN_RETRY_DELAYS[attempt - 1])

    if closes is None:
        raise ValueError(
            f"{ticker}: 유효한 종가를 2개 이상 가져오지 못했습니다 "
            f"({_NAN_RETRY_ATTEMPTS}번 재시도 후에도)."
        )

    # Yahoo Finance는 현재 ^TNX/^TYX를 이미 실제 금리(예: 4.758%)로 돌려줍니다.
    # 과거처럼 10으로 나누면 4.758%가 0.48%로 잘못 표시됩니다.

    historical_prev, last_close = closes[-2], closes[-1]
    prev_close = previous_close(historical_prev, last_close, quote_metadata, closes[-3] if len(closes) >= 3 else None)
    change_pct = (last_close - prev_close) / prev_close * 100

    return {
        "ticker": ticker,
        "name": name,
        "name_en": name_en or name,
        "price": round(last_close, 2),
        "change_pct": round(change_pct, 2),
        "series": [round(c, 4) for c in closes],
        "history": price_history.from_frame(hist),
        "unit": unit,
        "trading_date": last_trading_date,
    }


# ── 두 번째 원천(2026-10-05) ───────────────────────────────────────────────────────
# 야후 하나로 받던 종가를 공식 원천과 맞춘다 — 개별 종목·ETF는 나스닥 공식 일별 종가(12개 파일 240건이 야후와 모두 같았다),
# 나스닥 종합은 나스닥, 다우는 FRED(미국 18:02 ET에 올라온다). S&P500(20:01 ET)·VIX는 수집 시각(18:20 ET)에 아직 없어
# 그날 밤 증명서(close_check.us_recheck)가 공식 원천(official_series 원천표)으로 다시 맞춘다. 그날 줄이 아직 없으면 CNBC 마감 값,
# 금·원유는 결제가 셋 중 둘(2026-10-06 갱신 — 전에는 '두 번째 원천이 없다'였다).
_NASDAQ = "https://api.nasdaq.com/api/quote/{symbol}/historical"
_NASDAQ_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/141 Safari/537.36",
                   "Accept": "application/json"}
_FRED = "https://api.stlouisfed.org/fred/series/observations"
_FRED_SERIES = {"^DJI": "DJIA", "^GSPC": "SP500", "^IXIC": "NASDAQCOM", "^VIX": "VIXCLS"}


def nasdaq_closes(symbol: str, day: str) -> dict[str, float]:
    """나스닥 공식 일별 종가 {날짜: 종가}(그날까지 열흘). 종목이 아니면 ETF로, ^IXIC은 COMP 지수로 묻는다. 못 받으면 빈 dict."""
    if symbol == "^IXIC":
        tries = [("COMP", "index")]
    elif symbol.startswith("^") or "=" in symbol:
        return {}
    else:
        tries = [(symbol.replace("-", "."), "stocks"), (symbol.replace("-", "."), "etf")]
    start = (dt.date.fromisoformat(day) - dt.timedelta(days=10)).isoformat()
    for sym, cls in tries:
        try:
            body = requests.get(_NASDAQ.format(symbol=sym), headers=_NASDAQ_HEADERS, timeout=20,
                                params={"assetclass": cls, "fromdate": start, "todate": day, "limit": 15}).json()
        except (requests.RequestException, ValueError) as exc:
            print(f"[안내] 나스닥 {sym}: {exc}")
            return {}
        rows = (((body or {}).get("data") or {}).get("tradesTable") or {}).get("rows") or []
        if rows:
            return {f"{r['date'][6:]}-{r['date'][:2]}-{r['date'][3:5]}": float(str(r["close"]).replace("$", "").replace(",", ""))
                    for r in rows if r.get("date") and r.get("close")}
    return {}


def fred_closes(ticker: str, start: str) -> dict[str, float]:
    """FRED 공식 종가 {날짜: 값}. 열쇠가 없으면 예외 — 조용히 건너뛰지 않는다."""
    series = _FRED_SERIES.get(ticker)
    if not series:
        return {}
    key = os.environ.get("FRED_API_KEY")
    if not key:
        raise RuntimeError("FRED_API_KEY가 없습니다 — 워크플로 env 또는 .env를 확인하세요")
    body = requests.get(_FRED, timeout=20, params={"series_id": series, "api_key": key, "file_type": "json",
                                                    "observation_start": start}).json()
    return {o["date"]: float(o["value"]) for o in body.get("observations") or [] if o.get("value") not in (None, ".", "")}


# Cboe 공식 일별 종가(2026-10-05) — ^RUT·^TNX·^TYX·^VIX는 Cboe가 내는 지수고 S&P500(_SPX)도 있다(^TNX·^TYX는 금리×10으로 준다).
# 지난 25거래일이 야후와 모두 같았다(러셀은 소수 둘째 자리까지; S&P500 10/2 7,722.72 일치).
_CBOE = "https://cdn.cboe.com/api/global/delayed_quotes/charts/historical/{symbol}.json"
_CBOE_SYMBOLS = {"^GSPC": ("_SPX", 1), "^RUT": ("_RUT", 1), "^TNX": ("_TNX", 10), "^TYX": ("_TYX", 10), "^VIX": ("_VIX", 1)}
# 금·원유 선물은 결제가가 공식 종가다. 수집 시각의 야후 값은 결제가가 아닐 때가 있다(2026-10-02: 야후 금 4,172.1·원유 91.26,
# 결제가 4,162.30·91.11 — 야후도 나중에 고쳤다). 네이버 시장지표(뉴욕 선물 연결물)와 CNBC 결제가를 같이 본다.
_FUTURES = {"GC=F": ("metals/GCcv1", "@GC.1"), "CL=F": ("energy/CLcv1", "@CL.1")}
# 월물별 야후 시세(GCZ26.CMX 등) — 연결물(GC=F)이 네이버·CNBC보다 먼저 다음 월물로 넘어간 날, 전일 결제가를 같은 월물로 맞춰 볼 원천.
_CONTRACT_ROOT = {"GC=F": ("GC", "CMX"), "CL=F": ("CL", "NYM")}
_MONTH_CODE = dict(zip(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), "FGHJKMNQUVXZ"))


def cboe_closes(ticker: str) -> dict[str, float]:
    """Cboe 공식 일별 종가 {날짜: 값}(최근 40일). 못 받으면 빈 dict."""
    symbol, scale = _CBOE_SYMBOLS[ticker]
    try:
        rows = requests.get(_CBOE.format(symbol=symbol), headers=_NASDAQ_HEADERS, timeout=30).json().get("data") or []
    except (requests.RequestException, ValueError) as exc:
        print(f"[안내] Cboe {symbol}: {exc}")
        return {}
    return {r["date"]: round(float(r["close"]) / scale, 4) for r in rows[-40:] if r.get("date") and r.get("close")}


_CBOE_QUOTE = "https://cdn.cboe.com/api/global/delayed_quotes/quotes/{symbol}.json"


def cboe_quote_close(ticker: str, day: str, now: dt.datetime | None = None) -> float | None:
    """Cboe 당일 시세의 그날 마지막 값 — 일별 이력(`cboe_closes`)에 그날 줄이 아직 없는 아침에 **금리**를 같은 원천으로 맞추려고 쓴다
    (2026-11-13). 마지막 체결일이 그날이고, 지금이 그날 16:00 ET 뒤일 때만(금리 지수의 마지막 값은 15:00 ET에 찍힌다 — 장중 값은 쓰지 않는다).
    못 받거나 조건이 안 맞으면 None(그때는 종전대로 CNBC로 임시 대조한다)."""
    symbol, scale = _CBOE_SYMBOLS[ticker]
    try:
        data = requests.get(_CBOE_QUOTE.format(symbol=symbol), headers=_NASDAQ_HEADERS, timeout=30).json().get("data") or {}
        stamp = dt.datetime.fromisoformat(str(data.get("last_trade_time")))
        price = float(data.get("current_price"))
    except (requests.RequestException, ValueError, TypeError) as exc:
        print(f"[안내] Cboe 당일 시세 {symbol}: {exc}")
        return None
    eastern = ZoneInfo("America/New_York")
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=ZoneInfo("America/Chicago"))
    now = now or dt.datetime.now(eastern)
    closed = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(16, 0), tzinfo=eastern)
    if stamp.astimezone(eastern).date().isoformat() != day or now.astimezone(eastern) < closed or price <= 0:
        return None
    return round(price / scale, 4)


_TREASURY = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all"
             "?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv")
_TREASURY_COLUMN = {"^TNX": "10 Yr", "^TYX": "30 Yr"}


def treasury_series(ticker: str, day: str) -> dict[str, float]:
    """미 재무부 공식 일별 수익률 {날짜: 값}(그해, 1월에는 전해까지). 못 받으면 빈 dict."""
    column = _TREASURY_COLUMN.get(ticker)
    if not column:
        return {}
    import csv
    import io
    years = {day[:4]} | ({str(int(day[:4]) - 1)} if day[5:7] == "01" else set())
    out: dict[str, float] = {}
    for year in sorted(years):
        try:
            text = requests.get(_TREASURY.format(year=year), headers=_NASDAQ_HEADERS, timeout=30).text
            for row in csv.DictReader(io.StringIO(text)):
                if row.get(column):
                    out[dt.datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()] = round(float(row[column]), 4)
        except (requests.RequestException, ValueError, KeyError) as exc:
            print(f"[안내] 재무부 수익률 {ticker} {year}: {exc}")
            return {}
    return dict(sorted(out.items()))


def treasury_yield(ticker: str, day: str) -> float | None:
    """미 재무부 공식 일별 수익률(par yield curve)의 그날 값 — Cboe가 막힌 날 금리를 맞출 원천(2026-11-21).

    11/20 오후부터 Cboe가 맥·러너 모두에 403을 돌려 금리가 CNBC로만 대조됐고, 금리가 12bp 내린 날 CNBC '마감'(4.95·5.337)이
    야후(4.91·5.30)와 3bp 넘게 갈려 미국장 수집이 여섯 번 멈췄다. 재무부 값은 4.92·5.31로 야후와 맞았다. 7~11월 87일 대조에서
    야후와의 차이는 중간값 0.5bp·95%가 1.7bp 안(넘은 날은 7/29 하루, 4.8bp). 그날 줄이 아직 없거나 못 받으면 None."""
    return treasury_series(ticker, day).get(day)


def naver_future_closes(ticker: str) -> dict[str, float]:
    """네이버 시장지표의 뉴욕 선물 연결물 일별 종가 {날짜: 값}. 못 받으면 빈 dict.

    2026-12-18 아침부터 이 주소가 401 `{"code":"AuthenticationFail"}`(로그인 필요)를 돌려준다 — 목록 대신 오류 dict가 와서
    그 키(문자열)를 줄로 읽다가 수집 전체가 멈췄다. 목록이 아니면 '못 받음'이다 — 금·원유는 야후·CNBC 결제가 둘로 맞춘다
    (`_settle_futures`, 둘이 다르면 그대로 멈춘다). 로그인해서 받지 않는다."""
    path = _FUTURES[ticker][0]
    try:
        response = requests.get(f"https://api.stock.naver.com/marketindex/{path}/prices", headers=_NASDAQ_HEADERS,
                                params={"page": 1, "pageSize": 10}, timeout=20)
        rows = response.json()
    except (requests.RequestException, ValueError) as exc:
        print(f"[안내] 네이버 {path}: {exc}")
        return {}
    if not isinstance(rows, list):
        kept = _naver_futures_kept(path)
        print(f"[안내] 네이버 {path}: 목록이 아닌 응답(HTTP {response.status_code}) — {str(rows)[:80]}"
              + (f" → 맥이 로그인 세션으로 받아 둔 값 {len(kept)}일치(`{NAVER_FUTURES_FILE.name}`)를 씁니다" if kept else ""))
        return kept
    return {r["localTradedAt"][:10]: float(str(r["closePrice"]).replace(",", "")) for r in rows
            if isinstance(r, dict) and r.get("localTradedAt") and r.get("closePrice")}


# 2026-12-18: 네이버 선물 일별 시세가 로그인 뒤로 갔다. 사장님 결정으로 이 맥이 시황 블로그(fermata49) 로그인 세션으로
# 07:12 KST(화~토)에 받아 이 파일로 커밋한다(`~/.market-brief-naver/naver_futures.py`, launchd kr.it.fermata.naverfutures).
# 깃허브 러너(07:20 수집)는 로그인이 없으니 이 파일을 읽는다. 날짜별 값이라 낡은 파일은 그날 줄이 없을 뿐 — 그날 값은 '못 받음'이다.
NAVER_FUTURES_FILE = Path(__file__).resolve().parents[1] / "data" / "naver_futures.json"


def _naver_futures_kept(path: str, file: Path | None = None) -> dict[str, float]:
    try:
        doc = json.loads((file or NAVER_FUTURES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = (doc.get("rows") or {}).get(path) or {}
    return {str(d): float(v) for d, v in rows.items() if v is not None} if isinstance(rows, dict) else {}


def cnbc_settle(ticker: str) -> tuple[str, float] | tuple[str, float, str | None] | tuple[str, float, str | None, float | None] | None:
    """CNBC 시세의 최근 결제가 (결제일, 값, 월물 이름 예: "Dec'26", 같은 월물의 전일 값 `previous_day_closing`). 못 받으면 None.
    전일 값은 그 월물의 전 거래일 결제가다(2026-12-09 실측: 2월물 3,797.10 = 12/8 결제가 — 네이버·야후 2월물과 같다).
    다음 장이 열린 뒤에는 이 칸이 그날 결제가로 바뀌므로 부르는 쪽이 다른 원천과 같은지 보고서만 쓴다."""
    try:
        quote = requests.get("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol",
                             params={"symbols": _FUTURES[ticker][1], "requestMethod": "itv", "noform": 1, "partnerId": 2,
                                     "fund": 1, "exthrs": 1, "output": "json", "events": 1},
                             headers=_NASDAQ_HEADERS, timeout=20).json()["FormattedQuoteResult"]["FormattedQuote"][0]
        month = re.search(r"\((\w{3}'\d{2})\)", str(quote.get("name") or ""))
        try:
            prev = float(str(quote.get("previous_day_closing")).replace(",", ""))
        except ValueError:
            prev = None
        return (str(quote["settleDate"])[:10], float(str(quote["settlePrice"]).replace(",", "")),
                month.group(1) if month else None, prev)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        print(f"[안내] CNBC {_FUTURES[ticker][1]}: {exc}")
        return None


def contract_closes(ticker: str, contract: str | None) -> dict[str, float]:
    """야후의 그 월물 일별 종가 {날짜: 값} — `contract`는 CNBC 월물 이름("Dec'26"). 지난날 값은 결제가다(11/30 GCZ26 3,637.7 = 네이버).
    못 받거나 월물 이름을 못 읽으면 빈 dict."""
    month = re.fullmatch(r"(\w{3})'(\d{2})", contract or "")
    if ticker not in _CONTRACT_ROOT or not month or month.group(1) not in _MONTH_CODE:
        return {}
    root, exchange = _CONTRACT_ROOT[ticker]
    symbol = f"{root}{_MONTH_CODE[month.group(1)]}{month.group(2)}.{exchange}"
    try:
        closes = yf.Ticker(symbol).history(period="10d")["Close"]
    except Exception as exc:  # noqa: BLE001 — yfinance는 여러 종류로 실패한다
        print(f"[안내] 야후 월물 {symbol}: {exc}")
        return {}
    return {str(d.date()): round(float(v), 4) for d, v in closes.items() if v == v}


def naver_future_month(ticker: str) -> str | None:
    """네이버 연결물이 지금 보는 월물 "YYYY-MM"(시장지표 기본 정보의 `month` "26.12."). 못 받으면 None."""
    try:
        month = str(requests.get(f"https://api.stock.naver.com/marketindex/{_FUTURES[ticker][0]}", headers=_NASDAQ_HEADERS,
                                 timeout=20).json().get("month") or "")
    except (requests.RequestException, ValueError, AttributeError) as exc:
        print(f"[안내] 네이버 {_FUTURES[ticker][0]} 월물: {exc}")
        return None
    found = re.fullmatch(r"(\d{2})\.(\d{1,2})\.?", month.strip())
    return f"20{found.group(1)}-{int(found.group(2)):02d}" if found else None


def _contract_month(contract: str | None) -> str | None:
    """CNBC 월물 이름 "Feb'27" → "2027-02"."""
    found = re.fullmatch(r"(\w{3})'(\d{2})", contract or "")
    if not found or found.group(1) not in _MONTH_CODE:
        return None
    return f"20{found.group(2)}-{list(_MONTH_CODE).index(found.group(1)) + 1:02d}"


# 네이버(앞 월물)와 CNBC(거래 많은 월물)가 다른 월물일 때, 네이버 등락률로 CNBC 결제가를 확인하는 허용 폭(%).
# 두 월물의 하루 등락률 차이는 월물 사이 값 차이(스프레드)가 움직인 만큼이다 — 2026-12-02 0.002%p, 12-03 0.032%p.
CROSS_CONTRACT_TOLERANCE_PCT = 0.1


def _settle_across_contracts(ticker: str, day: str, readings: dict[str, float], settle, hist: dict[str, float]) -> tuple[float, float] | None:
    """네이버와 CNBC가 서로 다른 월물을 볼 때(2026-12-02부터: 네이버 연결물은 인도월에 든 12월물, CNBC·야후는 2월물) 결제가를 맞춘다.

    값은 CNBC 결제가(야후 연결물과 같은 월물 — 야후 그 월물 시세의 전일 값이 야후 연결물 전일 값과 같아야 한다). 확인은 두 갈래다:
    야후 이력의 전일 값(지난날은 결제가로 고쳐져 있다) × 네이버 자기 월물의 그날 등락 = CNBC 결제가(허용 폭 안).
    맞으면 (그날 값, 전일 결제가), 아니면 None — 부른 쪽이 종전대로 멈춘다."""
    if "cnbc_settle" not in readings or "naver" not in readings or not settle or len(settle) < 3:
        return None
    theirs, ours = _contract_month(settle[2]), naver_future_month(ticker)
    if not theirs or not ours or theirs == ours:
        return None
    naver_all = naver_future_closes(ticker)
    prior = [d for d in naver_all if d < day]
    prev_day = max(prior) if prior else None
    if not prev_day or not hist.get(prev_day) or not naver_all.get(prev_day) or day not in naver_all:
        return None
    if abs(contract_closes(ticker, settle[2]).get(prev_day, -1.0) - hist[prev_day]) >= 0.006:
        return None   # 야후 연결물이 CNBC 월물이 아니다
    value, prev_settle = readings["cnbc_settle"], hist[prev_day]
    implied = prev_settle * naver_all[day] / naver_all[prev_day]
    if abs(implied - value) / value * 100 > CROSS_CONTRACT_TOLERANCE_PCT:
        return None
    print(f"[안내] {ticker}: 네이버는 {ours} 월물, CNBC는 {settle[2]} — CNBC 결제가 {value}를 야후 전일 {prev_settle} × 네이버 등락"
          f"({naver_all[prev_day]}→{naver_all[day]}) = {implied:.1f}로 확인해 씁니다")
    return value, prev_settle


def _at_day(entry: dict, day: str) -> dict:
    """선물 줄을 지수 기준일 `day`로 맞춘다 — 휴장일 저녁엔 야후 마지막 줄이 다음 거래일 장일 수 있다. 이력에서 day 뒤를 자른다."""
    hist = entry.get("history") or {}
    dates, closes = list(hist.get("dates") or []), list(hist.get("close") or [])
    if str(entry.get("trading_date")) == day or day not in dates:
        return entry
    cut = dates.index(day) + 1
    n = len(entry.get("series") or [])
    out = {**entry, "history": {**hist, "dates": dates[:cut], "close": closes[:cut]}, "trading_date": day,
           "series": [round(c, 4) for c in closes[:cut][-n:]] if n else entry.get("series"), "price": round(closes[cut - 1], 2)}
    if cut >= 2:
        out["change_pct"] = round((closes[cut - 1] - closes[cut - 2]) / closes[cut - 2] * 100, 2)
    print(f"[안내] {entry.get('ticker')}: 야후 마지막 줄({entry.get('trading_date')})이 기준일({day}) 뒤라 기준일 값으로 맞춥니다")
    return out


def _settle_futures(entries: dict[str, dict], trading_date: str | None = None) -> list[str]:
    """금·원유: 야후·네이버·CNBC 결제가 중 둘이 같은 값을 쓴다. 야후가 혼자 다르면 결제가로 바꾸고 등락률을 다시 셈한다.
    날짜는 지수 기준일(`trading_date`)이다. 셋이 모두 다르거나 하나뿐이면(확인할 수 없으면) 문제로 돌려준다.
    부른 쪽(`fetch`)은 이 문제를 수집 중단이 아니라 **그 항목 빼기**로 다룬다(`_drop_unsettled`, 2026-12-18 결정)."""
    problems = []
    for ticker in list(entries):
        if ticker not in _FUTURES:
            continue
        entry = entries[ticker] = _at_day(entries[ticker], str(trading_date)) if trading_date else entries[ticker]
        day = str(entry.get("trading_date"))
        yahoo = float(entry["series"][-1]) if entry.get("series") else float(entry["price"])
        readings = {"yahoo": yahoo}
        naver = naver_future_closes(ticker).get(day)
        if naver is not None:
            readings["naver"] = naver
        settle = cnbc_settle(ticker)
        if settle and settle[0] == day:
            readings["cnbc_settle"] = settle[1]
        same = lambda a, b: abs(a - b) < 0.006   # noqa: E731 — 선물 호가 단위(0.01)보다 작게
        groups = [[k for k in readings if same(readings[k], v)] for v in readings.values()]
        best = max(groups, key=len)
        hist = dict(zip((entry.get("history") or {}).get("dates") or [], (entry.get("history") or {}).get("close") or []))
        across = _settle_across_contracts(ticker, day, readings, settle, hist) if len(best) < 2 else None
        if across:
            value, prev_settle = across
            if abs(yahoo - value) >= 0.006:
                print(f"[안내] {ticker}: 야후 {yahoo}가 결제가가 아니라 cnbc_settle {value}로 바꿉니다")
                entry["series"] = list(entry["series"][:-1]) + [round(value, 4)]
                entry["history"] = price_history.replace_last(entry.get("history"), value)
                entry["price"] = round(value, 2)
            entry["change_pct"] = round((value - prev_settle) / prev_settle * 100, 2)
            entry["close_sources"] = ["cnbc_settle", "naver_move"]
            continue
        if len(best) < 2:
            missing = [k for k in ("naver", "cnbc_settle") if k not in readings]
            problems.append(f"{entry.get('name', ticker)}({ticker}): {day} 결제가를 확인할 수 없습니다 — " +
                            ", ".join(f"{k} {v}" for k, v in readings.items()) +
                            (f" (그날 값이 없는 곳: {', '.join(missing)}" + (f"; CNBC 결제일 {settle[0]}" if settle else "") + ")" if missing else ""))
            continue
        value = readings[best[0]]
        # 등락률은 전일 결제가로 — 네이버 전일 값과 야후 이력의 같은 날 값(야후는 지난날을 결제가로 고쳐 둔다)이 같아야 쓴다
        naver_all = naver_future_closes(ticker)
        prior = [d for d in naver_all if d < day]
        prev_day = max(prior) if prior else None
        if prev_day and prev_day in hist and abs(hist[prev_day] - naver_all[prev_day]) < 0.006:
            prev_settle = naver_all[prev_day]
        elif prev_day and prev_day in hist and day in naver_all and hist[prev_day] and naver_all[prev_day] \
                and abs((naver_all[day] / naver_all[prev_day] - 1) - (value / hist[prev_day] - 1)) * 100 <= 0.02:
            # 월물 교체기(2026-10-06, 감사 F-021): 네이버 연결물과 야후가 전일에 다른 월물을 보면 전일 값이 다르다. 두 곳의 '자기 월물 기준
            # 등락률'이 0.02%p 안으로 같으면 그 등락률을 쓴다 — 전에는 이때마다 미국장 수집 전체가 멈췄다.
            prev_settle = value / (naver_all[day] / naver_all[prev_day])
            print(f"[안내] {ticker}: 전일 값이 네이버 {naver_all[prev_day]} / 야후 {hist[prev_day]}로 달라(월물 교체기) 두 곳이 같은 등락률을 씁니다")
        elif prev_day and {"naver", "cnbc_settle"} <= set(best) and len(settle) > 2 and settle[2] \
                and abs(contract_closes(ticker, settle[2]).get(prev_day, -1.0) - naver_all[prev_day]) < 0.006:
            # 야후 연결물이 먼저 다음 월물로 넘어간 날(2026-12-01 금: 야후 GC=F 11/30 줄이 2월물 3,665.8, 네이버·CNBC는 아직 12월물):
            # 오늘 값은 네이버·CNBC가 같은 월물(CNBC가 이름을 준다)로 맞았고, 전일 네이버 값을 야후의 그 월물 시세가 확인한다.
            prev_settle = naver_all[prev_day]
            print(f"[안내] {ticker}: 야후 연결물 전일({prev_day}) {hist.get(prev_day)}가 다른 월물이라, 네이버 {prev_settle}를 "
                  f"야후 {settle[2]} 월물 시세로 확인해 씁니다")
        elif prev_day and prev_day in hist and "cnbc_settle" in best and len(settle) > 3 and settle[3] is not None \
                and abs(settle[3] - hist[prev_day]) < 0.006:
            # 네이버 연결물이 그날 다음 월물로 넘어간 날(2026-12-08 금: 12/7 줄은 12월물 3,758.4, 12/8 줄은 2월물 3,797.1 —
            # 네이버만 전일·당일 월물이 달라 전일 값도 등락률도 맞지 않아 이틀 동안 미국장 수집이 멈췄다). 오늘 값을 맞힌 CNBC 월물의
            # 전일 값(previous_day_closing)과 야후 이력의 전일 값이 같으면 그 값이 전일 결제가다.
            prev_settle = hist[prev_day]
            print(f"[안내] {ticker}: 네이버 전일({prev_day}) {naver_all[prev_day]}는 다른 월물이라, CNBC {settle[2]} 전일 값 {settle[3]}과 "
                  f"야후 전일 {prev_settle}가 같은 것으로 씁니다")
        else:
            why = ("네이버 일별에 전일 줄이 없습니다" if not prev_day else
                   f"야후 이력에 전일({prev_day}) 줄이 없습니다(야후 마지막 {max(hist) if hist else '-'})" if prev_day not in hist else
                   f"전일({prev_day}) 네이버 {naver_all[prev_day]} / 야후 {hist[prev_day]}가 다르고 등락률도 다릅니다")
            problems.append(f"{entry.get('name', ticker)}({ticker}): 전일 결제가를 두 곳에서 확인하지 못했습니다 — {why}")
            continue
        if "yahoo" not in best:
            print(f"[안내] {ticker}: 야후 {yahoo}가 결제가가 아니라 {'·'.join(best)} {value}로 바꿉니다")
            entry["series"] = list(entry["series"][:-1]) + [round(value, 4)]
            entry["history"] = price_history.replace_last(entry.get("history"), value)
            entry["price"] = round(value, 2)
        entry["change_pct"] = round((value - prev_settle) / prev_settle * 100, 2)
        entry["close_sources"] = sorted(best)
    return problems


# CNBC 시세(2026-10-06) — 수집 시각(장 마감 2시간 20분 뒤)에 그날 종가가 이미 있는 유일한 독립 원천이다. Cboe·FRED·나스닥 공식
# 일별 종가는 그 시각에 그날 줄이 없다(10/6 06:45 KST 실측: 셋 다 10/2가 마지막). CNBC의 previous_day_closing은 10/2 공식 종가와
# 지수·금리·종목 모두 일치했다(다우 51,176.96·S&P500 7,722.72·나스닥 27,190.864·10년 5.277·엔비디아 233.95·애플 333.69).
_CNBC_QUOTE = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
_CNBC_INDEX = {"^DJI": ".DJI", "^GSPC": ".SPX", "^IXIC": ".IXIC", "^RUT": ".RUT", "^VIX": ".VIX", "^TNX": "US10Y", "^TYX": "US30Y"}


def _cnbc_number(text) -> float | None:
    try:
        return float(str(text).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _cnbc_day_quote(ticker: str, day: str) -> dict | None:
    """CNBC 시세 한 줄 — 마지막 체결 시각이 그날 정규장 마감(16:00 ET, 조기 마감일은 13:00 — `us_close_time`) 이후일 때만. 아니면 None."""
    symbol = _CNBC_INDEX.get(ticker) or ticker.replace("-", ".")
    try:
        quote = requests.get(_CNBC_QUOTE, params={"symbols": symbol, "requestMethod": "itv", "noform": 1, "partnerId": 2, "fund": 1,
                                                  "exthrs": 1, "output": "json", "events": 1},
                             headers=_NASDAQ_HEADERS, timeout=20).json()["FormattedQuoteResult"]["FormattedQuote"][0]
        stamp = re.sub(r"\.\d+", "", str(quote["last_time"]))
        when = dt.datetime.fromisoformat(re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", stamp))   # 파이썬 3.11은 -0400 꼴을 못 읽는다
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        print(f"[안내] CNBC {symbol}: {exc}")
        return None
    if when.date().isoformat() != day or when.time() < us_close_time(day):   # 시각은 CNBC가 준 뉴욕 현지 시각 그대로(조기 마감일은 13:00)
        return None
    return quote


def cnbc_previous_close(ticker: str, day: str) -> float | None:
    """CNBC가 그날 마감 뒤 주는 직전 거래일 종가(previous_day_closing — 10/2 공식 종가와 지수·금리·종목 모두 일치했다). 못 받으면 None."""
    quote = _cnbc_day_quote(ticker, day)
    return _cnbc_number(quote.get("previous_day_closing")) if quote else None


def cnbc_close(ticker: str, day: str) -> float | None:
    """CNBC의 그날 종가. 마지막 체결 시각이 그날 정규장 마감 이후일 때만 — 장중 값은 쓰지 않는다. 못 받으면 None.
    CNBC가 준 그날 등락률(%)은 `_CNBC_CHANGE[ticker]`에 둔다 — 공식 원천이 없는 예외 항목(TWO_SOURCE_ONLY)의 등락률을 맞출 때 쓴다."""
    _CNBC_CHANGE.pop(ticker, None)
    quote = _cnbc_day_quote(ticker, day)
    if quote is None:
        return None
    change = _cnbc_number(quote.get("change_pct"))
    if change is not None:
        _CNBC_CHANGE[ticker] = change
    return _cnbc_number(quote.get("last"))


def second_series(ticker: str, day: str) -> dict[str, float]:
    """두 번째 원천의 최근 일별 종가 {날짜: 값}(그날 포함, 없으면 빈 dict). 금·원유는 _settle_futures가 따로 맞춘다.
    공식 일별 종가(FRED·Cboe·나스닥)에 그날 줄이 아직 없으면 CNBC의 그날 종가를 더한다(전일 값은 공식 원천 그대로)."""
    _CNBC_USED.discard(ticker)
    _CBOE_QUOTE_USED.discard(ticker)
    _TREASURY_USED.discard(ticker)
    series = _official_series(ticker, day)
    if _SOURCE.get(ticker) == "treasury":
        _TREASURY_USED.add(ticker)
    if ticker in _FUTURES or day in series:
        return series
    if ticker in _YIELDS:
        # 금리는 CNBC보다 Cboe 당일 시세를 먼저 본다(2026-11-13) — 야후 ^TNX·^TYX가 바로 이 Cboe 지수라 같은 숫자다. CNBC의 '마감'은 더 늦게 잰
        # 국채 수익률이라 금리가 크게 움직인 날 3bp 넘게 갈렸다(11/4 1.6bp, 11/12 3.3bp — 두 번 다 야후가 맞았고 수집이 네 시간 멈췄다).
        quote = cboe_quote_close(ticker, day)
        if quote is not None:
            _CBOE_QUOTE_USED.add(ticker)
            return {**series, day: quote}
        official = None if _SOURCE.get(ticker) == "treasury" else treasury_yield(ticker, day)   # 이미 재무부 이력을 봤다
        if official is not None:
            _TREASURY_USED.add(ticker)
            return {**series, day: official}
    close = cnbc_close(ticker, day)
    if close is not None:
        _CNBC_USED.add(ticker)
        return {**series, day: close}
    return series


_CNBC_USED: set[str] = set()
_CNBC_CHANGE: dict[str, float] = {}   # 티커 → CNBC가 준 그날 등락률(cnbc_close)
_CBOE_QUOTE_USED: set[str] = set()
_TREASURY_USED: set[str] = set()
_SOURCE: dict[str, str] = {}   # 티커 → 그 실행에서 쓴 공식 원천 이름(official_series)


# 공식 일별 종가의 원천표 — 수집(second_series·_check_change·_bond_holiday)과 밤 증명서(close_check.us_recheck)가 **이 함수 하나**를 쓴다.
# 2026-11-20부터 Cboe가 막혔다(cdn.cboe.com이 cdn-api.cboe.com으로 307, 거기서 Cloudflare 403 — 차단이라 우회하지 않는다). 그 뒤 두 곳이
# 대체 원천을 따로 정해 수집 때는 등락률을 공식 전일 종가와 맞추지 못했다(이력이 비어 _check_change가 아무 말 없이 건너뜀).
# Cboe가 비면: S&P500·VIX는 FRED(같은 공식 종가), 금리는 재무부(재는 방식이 달라 1bp 안팎 — 허용을 넓힌다), 러셀은 무료 공식 원천이 없어
# 규칙의 예외로 야후·CNBC 두 곳을 맞춘다(TWO_SOURCE_ONLY).
NO_OFFICIAL = "공식 원천 없음"
# 규칙의 예외(2026-11-26 사장님 결정): 무료 공식 일별 원천이 없는 항목은 야후·CNBC 두 곳의 **종가와 등락률이 같으면** 낸다.
# 러셀2000 하나뿐이다 — 나스닥 지수 API에 없고(Symbol not exists), FRED에도 없고(변동성 RVXCLS뿐), FTSE Russell 무료 자료는 월말 값뿐.
# Cboe가 다시 열리면 Cboe 공식 종가가 먼저다(아래 official_series). 이 목록을 넓히지 말 것 — 넓히려면 사장님께 묻는다.
TWO_SOURCE = "두 곳 대조"
TWO_SOURCE_ONLY = {"^RUT"}


def official_series(ticker: str, day: str) -> tuple[dict[str, float], str]:
    """(공식 일별 종가 {날짜: 값}, 원천 이름). 그날 뒤의 줄도 그대로 둔다 — 밤 증명서가 '아직 안 올림'과 '그날만 빠짐'을 가른다.
    원천이 없으면 ({}, NO_OFFICIAL), 금·원유는 ({}, "settle")."""
    start = (dt.date.fromisoformat(day) - dt.timedelta(days=14)).isoformat()
    if ticker in _FUTURES:
        return {}, "settle"
    if ticker in _CBOE_SYMBOLS:
        series = cboe_closes(ticker)
        if series:
            return series, "cboe"
        if ticker in _FRED_SERIES:
            ticker_source = "fred"
        elif ticker in _TREASURY_COLUMN:
            return treasury_series(ticker, day), "treasury"
        else:
            return {}, TWO_SOURCE if ticker in TWO_SOURCE_ONLY else NO_OFFICIAL
    elif ticker == "^DJI":
        ticker_source = "fred"
    else:
        return nasdaq_closes(ticker, day), "nasdaq"
    try:
        return fred_closes(ticker, start), ticker_source
    except requests.RequestException as exc:
        print(f"[안내] FRED {ticker}: {exc}")
        return {}, ticker_source


# 재는 방식이 달라 값이 1bp 안팎 갈리는 원천 — 종가·전일 종가를 3bp 안에서 맞춘다(fetch_us.treasury_yield 실측: 중간값 0.5bp, 95%가 1.7bp 안)
LOOSE_SOURCES = {"treasury"}
LOOSE_TOLERANCE = 0.03


def _official_series(ticker: str, day: str) -> dict[str, float]:
    series, source = official_series(ticker, day)
    _SOURCE[ticker] = source
    return series


def second_close(ticker: str, day: str) -> float | None:
    """그날 두 번째 원천의 종가. 없거나(아직 안 올라옴·원천 없음) 못 받으면 None."""
    return second_series(ticker, day).get(day)


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


# 채권만 쉬는 날(SIFMA 권고, 주식은 연다) — 10년·30년 금리는 그날 새 값이 없다(2026-10-06, 감사 F-178: 야후·Cboe가 전날 값을 그날
# 줄로 내거나 서로 다른 값을 냈다). 해마다 SIFMA 달력과 대조해 다음 해를 넣는다 — 증명서가 12월에 알린다(daily_proof.calendar_issues).
US_BOND_HOLIDAYS = {"2026-10-12", "2026-11-11", "2027-10-11", "2027-11-11"}
_YIELDS = {"^TNX", "^TYX"}


def previous_us_session(day: str) -> str:
    """미국 주식시장의 전 거래일(주말·휴장일을 건너뛴다)."""
    from src.daily_proof import US_HOLIDAYS
    d = dt.date.fromisoformat(day) - dt.timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in US_HOLIDAYS:
        d -= dt.timedelta(days=1)
    return d.isoformat()


def _bond_holiday(entries: dict[str, dict], trading_date: str) -> None:
    """채권 휴장일: 금리는 전 거래일 공식 종가 그대로·등락 0·표시를 붙인다 — 글이 그날 금리가 움직였다고 쓰지 않게."""
    for ticker in _YIELDS & set(entries):
        prev = previous_us_session(trading_date)
        series, source = official_series(ticker, prev)
        official = series.get(prev)
        if official is None:
            raise ValueError(f"{ticker}: 채권 휴장일({trading_date})인데 전 거래일({prev}) 공식 금리를 받지 못했습니다({source})")
        entry = entries[ticker]
        entry.update(price=round(official, 3), change_pct=0.0, trading_date=trading_date, bond_market_closed=True,
                     close_sources=[source, "bond_market_closed"])
        print(f"[안내] {ticker}: {trading_date}는 채권 휴장일이라 전 거래일({prev}) 공식 금리 {official}를 그대로 둡니다(등락 0)")


def _committed_close(ticker: str, day: str) -> float | None:
    """우리가 그날 커밋한 미국장 시세 파일의 값(그날도 두 원천으로 확인된 값)."""
    path = DATA_DIR / f"price_us_{day}.json"
    if not path.exists():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    entry = (doc.get("macro") or {}).get(ticker) or (doc.get("watchlist") or {}).get(ticker) or {}
    return float(entry["price"]) if entry.get("price") is not None else None


def _check_change(ticker: str, entry: dict, series: dict[str, float], day: str) -> str | None:
    """등락률도 공식 원천의 전일 종가로 맞춘다(2026-10-05). 2026-09-23: 수집 때 야후 이력에 9/22 줄이 빠져 다우 -1.03%(실제 -0.68%)·
    나스닥 -0.69%(실제 -1.13%)처럼 이틀치 등락이 나갔다 — 가격은 맞아서 가격 대조로는 안 잡힌다.
    공식 전일 종가를 우리가 그날 커밋한 파일이 확인해 주면(두 원천) 등락률을 고치고, 아니면 문제로 돌려준다."""
    prior_days = [d for d in series if d < day]
    if day not in series or not prior_days or entry.get("change_pct") is None:
        return None
    prev_day = max(prior_days)
    expected = previous_us_session(day)
    if prev_day != expected:
        # 공식 이력에 전 거래일 줄이 빠지면 이틀치 등락률을 '공식'이라며 덮어썼다(2026-10-06, 감사 F-061) — 공식 값으로 고치지 않는다.
        # 다만 그 전 거래일을 우리가 두 원천으로 확인해 커밋한 파일이 있으면 그 값으로 야후 등락률을 맞춰 본다(2026-12-01: 나스닥 공식
        # 이력이 조기 마감일 11/27 줄을 사흘 뒤에야 올려 11/30 미국장을 잃었다). 맞으면 통과, 다르거나 파일이 없으면 멈춘다.
        ours = _committed_close(ticker, expected)
        if ours:
            via_ours = round((series[day] / ours - 1) * 100, 2)
            if abs(via_ours - float(entry["change_pct"])) <= 0.015:
                print(f"[안내] {ticker}: 공식 이력에 전 거래일({expected}) 줄이 없어 우리 {expected} 파일 값 {ours}로 등락률 {via_ours}%를 확인했습니다")
                return None
            return (f"{entry.get('name', ticker)}({ticker}): 공식 이력에 전 거래일({expected}) 줄이 없고, 우리 {expected} 파일 값 {ours} 기준 "
                    f"등락률 {via_ours}%가 야후 {entry['change_pct']}%와 다릅니다")
        return (f"{entry.get('name', ticker)}({ticker}): 공식 이력의 전일이 {prev_day}인데 전 거래일은 {expected}입니다 — "
                "등락률을 확인하지 못했습니다")
    if _SOURCE.get(ticker) in LOOSE_SOURCES:
        # 재무부 수익률은 야후(Cboe 지수)와 1bp 안팎 다르게 잰 값이라 등락률끼리는 대조가 안 된다(4.9에서 1bp가 0.2%) —
        # 야후 등락률이 가리키는 전일 값을 재무부 전일 값과 종가와 같은 허용(3bp)으로 맞춘다. 이틀치 등락이면 여기서 갈린다.
        implied = float(entry["price"]) / (1 + float(entry["change_pct"]) / 100)
        if round(abs(implied - series[prev_day]), 9) <= LOOSE_TOLERANCE:
            return None
        return (f"{entry.get('name', ticker)}({ticker}): 등락률 {entry['change_pct']}%가 가리키는 전일 값 {implied:.3f} / "
                f"재무부 전일({prev_day}) {series[prev_day]}")
    official = round((series[day] / series[prev_day] - 1) * 100, 2)
    if abs(official - float(entry["change_pct"])) <= 0.015:
        return None
    ours = _committed_close(ticker, prev_day)
    if ours is not None and abs(ours - series[prev_day]) <= max(0.011, abs(ours) * 0.00001):
        print(f"[안내] {ticker}: 등락률 {entry['change_pct']}%가 전일({prev_day}) 공식 종가 기준 {official}%와 달라 고칩니다 "
              f"(야후 이력에 전일 줄이 빠졌거나 어긋났다)")
        entry["change_pct"] = official
        return None
    # 그 전일 파일이 없으면(그날 수집이 다른 항목에서 멈췄다 — 2026-12-03 샌디스크: 12/2 파일이 금 월물 문제로 없었고, 러너의 야후는
    # 직전 종가를 94.40으로 줘 +7.12%, 나스닥 공식·CNBC는 90.07 → +12.27%) CNBC의 직전 종가가 공식 전일 종가의 둘째 눈이 된다.
    cnbc_prev = cnbc_previous_close(ticker, day) if ours is None else None
    if cnbc_prev is not None and abs(cnbc_prev - series[prev_day]) <= max(0.011, abs(cnbc_prev) * 0.00001):
        print(f"[안내] {ticker}: 등락률 {entry['change_pct']}%가 전일({prev_day}) 공식 종가 기준 {official}%와 달라 고칩니다 "
              f"(우리 {prev_day} 파일이 없어 CNBC 직전 종가 {cnbc_prev}로 확인)")
        entry["change_pct"] = official
        return None
    return (f"{entry.get('name', ticker)}({ticker}): 등락률 야후 {entry['change_pct']}% / 공식 {official}%"
            f"(전일 {prev_day} 공식 {series[prev_day]}, 우리 파일 {ours}" + (f", CNBC 직전 {cnbc_prev}" if ours is None else "") + ")")


def _check_change_cnbc(ticker: str, entry: dict, day: str) -> str | None:
    """공식 이력을 못 받은 항목의 등락률을 CNBC 등락률과 맞춘다(2026-12-23). 다르면 우리가 전 거래일에 두 원천으로 확인해 커밋한 종가가
    CNBC 편일 때만 고치고, 그 파일이 없거나 셋이 다 다르면 문제로 돌려준다."""
    theirs, mine = _CNBC_CHANGE[ticker], float(entry["change_pct"])
    if round(abs(theirs - mine), 9) <= 0.011:
        return None
    prev_day = previous_us_session(day)
    ours = _committed_close(ticker, prev_day)
    via_ours = round((float(entry["price"]) / ours - 1) * 100, 2) if ours else None
    if via_ours is not None and round(abs(via_ours - theirs), 9) <= 0.011:
        print(f"[안내] {ticker}: 등락률 {mine}%가 CNBC {theirs}%·우리 {prev_day} 파일 {ours} 기준 {via_ours}%와 달라 고칩니다")
        entry["change_pct"] = via_ours
        return None
    return f"{entry.get('name', ticker)}({ticker}): 등락률 야후 {mine}% / CNBC {theirs}% (우리 {prev_day} 파일 {ours})"


def _verify_second_source(entries: dict[str, dict]) -> list[str]:
    """야후 종가·등락률을 두 번째 원천과 맞춘다. 다르면 문제 목록에, 같으면 close_sources에 둘 다 적는다."""
    problems = []
    no_history = []
    for ticker, entry in entries.items():
        day = str(entry.get("trading_date"))
        series = second_series(ticker, day)
        other = series.get(day)
        two_source = _SOURCE.get(ticker) == TWO_SOURCE and ticker in _CNBC_USED
        no_official_change = False
        if other is not None and not any(d < day for d in series) and entry.get("change_pct") is not None and not two_source:
            # 공식 이력이 없으면 CNBC 등락률로 맞춘다(2026-12-23 — 나스닥이 맥에서도 시간 초과라 종목 21개·나스닥종합의 등락률이
            # 확인 없이 지나갔다). 그것도 없으면 맞출 수 없다 — 전에는 아무 말 없이 건너뛰었다(2026-11-20~). 세어서 찍는다.
            if ticker in _CNBC_USED and ticker not in _YIELDS and _CNBC_CHANGE.get(ticker) is not None:
                no_official_change = True
            else:
                no_history.append(f"{entry.get('name', ticker)}({_SOURCE.get(ticker) or '원천 모름'})")
        if other is None:
            # 공식 원천에 그날 값이 없으면 내보내지 않는다(2026-10-05) — 전에는 '야후 하나'로 조용히 통과했다(8/28·8/31 알파벳, 9/1 엔비디아가
            # 그렇게 틀린 채 나갔다). 재시도 예약(:27·:34)이 다시 묻는다.
            problems.append(f"{entry.get('name', ticker)}({ticker}): 공식 원천에 {day} 값이 없어 확인하지 못했습니다(야후 {entry['price']})")
            continue
        # 차이를 반올림해 잰다(2026-10-28) — 30년물 야후 5.3·공식 5.311은 차이가 딱 0.011인데 부동소수점으로 0.01100000000000012가 되어
        # 허용 안의 값이 막혔고 그날 아침 미국장 시세가 나가지 못했다.
        tolerance = max(0.011, abs(other) * 0.00001)
        if ticker in _YIELDS and (ticker in _CNBC_USED or ticker in _TREASURY_USED):
            # 금리를 CNBC로 임시 대조할 때만 3bp(2026-11-04) — Cboe 줄이 아직 없는 아침에 CNBC '마감'은 Cboe 종가(15시 ET)보다 늦게 잰
            # 값이라 10년물이 야후 4.95·CNBC 4.966으로 갈려 수집이 네 시간 멈췄다(뒤에 나온 Cboe 공식은 4.952, 야후가 맞았다). 밤 증명서는
            # Cboe 공식 값으로 0.011 안에서 다시 맞춘다(close_check.us_recheck).
            tolerance = 0.03
        if round(abs(other - float(entry["price"])), 9) > tolerance:
            problems.append(f"{entry.get('name', ticker)}({ticker}): 야후 {entry['price']} / 공식 {other}")
            continue
        bad_change = _check_change_cnbc(ticker, entry, day) if no_official_change else _check_change(ticker, entry, series, day)
        if two_source and entry.get("change_pct") is not None:
            # 공식 원천이 없는 예외 항목(러셀)은 등락률도 CNBC와 맞춘다 — 종가만 같고 전일 종가가 다르면 등락률이 틀린 채 나간다.
            # 둘 다 소수 둘째 자리로 반올림한 값이라 같은 전일 종가에서 나왔으면 똑같다.
            theirs = _CNBC_CHANGE.get(ticker)
            if theirs is None:
                bad_change = f"{entry.get('name', ticker)}({ticker}): CNBC 등락률을 받지 못해 등락률을 확인하지 못했습니다"
            elif round(abs(theirs - float(entry["change_pct"])), 9) > 0.011:
                bad_change = f"{entry.get('name', ticker)}({ticker}): 등락률 야후 {entry['change_pct']}% / CNBC {theirs}%"
        if bad_change:
            problems.append(bad_change)
            continue
        # 그날 값을 준 원천을 적는다 — 전에는 원천표와 따로 'Cboe 지수면 cboe'로 적어 FRED로 맞춘 값도 cboe가 될 뻔했다
        entry["close_sources"] = ["yahoo", "cboe_quote" if ticker in _CBOE_QUOTE_USED else "cnbc" if ticker in _CNBC_USED
                                  else _SOURCE.get(ticker) or "nasdaq"]
    if no_history:
        print(f"[확인 못 함] 등락률을 공식 전일 종가와 맞추지 못한 항목 {len(no_history)}개 — {', '.join(no_history)}")
    return problems


# 거래일을 읽는 지수. 2026-10-05부터는 설정의 모든 항목이 필수다(하나라도 못 받으면 멈춘다) — 이 셋은 기준일 판정에만 쓴다.
_REQUIRED = {"^DJI", "^GSPC", "^IXIC"}




def _fetch_group(rows, extra=None, fill_closed_nan: bool = False) -> tuple[dict, list[str]]:
    """설정의 각 줄을 받아온다. 실패한 항목은 (이유와 함께) 따로 돌려준다 — 2026-10-05부터 부른 쪽이 하나라도 있으면 멈춘다.

    fill_closed_nan은 종목에만 켠다(2026-11-20 메타·모더나·코인베이스 11/19 종가 칸이 비었다). 지수·선물·금리는 마감 시각과
    결제가 규칙이 달라 그대로 둔다."""
    out: dict[str, dict] = {}
    missing: list[str] = []
    for row in rows:
        ticker = row["ticker"]
        try:
            entry = _fetch_one(**{**row, "fill_closed_nan": fill_closed_nan or row.get("fill_closed_nan", False)})
        except Exception as exc:  # noqa: BLE001 — 센다: 부른 쪽이 모아서 멈춘다
            missing.append(f"{row.get('name', ticker)}({ticker}): {exc}")
            continue
        out[ticker] = {**entry, **(extra(row) if extra else {})}
    return out, missing


def fetch_all() -> dict:
    """설정 파일에 등록된 모든 지수/종목의 시세를 가져옵니다.

    trading_date: 다우존스(첫 macro 항목)의 실제 마지막 거래일입니다. 미국
    증시가 휴장(공휴일·주말)이었다면 데이터 소스가 그 전 거래일 값을 그대로
    돌려주므로, 이 값으로 "이 거래일을 이미 발행했는지"를 main.py에서
    판단합니다.
    """
    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    macro, miss_macro = _fetch_group(config["macro"])
    watchlist, miss_stock = _fetch_group(
        config["watchlist"], extra=lambda row: {"source": "core"}, fill_closed_nan=True
    )
    # 2026-10-05: 하나도 빼지 않는다. 전에는 지수 셋만 필수였고 코어는 80%까지 빠져도 글을 냈다 — 데이터가 중요한 사이트에서
    # 빼는 것은 누락이다. 야후는 항목마다 4분까지 다시 묻는다(_fetch_one). 그래도 못 받은 항목은 이름을 모두 적고 멈춘다.
    if miss_macro or miss_stock:
        raise ValueError(f"미국장 시세 {len(miss_macro) + len(miss_stock)}개를 받지 못했습니다 — 빼지 않고 멈춥니다: "
                         + " / ".join(miss_macro + miss_stock))
    # 거래일은 필수 지수에서 읽습니다.
    trading_date = required_trading_date(macro)
    watchlist.update(_fetch_dynamic_tier(config, watchlist, trading_date))
    bond_closed = trading_date in US_BOND_HOLIDAYS
    if bond_closed:
        _bond_holiday(macro, trading_date)
    # 금·원유를 두 곳에서 확인하지 못한 날은 그 항목만 빼고 쓴다(2026-12-18 결정 — 그날 아침 네이버 선물 일별이 로그인 뒤로 가서
    # 야후·CNBC 둘만 남았고 둘이 달라 미국장 시황 전체가 멈췄다). 두 원천 규칙은 그대로다 — 확인 못 한 값은 싣지 않는다.
    # 뺀 이름은 `unverified`에 남고 관문(`editorial_facts.level_issues`)이 그 값을 쓴 문장을 막는다.
    unverified = _drop_unsettled(macro, trading_date) + _drop_unsettled(watchlist, trading_date)
    problems: list[str] = []
    # 항목마다 기준일이 그날이어야 한다(2026-10-06, 감사 F-046) — 전에는 한 항목이 전날 값이어도 그 전날로 두 번째 원천과 맞춰 통과했다
    for group in (macro, watchlist):
        for t, e in group.items():
            if str(e.get("trading_date")) != trading_date:
                problems.append(f"{e.get('name', t)}({t}): 기준일이 {e.get('trading_date')}로 그날({trading_date})이 아닙니다")
    skip = set(_FUTURES) | (_YIELDS if bond_closed else set())
    problems += _verify_second_source({t: e for t, e in macro.items() if t not in skip}) + \
        _verify_second_source({t: e for t, e in watchlist.items() if t not in skip})
    # 몇 개를 실제로 대조했는지 찍는다 — 나스닥이 러너를 막으면 전부 '야후 하나'로 조용히 넘어가 대조가 장식이 된다(2026-10-05)
    both = {**macro, **watchlist}
    checked = [t for t, e in both.items() if len(e.get("close_sources") or []) > 1]
    stocks = [t for t in watchlist if not t.startswith("^")]
    print(f"[대조] 공식 원천과 맞춘 종가 {len(checked)}/{len(both)}개(종목 {sum(t in checked for t in stocks)}/{len(stocks)}) — "
          f"나머지는 그날 값이 아직 없거나 두 번째 원천이 없는 항목")
    if stocks and not any(t in checked for t in stocks):
        print("[경고] 나스닥 공식 종가를 한 종목도 받지 못했습니다 — 막혔거나 아직 안 올라왔습니다. 증명서가 그날 밤 다시 맞춥니다.")
    if problems:
        raise ValueError(f"야후 종가가 공식 원천과 다른 항목 {len(problems)}개 — 쓰지 않고 멈춥니다: " + " / ".join(problems))
    return {"macro": macro, "watchlist": watchlist, "trading_date": trading_date,
            "missing": [], "unverified": unverified}


def _drop_unsettled(entries: dict[str, dict], trading_date: str | None) -> list[dict]:
    """`_settle_futures`가 확인하지 못한 금·원유를 `entries`에서 빼고 [{ticker, name, why}]로 돌려준다."""
    before = {t: e.get("name", t) for t, e in entries.items() if t in _FUTURES}
    problems = _settle_futures(entries, trading_date)
    dropped = []
    for ticker, name in before.items():
        why = next((p for p in problems if f"({ticker})" in p), None)
        if why:
            entries.pop(ticker, None)
            dropped.append({"ticker": ticker, "name": name, "why": why})
            print(f"[빠짐] {why} — 이 항목만 빼고 씁니다(두 곳에서 확인한 값만 싣는다)")
    return dropped


def _fetch_dynamic_tier(
    config: dict, core: dict[str, dict], trading_date: str
) -> dict[str, dict]:
    """그날 거래대금 상위 종목을 코어 워치리스트 뒤에 붙입니다.

    2026-10-05부터 코어와 같다 — 조회 실패·기준일 차이를 빼지 않고 이름을 적고 멈춘다(그날 거래대금 상위가 빠진 글은 누락이다).
    """
    settings = config.get("dynamic") or {}
    if not settings.get("enabled"):
        return {}

    # 스크리너 이름("Dell Technologies Inc.")과 설정 키("Dell Technologies")가
    # 법인 형태 표기 때문에 어긋나므로, 양쪽 다 다듬어서 맞춥니다.
    name_ko_map = {
        fetch_movers.clean_us_name(key).lower(): value
        for key, value in (config.get("name_ko_map") or {}).items()
    }
    movers = None
    for attempt, delay in enumerate((0, 10, 30)):
        if delay:
            time.sleep(delay)
        try:
            movers = fetch_movers.fetch_top_dollar_volume_us(
                # 같은 회사의 다른 주식(GOOG ↔ GOOGL, BRK-A ↔ BRK-B)도 뺀다 — 코어 알파벳 옆에 편입 카드가 또 나왔다(감사 F-120)
                exclude_tickers=set(core) | {o for pair in ({"GOOG", "GOOGL"}, {"BRK-A", "BRK-B"}, {"FOX", "FOXA"}, {"NWS", "NWSA"})
                                             if pair & set(core) for o in pair},
                count=settings.get("count", 6),
                min_market_cap=settings.get("min_market_cap", 10_000_000_000),
                # 스크리너가 당일 데이터로 갱신됐는지 로그로 확인하려고 넘깁니다.
                reference_prices={
                    ticker: float(entry["price"])
                    for ticker, entry in list(core.items())[:3]
                    if entry.get("price")
                },
                trading_date=trading_date,   # 순위는 그날 종가 × 거래량으로(스크리너는 수집 시각에 전날 값, 2026-10-06)
            )
            if movers:
                break
            print(f"[안내] 거래대금 상위 목록이 비었습니다 — 다시 묻습니다({attempt + 1}/3)")
        except Exception as exc:  # noqa: BLE001 — 센다: 세 번 모두 실패하면 멈춘다
            print(f"[안내] 거래대금 상위 조회 실패 {attempt + 1}/3: {exc}")
    if not movers:
        raise ValueError("그날 거래대금 상위 종목을 세 번 모두 받지 못했습니다 — 편입 종목을 빼고 쓰지 않고 멈춥니다.")

    added: dict[str, dict] = {}
    failed: list[str] = []
    for mover in movers:
        ticker, name_en = mover["ticker"], mover["name"]
        name_ko = name_ko_map.get(name_en.lower())
        if not name_ko:
            print(
                f"[안내] '{name_en}'의 한글 표기가 config/watchlist_us.yaml의 "
                "name_ko_map에 없어 한국어판에도 영문 이름이 나갑니다."
            )
        try:
            entry = _fetch_one(
                ticker=ticker, name=name_ko or name_en, name_en=name_en, fill_closed_nan=True
            )
        except NewListing as exc:
            # 2026-11-20: 앤트로픽(ANT)이 상장 첫날 거래대금 상위에 들었는데 일봉이 하나라 전일 종가가 없었고, '빼지 않고 멈춘다'
            # 규칙 때문에 그날 미국장 글 전체가 다섯 번 멈췄다. 상장 첫날 종목은 등락률을 낼 수 없으니 이름을 적고 뺀다.
            print(f"[안내] {name_en}({ticker})는 상장 첫날이라 편입 카드에서 뺍니다 — {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 — 센다: 아래에서 모아 멈춘다
            failed.append(f"{name_en}({ticker}): {exc}")
            continue
        if entry.get("trading_date") != trading_date:
            failed.append(f"{name_en}({ticker}): 기준일 {entry.get('trading_date')}이 코어({trading_date})와 다릅니다")
            continue
        added[ticker] = {
            **entry,
            "source": "dynamic",
            "trading_value": mover["trading_value"],
            "sector": mover["sector"],
        }

    if failed:
        raise ValueError(f"편입 종목 {len(failed)}개의 시세를 받지 못했습니다 — 빼지 않고 멈춥니다: " + " / ".join(failed))
    if added:
        names = ", ".join(entry["name"] for entry in added.values())
        print(f"[안내] 그날 거래대금 상위로 편입: {names}")
    return added


if __name__ == "__main__":
    print(json.dumps(fetch_all(), ensure_ascii=False, indent=2))
