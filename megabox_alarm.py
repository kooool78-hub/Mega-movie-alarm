# megabox_alarm.py (메가박스 + CGV 통합 원격 제어 최종본)
import json
import os
import random
import re
import time
from datetime import datetime
from urllib.parse import quote
import requests

MEGA_LIST_URL = "https://www.megabox.co.kr/theater/list"
MEGA_SCHEDULE_URL = "https://www.megabox.co.kr/on/oh/ohc/Brch/schedulePage.do"
MEGA_BOOKING_URL = "https://www.megabox.co.kr/booking"
CGV_BOOKING_URL = "https://cgv.co.kr/cnm/movieBook/cinema"
STATE_FILE = "seen_schedules.json"

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

BUILTIN_MEGA_BRANCHES = {
    "4062": "송도(트리플스트리트)",
    "1351": "코엑스",
    "0019": "남양주현대아울렛 스페이스원",
    "4421": "안성스타필드",
    "0028": "대전신세계 아트앤사이언스",
    "7011": "대구신세계(동대구)",
    "4104": "수원AK플라자(수원역)",
    "4651": "하남스타필드",
    "1372": "강남",
    "1581": "목동",
    "1211": "상암월드컵경기장",
    "1311": "성수",
}

BUILTIN_CGV_BRANCHES = {
    "0013": "용산아이파크몰",
    "0074": "왕십리",
    "0056": "강남",
    "0002": "인천",
    "0196": "판교",
    "0059": "영등포",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.megabox.co.kr/booking",
    "X-Requested-With": "XMLHttpRequest",
}


def load_state() -> dict:
    today_str = datetime.now().strftime("%Y%m%d")
    default_state = {
        "last_update_id": 0,
        "megabox": {
            "active": True,
            "theaters": ["송도"],
            "dates": [today_str],
            "screens": ["돌비", "dolby"],
            "movies": [],
        },
        "cgv": {
            "active": True,
            "theaters": ["용산"],
            "dates": [today_str],
            "screens": ["imax", "아이맥스"],
            "movies": [],
        },
        "seen_ids": [],
    }
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                default_state["seen_ids"] = data
                return default_state
            if isinstance(data, dict):
                if "megabox" not in data and "theaters" in data:
                    default_state["last_update_id"] = data.get("last_update_id", 0)
                    default_state["seen_ids"] = data.get("seen_ids", [])
                    default_state["megabox"] = {
                        "active": data.get("active", True),
                        "theaters": data.get("theaters", ["송도"]),
                        "dates": data.get("dates", [today_str]),
                        "screens": data.get("screens", ["돌비", "dolby"]),
                        "movies": data.get("movies", []),
                    }
                    return default_state
                default_state["last_update_id"] = data.get("last_update_id", 0)
                default_state["seen_ids"] = data.get("seen_ids", [])
                if isinstance(data.get("megabox"), dict):
                    default_state["megabox"].update(data["megabox"])
                if isinstance(data.get("cgv"), dict):
                    default_state["cgv"].update(data["cgv"])
                return default_state
        except Exception:
            pass
    return default_state


def save_state(state: dict) -> None:
    state["seen_ids"] = sorted(list(set(state.get("seen_ids", []))))
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def send_telegram(message: str) -> None:
    print(message)
    if not BOT_TOKEN or not CHAT_ID:
        return

    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    chunks, current = [], ""
    for line in message.split("\n"):
        if len(current) + len(line) + 1 > 3800:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)

    for chunk in chunks:
        try:
            resp = requests.post(
                api_url,
                json={"chat_id": CHAT_ID, "text": chunk, "disable_web_page_preview": True},
                timeout=10,
            )
            resp.raise_for_status()
            time.sleep(0.4)
        except Exception as e:
            print(f"[경고] 텔레그램 발송 오류: {e}")


def fetch_mega_branches(session: requests.Session) -> dict:
    branches = dict(BUILTIN_MEGA_BRANCHES)
    try:
        resp = session.get(MEGA_LIST_URL, headers=HEADERS, timeout=10)
        if resp.ok:
            for match in re.finditer(r'data-brch-no="(\d{4})"[^>]*>(.*?)</li>', resp.text, re.DOTALL):
                code, inner = match.group(1), match.group(2)
                name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()
                if name:
                    branches[code] = name
    except Exception as e:
        print(f"[안내] 메가박스 내장 지점 코드 사용: {e}")
    return branches


def parse_dates(date_arg: str) -> list:
    if not isinstance(date_arg, str):
        return []
    today = datetime.now()
    parsed = []
    for raw in date_arg.split(","):
        token = raw.strip()
        if token == "오늘":
            parsed.append(today.strftime("%Y%m%d"))
            continue
        digits = re.sub(r"\D", "", token)
        if len(digits) == 4:
            year = today.year if digits >= today.strftime("%m%d") else today.year + 1
            digits = f"{year}{digits}"
        if len(digits) == 8:
            try:
                datetime.strptime(digits, "%Y%m%d")
                parsed.append(digits)
            except ValueError:
                pass
    return parsed


def expand_screens(screen_arg: str) -> list:
    if not isinstance(screen_arg, str) or not screen_arg or screen_arg in ("전체", "모두", "all", "ALL"):
        return []
    synonyms = {
        "돌비": ["돌비", "dolby"],
        "아이맥스": ["imax", "아이맥스"],
        "imax": ["imax", "아이맥스"],
        "포디": ["4dx", "mx4d", "4d"],
        "4dx": ["4dx"],
        "스크린x": ["screenx", "스크린x"],
        "리클라이너": ["리클라이너", "recliner"],
    }
    result = []
    for item in screen_arg.split(","):
        kw = item.strip()
        result.extend(synonyms.get(kw.lower(), synonyms.get(kw, [kw])))
    return result


def format_slot(label: str, slot: dict) -> str:
    icon = "🟢 감시 중" if slot.get("active", True) else "⏸️ 중지됨"
    screens = ", ".join(slot["screens"]) if slot["screens"] else "전체 상영관"
    movies = ", ".join(slot["movies"]) if slot["movies"] else "전체 영화"
    return (
        f"[{label}] {icon}\n"
        f"▪ 지점: {', '.join(slot['theaters'])}\n"
        f"▪ 날짜: {', '.join(slot['dates'])}\n"
        f"▪ 상영관: {screens} | 영화: {movies}"
    )


def format_status(state: dict) -> str:
    return (
        "📊 [통합 알림봇 현재 설정]\n\n"
        + format_slot("메가박스", state["megabox"])
        + "\n\n"
        + format_slot("CGV", state["cgv"])
    )


def process_telegram_commands(state: dict, mega_branches: dict) -> bool:
    if not BOT_TOKEN or not CHAT_ID:
        return False

    offset = state.get("last_update_id", 0) + 1
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates"
    try:
        resp = requests.get(url, params={"offset": offset, "timeout": 5}, timeout=10)
        resp.raise_for_status()
        updates = resp.json().get("result", [])
    except Exception as e:
        print(f"[경고] 텔레그램 명령어 조회 실패: {e}")
        return False

    changed = False
    for upd in updates:
        state["last_update_id"] = max(state.get("last_update_id", 0), upd["update_id"])
        changed = True

        msg = upd.get("message") or {}
        if str(msg.get("chat", {}).get("id", "")) != CHAT_ID:
            continue

        text = (msg.get("text") or "").strip()
        if not text:
            continue

        cmd = text.lstrip("/").strip()
        cmd_lower = cmd.lower()

        if cmd_lower in ("안녕", "안녕하세요", "hi", "hello"):
            continue

        if cmd_lower in ("도움말", "start", "help", "?"):
            send_telegram(
                "🤖 [메가박스 + CGV 통합 알림봇 명령어]\n\n"
                "1️⃣ 메가박스 설정:\n"
                "   ▪ 메가 송도 1206,1207 돌비\n"
                "   ▪ 메가 송도,코엑스 1206 돌비 위키드\n\n"
                "2️⃣ CGV 설정:\n"
                "   ▪ CGV 용산 오늘 아이맥스\n"
                "   ▪ CGV 용산 1206,1207 아이맥스\n"
                "   ▪ CGV 용산 1210 아이맥스 아바타\n\n"
                "3️⃣ 상태 및 제어:\n"
                "   ▪ 상태 : 두 극장 현재 설정 확인\n"
                "   ▪ 메가중지 / CGV중지 / 중지\n"
                "   ▪ 메가시작 / CGV시작 / 시작"
            )
            continue

        if cmd == "상태":
            send_telegram(format_status(state))
            continue

        if cmd_lower in ("중지", "메가중지", "cgv중지"):
            if cmd_lower in ("중지", "메가중지"):
                state["megabox"]["active"] = False
            if cmd_lower in ("중지", "cgv중지"):
                state["cgv"]["active"] = False
            send_telegram(f"⏸️ 요청하신 감시를 일시 중지했습니다.\n\n{format_status(state)}")
            continue

        if cmd_lower in ("시작", "메가시작", "cgv시작"):
            if cmd_lower in ("시작", "메가시작"):
                state["megabox"]["active"] = True
            if cmd_lower in ("시작", "cgv시작"):
                state["cgv"]["active"] = True
            send_telegram(f"▶️ 감시를 다시 시작합니다!\n\n{format_status(state)}")
            continue

        if cmd.startswith("설정 "):
            cmd = cmd[3:].strip()

        parts = cmd.split()
        target_brand = None
        if parts and parts[0].lower() in ("cgv", "씨지브이"):
            target_brand = "cgv"
            parts = parts[1:]
        elif parts and parts[0] in ("메가", "메가박스"):
            target_brand = "megabox"
            parts = parts[1:]

        if len(parts) < 2:
            send_telegram("⚠️ 형식이 짧아요!\n예1: 메가 송도 1206 돌비\n예2: CGV 용산 1206 아이맥스")
            continue

        if not target_brand:
            joined_lower = " ".join(parts).lower()
            if "용산" in parts[0] or "아이맥스" in joined_lower or "imax" in joined_lower or "4dx" in joined_lower:
                target_brand = "cgv"
            else:
                target_brand = "megabox"

        theater_kws = [t.strip() for t in parts[0].split(",") if t.strip()]
        dates = parse_dates(parts[1])
        if not dates:
            send_telegram("⚠️ 날짜 형식을 확인해 주세요! (예: 오늘, 1206, 1206,1207)")
            continue

        default_scr = "아이맥스" if target_brand == "cgv" else "전체"
        screen_label = parts[2] if len(parts) >= 3 else default_scr
        screens = expand_screens(screen_label)
