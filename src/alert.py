"""운영 알림 — 실패·건너뜀·하루 요약을 사장님 텔레그램 1:1 대화로 보낸다 (2026-09-12).

왜
--
루틴의 휴대폰 알림은 Claude 앱으로만 가고, GitHub Actions 실패는 메일로만 온다. 무엇이 어떤
상황으로 실패했는지 한곳에서 받아 보려고 채널(`@fermata_kr`, 독자용)과 별개로 봇과 사장님의
1:1 대화(`TELEGRAM_ADMIN_CHAT_ID`)에 운영 소식을 보낸다.

    python -m src.alert "<메시지>" [--level ok|warn|fail]     # 워크플로의 실패 단계·맥 작업이 부른다
    python -m src.alert --whoami                              # /start 를 누른 사람의 chat_id 찾기(처음 한 번)

설정이 없으면 찍고 건너뛴다(알림 실패가 본 작업을 실패시키면 안 된다).
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv()

TIMEOUT = 20
RETRY_DELAYS = (2, 5)   # 초 — 연결이 끊기거나 텔레그램이 잠깐 거절(429·5xx)하면 다시 보낸다(2026-12-15: 맥 기록에 'Connection reset by peer'로
                        # 사라진 알림이 있었다). 같은 알림이 두 번 갈 수는 있어도 빠지지는 않게 — 운영 알림은 빠지는 쪽이 더 나쁘다.
ICON = {"ok": "✅", "warn": "⚠️", "fail": "❌", "info": "ℹ️"}


def configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN")) and bool(os.environ.get("TELEGRAM_ADMIN_CHAT_ID"))


def send(message: str, level: str = "info") -> bool:
    if not configured():
        print(f"[알림 미설정] {ICON.get(level, '')} {message}")
        return False
    from src import live_guard
    if live_guard.blocked("TELEGRAM_BOT_TOKEN"):
        return False
    api = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}"
    text = f"{ICON.get(level, '')} {message}".strip()
    payload = {"chat_id": os.environ["TELEGRAM_ADMIN_CHAT_ID"], "text": text[:4000], "disable_web_page_preview": True}
    for attempt, delay in enumerate((0,) + RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        try:
            r = requests.post(f"{api}/sendMessage", timeout=TIMEOUT, json=payload)
        except requests.RequestException as error:   # 연결이 끊겼다 — 다시 보낸다
            print(f"[알림 실패] {error} ({attempt + 1}/{len(RETRY_DELAYS) + 1})")
            continue
        try:
            ok = bool(r.json().get("ok"))
        except ValueError:
            ok = False
        if ok:
            return True
        print(f"[알림 실패] {r.text[:200]} ({attempt + 1}/{len(RETRY_DELAYS) + 1})")
        if r.status_code != 429 and r.status_code < 500:
            return False   # 잘못된 열쇠·대화방 같은 거절은 다시 보내도 같다
    return False


def whoami() -> list[dict]:
    """봇에게 /start 를 보낸 대화 목록 — chat_id를 찾아 TELEGRAM_ADMIN_CHAT_ID에 넣는다."""
    api = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}"
    r = requests.get(f"{api}/getUpdates", timeout=TIMEOUT).json()
    out = []
    for u in r.get("result", []):
        m = u.get("message") or u.get("my_chat_member", {})
        chat = (m or {}).get("chat") or {}
        if chat.get("type") == "private":
            out.append({"chat_id": chat.get("id"), "name": chat.get("first_name") or chat.get("username"), "text": (m.get("text") if isinstance(m, dict) else None)})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("message", nargs="?")
    parser.add_argument("--level", default="info", choices=list(ICON))
    parser.add_argument("--whoami", action="store_true")
    args = parser.parse_args(argv)
    if args.whoami:
        rows = whoami()
        print(rows or "봇에게 /start 를 보낸 대화가 없습니다.")
        return 0
    if not args.message:
        parser.print_help()
        return 1
    return 0 if send(args.message, args.level) else 1


if __name__ == "__main__":
    sys.exit(main())
