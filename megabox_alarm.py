
# megabox_alarm.py
import json
import os
import random
import re
import time
from datetime import datetime
import requests

THEATER_LIST_URL = "https://www.megabox.co.kr/theater/list"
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


def load_state() -> dict:
    default_state = {
        "last_update_id": 0,
        "active": True,
        "theaters": ["송도"],
        "dates": [datetime.now().strftime("%Y%m%d")],
        "screens": ["돌비", "dolby"],
        "movies": [],
        "seen_ids": [],
    }
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            # 이전 버전(리스트 형태)과 자동 호환
            if isinstance(data, list):
                default_state["seen_ids"] = data
                return default_state
            if isinstance(data, dict):
                default_state.update(data)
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
        resp = requests.post(
            api_url,
            json={"chat_id": CHAT_ID, "text": chunk, "disable_web_page_preview": True},
            timeout=10,
        )
        resp.raise_for_status()
        time.sleep(0.4)


def fetch_branch_map(session: requests.Session) -> dict:
    """메가박스 극장 목록에서 {지점코드: 지점명} 전체 사전을 실시간 추출합니다."""
    resp = session.get(THEATER_LIST_URL, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    branches = {}
    for match in re.finditer(r'data-brch-no="(\d{4})"[^>]*>(.*?)</li>', resp.text, re.DOTALL):
        code, inner = match.group(1), match.group(2)
        name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()
        if name and code not in branches:
            branches[code] = name
    # 혹시 파싱이 비었을 때를 대비한 주요 지점 안전망
    branches.setdefault("1351", "코엑스")
    branches.setdefault("1372", "강남")
    return branches


def parse_dates(date_arg: str) -> list:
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
    if not screen_arg or screen_arg in ("전체", "모두", "all", "ALL"):
        return []
    synonyms = {
        "돌비": ["돌비", "dolby"],
        "리클라이너": ["리클라이너", "recliner"],
        "포디": ["mx4d", "4d"],
    }
    result = []
    for item in screen_arg.split(","):
        kw = item.strip()
        result.extend(synonyms.get(kw, [kw]))
    return result


def format_status(state: dict) -> str:
    status_icon = "🟢 감시 중" if state.get("active", True) else "⏸️ 일시중지됨"
    screens = ", ".join(state["screens"]) if state["screens"] else "전체 상영관"
    movies = ", ".join(state["movies"]) if state["movies"] else "전체 영화"
    return (
        f"📊 [현재 알림봇 설정 상태]\n"
        f"▪ 동작 상태: {status_icon}\n"
        f"▪ 감시 지점: {', '.join(state['theaters'])}\n"
        f"▪ 감시 날짜: {', '.join(state['dates'])}\n"
        f"▪ 상영관 필터: {screens}\n"
        f"▪ 영화 필터: {movies}"
    )


def process_telegram_commands(state: dict, branch_map: dict) -> bool:
    if not BOT_TOKEN or not CHAT_ID:
        return False

    offset = state.get("last_update_id", 0) + 1
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates"
    resp = requests.get(url, params={"offset": offset, "timeout": 5}, timeout=10)
    resp.raise_for_status()
    updates = resp.json().get("result", [])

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

        cmd = text.lstrip("/")
        if cmd in ("도움말", "start", "help", "?"):
            send_telegram(
                "🤖 [메가박스 알림봇 명령어 안내]\n\n"
                "1️⃣ 감시 조건 바꾸기:\n"
                "   지점 날짜 상영관 영화(선택)\n"
                "   예) 송도 오늘 돌비\n"
                "   예) 송도 1206,1207 돌비\n"
                "   예) 송도,코엑스 1206 돌비 위키드\n"
                "   예) 송도 1206 전체\n\n"
                "2️⃣ 기타 명령어:\n"
                "   ▪ 상태 : 현재 감시 설정 확인\n"
                "   ▪ 중지 : 알림 감시 잠시 끄기\n"
                "   ▪ 시작 : 알림 감시 다시 켜기"
            )
            continue

        if cmd == "상태":
            send_telegram(format_status(state))
            continue

        if cmd == "중지":
            state["active"] = False
            send_telegram("⏸️ 알림 감시를 일시 중지했습니다. 다시 켜시려면 '시작'을 보내주세요.")
            continue

        if cmd == "시작":
            state["active"] = True
            send_telegram("▶️ 알림 감시를 다시 시작합니다!\n\n" + format_status(state))
            continue

        if cmd.startswith("설정 "):
            cmd = cmd[3:].strip()

        parts = cmd.split()
        if len(parts) < 2:
            send_telegram("⚠️ 형식이 짧아요! 예: '송도 1206 돌비' 또는 '상태'라고 입력해 보세요.")
            continue

        theater_kws = [t.strip() for t in parts[0].split(",") if t.strip()]
        matched_names = [
            name for name in branch_map.values()
            if any(kw in name for kw in theater_kws)
        ]
        if not matched_names:
            send_telegram(f"❌ '{parts[0]}' 지점을 메가박스에서 찾지 못했습니다. 지점명을 확인해 주세요!")
            continue

        dates = parse_dates(parts)
        if not dates:
            send_telegram("⚠️ 날짜 형식을 확인해 주세요! (예: 오늘, 1206, 1206,1207, 20261206)")
            continue

        screens = expand_screens(parts) if len(parts) >= 3 else []
        movies = [m.strip() for m in " ".join(parts[3:]).split(",") if m.strip()] if len(parts) >= 4 else []

        state["active"] = True
        state["theaters"] = theater_kws
        state["dates"] = dates
        state["screens"] = screens
        state["movies"] = movies
        state["seen_ids"] = []  # 새 조건에 대해 즉시 알림을 받도록 기록 초기화

        send_telegram(
            f"✅ 감시 조건 변경 완료!\n"
            f"▪ 매칭 지점: {', '.join(matched_names)}\n"
            f"▪ 감시 날짜: {', '.join(dates)}\n"
            f"▪ 상영관: {parts if len(parts) >= 3 else '전체'}\n"
            f"▪ 영화: {', '.join(movies) if movies else '전체'}\n\n"
            f"지금 바로 첫 시간표 조회를 시작합니다!"
        )

    return changed


def matches_filter(movie_nm: str, theater_nm: str, state: dict) -> bool:
    if state["movies"]:
        if not any(kw.lower() in movie_nm.lower() for kw in state["movies"]):
            return False
    if state["screens"]:
        if not any(kw.lower() in theater_nm.lower() for kw in state["screens"]):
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


def main() -> None:
    state = load_state()
    session = requests.Session()
    branch_map = fetch_branch_map(session)

    state_changed = process_telegram_commands(state, branch_map)

    if not state.get("active", True):
        if state_changed:
            save_state(state)
        print("현재 일시중지(중지) 상태이므로 조회를 건너뜁니다.")
        return

    seen_set = set(state.get("seen_ids", []))
    target_branches = {
        code: name for code, name in branch_map.items()
        if any(kw in name for kw in state["theaters"])
    }

    for brch_no, brch_nm in target_branches.items():
        for play_de in state["dates"]:
            schedules = fetch_schedules(session, brch_no, brch_nm, play_de)
            newly_opened = []

            for item in schedules:
                schdl_no = str(item.get("playSchdlNo", ""))
                movie_nm = item.get("movieNm", "")
                theater_nm = item.get("theabExpoNm", "")

                if not schdl_no or schdl_no in seen_set:
                    continue
                if matches_filter(movie_nm, theater_nm, state):
                    newly_opened.append(item)
                    seen_set.add(schdl_no)

            if newly_opened:
                date_str = f"{play_de[:4]}-{play_de[4:6]}-{play_de[6:]}"
                lines = [f"🎬 [메가박스 {brch_nm}] 예매 오픈! ({date_str})\n"]
                for it in newly_opened:
                    lines.append(
                        f"▪ {it.get('movieNm')} ({it.get('playKindNm', '')})\n"
                        f"  └ {it.get('theabExpoNm')} | {it.get('playStartTime')}~{it.get('playEndTime')} "
                        f"| 잔여 {it.get('restSeatCnt')}/{it.get('totSeatCnt')}석"
                    )
                lines.append(f"\n👉 예매 바로가기: {BOOKING_URL}")
                send_telegram("\n".join(lines))
                state_changed = True

            time.sleep(random.uniform(1.0, 2.0))

    if state_changed:
        state["seen_ids"] = list(seen_set)
        save_state(state)


if __name__ == "__main__":
    main()
