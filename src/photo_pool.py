"""시황 표지에 쓸 **미리 승인된** 사진을 그날 데이터로 고릅니다.

왜 미리 승인하는가
------------------
시황은 사람 검수 없이 자동 공개됩니다. 발행 시점에 사진을 검색하면 틀린 사진이
그대로 사이트에 걸립니다 — `korean bank`가 삼청빌라, `korean won banknote`가
중국 위안화(마오쩌둥), `red traffic light`가 초록불로 나온 실측 기록이 있습니다.

그래서 **검색은 사람이 미리 하고, 자동 실행은 고르기만 합니다.**
`config/photo_pool.yaml`의 사진은 전부 `Read` 툴로 한 장씩 보고 승인한 것이며,
이 모듈은 네트워크를 쓰지 않습니다.

어떻게 고르는가
---------------
그날 주인공 종목이 정해지면(제목이 부른 종목, 없으면 등락 1위) 그 종목의
**업종** 사진을 씁니다. 업종이 맞으면 표지로 충분하다는 것이 2026-09-06에
정리한 규칙입니다 — 은행주가 무너진 글에 은행 사진이 나오는 것은 당연합니다.

같은 업종에 사진이 여럿이면 **가장 오래 안 쓴 사진을 고릅니다**
(`featured_image.cover_history`가 커밋된 시황 원고에서 이력을 다시 만든다, 2026-09-26).
다 쓰기 전에는 같은 사진이 돌아오지 않고, 보관함에 사진을 더해도 순서가 밀리지 않습니다. 2026-09-08~25에는 날짜÷장수의 나머지였는데 사흘 연속만 다르고
닷새 뒤엔 같은 사진이 왔습니다(인텔 9/17·SK하이닉스 9/22). 목록에서 어제 글과
구분되게 하는 것이 이 기능의 목적이라, 회전이 없으면 절반은 의미가 없습니다.

없으면 없는 대로 갑니다
-----------------------
업종에 사진이 없거나(보관함 밖의 업종) 주인공이 지수뿐인 날은 `None`을 돌려주고,
`featured_image`가 지금까지처럼 데이터 그래픽을 그립니다. 억지로 아무 사진이나
붙이지 않습니다 — 그러면 이 보관함을 만든 이유가 없어집니다.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "config" / "photo_pool.yaml"


class PhotoPoolError(RuntimeError):
    pass


def load(path: Path | None = None) -> list[dict]:
    """보관함을 읽습니다. 없거나 비어 있으면 **예외로 올립니다.**

    빈 목록을 조용히 돌려주면 "사진을 안 붙이기로 한 날"과 "설정 파일이 깨진
    날"이 같은 화면으로 나옵니다. 2026-09-06에 그 유형의 침묵을 여섯 개 걷어낸
    참이라 여기서 다시 만들지 않습니다.
    """
    path = path or MANIFEST
    if not path.exists():
        raise PhotoPoolError(f"사진 보관함이 없습니다: {path}")
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    photos = doc.get("photos") or []
    if not photos:
        raise PhotoPoolError(f"{path}에 사진이 하나도 없습니다.")
    missing = [p["id"] for p in photos if not (ROOT / p["file"]).exists()]
    if missing:
        raise PhotoPoolError(
            f"보관함이 가리키는 파일이 없습니다: {', '.join(missing)}. "
            f"assets/photos/를 확인하십시오.")
    return photos


def _candidates(photos: list[dict], entry: dict | None) -> list[dict]:
    """주인공 종목에 맞는 사진을 좁힙니다 — 티커 먼저, 그다음 업종."""
    if not entry:
        return []
    if entry.get("source") == "dynamic":
        # 그날 거래대금으로 편입된 종목에는 사진을 붙이지 않습니다 — 저장소가
        # 이미 정해 둔 규칙입니다(CLAUDE.md「비용/자동 발행 원칙」). 이름도 모르는
        # 종목에 업종 사진을 붙이면 엉뚱한 그림이 됩니다. 지금은 스크리너가 주는
        # 업종 이름("Technology")이 보관함과 안 맞아 저절로 걸러지지만, 그건
        # 우연이라 규칙으로 굳혀 둡니다.
        return []
    ticker = str(entry.get("ticker") or "")
    sector = entry.get("sector")
    # 티커로 직접 지정된 사진이 있으면 그쪽이 우선입니다(현대차 라인 사진처럼
    # 그 회사가 실제로 찍힌 것이 있습니다).
    exact = [p for p in photos if ticker and ticker in (p.get("tickers") or [])]
    if exact:
        return exact
    return [p for p in photos if sector and p.get("sector") == sector]


def candidate_ids(entry: dict | None, photos: list[dict] | None = None) -> tuple[str, ...]:
    """그 종목에 붙을 수 있는 사진 id 묶음(정렬). 표지 돌려쓰기의 **횟수를 세는 열쇠**다 — 미국 종목은 업종 없이
    티커로만 사진이 걸려 있어 업종 이름으로는 못 묶는다(2026-09-26)."""
    photos = photos if photos is not None else load()
    return tuple(sorted(p["id"] for p in _candidates(photos, entry)))


def pool_as_of(date_str: str, photos: list[dict] | None = None) -> list[dict]:
    """그 날짜에 보관함에 있었던 사진 — `added`(더한 날)가 그 뒤인 것은 뺀다. 옛 표지가 무엇이었는지 다시 셀 때 쓴다."""
    photos = photos if photos is not None else load()
    return [p for p in photos if (not p.get("added") or str(p["added"]) <= str(date_str)) and not _retired(p, date_str)]


def _retired(photo: dict, date_str: str) -> bool:
    """그 날짜에 이미 뺀 사진인가(2026-12-17). 표지 모습이 잡음처럼 보이는 사진을 지우지 않고 `retired`로 뺀다 —
    지우면 cover_history가 지난 표지를 다르게 다시 만든다."""
    return bool(photo.get("retired")) and str(photo["retired"]) <= str(date_str)


def pick(entry: dict | None, date_str: str, photos: list[dict] | None = None,
         exclude: set[str] | None = None, history: list[str] | None = None) -> dict | None:
    """그날 쓸 사진 하나. 맞는 것이 없으면 None(= 데이터 그래픽으로 갑니다).

    `date_str`로 돌려 쓰기 때문에 같은 종목이 이어져도 표지가 달라집니다.
    무작위가 아니라 날짜 함수라, 같은 날 다시 돌리면 같은 사진이 나옵니다 —
    재실행이 표지를 바꾸면 워드프레스에 미디어가 중복으로 쌓입니다.

    `exclude`는 같은 글 안에서 이미 쓴 사진 id입니다(2026-09-07). 인사이트
    스토리도 이 풀에서 고르게 되면서, 표지에 쓴 사진이 본문에 또 나오거나
    같은 업종 스토리 둘이 같은 사진을 받는 것을 막습니다. 후보가 전부
    제외되면 None — 억지로 다른 업종 사진을 붙이지 않습니다.
    """
    photos = photos if photos is not None else load()
    hits = [p for p in _candidates(photos, entry)
            if p["id"] not in (exclude or set()) and not _retired(p, date_str)]
    if not hits:
        return None
    hits = sorted(hits, key=lambda p: p["id"])
    if history is not None:
        # 2026-09-26 — 다양하게 돌려 쓴다. 날짜÷장수 나머지는 사흘 연속만 다르고
        # 닷새 뒤엔 같은 사진이 돌아왔다(인텔 9/17·SK하이닉스 9/22가 같은 남색 기판). `history`는 이 묶음이 지금까지
        # 표지로 쓴 사진 id를 오래된 순으로 늘어놓은 것(featured_image.cover_history가 커밋된 원고에서 다시 만든다).
        # **가장 오래 안 쓴 사진**을 고른다 — 한 번도 안 쓴 것이 먼저(id 순), 그다음 마지막으로 쓴 지 오래된 순.
        # 횟수÷장수로 하면 보관함에 사진을 더할 때마다 순서가 밀려 방금 쓴 사진이 또 걸렸다(실측: 9장이 되자 남색 기판).
        last = {pid: i for i, pid in enumerate(history)}
        return min(hits, key=lambda p: (last.get(p["id"], -1), p["id"]))
    try:
        ordinal = dt.date.fromisoformat(date_str).toordinal()
    except (TypeError, ValueError):
        raise PhotoPoolError(f"날짜를 읽지 못했습니다: {date_str!r}")
    return hits[ordinal % len(hits)]


def resolve(photo: dict) -> Path:
    return ROOT / photo["file"]


# 영어 글의 저작자 표시(2026-09-26). 풀의 `credit`은 한국어로 적혀 있어("사진: X / 플리커 (BY-SA 2.0)") 영어 시황
# 사진 밑에 그대로 찍혔다(us 9/14). 저작자 표시는 CC 라이선스상 빼면 안 되므로 글자만 영어로 바꾼다.
# 풀에 있는 꼴은 셋(Unsplash·플리커·위키미디어 공용)이다. 모르는 한국어가 남으면 예외로 올린다 — 조용히
# 한국어를 영어 글에 내보내지 않는다.
_CREDIT_EN = (("사진: ", "Photo: "), ("플리커", "Flickr"), ("위키미디어 공용", "Wikimedia Commons"),
              ("퍼블릭 도메인", "Public domain"))


def credit_en(credit: str) -> str:
    text = str(credit or "")
    for ko, en in _CREDIT_EN:
        text = text.replace(ko, en)
    if any("가" <= ch <= "힣" for ch in text):
        raise ValueError(f"영어로 바꾸지 못한 저작자 표시입니다 — photo_pool._CREDIT_EN에 더하십시오: {credit!r}")
    return text
