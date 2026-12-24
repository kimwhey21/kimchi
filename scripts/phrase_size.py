"""검색되는 말 후보의 크기를 잰다 — 한 달에 몇 번 검색되는지(수요)와 그 말로 쓴 블로그 글이 몇 편인지(경쟁).

    python -m scripts.phrase_size "후보1" "후보2" "후보3"      # 고를 말부터 차례로
    python -m scripts.phrase_size --related "씨앗 낱말"         # 그 낱말의 연관 검색어를 검색 수 순으로 재어 준다(광고가 붙는 말만 — 뉴스로 뜬 말은 하나만 온다)
    python -m scripts.phrase_size --variants "말"               # 그 말의 같은 뜻 다른 표기(블로그 글·기사에 실제로 쓰인 꼴)를 찾아 함께 잰다
    python -m scripts.phrase_size --json "후보1" "후보2"
    python -m scripts.phrase_size --news "말"                   # 그 말의 최신 기사 제목·매체(국내 매체가 실제로 쓰는 표기와 출처 찾기)
    python -m scripts.phrase_size --official "말"               # 그 말을 다룬 공식 기관 문서(국세청·금융감독원·거래소 …)
    python -m scripts.phrase_size --guide                       # 한국어 가이드의 남은 주제를 지금 쓸 차례대로(먼저 갈래 → 뜨는 말 → 제철 → 나머지)

쓰는 자리: 「실험」 절의 검색되는 말 고르기(`docs/routine_magazine.md`·`routine_column.md`).
넓은 말(글이 십만 편 안팎부터)로는 새 글이 앞에 서지 못하고, 찾는 사람이 없는 말은 앞에 서도 아무도 오지 않는다 —
**좁은 말 가운데 검색 수가 가장 많은 말**을 고른다(좁음에 없으면 보통에서).
원천은 둘 다 공식 API다(화면을 긁지 않는다): 경쟁 글 수는 NAVER API HUB 블로그 검색(`NAVER_CLIENT_ID`·`NAVER_CLIENT_SECRET`),
월 검색 수는 네이버 검색광고 키워드 도구(`SEARCHAD_CUSTOMER_ID`·`SEARCHAD_API_KEY`·`SEARCHAD_SECRET`). 환경변수에서 읽고,
이 맥에서는 `~/.market-brief-naver/naver_api.env`. 열쇠 값은 어디에도 찍지 않는다. 검색광고 열쇠가 없으면 경쟁만 재고 그렇다고 알린다.

때를 재는 값 둘(2026-11-14): **기사 24시간**(뉴스 검색 — 지금 그 말로 기사가 쏟아지는가, `NAVER_NEWS_CLIENT_ID`·`NAVER_NEWS_CLIENT_SECRET`,
`--official`의 웹문서 검색도 이 열쇠)과 **검색 ×N**(검색어 트렌드 — 어제 검색이 그 앞 14일 평균의 몇 배인가, 블로그 검색과 같은 열쇠).
월 검색 수는 지난 30일 값이라 **오늘 처음 뜬 말은 0으로 나온다** — 그런 말은 기사 24시간 건수로 고른다(`pick`).
뉴스 열쇠가 없거나 이 둘을 못 받아도 고르기는 예전대로 된다(못 받았다고 알린다).

**재는 법이 바뀐다(2026-12-24 — 네이버 공지: 2027-01-25 16시부터 한 번에 20건·start 181·전체 건수 200까지·최신순 없음).**
전체 건수가 200에서 멈추면 모든 말이 '좁음'이 되므로 `SWITCH` 날부터 경쟁은 **제목 경쟁**(관련도순 앞 40편 가운데 제목에 그 말의 낱말을 모두 넣은 글 수),
기사는 **관련도순 앞 100건 가운데 24시간 안의 기사 수**로 잰다. 그 전에는 옛 값으로 고르고 새 값은 `crowd`·`band_new`로 나란히 적는다.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

HUB = "https://naverapihub.apigw.ntruss.com"
API = HUB + "/search/v1/blog"
NEWS_API, DOCS_API, TREND_API = HUB + "/search/v1/news", HUB + "/search/v1/webkr", HUB + "/search-trend/v1/search"
KST = dt.timezone(dt.timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
GUIDE_DOC = ROOT / "docs" / "routine_guide_ko.md"
GUIDES = ROOT / "editorial" / "guides"
KEY_FILE = Path.home() / ".market-brief-naver" / "naver_api.env"
# 띠의 문턱(경쟁 글 수). 실측으로 정했다 — 내력은 비공개 기록. 바꿀 때는 그 뒤 올린 글의 순위를 다시 보고 바꾼다.
NARROW, MIDDLE = 15_000, 60_000
BANDS = ("좁음", "보통", "넓음")
# 새 방법으로 바꾸는 날(한국 시간). 네이버가 옛 값을 막는 날(2027-01-25)보다 한 주 앞 — 바꾼 뒤 탈이 나면 볼 시간을 둔다.
SWITCH = dt.date(2027, 1, 18)
# 제목 경쟁의 문턱. 2026-12-24 실측(올린 글 139편, 순위 중앙값): 15 이하는 43편 중 36편이 30위 안, 16~30은 38편 중 27편, 31 이상은 58편 중 12편.
# 같은 글을 전체 글 수로 가르면 좁음 84편 중 50편·보통 46편 중 22편 — 전체 글 수는 앞에 설지를 거의 못 가렸다.
CROWD_TOP, CROWD_NARROW, CROWD_MIDDLE = 40, 15, 30
# 한 번에 받는 건수. **20을 넘기지 않는다**(네이버 상한, 2027-01-25부터 넘으면 오류). 10건씩과 20건씩은 순서가 같다(2026-12-24 실측).
PAGE = 20
MAX_START = 181         # 네이버 상한
# 블로그 관련도순은 서로 다른 글을 70편쯤까지만 준다 — 그 뒤 쪽은 51~70번째를 되풀이한다(2026-12-24 실측). 겹친 글은 빼고 센다:
# 전에는 되풀이된 글에 81~90위를 매겨 61~70위가 20씩 밀려 적혔다.
BLOG_DEPTH = 70
AD_API, AD_URI = "https://api.searchad.naver.com", "/keywordstool"
MIN_SEARCHES = 100      # 월 검색이 이보다 적은 말은 앞에 서도 올 사람이 없다(잠정 — 순위 기록이 쌓이면 고친다)
RELATED_TOP = 15        # --related가 경쟁까지 재는 연관어 수(연관어마다 호출 한 번)
FRESH_NEWS = 10         # 월 검색이 아직 안 잡힌 말이라도 24시간 기사가 이만큼이면 '새로 뜬 말'로 고를 수 있다(잠정)
FRESH_SHARE = 0.005     # …그리고 그 24시간 기사가 그 말의 전체 기사의 이 몫을 넘어야 한다 — 늘 기사가 많은 흔한 말(`주식 유상증자`)을 거른다
NEWS_CAP = 100          # 기사를 보는 건수 — 옛 방법(최신순)에서 24시간 기사가 이보다 많으면 '100+'
FRESH_NEWS_SIM = 8      # 새 방법(관련도순 100건 가운데 24시간 안)의 '기사 몰림' 문턱 — 옛 몰림 19개 중 16개가 넘는다(2026-12-24, 말 295개)
FLOOD_NEWS_SIM = 25     # 새 방법의 '기사 넘침' 문턱 — 옛 '100+'인 말 44개 중 37개를 잡고 잘못 붙는 것은 7개(같은 실측)
SURGE = 1.5             # 어제 검색이 그 앞 14일 평균의 이 배수를 넘으면 '뜨는 중'
SURGE_MIN = 1_000       # 월 검색이 이보다 적은 말은 하루 몇 번꼴이라 배수가 우연히 튄다 — '뜨는 중'으로 치지 않는다(기사가 몰린 말은 예외)
SEASON_SHARE = 0.7      # 이번 달이나 다음 달 검색이 한 해 꼭대기의 이만큼이면 '제철'
SEASON_CONTRAST = 1.5   # …그리고 꼭대기가 보통 달(중앙값)의 이 배수는 돼야 한다 — 일 년 내내 비슷한 말은 제철이 없다
OFFICIAL = re.compile(r"(\.go\.kr|(^|\.)(fss|kofia|ksd|bok|kinfa|fsec|kcmi|nhis|nps|hira|comwel|kdic|hf)\.or\.kr|(^|\.)krx\.co\.kr|(^|\.)hometax\.go\.kr)$")


class NoKeys(RuntimeError):
    """열쇠가 없다 — 조용히 넘어가지 않고 알린다."""


def _env(names: tuple[str, ...]) -> tuple[str, ...]:
    vals = [os.environ.get(n, "") for n in names]
    if not all(vals) and KEY_FILE.exists():
        f = dict(line.strip().split("=", 1) for line in KEY_FILE.read_text(encoding="utf-8").splitlines() if "=" in line)
        vals = [os.environ.get(n) or f.get(n, "") for n in names]
    return tuple(vals)


def load_keys() -> tuple[str, str]:
    cid, sec = _env(("NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET"))
    if not (cid and sec):
        raise NoKeys("NAVER_CLIENT_ID·NAVER_CLIENT_SECRET가 없습니다 — 환경변수(루틴) 또는 ~/.market-brief-naver/naver_api.env(맥)")
    return cid, sec


def load_news_keys() -> tuple[str, str] | None:
    """뉴스·웹문서 검색 열쇠(블로그 검색과 다른 애플리케이션). 없으면 None — 부르는 쪽이 '기사 수는 못 쟀다'고 알린다."""
    vals = _env(("NAVER_NEWS_CLIENT_ID", "NAVER_NEWS_CLIENT_SECRET"))
    return vals if all(vals) else None


def load_ad_keys() -> tuple[str, str, str] | None:
    """검색광고 열쇠(고객 번호, 액세스라이선스, 비밀키). 없으면 None — 부르는 쪽이 '검색 수는 못 쟀다'고 알린다."""
    vals = _env(("SEARCHAD_CUSTOMER_ID", "SEARCHAD_API_KEY", "SEARCHAD_SECRET"))
    return vals if all(vals) else None


def _norm(phrase: str) -> str:
    """키워드 도구의 표기: 띄어쓰기 없이, 로마자는 대문자."""
    return re.sub(r"\s+", "", phrase).upper()


def _count(v) -> int:
    """월 검색 수 칸. 10 미만은 문자열 '< 10'으로 온다 — 0으로 센다."""
    return v if isinstance(v, int) else 0


def keyword_tool(hints: list[str], ad_keys: tuple[str, str, str]) -> list[dict]:
    """키워드 도구 한 번(힌트 다섯 개까지). [{keyword, searches}] — searches는 PC+모바일 월 검색 수."""
    customer, api_key, secret = ad_keys
    ts = str(int(time.time() * 1000))
    sig = base64.b64encode(hmac.new(secret.encode(), f"{ts}.GET.{AD_URI}".encode(), hashlib.sha256).digest()).decode()
    url = AD_API + AD_URI + "?" + urllib.parse.urlencode({"hintKeywords": ",".join(_norm(h) for h in hints), "showDetail": 1})
    req = urllib.request.Request(url, headers={"X-Timestamp": ts, "X-API-KEY": api_key, "X-Customer": customer, "X-Signature": sig})
    with urllib.request.urlopen(req, timeout=30) as r:
        rows = json.loads(r.read()).get("keywordList") or []
    return [{"keyword": str(k.get("relKeyword", "")), "searches": _count(k.get("monthlyPcQcCnt")) + _count(k.get("monthlyMobileQcCnt"))} for k in rows]


def volumes(phrases: list[str], ad_keys: tuple[str, str, str]) -> dict[str, int]:
    """말마다 월 검색 수. 도구가 돌려주지 않은 말은 0(검색이 거의 없는 말)."""
    out: dict[str, int] = {}
    for i in range(0, len(phrases), 5):
        chunk = phrases[i:i + 5]
        got = {r["keyword"].upper(): r["searches"] for r in keyword_tool(chunk, ad_keys)}
        for p in chunk:
            out[p] = got.get(_norm(p), 0)
        time.sleep(0.5)
    return out


def related(seed: str, ad_keys: tuple[str, str, str], raw: list[dict] | None = None) -> list[dict]:
    """씨앗 낱말의 연관 검색어(씨앗의 낱말을 하나라도 품은 것만), 검색 수 많은 순. raw는 이미 받은 도구 응답(없으면 받는다).
    도구의 연관어는 광고주가 산 말끼리의 관계라 **뉴스로 뜬 말·고유명사는 넣은 말 하나만 돌아온다**(2026-11-30 원 응답 실측) —
    같은 뜻의 다른 표기는 이 도구가 아니라 `variant_candidates`(`--variants`)가 찾는다."""
    tokens = [t.upper() for t in seed.split() if len(t) >= 2] or [_norm(seed)]
    rows = [r for r in (keyword_tool([seed], ad_keys) if raw is None else raw) if any(t in r["keyword"].upper() for t in tokens)]
    return sorted(rows, key=lambda r: -r["searches"])


TOKEN = re.compile(r"[0-9A-Za-z가-힣&]+")
# 낱말 뒤에 붙는 토씨·어미(긴 것부터 대본다). 떼어 낸 꼴이 다른 곳에 홀로 나올 때만 떼므로 '공매도'·'SK하이닉스인수'는 그대로다.
JOSA = tuple(sorted({"으로", "에서", "까지", "부터", "처럼", "보다", "에게", "이란", "이라는", "라는", "이라", "라", "이나", "나", "이며", "이고",
                     "입니다", "이에요", "예요", "이다", "다", "란", "이", "가", "은", "는", "을", "를", "에", "의", "도", "로", "와", "과", "만"},
                    key=lambda j: -len(j)))
VARIANT_TOP = 6         # --variants가 재는 다른 표기 수(표기마다 경쟁·기사 호출이 붙는다)
VARIANT_MIN = 2         # 글·기사 두 곳 이상에 나온 표기만 — 한 번 나온 것은 오타일 수 있다


def _strip_josa(tok: str, known: set[str]) -> str:
    """'증안기금이' → '증안기금' — 떼어 낸 꼴이 다른 곳에 홀로 나올 때만 뗀다('공매도'의 '도'는 안 뗀다)."""
    for j in JOSA:
        if tok.endswith(j) and tok[:-len(j)] in known:
            return tok[:-len(j)]
    return tok


def _subseq(short: str, long: str) -> bool:
    it = iter(long)
    return all(ch in it for ch in short)


def _alike(a: str, b: str) -> bool:
    """같은 것을 가리킬 법한 두 낱말: 하나가 다른 하나를 품거나(SK하이닉스·하이닉스), 첫 두 글자가 같거나(증안펀드·증안기금),
    줄임말 꼴(증안 ⊂ 증시안정기금). 뜻이 같은지는 모른다 — 고르는 쪽이 보기 문장으로 확인한다."""
    a, b = a.upper(), b.upper()
    if a == b or min(len(a), len(b)) < 2:
        return False
    if a in b or b in a:
        return True
    short, long = sorted((a, b), key=len)
    return short[0] == long[0] and (short[:2] == long[:2] or _subseq(short[:2], long))


def variant_candidates(seed: str, texts: list[str], top: int = VARIANT_TOP) -> list[dict]:
    """글·기사 문장들에서 seed와 같은 자리에 실제로 쓰인 다른 표기. [{phrase, count, example}] — 많이 나온 순.
    낱말 하나를 비슷한 낱말로 바꾼 꼴(SK하이닉스 → 하이닉스, 증안펀드 → 증안기금)과, 여러 낱말 말이면 같은 길이의 이어진 낱말 가운데
    seed 낱말을 하나 이상 그 자리에 둔 꼴(적대적 인수합병 → 적대적 M&A — 바뀐 낱말이 비슷한 말이거나 영문일 때만). 지어내지 않는다."""
    seed_toks = seed.split()
    n = len(seed_toks)
    seqs = [TOKEN.findall(t) for t in texts]
    known = {t for s in seqs for t in s}
    seqs = [[_strip_josa(t, known) for t in s] for s in seqs]
    seed_up = [s.upper() for s in seed_toks]
    counts: dict[str, int] = {}
    example: dict[str, str] = {}
    for text, toks in zip(texts, seqs):
        found: set[str] = set()
        for i in range(len(toks) - n + 1):
            gram = toks[i:i + n]
            if [g.upper() for g in gram] == seed_up:
                continue
            same = [g.upper() == s for g, s in zip(gram, seed_up)]
            if n > 1 and not any(same):
                continue
            if all(sm or _alike(g, s) or (n > 1 and re.search(r"[A-Za-z]", g)) for g, s, sm in zip(gram, seed_toks, same)):
                found.add(" ".join(gram))
        for f in found:
            counts[f] = counts.get(f, 0) + 1
            example.setdefault(f, text)
    rows = [{"phrase": p, "count": c, "example": example[p]} for p, c in counts.items()
            if c >= VARIANT_MIN and _norm(p) != _norm(seed)]
    rows.sort(key=lambda r: -r["count"])
    out, seen = [], set()
    for r in rows:   # 띄어쓰기·대소문자만 다른 꼴은 한 번만(키워드 도구가 같은 말로 잰다)
        if _norm(r["phrase"]) not in seen:
            seen.add(_norm(r["phrase"]))
            out.append(r)
    return out[:top]


def variant_texts(seed: str, keys: tuple[str, str], news_keys: tuple[str, str] | None) -> list[str]:
    """다른 표기를 찾을 문장: 그 말의 블로그 글 70편(제목+요약, 관련도순 — 겹친 글은 뺀다)과 기사 제목 100건(뉴스 열쇠가 있으면)."""
    texts = [_plain(it.get("title", "")) + " " + _plain(it.get("description", "")) for it in blog_posts(seed, BLOG_DEPTH, keys)[0]]
    if news_keys:
        texts += [a["title"] for a in news(seed, news_keys)[0]]
    return texts


def _hub(url: str, keys: tuple[str, str], params: dict | None = None, body: dict | None = None) -> dict:
    """NAVER API HUB 한 번. params면 GET, body면 JSON POST. 실패는 예외로 올린다."""
    headers = {"X-NCP-APIGW-API-KEY-ID": keys[0], "X-NCP-APIGW-API-KEY": keys[1]}
    data = None
    if params:
        url += "?" + urllib.parse.urlencode(params)
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=30) as r:
        return json.loads(r.read())


def aimed_phrase(doc: dict) -> str:
    """원고가 노린 말. 정해진 자리는 `ko.search_phrase`이지만 루틴이 원고 맨 위(`search_phrase`)에 적은 일이 있어 그 자리도 읽는다 —
    순위 기록(`naver_rank`)이 이 함수 하나로 읽는다. 둘 다 비었으면 ''."""
    for v in ((doc.get("ko") or {}).get("search_phrase"), doc.get("search_phrase")):
        if str(v or "").strip():
            return str(v).strip()
    return ""


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text)).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")).strip()


def _host(link: str) -> str:
    return urllib.parse.urlparse(link).netloc.removeprefix("www.")


def renewed() -> bool:
    """새 방법으로 고르는 때인가(SWITCH 날부터)."""
    return dt.datetime.now(KST).date() >= SWITCH


def search(query: str, start: int = 1, display: int = PAGE, keys: tuple[str, str] | None = None) -> dict:
    """블로그 검색 한 쪽(관련도순). 실패는 예외로 올린다. display는 PAGE 이하로만 쓴다(위 PAGE 설명)."""
    return _hub(API, keys or load_keys(), {"query": query, "display": display, "start": start, "sort": "sim"})


def blog_posts(query: str, depth: int, keys: tuple[str, str] | None = None) -> tuple[list[dict], int]:
    """관련도순 앞 글 depth편(겹친 글은 뺀 것)과 네이버가 준 전체 건수(2027-01-25부터는 200에서 멈춘다 — 크기로 쓰지 않는다)."""
    keys = keys or load_keys()
    out, seen, total = [], set(), 0
    for start in range(1, MAX_START + 1, PAGE):
        page = search(query, start=start, display=PAGE, keys=keys)
        total = int(page.get("total") or 0)
        items = page.get("items") or []
        new = []
        for it in items:
            key = str(it.get("link") or it.get("title"))
            if key not in seen:
                seen.add(key)
                new.append(it)
        out += new
        if len(out) >= depth or len(items) < PAGE or len(new) * 2 <= len(items):   # 절반 넘게 겹치면 되풀이가 시작된 것
            break
        time.sleep(0.15)
    return out[:depth], total


def crowd(query: str, posts: list[dict]) -> int:
    """제목 경쟁: 앞 CROWD_TOP편 가운데 제목에 그 말의 낱말을 모두 넣은 글 수(띄어쓰기·대소문자는 안 가린다)."""
    words = [_norm(w) for w in query.split()]
    return sum(all(w in _norm(_plain(p.get("title", ""))) for w in words) for p in posts[:CROWD_TOP])


def crowd_band(n: int) -> str:
    return BANDS[0] if n <= CROWD_NARROW else BANDS[1] if n <= CROWD_MIDDLE else BANDS[2]


def _rivals(total: int, n: int) -> dict:
    """경쟁 값 묶음. band가 고르기에 쓰는 띠다 — SWITCH 전에는 전체 글 수, 그날부터는 제목 경쟁."""
    return {"total": total, "crowd": n, "band": crowd_band(n) if renewed() else band(total), "band_new": crowd_band(n)}


def news_sim(query: str, news_keys: tuple[str, str]) -> list[dict]:
    """관련도순 앞 NEWS_CAP건(겹친 것은 뺀 것)을 최신순으로 다시 세운 것."""
    items = []
    for start in range(1, NEWS_CAP + 1, PAGE):
        got = _hub(NEWS_API, news_keys, {"query": query, "display": PAGE, "start": start, "sort": "sim"}).get("items") or []
        items += got
        if len(got) < PAGE:
            break
        time.sleep(0.1)
    rows = {a["link"]: a for a in _articles(items)}
    return sorted(rows.values(), key=lambda a: a["at"], reverse=True)


def news(query: str, news_keys: tuple[str, str]) -> tuple[list[dict], int | None]:
    """그 말의 기사 NEWS_CAP건(최신순)과 전체 기사 수. 기사는 [{title, press, link, at}] — at은 시간대가 붙은 datetime.
    SWITCH 날부터는 관련도순 100건을 시간으로 세운 것이고 전체 기사 수는 None이다(네이버가 200에서 멈춘다)."""
    if renewed():
        return news_sim(query, news_keys), None
    page = _hub(NEWS_API, news_keys, {"query": query, "display": NEWS_CAP, "start": 1, "sort": "date"})
    return _articles(page.get("items") or []), int(page.get("total") or 0)


def _articles(items: list[dict]) -> list[dict]:
    out = []
    for it in items:
        try:
            at = parsedate_to_datetime(str(it.get("pubDate", "")))
        except (TypeError, ValueError):
            continue
        link = str(it.get("originallink") or it.get("link") or "")
        out.append({"title": _plain(it.get("title", "")), "press": _host(link), "link": link, "at": at})
    return out


def _within_day(items: list[dict], now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    return sum(1 for a in items if (now - a["at"]).total_seconds() <= 86400)


def news24(query: str, news_keys: tuple[str, str], now: dt.datetime | None = None) -> tuple[int, int | None]:
    """(지난 24시간에 그 말로 나온 기사 수, 전체 기사 수). 앞의 값은 NEWS_CAP에서 멈춘다 — 그 값이면 '그 이상'.
    SWITCH 날부터는 (관련도순 100건 가운데 24시간 안의 기사 수, None)."""
    items, total = news(query, news_keys)
    return _within_day(items, now), total


def news24_sim(query: str, news_keys: tuple[str, str], now: dt.datetime | None = None) -> int:
    """새 방법의 기사 수 — SWITCH 전에 순위 기록(naver_rank)이 옛 값과 나란히 적으려고 부른다."""
    return _within_day(news_sim(query, news_keys), now)


def is_flooded(row: dict) -> bool:
    """'기사 넘침': 큰 매체와 글이 한꺼번에 쏟아져 새 글이 앞에 서기 어려운 말."""
    return (row.get("news24") or 0) >= (FLOOD_NEWS_SIM if renewed() else NEWS_CAP)


def is_fresh(row: dict) -> bool:
    """새로 뜬 말인가: 24시간 기사가 FRESH_NEWS건을 넘고, 그것이 그 말의 전체 기사에서 FRESH_SHARE를 넘는다.
    SWITCH 날부터는 FRESH_NEWS_SIM건을 넘고 넓음 띠가 아닌 말(전체 기사 수가 없어, 늘 기사가 많은 흔한 말은 제목 경쟁이 거른다)."""
    n = row.get("news24") or 0
    if renewed():
        return n >= FRESH_NEWS_SIM and row.get("band") != BANDS[2]
    return n >= FRESH_NEWS and n >= FRESH_SHARE * (row.get("news_total") or 0)


def official(query: str, news_keys: tuple[str, str]) -> list[dict]:
    """그 말을 다룬 공식 기관 문서(웹문서 검색 40건 가운데 OFFICIAL 도메인만). [{title, host, link, text}]"""
    items = []
    for start in (1, 1 + PAGE):
        got = _hub(DOCS_API, news_keys, {"query": query, "display": PAGE, "start": start}).get("items") or []
        items += got
        if len(got) < PAGE:
            break
        time.sleep(0.1)
    items = list({str(it.get("link", "")): it for it in items}.values())
    rows = [{"title": _plain(it.get("title", "")), "host": _host(str(it.get("link", ""))), "link": str(it.get("link", "")),
             "text": _plain(it.get("description", ""))} for it in items]
    return [r for r in rows if OFFICIAL.search(r["host"])]


def trend(phrases: list[str], keys: tuple[str, str], start: dt.date, end: dt.date, unit: str = "date") -> dict[str, dict[str, float]]:
    """검색어 트렌드: 말마다 {기간 첫날: 비율}. 한 번에 다섯 말. 비율은 그 호출 안의 상대값이다 —
    **말끼리 크기를 견주지 않고 한 말의 흐름만 본다.** 검색이 없던 날은 빠져서 온다(0으로 읽는다). 띄어 쓴 꼴과 붙여 쓴 꼴을 한 말로 묶는다."""
    out: dict[str, dict[str, float]] = {}
    phrases = list(dict.fromkeys(phrases))
    for i in range(0, len(phrases), 5):
        chunk = phrases[i:i + 5]
        body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "timeUnit": unit,
                "keywordGroups": [{"groupName": p, "keywords": sorted({p, re.sub(r"\s+", "", p)})} for p in chunk]}
        for r in _trend_call(body, keys).get("results") or []:
            out[str(r.get("title", ""))] = {str(d["period"]): float(d["ratio"]) for d in r.get("data") or []}
        time.sleep(0.15)
    return out


TREND_RETRY_WAITS = (1.0, 3.0)   # 거절되면 이만큼 쉬고 다시 묻는다(2026-12-05)
TREND_RETRIED: list[str] = []    # 다시 물어서 받은 일 — 조용히 넘기지 않고 main이 알린다


def _trend_call(body: dict, keys: tuple[str, str]) -> dict:
    """검색어 트렌드 한 번. 2026-12-05 주간 검토에서 같은 요청이 일곱 번 중 다섯 번 400(Bad Request)으로 거절됐고
    곧바로 다시 보내면 받아졌다 — 같은 내용이 받아지므로 요청 꼴 문제가 아니라 그 순간의 거절이다(원인은 네이버 쪽, 재현 안 됨).
    TREND_RETRY_WAITS만큼 쉬고 다시 묻는다. 끝내 못 받으면 네이버가 준 거절 이유를 붙여 올린다(다음에 원인을 가리게)."""
    for attempt, wait in enumerate((*TREND_RETRY_WAITS, None)):
        try:
            got = _hub(TREND_API, keys, body=body)
        except urllib.error.HTTPError as e:
            reason = e.read()[:200].decode("utf-8", "replace").strip() if e.fp else ""
            if e.code not in (400, 429, 500, 502, 503, 504) or wait is None:
                raise urllib.error.URLError(f"HTTP {e.code} {reason} (모두 {attempt + 1}번 물음)") from e
            time.sleep(wait)
            continue
        if attempt:
            TREND_RETRIED.append(", ".join(g["groupName"] for g in body["keywordGroups"]))
        return got
    raise AssertionError("unreachable")


def surge(series: dict[str, float], today: dt.date) -> float | None:
    """가장 최근에 집계된 날(어제, 새벽에는 그제)의 검색이 그 앞 14일 평균의 몇 배인가. 그날 검색이 없으면 None."""
    for back in (1, 2):
        last_day = today - dt.timedelta(days=back)
        if series.get(last_day.isoformat()):
            break
    else:
        return None
    base = sum(series.get((last_day - dt.timedelta(days=i)).isoformat(), 0.0) for i in range(1, 15)) / 14
    return round(min(series[last_day.isoformat()] / base, 99.0), 1) if base > 0 else 99.0


def surges(phrases: list[str], keys: tuple[str, str], today: dt.date | None = None) -> dict[str, float | None]:
    today = today or dt.datetime.now(KST).date()
    got = trend(phrases, keys, today - dt.timedelta(days=20), today)
    return {p: surge(got.get(p, {}), today) for p in phrases}


def seasons(phrases: list[str], keys: tuple[str, str], today: dt.date | None = None) -> dict[str, dict[int, float]]:
    """말마다 지난 열두 달의 달별 검색 비율 {월: 비율}."""
    today = today or dt.datetime.now(KST).date()
    end = today.replace(day=1) - dt.timedelta(days=1)
    start = end.replace(year=end.year - 1, day=1) + dt.timedelta(days=32)
    got = trend(phrases, keys, start.replace(day=1), end, unit="month")
    return {p: {int(k[5:7]): v for k, v in got.get(p, {}).items()} for p in phrases}


def in_season(months: dict[int, float], today: dt.date) -> bool:
    """이번 달이나 다음 달이 그 말의 한 해 꼭대기에 가까운가."""
    peak = max(months.values(), default=0)
    if peak <= 0:
        return False
    vals = sorted(months.get(m, 0.0) for m in range(1, 13))
    if peak < SEASON_CONTRAST * (vals[5] + vals[6]) / 2:
        return False
    return max(months.get(today.month, 0), months.get(today.month % 12 + 1, 0)) >= SEASON_SHARE * peak


def is_rising(row: dict) -> bool:
    """검색이 뜨는 중인가: 어제 검색이 평소의 SURGE배를 넘고, 그 배수를 믿을 만큼 찾는 사람이 있거나(SURGE_MIN) 기사가 몰린 말이다."""
    return (row.get("surge") or 0) >= SURGE and ((row.get("searches") or 0) >= SURGE_MIN or is_fresh(row))


def band(total: int) -> str:
    return BANDS[0] if total <= NARROW else BANDS[1] if total <= MIDDLE else BANDS[2]


def size(query: str, keys: tuple[str, str] | None = None) -> dict:
    """그 말의 경쟁(전체 글 수·제목 경쟁)과 띠."""
    posts, total = blog_posts(query, CROWD_TOP, keys)
    return {"phrase": query, **_rivals(total, crowd(query, posts))}


def rank(query: str, blog_pattern: str, depth: int = BLOG_DEPTH, keys: tuple[str, str] | None = None) -> dict:
    """그 말로 검색했을 때 `blog_pattern`(정규식, 블로그 주소에 대조)에 맞는 첫 글의 순위. depth 안에 없으면 rank는 None.
    제목 경쟁은 그 글을 빼고 센다(내 글이 경쟁자로 잡히지 않게)."""
    pat = re.compile(blog_pattern)
    posts, total = blog_posts(query, max(depth, CROWD_TOP), keys)
    mine = [i for i, it in enumerate(posts) if pat.search(str(it.get("link", ""))) or pat.search(str(it.get("bloggerlink", "")))]
    others = [it for i, it in enumerate(posts[:CROWD_TOP]) if i not in mine]
    hit = posts[mine[0]] if mine and mine[0] < depth else {}
    return {"phrase": query, **_rivals(total, crowd(query, others)), "rank": mine[0] + 1 if hit else None,
            "title": re.sub(r"<[^>]+>", "", str(hit.get("title", ""))), "link": str(hit.get("link", ""))}


def _weight(r: dict) -> int:
    """경쟁의 크기 — 지금 고르기에 쓰는 값."""
    return r.get("crowd") or 0 if renewed() else r["total"]


def _rival_text(r: dict) -> str:
    return f"제목 경쟁 {r['crowd']}/{CROWD_TOP}편" if renewed() else f"경쟁 글 {r['total']:,}편"


def pick(rows: list[dict]) -> dict | None:
    """고를 말: 월 검색이 MIN_SEARCHES를 넘는 말 가운데 좁음 띠에서 검색 수가 가장 많은 것, 좁음에 없으면 보통 띠에서.
    넓음 띠는 고르지 않는다. 검색 수를 못 쟀으면 None. (보통 띠의 검색 많은 말은 센 글이 몰려 있어 좁음을 먼저 본다.)"""
    for b in BANDS[:2]:
        ok = [r for r in rows if r["band"] == b and r.get("searches") is not None and r["searches"] >= MIN_SEARCHES]
        if ok:
            return max(ok, key=lambda r: (r["searches"], -_weight(r)))
    # 새로 뜬 말(2026-11-14): 월 검색은 지난 30일 값이라 오늘 처음 뜬 이름·사건은 0으로 나온다 — 재긴 했는데 문턱 아래인 말 가운데
    # 지난 24시간에 기사가 몰린 것(`is_fresh`)을 고른다(실측: 방문을 가장 많이 만든 말들이 그날 뉴스의 이름+사건이었다).
    for b in BANDS[:2]:
        fresh = [r for r in rows if r["band"] == b and r.get("searches") is not None and is_fresh(r)]
        if fresh:
            return max(fresh, key=lambda r: (r["news24"], -_weight(r)))
    return None


def _order(r: dict) -> tuple:
    return (BANDS.index(r["band"]), -(r.get("searches") or 0), _weight(r))


NET_ERRORS = (urllib.error.URLError, ValueError, TimeoutError, KeyError)


def timing(rows: list[dict], keys: tuple[str, str], news_keys: tuple[str, str] | None, failed: list[tuple[str, str]]) -> None:
    """말마다 때를 재는 값을 붙인다: news24·news_total(뉴스 열쇠가 있을 때)과 surge. 못 받은 것은 failed에 적고 값은 None으로 둔다."""
    for r in rows:
        r["news24"] = r["news_total"] = r["surge"] = None
    if news_keys:
        for r in rows:
            try:
                r["news24"], r["news_total"] = news24(r["phrase"], news_keys)
            except NET_ERRORS as e:
                failed.append((f"기사 수: {r['phrase']}", f"{type(e).__name__}: {e}"))
            time.sleep(0.1)
    try:
        got = surges([r["phrase"] for r in rows], keys)
        for r in rows:
            r["surge"] = got.get(r["phrase"])
    except NET_ERRORS as e:
        failed.append(("검색 추세", f"{type(e).__name__}: {e}"))


def _report(failed: list[tuple[str, str]]) -> int:
    """못 받은 것과 다시 물어 받은 것을 알리고 종료 코드를 돌려준다(못 받은 것이 있으면 3)."""
    for p, why in failed:
        print(f"⚠ 받지 못했습니다: {p} ({why})", file=sys.stderr)
    for who in TREND_RETRIED:   # 실패가 아니다(값은 받았다) — 다만 거절이 얼마나 잦은지 보이게 한다
        print(f"(검색 추세: 처음에 거절됐고 다시 물어 받았습니다 — {who})", file=sys.stderr)
    return 3 if failed else 0


def _line(r: dict) -> str:
    s_txt = "      –" if r.get("searches") is None else f"{r['searches']:>7,}"
    n = r.get("news24")
    n_txt = "   –" if n is None else f"{n:>3}/{NEWS_CAP}" if renewed() else f"{NEWS_CAP}+" if n >= NEWS_CAP else f"{n:>4}"
    g = r.get("surge")
    g_txt = "     " if g is None else f"×{g:<4}"
    mark = (" 기사 몰림" if is_fresh(r) else "") + (" 기사 넘침" if is_flooded(r) else "") + (" 검색 뜨는 중" if is_rising(r) else "")
    rivals = _rival_text(r) if renewed() else f"경쟁 글 {r['total']:>9,}편"
    return f"{r['band']}  월 검색 {s_txt}회  {rivals}  기사 24시간 {n_txt}건  검색 {g_txt}{mark}  {r['phrase']}"


def guide_topics(doc: Path | None = None) -> list[dict]:
    """가이드 지시문의 주제 목록 줄(- `slug` — 설명 (검색어))을 읽는다. 이미 쓴 것은 written=True."""
    text = (doc or GUIDE_DOC).read_text(encoding="utf-8")
    group, first, out = "", False, []
    for line in text.splitlines():
        g = re.match(r"\*\*([A-Z])\. ", line)
        if g:
            group, first = g.group(1), line.rstrip().endswith("(먼저)")   # 머리줄 끝의 (먼저) — 그 갈래를 위에 세운다. 끝내려면 그 표시만 지운다
        m = re.match(r"- `([a-z0-9-]+)` — (.+?) \(([^()]+)\)\s*$", line)
        if m:
            out.append({"slug": m.group(1), "what": m.group(2), "phrase": m.group(3), "group": group, "first": first,
                        "written": (GUIDES / f"ko_{m.group(1)}.json").exists()})
    return out


def guide_main(as_json: bool) -> int:
    """남은 가이드 주제를 지금 쓸 차례대로. 차례: 머리줄에 (먼저)가 붙은 갈래 → 기사 몰림·검색 뜨는 중 → 제철 → 나머지, 그 안에서는 띠가 좁고 검색이 많은 것부터."""
    try:
        keys = load_keys()
    except NoKeys as e:
        print(f"⚠ {e}", file=sys.stderr)
        return 2
    topics = guide_topics()
    if not topics:
        print(f"⚠ 주제 목록을 읽지 못했습니다: {GUIDE_DOC}", file=sys.stderr)
        return 3
    today, failed = dt.datetime.now(KST).date(), []
    ad_keys, news_keys = load_ad_keys(), load_news_keys()
    phrases = [t["phrase"] for t in topics]
    vol: dict[str, int] = {}
    if ad_keys:
        try:
            vol = volumes(phrases, ad_keys)
        except NET_ERRORS as e:
            failed.append(("월 검색 수", f"{type(e).__name__}: {e}"))
    months: dict[str, dict[int, float]] = {}
    try:
        months = seasons(phrases, keys, today)
    except NET_ERRORS as e:
        failed.append(("달별 검색", f"{type(e).__name__}: {e}"))
    for t in topics:
        m = months.get(t["phrase"], {})
        t["searches"] = vol.get(t["phrase"]) if vol else None
        # 찾는 사람이 거의 없는 말은 달별 값도 우연이다 — 제철로 치지 않는다
        t["season"] = in_season(m, today) and (t["searches"] is None or t["searches"] >= MIN_SEARCHES)
        t["peak"] = max(m, key=m.get) if m else None
    left = [t for t in topics if not t["written"]]
    for t in left:
        try:
            t.update(size(t["phrase"], keys))
        except NET_ERRORS as e:
            failed.append((t["phrase"], f"{type(e).__name__}: {e}"))
            t.update(total=0, crowd=0, band=BANDS[2])
        time.sleep(0.1)
    timing(left, keys, news_keys, failed)
    left.sort(key=lambda t: (not t["first"], not (is_fresh(t) or is_rising(t)), not t["season"], *_order(t)))
    again = [t for t in topics if t["written"] and t["season"]]
    if as_json:
        print(json.dumps({"left": left, "written_in_season": again, "failed": [p for p, _ in failed]}, ensure_ascii=False, default=str))
    else:
        print(f"남은 주제 {len(left)}개 — 위에서부터 씁니다(어제와 같은 갈래는 건너뜁니다). 제철 = 이번 달·다음 달이 한 해 검색의 꼭대기")
        for t in left:
            flags = ("먼저 " if t["first"] else "") + ("제철 " if t["season"] else "     ") + (f"꼭대기 {t['peak']:>2}월" if t["peak"] else "          ")
            print(f"{t['group']} {flags}  {_line(t)}  → {t['slug']}")
        if again:
            print("이미 쓴 주제 가운데 지금이 제철인 것(주제가 떨어졌을 때 파생 질문의 첫 후보): "
                  + ", ".join(f"{t['phrase']}({t['peak']}월)" for t in again))
        if not news_keys:
            print("(기사 수는 재지 못했습니다 — 뉴스 열쇠 NAVER_NEWS_CLIENT_ID·NAVER_NEWS_CLIENT_SECRET가 없습니다.)")
    return _report(failed)


def news_main(query: str, as_official: bool) -> int:
    news_keys = load_news_keys()
    if not news_keys:
        print("⚠ NAVER_NEWS_CLIENT_ID·NAVER_NEWS_CLIENT_SECRET가 없습니다 — 환경변수(루틴) 또는 ~/.market-brief-naver/naver_api.env(맥)", file=sys.stderr)
        return 2
    try:
        if as_official:
            rows = official(query, news_keys)
            for r in rows:
                print(f"{r['host']}  {r['title']}\n    {r['link']}\n    {r['text'][:110]}")
            if not rows:
                print(f"공식 기관 문서가 잡히지 않았습니다: {query} — 기관 이름을 붙여 다시 찾아 보십시오(예: `{query} 국세청`).")
            return 0
        now = dt.datetime.now(dt.timezone.utc)
        items, total = news(query, news_keys)
        day = [a for a in items if (now - a["at"]).total_seconds() <= 86400]
        scope = f"관련도순 {len(items)}건 가운데" if total is None else f"전체 {total:,}건"
        print(f"{query}: 지난 24시간 기사 {len(day)}{'건 이상' if len(day) >= NEWS_CAP else '건'} ({scope}) — 최신 15건")
        for a in items[:15]:
            print(f"{int((now - a['at']).total_seconds() // 3600):>4}시간 전  {a['press']:<22} {a['title']}\n            {a['link']}")
        return 0
    except NET_ERRORS as e:
        print(f"⚠ 받지 못했습니다: {query} ({type(e).__name__}: {e})", file=sys.stderr)
        return 3


def main(argv: list[str]) -> int:
    as_json, want_related = "--json" in argv, "--related" in argv
    phrases = [a for a in argv if not a.startswith("--")]
    if "--guide" in argv:
        return guide_main(as_json)
    if not phrases:
        print(__doc__.strip())
        return 2
    if "--news" in argv or "--official" in argv:
        return news_main(" ".join(phrases), "--official" in argv)
    try:
        keys = load_keys()
    except NoKeys as e:
        print(f"⚠ {e}", file=sys.stderr)
        return 2
    ad_keys, news_keys = load_ad_keys(), load_news_keys()
    failed: list[tuple[str, str]] = []
    vol: dict[str, int] = {}
    if "--variants" in argv and not want_related:
        seed = " ".join(phrases)
        try:
            cands = variant_candidates(seed, variant_texts(seed, keys, news_keys))
        except NET_ERRORS as e:
            print(f"⚠ 받지 못했습니다: 다른 표기 찾기 ({type(e).__name__}: {e})", file=sys.stderr)
            return 3
        if cands:
            print(f"'{seed}'의 다른 표기 — 블로그 글·기사에 실제로 쓰인 꼴입니다. **같은 뜻인지 보기 문장으로 확인하고** 다른 뜻이면 고르지 마십시오:")
            for c in cands:
                print(f"  {c['count']:>3}곳  {c['phrase']}  — 보기: {c['example'][:90]}")
        else:
            print(f"'{seed}'의 다른 표기가 블로그 글·기사에 두 번 이상 나오지 않았습니다 — 넣은 말만 잽니다.")
        phrases = [seed] + [c["phrase"] for c in cands]
    if want_related:
        if not ad_keys:
            print("⚠ --related는 검색광고 열쇠(SEARCHAD_*)가 있어야 합니다", file=sys.stderr)
            return 2
        seed = " ".join(phrases)
        try:
            raw = keyword_tool([seed], ad_keys)
            rel = [r for r in related(seed, ad_keys, raw) if r["searches"] >= MIN_SEARCHES]
        except (urllib.error.URLError, ValueError, TimeoutError) as e:
            print(f"⚠ 받지 못했습니다: 연관 검색어 ({type(e).__name__}: {e})", file=sys.stderr)
            return 3
        if all(_norm(r["keyword"]) == _norm(seed) for r in raw):
            print(f"(검색광고 도구가 '{seed}'에는 연관어를 주지 않습니다 — 광고가 붙는 말끼리의 관계라 뉴스로 뜬 말·고유명사는 넣은 말 하나만 옵니다. "
                  f"같은 뜻의 다른 표기는 `--variants \"{seed}\"`로 찾으십시오.)")
        if len(rel) > RELATED_TOP:
            print(f"(연관 검색어 {len(rel)}개 중 검색 수 상위 {RELATED_TOP}개만 잽니다)")
        vol = {r["keyword"]: r["searches"] for r in rel[:RELATED_TOP]}
        phrases = list(vol)
        if not phrases:
            print(f"연관 검색어가 없습니다(월 검색 {MIN_SEARCHES}회 이상): {seed} — 새 이름·사건은 도구에 아직 없을 수 있습니다. 후보를 직접 적어 재 보십시오.")
            return 0
    elif ad_keys:
        try:
            vol = volumes(phrases, ad_keys)
        except (urllib.error.URLError, ValueError, TimeoutError) as e:
            failed.append(("월 검색 수", f"{type(e).__name__}: {e}"))
    rows = []
    for p in dict.fromkeys(phrases):
        try:
            rows.append({**size(p, keys), "searches": vol.get(p) if vol else None})
        except (urllib.error.URLError, ValueError, TimeoutError) as e:
            failed.append((p, f"{type(e).__name__}: {e}"))
        if want_related:
            time.sleep(0.15)
    timing(rows, keys, None if want_related else news_keys, failed)
    rows.sort(key=_order)
    best = pick(rows)
    if as_json:
        print(json.dumps({"rows": rows, "pick": best and best["phrase"], "failed": [p for p, _ in failed]}, ensure_ascii=False))
    else:
        for r in rows:
            print(_line(r))
        if not vol:
            print("(월 검색 수는 재지 못했습니다 — 검색광고 열쇠 SEARCHAD_*가 없습니다. 경쟁 글 수만으로 고르십시오.)")
            narrow = [r["phrase"] for r in rows if r["band"] == BANDS[0]]
            print(f"→ 좁은 말: {', '.join(narrow)}" if narrow else
                  "→ 좁은 말이 없습니다. 같은 이야기의 더 좁힌 말(이름+사건, 이름+제도, 낯선 고유명사)을 두세 개 더 재 보십시오.")
        elif best and (best["searches"] or 0) >= MIN_SEARCHES:
            print(f"→ 고를 말: {best['phrase']} (월 검색 {best['searches']:,}회 · {_rival_text(best)} · {best['band']})")
        elif best:
            print(f"→ 고를 말: {best['phrase']} (새로 뜬 말 — 월 검색은 아직 안 잡혔고 지난 24시간 기사 {best['news24']}건 · {_rival_text(best)} · {best['band']})")
        elif rows:
            print(f"→ 고를 말이 없습니다 — 앞에 설 수 있는 말(좁음·보통) 가운데 월 검색 {MIN_SEARCHES}회를 넘는 것도, 지난 24시간에 기사가 몰린 것도 없습니다. "
                  "다른 꼴(이름+사건, 이름+제도)을 더 재거나 `--related \"씨앗\"`으로 사람들이 실제로 치는 꼴을 찾으십시오.")
    if not news_keys and not want_related:   # 실패가 아니다(종료 코드는 그대로) — 다만 조용히 넘어가지 않는다
        print("(기사 수는 재지 못했습니다 — 뉴스 열쇠 NAVER_NEWS_CLIENT_ID·NAVER_NEWS_CLIENT_SECRET가 없습니다. 새로 뜬 말은 못 가립니다.)", file=sys.stderr)
    return _report(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
