# megabox_alarm.py
import json
import os
import random
import time
from datetime import datetime
import requests

import config

SCHEDULE_URL = "https://www.megabox.co.kr/on/oh/ohc/Brch/schedulePage.do"
BOOKING_URL = "https://www.megabox.co.kr/booking"
STATE_FILE = "seen_schedules.json"

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.megabox.co.kr/booking",
    "X-Requested-With": "XMLHttpRequest",
}


def load_seen_ids() -> set:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_seen_ids(seen_ids: set) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen_ids)), f, ensure_ascii=False, indent=2)


def send_telegram(message: str) -> None:
    print(message)
    if not BOT_TOKEN or not CHAT_ID:
        print("[알림] 텔레그램 Secrets가 비어 있어 콘솔 출력만 수행했습니다.")
        return

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    # 텔레그램 1회 최대 글자 수(4096자) 초과 방지를 위한 줄 단위 분할 전송
    chunks = []
    current = ""
    for line in message.split("\n"):
        if len(current) + len(line) + 1 > 3800:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)

    for chunk in chunks:
        resp = requests.post(
            api_url,
            json={"chat_id": CHAT_ID, "text": chunk, "disable_web_page_preview": True},
            timeout=10,
        )
        resp.raise_for_status()
        time.sleep(0.5)


def matches_filter(movie_nm: str, theater_nm: str) -> bool:
    if config.MOVIE_KEYWORDS:
        if not any(kw.lower() in movie_nm.lower() for kw in config.MOVIE_KEYWORDS):
            return False
    if config.THEATER_KEYWORDS:
        if not any(kw.lower() in theater_nm.lower() for kw in config.THEATER_KEYWORDS):
            return False
    return True


def fetch_schedules(session: requests.Session, brch_no: str, brch_nm: str, play_de: str) -> list:
    payload = {
        "masterType": "brch",
        "detailType": "area",
        "brchNo": brch_no,
        "brchNo1": brch_no,
        "brchNm": brch_nm,
        "firstAt": "N",
        "playDe": play_de,
    }
    resp = session.post(SCHEDULE_URL, json=payload, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    if "megaMap" not in data:
        resp = session.post(SCHEDULE_URL, data=payload, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()

    raw_list = data.get("megaMap", {}).get("movieFormList", []) or []
    return [item for item in raw_list if item.get("playDe") == play_de]


def check_once() -> None:
    seen_ids = load_seen_ids()
    session = requests.Session()
    updated = False

    for brch_no, brch_nm in config.TARGET_THEATERS.items():
        for play_de in config.TARGET_DATES:
            schedules = fetch_schedules(session, brch_no, brch_nm, play_de)
            newly_opened = []

            for item in schedules:
                schdl_no = str(item.get("playSchdlNo", ""))
                movie_nm = item.get("movieNm", "")
                theater_nm = item.get("theabExpoNm", "")

                if not schdl_no or schdl_no in seen_ids:
                    continue
                if matches_filter(movie_nm, theater_nm):
                    newly_opened.append(item)
                    seen_ids.add(schdl_no)

            if newly_opened:
                date_str = f"{play_de[:4]}-{play_de[4:6]}-{play_de[6:]}"
                lines = [f"🎬 [메가박스 {brch_nm}] 예매 오픈! ({date_str})\n"]
                for it in newly_opened:
                    lines.append(
                        f"▪ {it.get('movieNm')} ({it.get('playKindNm', '')})\n"
                        f"  └ {it.get('theabExpoNm')} | {it.get('playStartTime')}~{it.get('playEndTime')} "
                        f"| 잔여 {it.get('restSeatCnt')}/{it.get('totSeatCnt')}석"
                    )
                lines.append(f"\n👉 예매 바로가기: {BOOKING_URL}")
                send_telegram("\n".join(lines))
                updated = True

            time.sleep(random.uniform(1.0, 2.0))

    if updated:
        save_seen_ids(seen_ids)
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 신규 오픈 감지 및 상태 저장 완료")
    else:
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 신규 오픈 회차 없음")


if __name__ == "__main__":
    check_once()
