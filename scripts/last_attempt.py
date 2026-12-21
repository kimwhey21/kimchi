"""이 실패 뒤에 같은 일을 다시 할 시도가 남았는지 본다 — 남았으면 ❌ 알림을 미룬다(2026-12-14).

재시도가 있는 작업(시세 수집 :20·:27·:34, 종목 DB 17:05→17:50→18:40)은 첫 시도가 실패해도 다음 시도가 메우는 일이 많다
(12/9 22:20 미국장 수집 실패 → 22:27 성공, 12/14 17:05 종목 DB 실패 → 17:50 성공). 그런데 실패할 때마다 ❌가 가서
사장님이 매번 확인을 부탁했다. 그래서 **마지막 시도가 실패했을 때만** ❌를 보낸다 — 마지막 ❌에는 앞 시도도 실패했다고 적힌다.

남은 시도는 Cloudflare 예약 표(cloudflare/backup_cron/jobs.json, 정시에 누르는 쪽)에서 읽는다. 같은 작업의 같은 입력이거나
같은 입력에 retry만 더한 줄이 '같은 사슬'이고, 지금부터 LOOKAHEAD분 안에 그 사슬의 누름이 있으면 '남음'이다.
알림을 미뤄도 놓치지 않는 이유: 마지막 시도가 실패하면 ❌가 가고, 그 시도마저 돌지 않으면 결과물 감시(artifact_watch,
마감 10분 뒤)·발행 점검(10:00·19:30)·밤 증명서가 빠진 파일을 따로 알린다.

    python -m scripts.last_attempt stock_db.yml                 # 'last' 또는 'more HH:MM'(다음 시도, UTC)
    python -m scripts.last_attempt market_brief.yml --input market=us
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOBS = ROOT / "cloudflare" / "backup_cron" / "jobs.json"
LOOKAHEAD = 90   # 분 — 재시도 간격(7분·45분·50분)보다 넉넉하고, 다음 날 아침 실행(13시간 뒤)은 넘지 않는다

# Cloudflare 표 밖의 시도 — 이 맥의 launchd 작업(2026-12-21). 깃허브 러너가 api.nasdaq.com에 닿지 않는 날이 이어져
# (12/18·12/19 아침 세 번 모두 시간 초과) 07:34 실패마다 ❌가 갔지만, 07:50에 맥(`~/.market-brief-naver/us_fallback.py`,
# `kr.it.fermata.usfallback`, 화~토 KST = 월~금 UTC)이 같은 수집을 대신 해 12/19는 30/30으로 메웠다. 맥도 실패하면 맥이
# 직접 알리고, 맥이 꺼져 있으면 08:10 결과물 감시가 '미국장 시세'(마감 08:00) 빠짐을 알린다. 시각을 바꾸면 docs/ops.md·plist도 같이.
MAC_ATTEMPTS = ({"workflow": "market_brief.yml", "inputs": {"market": "us"}, "days": "1-5", "utc": ["22:50"]},)


def _days(mask: str) -> set[int]:
    """cron 요일(0=일요일) '1-5'·'0-5'·'5,6' → 집합."""
    out: set[int] = set()
    for part in mask.split(","):
        a, _, b = part.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def next_attempt(workflow: str, inputs: dict[str, str], now: dt.datetime, jobs: dict | None = None) -> dt.datetime | None:
    """지금 뒤 LOOKAHEAD분 안에 같은 사슬의 누름이 있으면 그 시각(UTC), 없으면 None."""
    jobs = jobs if jobs is not None else json.loads(JOBS.read_text(encoding="utf-8"))
    mine = {k: v for k, v in inputs.items() if v not in ("", "false", None) and k != "retry"}
    best = None
    for job in [*jobs.get("direct", []), *MAC_ATTEMPTS]:
        if job["workflow"] != workflow:
            continue
        theirs = {k: v for k, v in (job.get("inputs") or {}).items() if k != "retry"}
        if theirs != mine:
            continue
        for day in (now.date(), now.date() + dt.timedelta(days=1)):
            if (day.isoweekday() % 7) not in _days(job["days"]):
                continue
            for hhmm in job["utc"]:
                h, m = map(int, hhmm.split(":"))
                at = dt.datetime.combine(day, dt.time(h, m), tzinfo=dt.timezone.utc)
                if now < at <= now + dt.timedelta(minutes=LOOKAHEAD) and (best is None or at < best):
                    best = at
    return best


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("workflow")
    ap.add_argument("--input", action="append", default=[], help="key=value (워크플로 입력)")
    a = ap.parse_args(argv)
    inputs = dict(item.split("=", 1) for item in a.input if "=" in item)
    at = next_attempt(a.workflow, inputs, dt.datetime.now(dt.timezone.utc))
    print(f"more {at:%H:%M}" if at else "last")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
