"""시황 원고의 **커밋 전 관문**. 루틴은 이것이 "통과"를 찍은 뒤에만 커밋합니다.

왜 생겼는가 (2026-09-08)
------------------------
제목·소제목 지적을 사용자가 세 번(9/4·9/6·9/8) 했다. 규칙은 문서에 있었고 발행
단계에 검사도 있었는데, 발행 단계의 검사는 **루틴이 이미 끝난 뒤**에 돈다. 걸리면
아무도 못 고친 채 그날 글만 빠지고, 안 걸리면 아쉬운 제목이 그대로 나갔다. 그래서
발행을 멈추게 하지 않고, 처음부터 제목을 제대로 쓰게 한다.

이 관문은 루틴이 **원고를 쓴 직후, 커밋하기 전에** 돌리는 것이다. 걸리면 고치고
다시 돌린다. 발행 단계(`publish_editorial`)는 같은 검사를 경고로만 남기고 글을
막지 않는다(숫자 대조만 막는다).

무엇을 보는가
-------------
1. 문체 — `editorial_quality.collect_issues` (어색한 표현, 지어낸 말)
2. 제목·소제목 — `editorial_title.collect_issues(kind="시황")` (모든 글 공통 규칙: 후킹 장치,
   등락률 둘 이상 금지, 6절 이상, 소제목 32자 이하, 소제목에 이름 거는 종목 셋까지)
3. 판단·어제·초보자 — `editorial_judgment` (Fermata's Take 세 문장 + 확인 지점, 어제 판정,
   초보자 설명, 포지션 화법 금지, 증권사·기관 견해 한 건, 최근 다섯 편과 같은 문장 금지)
4. 인사이트 — `editorial_insight` (본문 숫자를 다시 옮긴 편, 앞 두 주와 같은 이야기 — 2026-12-17)
4. 숫자 — `editorial_facts` (원고의 등락률이 시세와 맞는지, 1위 종목을 다뤘는지)
5. 영어판 문체 — `editorial_quality_en`
6. 시각자료 — 본문 `graphic`을 실제로 그려 보고(틀린 티커·없는 이력은 여기서 드러남),
   `photo`가 승인 풀에 있는지 보고, 합계가 최소 개수 이상인지 센다.
   그린 그림은 `output/gate/<market>_<date>/`에 남기고, 표지와 함께 `sheets/`에 모음판으로 이어 붙인다 —
   **루틴은 모음판만 `Read`로 본다**(2026-09-25, 낱장 11턴 → 서너 턴).

    python -m src.editorial_gate editorial/kr_2026-09-08.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

from src import (
    contact_sheet,
    data_graphics,
    editorial_facts,
    editorial_insight,
    editorial_judgment,
    editorial_quality,
    editorial_quality_en,
    editorial_title,
    evidence_check,
    feature_checks,
    featured_image,
    graphic_checks,
    photo_pool,
    title_feed,
)

ROOT = Path(__file__).resolve().parent.parent
GATE_DIR = ROOT / "output" / "gate"

# 표지를 뺀 본문 시각자료(그래픽 + 사진 + 인사이트 사진) 최소 개수. 벤치마크 최근
# 104편의 편당 이미지는 중앙값 10(p25 6). 우리 9/8 글은 4였다. 다섯은 하한이지 목표가
# 아니다 — 지수·주인공 종목 3개월 흐름, 숫자 카드, 업종, 종목 목록, 수급, 사진을
# 그날 이야기에 맞게 고르면 저절로 넘는다.
MIN_VISUALS = 5



def _save_photo(render_dir: Path, index: int, *, url: str = "", local: Path | None = None,
                issues: list[str], label: str = "photo") -> None:
    """본문 사진을 `NN-photo.<확장자>`로 남긴다 — NN은 **절 번호**(그래픽과 같은 규칙).

    네이버로 옮기는 코드(`scripts/naver_post.py`)가 이 폴더만 보기 때문에, 여기에 파일이
    없으면 사진은 네이버에 한 장도 가지 않는다. 2026-09-16까지 실제로 그랬다.
    실패는 **세어서 목록에 남긴다** — 조용히 삼키면 "사진 없음"과 "사진 못 받음"이 같아진다.
    """
    try:
        if local is not None:
            data, suffix = Path(local).read_bytes(), Path(local).suffix or ".jpg"
        else:
            response = requests.get(url, timeout=60, headers={"User-Agent": "fermata/1.0"},
                                    params={"w": 1200, "q": 80} if "unsplash" in url else None)
            response.raise_for_status()
            kind = response.headers.get("content-type", "")
            if not kind.startswith("image/"):
                raise ValueError(f"이미지가 아닙니다 ({kind or '형식 불명'})")
            data = response.content
            suffix = ".png" if "png" in kind else ".jpg"
        (render_dir / f"{index:02d}-{label}{suffix}").write_bytes(data)
    except Exception as exc:  # noqa: BLE001 - 종류가 무엇이든 목록에 남긴다
        issues.append(f"사진({label} {index}) — 파일로 남기지 못했습니다: {exc}")


def _previous_price_data(market: str, date_str: str) -> dict | None:
    files = sorted(
        p for p in (ROOT / "data").glob(f"price_{market}_*.json")
        if p.stem < f"price_{market}_{date_str}"
    )
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None


def _heading_lines(ko: dict) -> list[str]:
    lines = []
    for index, section in enumerate(ko.get("narrative") or [], start=1):
        heading = str(section.get("heading", "")).strip()
        bare = editorial_title._HEADING_NUMBER.sub("", heading)
        lines.append(f"  {index:>2}. {heading}  ({len(bare)}자)")
    return lines


def run(path: Path, min_visuals: int = MIN_VISUALS,
        render_dir: Path | None = None) -> tuple[list[str], list[str]]:
    """(문제 목록, 요약 줄) — 문제 목록이 비어 있으면 통과."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("kind") == "feature" or "price_data" not in doc:
        raise SystemExit("이 관문은 시황 원고용입니다. 기준표·프리뷰는 `python -m src.feature_gate`.")
    market, date_str = doc["market"], doc["date"]
    price_data = doc["price_data"]
    ko, en = doc["ko"], doc.get("en")
    issues: list[str] = []
    summary: list[str] = []

    issues += [f"문체 — {i}" for i in editorial_quality.collect_issues(ko)]
    notes: list[str] = []
    previous_docs = editorial_judgment.previous_manuscripts(market, date_str)
    # 제목 대조 목록은 같은 시장 다섯 편이 아니라 독자가 보는 한 줄이다(2026-09-18, `title_feed`) —
    # 목록별로 보다가 '은행주' 셋·'3년 2개월 만의 금리 인상' 둘이 나란히 나갔다. 문장 반복(repeat_issues)은 같은 시장.
    recent_titles = title_feed.feed_titles(doc, path)
    issues += [f"제목·소제목 — {i}" for i in editorial_title.collect_issues(
        ko, price_data, kind="시황", notes_out=notes, recent_titles=recent_titles)]
    summary += [f"(참고) {n}" for n in notes]
    j_issues, j_notes = editorial_judgment.collect_issues(
        doc, editorial_judgment.previous_manuscript(market, date_str), previous_docs)
    issues += [f"판단·어제·초보자 — {i}" for i in j_issues]
    summary += [f"(참고) {n}" for n in j_notes]
    # 네이버 전용 본문(2026-09-14부터). 시황이 본진 문장을 그대로 옮겨 21.9~40.9% 겹치고 있었다 —
    # 유사문서로 걸리면 네이버 통로가 통째로 막힌다. 여기서 막아 처음부터 다른 문장으로 쓰게 한다.
    issues += [f"네이버 — {i}" for i in feature_checks.naver_issues(doc)]
    issues += [f"시세 사본 — {i}" for i in editorial_facts.copy_issues(price_data, market)]
    issues += [f"목표주가 — {i}" for i in editorial_facts.target_phrase_issues(doc)]
    issues += [f"내부 이름 — {i}" for i in editorial_facts.internal_name_issues(doc)]
    # 인사이트가 새것인지(2026-12-17) — 본문 숫자를 다시 옮긴 편, 앞 두 주에 낸 같은 이야기를 막는다.
    issues += [f"인사이트 — {i}" for i in editorial_insight.overlap_issues(ko)]
    issues += [f"인사이트 — {i}" for i in editorial_insight.recurring_issues(
        ko, editorial_judgment.previous_manuscripts(market, date_str, count=editorial_insight.WINDOW))]
    issues += [f"근거 — {i}" for i in evidence_check.evidence_issues(doc, numbers=False)]   # 큰따옴표 인용의 출처 원문(2026-10-06)
    from src import unsplash_ping
    issues += [f"사진 — {i}" for i in unsplash_ping.missing_ids(doc)]   # Unsplash 사진은 번호와 함께(2026-10-06)
    for lang, part in (("ko", ko), ("en", en)):   # 값 수준·판단 낱말·금리 %p(2026-10-06, 감사 F-031·F-035)
        if part:
            issues += [f"숫자 수준({lang}) — {i}" for i in editorial_facts.level_issues(part, price_data, lang)]
            issues += [f"판단 낱말({lang}) — {i}" for i in editorial_facts.judgment_word_issues(part, price_data, lang)]
            issues += [f"금리 표기({lang}) — {i}" for i in editorial_facts.yield_change_issues(part, price_data, lang)]
    try:
        editorial_facts.validate(editorial_facts.with_review(ko, doc), price_data, lang="ko")
    except Exception as exc:  # noqa: BLE001 - 종류가 무엇이든 목록에 담는다
        issues.append(f"숫자(한국어) — {exc}")
    if en:
        try:
            editorial_quality_en.validate_generated(en)
        except Exception as exc:  # noqa: BLE001
            issues.append(f"영어 문체 — {exc}")
        try:
            editorial_facts.validate(en, price_data, lang="en")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"숫자(영어) — {exc}")

    # 시각자료: 실제로 그려 본다.
    render_dir = render_dir or (GATE_DIR / f"{market}_{date_str}")
    render_dir.mkdir(parents=True, exist_ok=True)
    graphics, photos, story_photos = 0, 0, 0
    rendered: list[str] = []
    watchlist = price_data.get("watchlist") or {}
    # 표지에 실제로 붙는 사진은 본문·인사이트에서 다시 쓰지 않는다(2026-09-26) — 네이버 표지도 같은 그림이다.
    cover = featured_image.cover_photo(price_data, ko, date_str, market)
    used: set[str] = {cover["id"]} if cover else set()
    for index, section in enumerate(ko.get("narrative") or [], start=1):
        spec = section.get("graphic")
        source = None
        if isinstance(spec, dict) and spec.get("kind"):
            try:
                source, options = data_graphics.graphic_inputs(spec, price_data, _previous_price_data(market, date_str))
            except ValueError as exc:       # 그림만 건너뛴다 — 같은 절의 사진 검사는 아래에서 계속한다
                issues.append(f"그래픽(본문 {index}, {spec['kind']}) — {exc}")
        if source is not None:
            kind = spec["kind"]
            allowed = {"movers_list": data_graphics.MOVERS_STYLES,
                       "stock_spotlight": data_graphics.SPOTLIGHT_STYLES}.get(kind)
            if allowed and options.get("style") and options["style"] not in allowed:
                # 발행 단계는 상황에 맞는 모양으로 대신 그리지만, 루틴은 여기서 고친다.
                issues.append(f"그래픽(본문 {index}, {kind}) — style {options['style']!r}은 없습니다. "
                              f"{', '.join(allowed)} 중 하나로 쓰세요(2026-09-09 사용자가 고른 모양).")
            # 그림 제목이 데이터와 어긋나는 것('반도체만 웃었습니다'인데 둘이 올랐다, '신고가'인데 고점 아래),
            # 그린 종목이 그 절 본문에 하나도 없는 것, 표 셀 글자가 열을 넘는 것 — 2026-09-25 감사에서 눈으로만
            # 잡히던 오류 7건 가운데 6건의 꼴을 코드가 본다(src/graphic_checks.py). 절반 넘게 빠진 것은 참고로만.
            graphic_notes: list[str] = []
            try:
                spec_issues = graphic_checks.collect_spec_issues(
                    kind, options, str(options.get("title") or ""), price_data=source,
                    section_body=str(section.get("body") or ""), notes_out=graphic_notes)
            except Exception as exc:  # noqa: BLE001 - 검사 자체가 죽으면 그것도 목록에(조용히 통과시키지 않는다)
                spec_issues = [f"그래픽 검사 실패: {exc}"]
            issues += [f"그래픽(본문 {index}, {kind}) — {m}" for m in spec_issues]
            summary += [f"(참고) 그래픽(본문 {index}, {kind}) — {n}" for n in graphic_notes]
            try:
                out = render_dir / f"{index:02d}-{kind}.png"
                data_graphics.build(kind, source, out, **options)
                graphics += 1
                rendered.append(str(out))
            except Exception as exc:  # noqa: BLE001 - 어떤 실패든 목록에 담는다
                issues.append(f"그래픽(본문 {index}, {kind}) — {exc}")
        elif spec and not (isinstance(spec, dict) and spec.get("kind")):
            issues.append(f"그래픽(본문 {index}) — graphic에 kind가 없습니다: {spec!r}")
        photo = section.get("photo")
        if isinstance(photo, dict):
            if str(photo.get("url", "")).startswith("http"):
                photos += 1
                _save_photo(render_dir, index, url=str(photo["url"]), issues=issues)
            else:
                ticker = str(photo.get("ticker") or "")
                entry = watchlist.get(ticker)
                picked = None
                if entry:
                    entry = {**entry, "ticker": entry.get("ticker") or ticker}
                    picked = photo_pool.pick(entry, date_str, exclude=used)
                if picked:
                    used.add(picked["id"])
                    photos += 1
                    _save_photo(render_dir, index, local=photo_pool.resolve(picked), issues=issues)
                else:
                    issues.append(
                        f"사진(본문 {index}) — '{ticker}'에 맞는 승인 사진이 없습니다. 코어 종목의 "
                        "티커를 쓰거나(동적 편입 종목은 사진을 붙이지 않습니다) photo를 빼십시오.")
        elif photo:
            issues.append(f"사진(본문 {index}) — photo는 {{\"ticker\": ...}} 또는 {{\"url\": ...}}입니다: {photo!r}")
    # 영어판 그림도 그려 본다(2026-09-26). 발행이 영어 명세를 영어 모드로 그리므로, 명세가 틀렸으면 여기서 막는다.
    # 파일은 `en/` 아래에 둔다 — 네이버로 옮기는 코드는 이 폴더 바로 아래 `NN-` 파일만 보므로 영어 그림이 섞이지 않는다.
    en_narrative = (doc.get("en") or {}).get("narrative") or []
    for index, section in enumerate(en_narrative, start=1):
        spec = section.get("graphic")
        if not (isinstance(spec, dict) and spec.get("kind")):
            continue
        kind = spec["kind"]
        try:
            source, options = data_graphics.graphic_inputs(spec, price_data, _previous_price_data(market, date_str))
            data_graphics.build(kind, source, render_dir / "en" / f"{index:02d}-{kind}.png", lang="en", **options)
        except Exception as exc:  # noqa: BLE001 - 어떤 실패든 목록에 담는다
            issues.append(f"영어 그래픽(본문 {index}, {kind}) — {exc}")
    # 인사이트 사진도 파일로 남긴다(2026-09-16) — 번호 90번대는 본문 절과 겹치지 않게 띄운 것이다.
    # 네이버로 옮기는 코드가 이 폴더만 보므로, 파일이 없으면 인사이트 사진은 한 장도 못 간다.
    for story_index, story in enumerate((ko.get("insight_section") or {}).get("stories") or [], start=1):
        image = story.get("image")
        if isinstance(image, dict) and str(image.get("url", "")).startswith("http"):
            story_photos += 1
            _save_photo(render_dir, 90 + story_index, url=str(image["url"]), issues=issues, label="story")
        elif story.get("image_query"):
            # 발행 단계가 코어 종목명으로 풀에서 고른다. 여기서는 셀 수만 있으면 된다.
            query = str(story["image_query"]).lower()
            for entry in watchlist.values():
                if entry.get("source") == "dynamic":
                    continue
                if str(entry.get("name", "")).lower() in query or str(entry.get("name_en", "")).lower() in query:
                    picked = photo_pool.pick(entry, date_str, exclude=used)
                    if picked:
                        story_photos += 1
                        _save_photo(render_dir, 90 + story_index, local=photo_pool.resolve(picked),
                                    issues=issues, label="story")
                    break
    visuals = graphics + photos + story_photos
    if visuals < min_visuals:
        issues.append(
            f"시각자료 — {visuals}개입니다(본문 그래픽 {graphics}, 본문 사진 {photos}, 인사이트 사진 "
            f"{story_photos}). 최소 {min_visuals}개, 권장 6~10개. price_history(지수·주인공 종목)·"
            "number_cards·sector_bars·movers_list·investor_flows·본문 photo를 그날 이야기에 맞게 "
            "더하십시오 — 장식이 아니라 본문이 설명하는 것에 붙입니다.")

    summary.append(f"제목: {ko.get('title')}")
    summary.append(f"본문 {len(ko.get('narrative') or [])}절:")
    summary += _heading_lines(ko)
    summary.append(f"시각자료 {visuals}개 (본문 그래픽 {graphics} · 본문 사진 {photos} · 인사이트 사진 {story_photos})")
    # 표지도 여기서 그린다(2026-09-25) — 발행 때 같은 함수가 같은 입력으로 그리므로 여기서 보면 발행본을 본 것이다.
    # 옛날에는 render-only를 따로 돌려 output/의 표지를 또 Read했다. `sheets/` 아래에 두는 것은 naver_post가
    # 이름에 'cover'가 든 파일을 표지로 집어 가기 때문이다(하위 폴더는 보지 않는다).
    sheet_dir = render_dir / contact_sheet.SUBDIR
    sheet_dir.mkdir(parents=True, exist_ok=True)
    cover_path = sheet_dir / "00-cover.png"
    try:
        featured_image.create(market, date_str, price_data, cover_path, doc=ko)
    except Exception as exc:  # noqa: BLE001 - 발행 때도 같은 자리에서 죽는다. 여기서 알린다.
        issues.append(f"표지 — 그리지 못했습니다(발행도 같은 자리에서 실패합니다): {exc}")
        cover_path = None
    # 낱장 열한 장을 따로 Read하면 11턴이다. 원본 크기 그대로 이어 붙인 모음판만 읽게 한다(src/contact_sheet.py).
    try:
        sheets = contact_sheet.build(
            ([cover_path] if cover_path else [])
            + [f for f in contact_sheet.gather(render_dir) if "cover" not in f.name],   # 맥의 naver_post 표지는 중복
            sheet_dir)
    except Exception as exc:  # noqa: BLE001 - 모음판 실패는 낱장 목록으로 대신하고 이유를 남긴다
        sheets = []
        summary.append(f"(참고) 그림 모음판을 만들지 못했습니다 — 낱장을 읽으십시오: {exc}")
    if sheets:
        summary += contact_sheet.describe(sheets)
    elif rendered:
        summary.append("그린 그림 — Read 툴로 직접 보십시오:")
        summary += [f"  {p}" for p in rendered]
    return issues, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--min-visuals", type=int, default=MIN_VISUALS)
    args = parser.parse_args(argv)
    issues, summary = run(args.path, min_visuals=args.min_visuals)
    print("\n".join(summary))
    if issues:
        print(f"\n관문 실패 — {len(issues)}건. 고쳐서 다시 돌리십시오. 통과 전에는 커밋하지 않습니다.")
        for issue in issues:
            print(f"- {issue}")
        return 1
    print("\n관문 통과 — 제목·소제목을 한 번 더 소리 내어 읽고, 그림을 Read로 본 뒤 커밋하십시오.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
