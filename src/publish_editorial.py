"""저장소에 커밋된 편집 원고(editorial/*.json)를 워드프레스 초안으로 발행합니다.

왜 이 단계가 따로 있는가
------------------------
`generate_free.py`는 시세와 RSS 제목만 조합하므로 "왜 그렇게 움직였는지"를 쓸 수
없습니다. 그 조사·해석은 웹 검색이 가능한 에이전트(클라우드 루틴)가 맡고, 결과를
`editorial/<market>_<date>.json`으로 저장소에 커밋합니다. 이 스크립트는 그 파일을
읽어 렌더링·업로드만 합니다.

이렇게 나눈 이유는 자격증명입니다. 클라우드 루틴은 로컬 `.env`나 GitHub Secrets에
접근할 수 없습니다. 반대로 GitHub Actions는 이미 `WORDPRESS_*` 시크릿을 갖고
있습니다. 그래서 **조사·집필은 루틴이, 발행은 Actions가** 맡고 워드프레스
비밀번호는 GitHub 밖으로 나가지 않습니다.

원고 파일 형식
--------------
{
  "market": "kr",
  "date": "2026-09-02",
  "price_data": { ... fetch_kr.fetch_all() 결과 그대로 ... },
  "ko": {"title":..., "narrative":[...], "insight_section":{...}, "sources":[...]},
  "en": {...}                      # 선택. 없으면 한국어판만 발행합니다.
}

price_data를 함께 저장하는 이유는 재현성입니다. 발행 시점에 시세를 다시 부르면
원고가 인용한 숫자와 달라질 수 있습니다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html as html_lib
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from src import (  # noqa: E402
    data_graphics,
    editorial_facts,
    editorial_judgment,
    editorial_quality,
    editorial_title,
    editorial_quality_en,
    featured_image,
    photo_pool,
    publish_wordpress,
    render_html,
    title_feed,
)
from src import post_tags  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EDITORIAL_DIR = ROOT / "editorial"
OUTPUT_DIR = ROOT / "output"

_KO_TAGS = ["코스피", "코스닥", "원달러 환율"]
_EN_TAGS = ["KOSPI", "KOSDAQ", "Korean won"]


def _seo_lead(market: str, date_str: str, lang: str = "ko") -> str:
    """검색 결과 설명문의 첫 문장 — 날짜와 검색어 (2026-09-08, 사용자 승인).

    제목은 사람 말투 그대로 두고(검색어 접미어는 보기 싫다는 사장님 판단), 검색어는
    설명문에만 넣는다. 설명문은 글 화면에는 안 보이고 검색 결과와 홈 카드 요약에 보인다.
    """
    day = dt.date.fromisoformat(date_str)
    if lang == "en":
        label = "KOSPI close" if market == "kr" else "Wall Street close"
        return f"{label} for {day:%B} {day.day}, {day.year}. "
    label = "코스피 마감 시황" if market == "kr" else "뉴욕증시 마감 시황"
    return f"{day.month}월 {day.day}일 {label}입니다. "


def _excerpt(doc: dict, limit: int = 300, lead: str = "") -> str:
    body = (doc.get("narrative") or [{}])[0].get("body", "").replace("\n\n", " ")
    room = max(60, limit - len(lead))
    if len(body) <= room:
        return (lead + body).strip()
    return lead + body[:room].rsplit(" ", 1)[0].strip() + "…"


_NAME_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})\.json$")


def _editorial_order(path: Path) -> tuple[str, float]:
    """파일명에 든 거래일을 우선 보고, 없으면 수정 시각으로 정렬합니다."""
    match = _NAME_DATE.search(path.name)
    return (match.group(1) if match else "", path.stat().st_mtime)


def _latest_editorial() -> Path | None:
    """가장 최근 거래일 원고를 고릅니다.

    전에는 `sorted(glob("*.json"))[-1]`이었습니다. 그건 '가장 최근'이 아니라
    '파일명 알파벳 마지막'이고, "us" > "kr"이라 미국장 원고가 하나라도 있으면
    한국장 원고는 날짜가 더 최신이어도 절대 선택되지 않았습니다.

    2026-09-03에 실제로 그렇게 됐습니다. 그날 한국장 원고(kr_2026-09-03.json)를
    커밋했더니 워크플로가 us_2026-09-02.json을 골랐고, 그 글은 이미 공개 상태라
    아무것도 바뀌지 않은 채 초록 체크로 끝났습니다. 한국장 글은 발행되지 않았고
    실패로 잡히지도 않았습니다.

    이제 워크플로는 푸시에 실제로 들어 있던 파일 경로를 넘기므로 이 함수는
    수동 실행(workflow_dispatch, 경로를 비운 경우)의 기본값으로만 쓰입니다.
    """
    files = sorted(EDITORIAL_DIR.glob("*.json"), key=_editorial_order)
    return files[-1] if files else None


def _watchlist_names(price_data: dict) -> list[str]:
    """사진을 붙여도 되는 종목명(한글·영문)을 모읍니다 — **코어 종목만**.

    거래대금 상위로 그날 자동 편입된 종목(source="dynamic")은 제외합니다.
    이 경로는 사람 검수 없이 바로 공개되는데, 편입 종목은 매일 달라지고 그중
    상당수는 사진으로 확인할 만한 대상이 없습니다(지주회사, 중견 제조사 등).
    삼성전자·현대차처럼 사진이 분명한 대상만 통과시키는 원칙을 유지하려면
    목록이 고정된 코어만 여는 것이 맞습니다.
    """
    names: list[str] = []
    for entry in (price_data.get("watchlist") or {}).values():
        if entry.get("source") == "dynamic":
            continue
        for key in ("name", "name_en"):
            value = (entry.get(key) or "").strip()
            if value:
                names.append(value)
    return names


def _concrete_image_query(query: str | None, price_data: dict) -> str | None:
    """사진을 붙여도 되는 검색어면 그대로, 아니면 None을 돌려줍니다."""
    matched = _matched_core_name(query, price_data)
    return query if matched else None


def _matched_core_name(query: str | None, price_data: dict) -> str | None:
    """검색어 안에 들어 있는 코어 종목명을 돌려줍니다. 없으면 None.

    반환된 이름은 두 곳에 쓰입니다. 첫째, 사진을 붙여도 되는 검색어인지 판단
    (아래 설명). 둘째, Unsplash에 결과가 없을 때 위키미디어에서 그 회사 사진을
    찾는 열쇠 — 검색어가 아니라 종목 자체로 찾아야 엉뚱한 사진을 피합니다.

    통과 조건은 하나입니다 — **검색어에 그날 워치리스트 종목명이 들어 있을 것.**

    왜 이렇게 좁게 여는가: 이 경로는 사람 검수 없이 바로 공개됩니다. 검색어가
    추상적이면 엉뚱한 사진이 그대로 나갑니다. 실제로 걸러낸 사례가 있습니다 —
    "korean won banknote"에 중국 위안화(마오쩌둥) 지폐, "red traffic light"에
    초록불, "currency exchange booth"에 태국 길거리 환전소, "hourglass on
    wooden desk"에 아이맥이 놓인 책상. 반면 삼성전자·엔비디아처럼 사진으로
    확인 가능한 대상은 검색이 비교적 안전합니다. src/main.py의 대표 이미지
    로직이 watchlist만 대상으로 하고 macro(지수·환율·금리)를 제외하는 것과
    같은 원칙입니다.

    통과하지 못한 검색어는 조용히 버리지 않고 이유를 출력합니다.
    """
    if not query:
        return None
    lowered = query.lower()
    for name in _watchlist_names(price_data):
        if name.lower() in lowered:
            return name
    print(
        f"[안내] 사진 없이 갑니다 — 검색어 '{query}'에 워치리스트 종목명이 없습니다. "
        "검수 없이 공개되는 경로라 구체적인 종목명이 든 검색어만 사진을 붙입니다."
    )
    return None


def _watchlist_entry_named(name: str, price_data: dict) -> dict | None:
    """코어 종목명(한/영)으로 그날 워치리스트 항목을 찾습니다."""
    for ticker, entry in (price_data.get("watchlist") or {}).items():
        if entry.get("source") == "dynamic":
            continue
        if name in ((entry.get("name") or "").strip(), (entry.get("name_en") or "").strip()):
            return {**entry, "ticker": entry.get("ticker") or ticker}
    return None


def _pool_image(photo: dict, upload: bool) -> dict:
    """승인 풀 사진 하나를 템플릿이 읽는 image dict로 바꿉니다."""
    path = photo_pool.resolve(photo)
    url = str(path)
    if upload and publish_wordpress.is_configured():
        uploaded = publish_wordpress.upload_image_url(
            {"local_path": str(path), "alt": photo.get("seen", ""),
             "caption": photo.get("credit", ""), "id": photo["id"]}
        )
        if not uploaded:
            raise publish_wordpress.WordPressPublishError(f"풀 사진 업로드 실패: {photo['id']}")
        url = uploaded
    return {"id": photo["id"], "url": url, "alt": photo.get("seen", ""),
            "credit": photo.get("credit", ""), "credit_url": photo.get("source_page")}


def _attach_story_images(doc_section: dict | None, price_data: dict, date_str: str = "",
                         upload: bool = True, exclude_ids: set[str] | None = None) -> dict | None:
    """인사이트 스토리 사진. 두 경로뿐이고 **둘 다 사람이 본 사진**입니다(2026-09-07).

    1. 루틴이 `image`를 채워 보냈으면 그대로 씁니다. 루틴 샌드박스 네트워크가
       열려서(2026-09-07 실측) 루틴이 Unsplash 후보를 직접 내려받아 `Read`로 보고
       고른 뒤 **URL과 출처만** 원고에 적습니다 — 파일은 커밋하지 않습니다.
       필수 키 `url`, 선택 `alt`·`photographer`·`photographer_url`·`credit`·
       `credit_url`·`width`·`height`(템플릿이 그대로 읽습니다).
    2. 없으면 `image_query`에 든 코어 종목명으로 승인 풀(`config/photo_pool.yaml`)
       에서 그 종목·업종 사진을 고릅니다. 네트워크를 쓰지 않습니다. 풀에 없으면
       사진 없이(표·차트만) 갑니다.

    발행 시점의 실시간 검색은 뺐습니다. 아무도 안 보고 붙는 유일한 사진이었고,
    실제로 'SK Hynix memory chip'에 로고 사진이 나갔습니다(2026-09-07). 사진이
    없는 것이 틀린 사진보다 낫다는 원칙은 그대로입니다.
    """
    if not doc_section or not doc_section.get("stories"):
        return doc_section
    stories = []
    used: set[str] = set(exclude_ids or ())
    for story in doc_section["stories"]:
        story = dict(story)
        provided = story.get("image")
        if isinstance(provided, dict) and str(provided.get("url", "")).startswith("http"):
            # 루틴이 눈으로 보고 고른 사진. 건드리지 않습니다.
            print(f"[안내] 루틴이 고른 사진 사용: {provided.get('url')}")
            stories.append(story)
            continue
        story["image"] = None
        query = story.get("image_query")
        name = _matched_core_name(query, price_data)
        entry = _watchlist_entry_named(name, price_data) if name else None
        if entry:
            try:
                photo = photo_pool.pick(entry, date_str, exclude=used)
            except photo_pool.PhotoPoolError as error:
                print(f"[경고] 사진 풀을 읽지 못해 사진 없이 갑니다: {error}")
                photo = None
            if photo:
                used.add(photo["id"])
                story["image"] = _pool_image(photo, upload)
                print(f"[안내] 풀 사진 첨부: '{query}' -> {photo['id']} ({photo.get('seen', '')[:40]})")
            else:
                print(f"[안내] 사진 없이 갑니다 — '{entry.get('name')}'({entry.get('sector')})에 맞는 풀 사진이 없습니다.")
        stories.append(story)
    return {**doc_section, "stories": stories}


def _style_warnings(ko: dict, en: dict | None, price_data: dict, doc: dict | None = None) -> list[str]:
    """문체(editorial_quality)·제목·소제목(editorial_title, 모든 글 공통)·영어 문체 검사를
    한데 모아 **목록으로** 돌려줍니다. 발행을 막지 않고 로그에 남기기 위한 것입니다."""
    issues: list[str] = []
    issues += editorial_quality.collect_issues(ko)
    previous_docs = (editorial_judgment.previous_manuscripts(doc.get("market", ""), str(doc.get("date", "")))
                     if doc is not None else [])
    issues += editorial_title.collect_issues(   # 제목·소제목, 모든 글 공통 (독자가 보는 최근 다섯 편과 대조, 2026-09-18)
        ko, price_data, kind="시황",
        recent_titles=title_feed.feed_titles(doc) if doc is not None else None)
    if doc is not None:
        j_issues, _ = editorial_judgment.collect_issues(
            doc, editorial_judgment.previous_manuscript(doc.get("market", ""), str(doc.get("date", ""))),
            previous_docs)
        issues += j_issues
    if en:
        try:
            editorial_quality_en.validate_generated(en)
        except Exception as exc:  # noqa: BLE001 - 영어 문체 검사도 경고로만
            issues.append(f"영어판: {exc}")
    return issues


def _attach_section_photos(narrative: list | None, price_data: dict, date_str: str,
                           upload: bool = True, exclude_ids: set[str] | None = None) -> set[str]:
    """본문 절의 `photo` 지정을 사진으로 바꿉니다(2026-09-08). 두 경로뿐이고 둘 다
    **사람이 본 사진**입니다 — 인사이트 스토리와 같은 규칙입니다.

    1. `{"url": "https://images.unsplash.com/...", "alt": "...", "photographer": "...",
       "photographer_url": "..."}` — 루틴이 샌드박스에서 대조표를 `Read`로 보고 고른
       사진. 그대로 씁니다.
    2. `{"ticker": "005930"}` — 코어 종목이면 승인 풀(`config/photo_pool.yaml`)에서 그
       종목·업종 사진을 날짜로 돌려 고릅니다. 동적 편입 종목에는 붙이지 않습니다
       (풀 규칙). 맞는 사진이 없으면 사진 없이 가고 이유를 찍습니다.

    돌려주는 값은 이 글에서 이미 쓴 풀 사진 id — 인사이트 스토리가 같은 사진을
    다시 쓰지 않게 합니다.
    """
    used: set[str] = set(exclude_ids or ())
    for index, section in enumerate(narrative or [], start=1):
        spec = section.get("photo")
        if not isinstance(spec, dict):
            continue
        if str(spec.get("url", "")).startswith("http"):
            print(f"[안내] 본문 {index} 사진: 루틴이 고른 {spec['url']}")
            continue
        section["photo"] = None
        ticker = str(spec.get("ticker") or "")
        entry = (price_data.get("watchlist") or {}).get(ticker)
        if not entry:
            print(f"[안내] 본문 {index} 사진 없이 갑니다 — {ticker!r}는 그날 시세에 없습니다.")
            continue
        entry = {**entry, "ticker": entry.get("ticker") or ticker}
        try:
            photo = photo_pool.pick(entry, date_str, exclude=used)
        except photo_pool.PhotoPoolError as error:
            print(f"[경고] 사진 풀을 읽지 못해 사진 없이 갑니다: {error}")
            photo = None
        if photo:
            used.add(photo["id"])
            section["photo"] = _pool_image(photo, upload)
            print(f"[안내] 본문 {index} 사진: 풀 {photo['id']} ({photo.get('seen', '')[:40]})")
        else:
            print(f"[안내] 본문 {index} 사진 없이 갑니다 — '{entry.get('name')}'에 맞는 풀 사진이 "
                  "없습니다(동적 편입 종목에는 붙이지 않습니다).")
    return used


def _share_section_photos(ko_narrative: list, en_narrative: list, price_data: dict, date_str: str,
                          upload: bool = True, exclude_ids: set[str] | None = None) -> None:
    """영어판 본문 사진. 절 수가 같으면 같은 절에 한국어판 사진을 그대로 쓴다(같은 날 같은 이야기).

    그 복사로 채워지지 않은 영어 명세(`{"ticker": ...}`)는 한국어판과 같은 규칙으로 고른다(2026-09-26).
    전에는 절 수가 다르면 복사를 통째로 건너뛰어 명세가 그대로 남았고, 템플릿이 `<img src="">`를 찍었다 —
    us 9/14는 한국어 10절·영어 9절이라 영어판 MU 절의 사진 자리가 비었다. 풀은 날짜와 제외 목록으로
    고르므로 같은 종목이면 한국어판과 같은 사진이 나온다. 맞는 사진이 없으면 photo를 지운다.
    """
    if len(en_narrative) == len(ko_narrative):
        for ko_section, en_section in zip(ko_narrative, en_narrative):
            if ko_section.get("photo"):
                en_section["photo"] = ko_section["photo"]
    pending = [s for s in en_narrative if isinstance(s.get("photo"), dict) and not s["photo"].get("url")]
    if pending:
        _attach_section_photos(pending, price_data, date_str, upload=upload, exclude_ids=exclude_ids)


def _count_visuals(ko: dict) -> tuple[int, int, int]:
    graphics = sum(1 for s in ko.get("narrative") or [] if (s.get("graphic") or {}).get("url"))
    photos = sum(1 for s in ko.get("narrative") or [] if (s.get("photo") or {}).get("url"))
    stories = sum(1 for s in (ko.get("insight_section") or {}).get("stories") or []
                  if (s.get("image") or {}).get("url"))
    return graphics, photos, stories


def _attach_section_graphics(doc_section: list, price_data: dict, market: str,
                             date_str: str, previous: dict | None,
                             upload: bool = True, lang: str = "ko") -> None:
    """본문 절에 지정된 데이터 그래픽을 만들고, `upload`면 사이트에 올려 URL을 채웁니다.

    사진과 달리 이 그림은 그날 시세에서 그리므로 숫자가 어긋날 수 없습니다.
    업로드에 실패하면 그림 없이 글이 나갑니다 — 그림 하나가 발행을 막으면 안 됩니다.

    `upload=False`(렌더 전용 확인)면 미디어 라이브러리에 쓰지 않고 로컬 파일
    경로를 그대로 `url`에 넣는다 — `output/`에 결과 HTML과 PNG가 같이 있으므로
    브라우저로 열어 보면 그대로 뜬다. 2026-09-06에 이 구분이 없어서 렌더
    확인만 하려다 실제로 미디어 라이브러리에 업로드해버린 적이 있다.
    """
    for index, section in enumerate(doc_section or [], start=1):
        spec = section.get("graphic")
        if not isinstance(spec, dict) or not spec.get("kind"):
            continue
        kind = spec["kind"]
        try:
            source, options = data_graphics.graphic_inputs(spec, price_data, previous)
            suffix = "_en" if lang == "en" else ""
            local = OUTPUT_DIR / f"{market}_{date_str}_{index}_{kind}{suffix}.png"
            data_graphics.build(kind, source, local, lang=lang, **options)
            if not upload:
                section["graphic"] = {"url": str(local), "alt": spec.get("title", ""), "kind": kind}
                print(f"[안내] 본문 그래픽(업로드 안 함): {kind} -> {local}")
                continue
            url = publish_wordpress.upload_image_url(
                {"local_path": str(local), "alt": spec.get("title", ""),
                 "caption": ("Data graphic built from this article's closing prices." if lang == "en"
                             else "이 글의 시세로 만든 데이터 그래픽입니다.")}
            )
            if url:
                section["graphic"] = {"url": url, "alt": spec.get("title", ""), "kind": kind}
                print(f"[안내] 본문 그래픽: {kind} -> {url}")
            else:
                print(f"[경고] 본문 그래픽 업로드 실패 — {kind}: 그림을 빼고 발행합니다")
                section.pop("graphic", None)
        except Exception as exc:  # noqa: BLE001
            # 관문 뒤의 실패는 아무도 모른다(감사 F-110) — '[경고]'로 찍어 발행 워크플로가 운영 대화로 보낸다
            print(f"[경고] 본문 그래픽 생략 — {kind}: {exc!r}")
            section.pop("graphic", None)


def _previous_price_data(market: str, date_str: str) -> dict | None:
    """전 거래일 시세 파일(이틀 비교 그래픽용)."""
    files = sorted(
        p for p in (ROOT / "data").glob(f"price_{market}_*.json") if p.stem < f"price_{market}_{date_str}"
    )
    if not files:
        return None
    return json.loads(files[-1].read_text(encoding="utf-8"))


GUIDE_LINKS = 3
_GUIDE_TAG_TAIL = re.compile(r"\s+(stock|stocks)$")


def _guide_candidates(en: dict) -> list[dict]:
    """영어 시황 본문에 걸리는 영어 가이드를 점수순으로(2026-09-26).

    영어 시황은 매일 새로 크롤링되는 글이고, 검색어로 순위를 다투는 것은 가이드다 — 시황에서 가이드로
    링크를 보내야 가이드가 힘을 받는다. 그전에는 시황에서 가이드로 가는 링크가 0개였다(9/26 실측).
    가이드 원고의 `tags`(검색어)가 시황 본문에 나오면 점수를 준다. 여러 가이드에 흔한 꼬리표(KOSPI·
    Korea Exchange)는 가볍게 — 1/(그 꼬리표를 가진 가이드 수). 고르는 것까지만 하고 살아 있는지는 따로 본다.
    """
    guides: dict[str, dict] = {}
    for path in sorted((ROOT / "editorial" / "guides").glob("en_*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        slug = str(doc.get("slug") or "")
        if doc.get("lang") != "en" or not slug:
            continue
        tags = {_GUIDE_TAG_TAIL.sub("", str(t).strip().lower()) for t in doc.get("tags") or [] if str(t).strip()}
        entry = guides.setdefault(slug, {"slug": slug, "title": (doc.get("ko") or {}).get("title") or "", "tags": set()})
        entry["tags"] |= tags
    df: dict[str, int] = {}
    for g in guides.values():
        for tag in g["tags"]:
            df[tag] = df.get(tag, 0) + 1
    parts = [str(en.get("title") or "")]
    for section in en.get("narrative") or []:
        parts += [str(section.get("heading") or ""), str(section.get("body") or "")]
    text = " ".join(parts).lower()
    scored = []
    for g in guides.values():
        hits = [t for t in g["tags"] if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text)]
        score = sum(1 / df[t] for t in hits)
        if score > 0:
            scored.append((round(score, 4), g["slug"], g))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [g for _, _, g in scored]


def _guide_links(en: dict | None, limit: int = GUIDE_LINKS) -> list[dict]:
    """고른 가이드 가운데 **공개 상태로 살아 있는 것**만, 살아 있는 제목으로. 설정이 없거나 조회가 실패하면 빈 목록 —
    링크는 있으면 좋은 것이지 발행 조건이 아니다(`_previous_daily_post`와 같은 원칙). 못 찾은 수는 찍는다."""
    if not en or not publish_wordpress.is_configured():
        return []
    base = os.environ["WORDPRESS_URL"].rstrip("/")
    auth = (os.environ["WORDPRESS_USERNAME"], os.environ["WORDPRESS_APP_PASSWORD"])
    out, missed = [], 0
    for guide in _guide_candidates(en):
        if len(out) >= limit:
            break
        try:
            post = publish_wordpress._find_existing_post_by_slug(base, auth, guide["slug"])
        except Exception as exc:  # noqa: BLE001 - 링크 하나 때문에 발행을 막지 않음
            print(f"[안내] 가이드 링크 조회 실패({guide['slug']}): {exc!r}", file=sys.stderr)
            missed += 1
            continue
        if not post or post.get("status") != "publish":
            missed += 1
            continue
        title = html_lib.unescape(post["title"]["rendered"]).strip() or guide["title"]
        out.append({"title": title, "url": post["link"]})
    print(f"[안내] 영어 가이드 링크 {len(out)}개" + (f" (못 찾은 것 {missed}개)" if missed else ""))
    return out


def _previous_daily_post(market: str, date_str: str, lang: str) -> dict | None:
    """전 거래일 같은 시장·같은 언어 시황 글을 찾습니다(내부 링크용, 2026-09-06 추가).

    벤치마크(재테크농부)는 이전 글로 내부 링크를 99% 걸지만 시황 자동 발행
    경로는 0%였다. 날짜는 이 시장의 실제 전 거래일 시세 파일명에서 가져온다 —
    주말·공휴일을 건너뛴 진짜 전 거래일이라야 slug가 실제로 존재한다.
    자동 공개 경로이므로 조회가 실패하거나(네트워크, 설정 없음) 그날 글이
    없거나(첫 글, 이전 발행 실패) 아직 초안이면 조용히 None을 돌려주고
    발행을 막지 않는다 — 관련 글 링크는 있으면 좋은 것이지 필수 조건이 아니다.
    """
    files = sorted(
        p for p in (ROOT / "data").glob(f"price_{market}_*.json")
        if p.stem < f"price_{market}_{date_str}"
    )
    if not files:
        return None
    prev_date = files[-1].stem.removeprefix(f"price_{market}_")
    if not publish_wordpress.is_configured():
        return None
    try:
        base = os.environ["WORDPRESS_URL"].rstrip("/")
        auth = (os.environ["WORDPRESS_USERNAME"], os.environ["WORDPRESS_APP_PASSWORD"])
        slug = f"editorial-{market}-{prev_date}-{lang}"
        post = publish_wordpress._find_existing_post_by_slug(base, auth, slug)
        if not post or post.get("status") != "publish":
            return None
        # rendered는 이미 HTML 이스케이프된 제목(We&#8217;re) — 템플릿이 한 번 더 이스케이프하면 화면에 글자 그대로 나온다(2026-09-27 전수 점검)
        return {"title": html_lib.unescape(post["title"]["rendered"]).strip(), "url": post["link"]}
    except Exception as exc:  # noqa: BLE001 - 링크 하나 때문에 발행을 막지 않음
        print(f"[안내] 이전 글 링크 조회 실패, 링크 없이 계속합니다: {exc!r}", file=sys.stderr)
        return None


# 한국어 시황을 워드프레스에도 올릴 것인가 (2026-09-16, 사용자 지시로 다시 켬).
#
# 2026-09-15에 껐다가 하루 만에 되돌렸다. 끄고 보니 본진에만 있던 것들(`outlook`·
# `insight_section`·`sources`)이 **아무 데도 실리지 않았다** — 네이버로 옮기는 코드가
# 처음부터 그 셋을 집어 가지 않았는데, 본진이 공개였을 때는 거기서 읽혀 손해가 안 보였다.
# 한국어 시황은 본진에 비공개로 올렸다(2026-09-16~2026-09-25).
#
# **상태는 `private`다.** 글·주소·분류는 그대로 남지만 사이트맵·목록·피드·익명 접근에서
# 빠지므로, 네이버에 같은 글이 전문으로 올라가도 두 곳에 공개된 상태가 되지 않는다.
# 되돌리려면 KO_DAILY_STATUS를 "publish"로 바꾼다.
#
# 2026-09-26부터는 **아예 올리지 않는다**(사장님 결정). 비공개로 둔 이유(9/16: 네이버 사본이 전망·인사이트·출처를 빠뜨려 본진이 유일한 보관처였다)는
# 네이버가 원고를 빠짐없이 옮기게 되면서(test_naver_completeness·naver_audit) 사라졌다. 한국어 그림도 올리지 않는다 —
# 다만 본문·인사이트 **사진**은 영어판이 같은 것을 쓰므로 그대로 올린다. 되돌리려면 True로.
KO_DAILY_TO_WORDPRESS = False
# 영어 시황도 2026-11-27부터 본진에 올리지 않는다(사장님 결정). 10/14부터 검색 제외(noindex·사이트맵 제외)라 구글 유입이 없었고,
# 날마다 그림 20여 장이 서버에 쌓였다(그날 정사각 썸네일 업로드가 서버 500으로 실패). 원고·검사·렌더는 그대로 한다 —
# 워드프레스에 쓰는 일(그림·사진·글)만 하지 않는다. 되돌리려면 True로(check_publication·site_audit도 이 값을 본다).
EN_DAILY_TO_WORDPRESS = False
# 본진 영어 시황의 분류(2026-09-27). Daily(121) 아래 하위 분류로 시장을 나눠
# 목록 이름표가 한국장(초록)·미국장(주황)·가이드(파랑) 세 색이 된다. Daily는 그대로 붙인다 — /daily/ 목록·탭·
# 색인 요청 순서가 121을 읽는다. 숫자 id라 이름 검색·생성을 하지 않는다.
DAILY_CATEGORY_ID = 121
MARKET_CATEGORY_IDS = {"kr": 684, "us": 685}   # Korea Close · Wall Street Close
KO_DAILY_STATUS = "private"


def fact_blockers(doc: dict) -> list[str]:
    """시황 원고의 숫자 검사 중 **막는 것** 전부(2026-10-06) — 발행 단계와 네이버 게시 직전 검사(`scripts.pre_post_check`)가 같이 쓴다.

    원고 속 시세 사본이 커밋된 시세 파일과 같은지, 그날 종가 수준(지수·금·원유·VIX·금리·환율), 등락률·방향·주인공(`validate`).
    검수 없이 공개되는 경로에서 틀린 숫자는 글이 없는 것보다 나쁘다."""
    price_data, ko, en = doc["price_data"], doc["ko"], doc.get("en")
    problems = [f"시세 사본: {p}" for p in editorial_facts.copy_issues(price_data, doc["market"])]
    problems += [f"종가 수준({lang}): {p}" for lang, part in (("ko", ko), ("en", en)) if part
                 for p in editorial_facts.level_issues(part, price_data, lang)]
    for lang, part in (("ko", ko), ("en", en)):
        if part:
            checked = editorial_facts.with_review(part, doc) if lang == "ko" else part
            problems += [f"등락률({lang}): {p}" for p in editorial_facts.collect_issues(checked, price_data, lang=lang)]
    return problems


def ko_daily_status(publish_live: bool) -> str:
    """한국어 시황이 워드프레스에서 가질 상태. 수동 실행은 종전대로 임시저장이다."""
    return KO_DAILY_STATUS if publish_live else "draft"


def publish(path: Path, publish_live: bool = False, render_only: bool = False, only_en: bool = False) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    doc = json.loads(path.read_text(encoding="utf-8"))
    # 기준표(feature) 원고는 스키마가 다릅니다 — 그날 시세가 아니라 밸류에이션·
    # 일정을 다루므로 market·price_data가 없습니다. **`doc["market"]`을 읽기 전에**
    # 걸러야 KeyError로 죽지 않습니다(워크플로 트리거도 좁혀 뒀지만, 수동 실행에서
    # 경로를 직접 넘길 수 있어 여기도 막습니다).
    if doc.get("kind") == "feature" or "price_data" not in doc:
        print(f"[안내] {path.name}은 기준표 원고입니다 — 이 워크플로가 발행하지 않습니다. "
              f"docs/feature-style.md 참조.")
        return
    market = doc["market"]
    date_str = doc["date"]
    price_data = doc["price_data"]
    ko = doc["ko"]
    en = doc.get("en")
    if not (KO_DAILY_TO_WORDPRESS or EN_DAILY_TO_WORDPRESS) and not render_only:
        print("본진 매일 시황: 한국어·영어 모두 워드프레스에 올리지 않는 설정입니다 — 검사와 렌더만 하고 끝냅니다.")
        render_only = True

    # 문체·제목·구조 검사는 여기서 **경고**로만 남깁니다(2026-09-08). 이 검사들은 루틴이 커밋 전에
    # `python -m src.editorial_gate <원고>`로 통과시키는 것이고, 발행 단계는 놓친 것을
    # 로그에 남길 뿐 글을 막지 않습니다 — 제목이 아쉬운 글과 그날 글이 없는 것은
    # 무게가 다릅니다. 전에는 여기서 예외로 멈췄고(2026-09-04~09-08), 그러면 루틴이
    # 이미 끝난 뒤라 아무도 고치지 못한 채 그날 글만 빠졌습니다.
    warnings = _style_warnings(ko, en, price_data, doc=doc)
    for line in warnings:
        print(f"[경고] 문체·제목·구조: {line}")
    if warnings:
        print(f"[경고] 위 {len(warnings)}건은 루틴이 editorial_gate를 통과시키지 않고 커밋한 것입니다. "
              "발행은 계속합니다.")
    else:
        print("한국어 편집 기준·제목·구조 검사 통과")
    # 원고의 숫자를 시세와 대조합니다. 이것은 그대로 막습니다 — 검수 없이 공개되는
    # 경로에서 틀린 숫자는 글이 없는 것보다 나쁩니다.
    blockers = fact_blockers(doc)
    if blockers:
        raise ValueError(f"숫자 검사 실패 {len(blockers)}건 — 발행하지 않습니다: " + " / ".join(blockers[:10]))
    for line in editorial_facts.internal_name_issues(doc):
        print(f"[경고] 내부 이름: {line}")
    for lang, part in (("ko", ko), ("en", en)):   # 표현 문제는 경고만(관문이 막는다)
        if part:
            for line in (editorial_facts.judgment_word_issues(part, price_data, lang)
                         + editorial_facts.yield_change_issues(part, price_data, lang)):
                print(f"[경고] 표현({lang}): {line}")
    print("시세 대조 검사 통과" + (" (한국어·영어)" if en else " (한국어)"))

    # 본문 데이터 그래픽 (한국어판). 그날 시세로 그리므로 숫자가 어긋날 수 없습니다.
    # render_only일 때는 로컬 파일만 만들고 미디어 라이브러리에는 올리지 않는다.
    if publish_wordpress.is_configured():
        _attach_section_graphics(
            ko.get("narrative"), price_data, market, date_str,
            _previous_price_data(market, date_str),
            upload=not render_only and KO_DAILY_TO_WORDPRESS,   # 한국어판을 안 올리면 그 그림도 안 올린다
        )
        # 영어판 그림(2026-09-26). 전에는 한국어판만 그려, 영어 글 절의 graphic에는 명세만 남아 템플릿이
        # `<img src="">`를 찍었다 — 9/9부터 영어 시황 24편의 그림 자리가 전부 비었다. 영어 명세(글자는 영어)를
        # 영어 모드로 그린다. 명세가 없거나 그리기에 실패한 절은 graphic을 지워 빈 그림이 나가지 않는다.
        if en and en.get("narrative"):
            _attach_section_graphics(
                en.get("narrative"), price_data, market, date_str,
                _previous_price_data(market, date_str),
                upload=not render_only and EN_DAILY_TO_WORDPRESS, lang="en",
            )

    # 인사이트 스토리 사진. 한국어판에서 찾은 사진을 영어판이 그대로 쓰도록
    # 순서를 맞춰 재사용합니다(같은 소재에 다른 사진이 붙지 않게, 그리고
    # Unsplash 호출을 두 배로 늘리지 않게).
    # 표지가 풀 사진을 쓰는 날은 그 사진을 본문에서 다시 쓰지 않습니다.
    cover_photo = featured_image.cover_photo(price_data, ko, date_str, market)
    used_photos = _attach_section_photos(
        ko.get("narrative"), price_data, date_str,
        upload=not render_only,
        exclude_ids={cover_photo["id"]} if cover_photo else None,
    )
    if en and en.get("narrative"):
        _share_section_photos(ko.get("narrative") or [], en["narrative"], price_data, date_str,
                              upload=not render_only,
                              exclude_ids={cover_photo["id"]} if cover_photo else None)
    ko["insight_section"] = _attach_story_images(
        ko.get("insight_section"), price_data, date_str,
        upload=not render_only,
        exclude_ids=used_photos or None,
    )
    graphics_n, photos_n, stories_n = _count_visuals(ko)
    visuals = graphics_n + photos_n + stories_n
    print(f"[안내] 시각자료 {visuals}개 — 본문 그래픽 {graphics_n}, 본문 사진 {photos_n}, "
          f"인사이트 사진 {stories_n} (표지 제외). 벤치마크 중앙값은 10개입니다.")
    if visuals < 5:
        if render_only and not publish_wordpress.is_configured():
            # 샌드박스(WORDPRESS_* 없음)의 render-only는 그래픽을 붙이지 않으므로 이 수는 늘 작다 — 2026-09-25 감사에서
            # 시황 루틴 8건 전부가 이 경고를 해석하려고 코드를 3~5턴씩 읽었다. 시각자료 수의 기준은 관문(editorial_gate)이 센 값이다.
            print("[안내] WORDPRESS_* 미설정 render-only는 본문 그래픽을 붙이지 않으므로 이 수는 정상입니다 — "
                  "시각자료 수는 editorial_gate가 센 값이 기준입니다.")
        else:
            print("[경고] 시각자료가 5개 미만입니다. 루틴이 editorial_gate를 통과시키지 않았습니다.")
    if en and en.get("insight_section") and ko.get("insight_section"):
        ko_images = [s.get("image") for s in ko["insight_section"].get("stories", [])]
        en_stories = []
        for index, story in enumerate(en["insight_section"].get("stories", [])):
            story = dict(story)
            story["image"] = ko_images[index] if index < len(ko_images) else None
            en_stories.append(story)
        en["insight_section"] = {**en["insight_section"], "stories": en_stories}

    market_label_en = "Korea Market Close" if market == "kr" else "U.S. Market Close"
    related_ko = _previous_daily_post(market, date_str, "ko")
    html_ko = render_html.render(
        market, date_str, price_data, ko,
        related=[related_ko] if related_ko else None,
    )
    OUTPUT_DIR.mkdir(exist_ok=True)
    (OUTPUT_DIR / f"{market}_{date_str}_editorial.html").write_text(html_ko, encoding="utf-8")

    html_en = None
    if en:
        related_en = _previous_daily_post(market, date_str, "en")
        html_en = render_html.render(
            market, date_str, price_data, en, lang="en", market_label=market_label_en,
            related=[related_en] if related_en else None,
            guides=_guide_links(en),
        )
        (OUTPUT_DIR / f"{market}_{date_str}_editorial_en.html").write_text(
            html_en, encoding="utf-8"
        )

    # 대표 이미지는 실제 마감 수치로 생성합니다. 검수되지 않은 사진 검색 결과를
    # 예약 경로에 쓰지 않는다는 CLAUDE.md 원칙을 그대로 따릅니다.
    # 업로드 여부와 무관하게 만들어 둡니다 — 자격증명 없이 돌려도 결과물을
    # 눈으로 확인할 수 있어야 하기 때문입니다.
    # 언어마다 따로 만듭니다. 영어 글에 한글 종목명이 박힌 그림이 붙으면 읽는
    # 사람이 무슨 종목인지 알 수 없습니다. 레이아웃은 두 언어가 같습니다 —
    # 같은 날 같은 이야기이므로 한국어 원고 하나로 정합니다.
    image_meta = None
    image_meta_en = None
    try:
        # 원고를 함께 넘깁니다 — 제목이 종목 하나를 부르면 그 종목을 대문에
        # 크게 세우고, 여럿을 부르거나 지수가 주인공인 날이면 상위 셋을
        # 나열합니다(featured_image.choose_layout).
        image_meta = featured_image.create(
            market, date_str, price_data,
            OUTPUT_DIR / f"{market}_{date_str}_editorial.png", ko,
        )
        print(f"대표 이미지 생성: {image_meta['local_path']}")
        if en:
            image_meta_en = featured_image.create(
                market, date_str, price_data,
                OUTPUT_DIR / f"{market}_{date_str}_editorial_en.png", ko, lang="en",
            )
            print(f"대표 이미지(영어) 생성: {image_meta_en['local_path']}")
    except Exception as exc:  # noqa: BLE001 - 이미지 실패로 발행을 막지 않음
        print(f"[경고] 대표 이미지 생성 실패, 이미지 없이 계속합니다: {exc!r}")
    # 본진 목록용 정사각 썸네일(2026-09-27) — 같은 그날 판단(레이아웃·주인공·사진)으로 그린다.
    square_en = None
    if en:
        try:
            square_en = featured_image.create_square(
                market, date_str, price_data, OUTPUT_DIR / f"{market}_{date_str}_square_en.png", ko, lang="en")
            print(f"정사각 썸네일(영어) 생성: {square_en['local_path']} ({square_en['layout']})")
        except Exception as exc:  # noqa: BLE001 - 썸네일 실패로 발행을 막지 않음(목록은 가로 표지를 틀 안에 넣어 보여 준다)
            print(f"[정사각 썸네일 실패] 생성하지 못했습니다: {exc!r}")

    if not publish_wordpress.is_configured():
        # **이 경로는 `editorial_publish.yml`이 자동으로 돌립니다.** 조용히
        # 돌아가면 워크플로가 초록 체크로 끝나고 사이트에는 아무것도 없습니다 —
        # 2026-09-03 아침에 실제로 그렇게 됐고, 알아챈 것은 사람이 사이트를
        # 열어봤기 때문이었습니다. 빨간 X로 끝나야 메일이 옵니다.
        #
        # 손으로 렌더만 해 보고 싶을 때는 `--render-only`를 쓰십시오.
        if render_only:
            print("WORDPRESS_* 환경변수가 없습니다. 렌더링만 하고 끝냅니다.")
            return
        raise publish_wordpress.WordPressPublishError(
            "WORDPRESS_* 환경변수가 없어 발행하지 못했습니다. 자동 실행이라면 "
            "저장소 시크릿(WORDPRESS_URL·WORDPRESS_USERNAME·WORDPRESS_APP_PASSWORD)을 "
            "확인하십시오. 렌더된 HTML은 output/에 있습니다.")

    if render_only:
        # 워드프레스 설정이 있어도 여기서 멈춘다 — 위 그래픽은 이미 업로드 없이
        # 로컬로만 만들었고(upload=not render_only), html_ko/html_en도 이미
        # output/에 썼다. 아래 publish_draft는 실제 글 발행/미디어 업로드를
        # 하므로 호출 자체를 건너뛴다. 2026-09-06 전에는 이 분기가 없어서
        # `--render-only`가 워드프레스 설정이 있으면 이름과 달리 실제로
        # 그래픽을 올리고, 새 날짜면 글까지 만들었다.
        print("--render-only: 워드프레스에 쓰지 않고 렌더 결과만 output/에 남깁니다.")
        return

    status = "publish" if publish_live else "draft"
    # 영어판을 먼저 올린다 (2026-09-09, 사용자 승인). 홈·전체 목록의 맨 위 큰 자리(히어로)는
    # 가장 최근 글인데, 한국어판 몇 초 뒤에 나가던 영어판이 그 자리를 차지했다(2026-09-08
    # 실측: /all/ 히어로가 "Daewoo E&C jumps 8.47%…"). 영어판이 먼저 나가면 한국어판이
    # 늘 최신 글이 된다. 두 발행은 서로의 결과를 쓰지 않아 순서만 바꿨다.
    if en and EN_DAILY_TO_WORDPRESS:
        en_result = publish_wordpress.publish_draft(
            en["title"],
            html_en,
            lang="en",
            excerpt=_excerpt(en, lead=_seo_lead(market, date_str, "en")),
            tags=_EN_TAGS,
            category=[DAILY_CATEGORY_ID, MARKET_CATEGORY_IDS[market]],   # Daily + Korea Close/Wall Street Close(2026-09-27)
            image=image_meta_en,
            slug=f"editorial-{market}-{date_str}-en",
            focus_keyword="Kospi close" if market == "kr" else "US stocks close",
            status=status,
            post_id=(doc.get("wp_post_ids") or {}).get("en"),
        )
        print(f"영어 {status}: id={en_result.get('id')} {en_result.get('link','')}")
        if square_en and en_result.get("id"):
            try:
                media = publish_wordpress.set_square_thumb(en_result["id"], square_en)
                print(f"정사각 썸네일: 미디어 {media}")
            except Exception as exc:  # noqa: BLE001 - 알림과 같은 곁가지 — 크게 찍고 발행은 계속
                print(f"[정사각 썸네일 실패] 글 {en_result.get('id')}: {exc}")
        if publish_live:
            publish_wordpress.verify_published(en_result["id"], en["title"])
            if status == "publish" and en_result.get("link"):
                from src import indexnow   # 빙에 새 글을 바로 알린다(2026-09-28) — 실패해도 발행은 성공
                indexnow.submit([en_result["link"]])

    if only_en:
        # 영어판만 다시 올린다(2026-09-26) — 9/9~9/25 영어 시황 24편에 그림을 채울 때 한국어 비공개 글은 건드리지 않으려고.
        print("--only-en: 한국어판은 건드리지 않습니다.")
        return

    if not KO_DAILY_TO_WORDPRESS:
        print("한국어: 워드프레스에 올리지 않습니다(KO_DAILY_TO_WORDPRESS가 꺼져 있습니다).")
        print(f"상태: {status} (영어만 워드프레스)")
        return

    ko_status = ko_daily_status(publish_live)
    ko_result = publish_wordpress.publish_draft(
        ko["title"],
        html_ko,
        excerpt=_excerpt(ko, lead=_seo_lead(market, date_str)),
        tags=post_tags.build_tags(doc),   # 글에서 뽑은 태그(src/post_tags.py, 2026-09-12) — 전에는 셋이 매일 같았다
        category="Daily",
        image=image_meta,
        slug=f"editorial-{market}-{date_str}-ko",
        focus_keyword="코스피 마감 시황" if market == "kr" else "뉴욕증시 마감",
        status=ko_status,
        post_id=(doc.get("wp_post_ids") or {}).get("ko"),   # 옛 글 재작성: 글 번호로 덮어쓴다
    )
    print(f"한국어 {ko_status}: id={ko_result.get('id')} {ko_result.get('link','')}")
    if publish_live:
        publish_wordpress.verify_published(ko_result["id"], ko["title"], expected_status=ko_status)
        if ko_status == "publish":
            # 텔레그램 채널 알림(2026-09-12, 홍보 1번) — 한국어 글만, 다시 올린 글은 notify_post가 거른다.
            # 비공개 글에는 보내지 않는다(2026-09-16): 그 주소는 독자에게 404다. 알림은 맥의
            # 동기화가 네이버에 올린 뒤 네이버 주소로 보낸다(scripts/notify_naver_post.py).
            from src import notify_telegram, notify_threads
            notify_telegram.notify_post(os.environ["WORDPRESS_URL"].rstrip("/"), ko_result["id"], ko["title"], doc)
            notify_threads.notify_post(os.environ["WORDPRESS_URL"].rstrip("/"), ko_result["id"], ko["title"], doc)

    print(
        f"상태: 영어 {status} · 한국어 {ko_status}"
        + (" (바로 반영)" if publish_live else " (검수 후 공개 전환)")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="커밋된 편집 원고를 워드프레스에 올립니다")
    # 한 번의 푸시에 한국장·미국장 원고가 함께 들어올 수 있어 경로를 여러 개
    # 받습니다. 하나만 받던 시절에는 나머지가 조용히 발행되지 않았습니다.
    parser.add_argument(
        "paths",
        nargs="*",
        help="editorial/*.json 경로 (생략하면 가장 최근 거래일 파일 하나)",
    )
    parser.add_argument(
        "--publish-live",
        action="store_true",
        help="임시저장이 아니라 바로 공개 상태로 올립니다 (원고 커밋 자동 실행 전용).",
    )
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="워드프레스 설정이 없어도 HTML만 만들고 조용히 끝냅니다. "
             "**자동 실행에는 붙이지 마십시오** — 설정 누락이 성공으로 보입니다.",
    )
    parser.add_argument(
        "--only-en",
        action="store_true",
        help="영어판만 올리고 한국어판은 건드리지 않습니다 (지난 영어 글 고치기용).",
    )
    args = parser.parse_args()
    if args.render_only:
        from src.publish_feature import blank_wordpress   # 그림만 — 접속 정보를 스스로 비운다(2026-12-14)
        blank_wordpress()

    if args.paths:
        paths = [Path(p) for p in args.paths]
    else:
        latest = _latest_editorial()
        paths = [latest] if latest else []
    if not paths:
        sys.exit("발행할 원고 파일이 없습니다 (editorial/*.json).")

    # 하나라도 없는 경로가 있으면 아무것도 올리기 전에 멈춥니다.
    missing = [p for p in paths if not p.exists()]
    if missing:
        sys.exit("원고 파일이 없습니다: " + ", ".join(str(p) for p in missing))

    for path in paths:
        print(f"원고: {path}")
        publish(path, publish_live=args.publish_live, render_only=args.render_only, only_en=args.only_en)


if __name__ == "__main__":
    main()
