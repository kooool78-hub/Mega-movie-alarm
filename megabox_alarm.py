# megabox_alarm.py (메가박스 + CGV 통합 원격 제어 버전)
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
                # 이전 메가박스 단독 버전 설정을 손실 없이 자동 이관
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

        # 앞에 메가/CGV를 생략했을 때 자동 판별
        if not target_brand:
            joined_lower = " ".join(parts).lower()
            if "용산" in parts[0] or "아이맥스" in joined_lower or "imax" in joined_lower or "4dx" in joined_lower:
                target_brand = "cgv"
            else:
                target_brand = "megabox"

        theater_kws = [t.strip() for t in parts[0].split(",") if t.strip()]
        dates = parse_dates(parts)
        if not dates:
            send_telegram("⚠️ 날짜 형식을 확인해 주세요! (예: 오늘, 1206, 1206,1207)")
            continue

        default_scr = "아이맥스" if target_brand == "cgv" else "전체"
        screen_label = parts if len(parts) >= 3 else default_scr
        screens = expand_screens(screen_label)
        movies = [m.strip() for m in " ".join(parts[3:]).split(",") if m.strip()] if len(parts) >= 4 else []

        if target_brand == "megabox":
            matched = [
                name for code, name in mega_branches.items()
                if any(kw in name or kw == code for kw in theater_kws)
            ]
            if not matched:
                send_telegram(f"❌ 메가박스에서 '{parts[0]}' 지점을 찾지 못했습니다.")
                continue
            state["megabox"] = {
                "active": True,
                "theaters": theater_kws,
                "dates": dates,
                "screens": screens,
                "movies": movies,
            }
            # 메가박스 이력만 초기화 (CGV 이력은 보존)
            state["seen_ids"] = [s for s in state.get("seen_ids", []) if str(s).startswith("CGV_")]
            brand_title = "메가박스"
        else:
            matched = [
                name for code, name in BUILTIN_CGV_BRANCHES.items()
                if any(kw in name or kw == code for kw in theater_kws)
            ]
            if not matched:
                # 4자리 지점코드 직접 입력 허용 (예: CGV 0002 1206 아이맥스)
                matched = [kw for kw in theater_kws if re.fullmatch(r"\d{4}", kw)]
            if not matched:
                send_telegram(
                    f"❌ CGV 내장 지점(용산, 왕십리, 강남)에서 '{parts[0]}'을 찾지 못했습니다.\n"
                    f"다른 지점은 4자리 siteNo 코드로 입력해 주세요!"
                )
                continue
            state["cgv"] = {
                "active": True,
                "theaters": theater_kws,
                "dates": dates,
                "screens": screens,
                "movies": movies,
            }
            # CGV 이력만 초기화 (메가박스 이력은 보존)
            state["seen_ids"] = [s for s in state.get("seen_ids", []) if not str(s).startswith("CGV_")]
            brand_title = "CGV"

        send_telegram(
            f"✅ [{brand_title}] 감시 조건 변경 완료!\n"
            f"▪ 매칭 지점: {', '.join(matched)}\n"
            f"▪ 감시 날짜: {', '.join(dates)}\n"
            f"▪ 상영관: {screen_label}\n"
            f"▪ 영화: {', '.join(movies) if movies else '전체'}\n\n"
            f"지금 바로 시간표 조회를 시작합니다!"
        )

    return changed


def matches_slot(movie_nm: str, theater_nm: str, slot: dict) -> bool:
    if slot["movies"]:
        if not any(kw.lower() in movie_nm.lower() for kw in slot["movies"]):
            return False
    if slot["screens"]:
        if not any(kw.lower() in theater_nm.lower() for kw in slot["screens"]):
            return False
    return True


def check_megabox(session: requests.Session, mega_branches: dict, state: dict, seen_set: set) -> bool:
    slot = state["megabox"]
    if not slot.get("active", True):
        return False

    updated = False
    targets = {
        code: name for code, name in mega_branches.items()
        if any(kw in name or kw == code for kw in slot["theaters"])
    }

    for brch_no, brch_nm in targets.items():
        for play_de in slot["dates"]:
            try:
                payload = {
                    "masterType": "brch",
                    "detailType": "area",
                    "brchNo": brch_no,
                    "brchNo1": brch_no,
                    "brchNm": brch_nm,
                    "firstAt": "N",
                    "playDe": play_de,
                }
                resp = session.post(MEGA_SCHEDULE_URL, json=payload, headers=HEADERS, timeout=15)
                resp.raise_for_status()
                data = resp.json()
                if "megaMap" not in data:
                    resp = session.post(MEGA_SCHEDULE_URL, data=payload, headers=HEADERS, timeout=15)
                    resp.raise_for_status()
                    data = resp.json()
                schedules = [
                    it for it in (data.get("megaMap", {}).get("movieFormList", []) or [])
                    if it.get("playDe") == play_de
                ]
            except Exception as e:
                print(f"[경고] 메가박스 조회 오류 ({brch_nm}/{play_de}): {e}")
                continue

            newly_opened = []
            for item in schedules:
                schdl_no = str(item.get("playSchdlNo", ""))
                movie_nm = item.get("movieNm", "")
                theater_nm = item.get("theabExpoNm", "")
                if not schdl_no or schdl_no in seen_set:
                    continue
                if matches_slot(movie_nm, theater_nm, slot):
                    newly_opened.append(item)
                    seen_set.add(schdl_no)

            if newly_opened:
                date_str = f"{play_de[:4]}-{play_de[4:6]}-{play_de[6:]}"
                lines = [f"🎬 [메가박스 {brch_nm}] 예매 오픈! ({date_str})\n"]
                for it in newly_opened:
                    lines.append(
                        f"▪ {it.get('movieNm')} ({it.get('playKindNm', '')})\n"
                        f"  └ {it.get('theabExpoNm')} | {it.get('playStartTime')}~{it.get('playEndTime')} "
                        f"| 잔여 {it.get('restSeatCnt')}/{it.get('totSeatCnt')}석"
                    )
                lines.append(f"\n👉 예매 바로가기: {MEGA_BOOKING_URL}")
                send_telegram("\n".join(lines))
                updated = True

            time.sleep(random.uniform(1.0, 2.0))
    return updated


def format_hhmm(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) >= 4:
        return f"{digits[:2]}:{digits[2:4]}"
    return str(raw or "")


def parse_cgv_jsons(captured: list, site_no: str, play_de: str) -> tuple:
    """가로챈 CGV API JSON에서 오픈된 날짜 집합과 상영 회차 목록을 추출합니다."""
    open_ymds = set()
    items = []

    def walk(node, ctx):
        if isinstance(node, dict):
            new_ctx = dict(ctx)
            for k in ("scnYmd", "playYmd", "playDe"):
                if k in node and node[k]:
                    ymd_clean = re.sub(r"\D", "", str(node[k]))
                    if len(ymd_clean) == 8:
                        open_ymds.add(ymd_clean)
                        new_ctx["ymd"] = ymd_clean
            for k in ("movNm", "expoMovNm", "korMovNm", "movieNm"):
                if node.get(k):
                    new_ctx["movie"] = str(node[k]).strip()
            for k in ("scnsNm", "expoScnsNm", "hallNm", "thallNm", "scrnNm"):
                if node.get(k):
                    new_ctx["hall"] = str(node[k]).strip()
            for k in ("scnsKindNm", "movKindNm", "screenTypeNm", "playKindNm"):
                if node.get(k):
                    new_ctx["kind"] = str(node[k]).strip()

            start_val = None
            for k in ("scnStartTm", "scnsStartTm", "startTm", "strtTm", "playStartTime"):
                if node.get(k):
                    start_val = format_hhmm(node[k])
                    break

            if start_val and ":" in start_val and (new_ctx.get("hall") or new_ctx.get("movie")):
                item_ymd = new_ctx.get("ymd", play_de)
                if item_ymd == play_de:
                    end_val = ""
                    for k in ("scnEndTm", "scnsEndTm", "endTm", "playEndTime"):
                        if node.get(k):
                            end_val = format_hhmm(node[k])
                            break
                    rest = node.get("frSeatCnt", node.get("remSeatCnt", node.get("restSeatCnt", "?")))
                    tot = node.get("totSeatCnt", node.get("seatCnt", "?"))
                    hall_nm = new_ctx.get("hall", "상영관")
                    mov_nm = new_ctx.get("movie", "제목미상")
                    kind_nm = new_ctx.get("kind", "")
                    raw_id = node.get("scnscNo") or node.get("scnSchdlNo") or f"{hall_nm}_{start_val}_{mov_nm}"
                    items.append({
                        "id": f"CGV_{site_no}_{play_de}_{raw_id}",
                        "movieNm": mov_nm,
                        "theaterNm": f"{hall_nm} {kind_nm}".strip(),
                        "startTime": start_val,
                        "endTime": end_val,
                        "seatInfo": f"잔여 {rest}/{tot}석",
                    })

            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v, new_ctx)
        elif isinstance(node, list):
            for elem in node:
                walk(elem, ctx)

    for _, payload in captured:
        walk(payload, {})
    return open_ymds, items


def parse_cgv_dom_text(body_text: str, site_no: str, play_de: str) -> list:
    """SSR 렌더링 화면 텍스트에서 영화·상영관·시간·잔여석을 정밀 추출합니다."""
    items = []
    current_movie = "제목미상"
    current_hall = ""
    prev_line = ""

    rating_re = re.compile(
        r"^(.*?)\s*(전체\s*관람가|12세\s*관람가|15세\s*관람가|청소년\s*관람불가|"
        r"전체관람가|12세이상관람가|15세이상관람가|청소년관람불가|관람등급\s*미정)"
    )
    time_re = re.compile(
        r"(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})\s*(?:(\d+)\s*/\s*(\d+)\s*석|(매진|예매종료|준비중))(.*)$"
    )
    hall_re = re.compile(r"(IMAX|아이맥스|4DX|SCREENX|돌비|DOLBY|CINE|시네마|\d+관|[가-힣A-Za-z]+관)", re.I)

    for raw_line in body_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        r_match = rating_re.search(line)
        if r_match:
            candidate = r_match.group(1).strip()
            current_movie = candidate if candidate else (prev_line or current_movie)
            prev_line = line
            continue

        t_match = time_re.search(line)
        if t_match:
            start_tm, end_tm, rest_s, tot_s, closed_txt, tail = t_match.groups()
            if closed_txt == "예매종료":
                continue
            hall_nm = tail.strip() if (tail and "관" in tail) else current_hall
            if not hall_nm:
                hall_nm = "일반관"
            seat_str = "매진" if closed_txt == "매진" else (f"잔여 {rest_s}/{tot_s}석" if rest_s else closed_txt)
            items.append({
                "id": f"CGV_{site_no}_{play_de}_{hall_nm}_{start_tm}_{current_movie}",
                "movieNm": current_movie,
                "theaterNm": hall_nm,
                "startTime": start_tm,
                "endTime": end_tm,
                "seatInfo": seat_str,
            })
            prev_line = line
            continue

        if hall_re.search(line) and len(line) <= 60:
            current_hall = line

        prev_line = line

    return items


def check_cgv(state: dict, seen_set: set) -> bool:
    slot = state["cgv"]
    if not slot.get("active", True):
        return False

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[경고] playwright 미설치 상태입니다. megabox.yml을 업데이트해 주세요.")
        return False

    targets = {}
    for code, name in BUILTIN_CGV_BRANCHES.items():
        if any(kw in name or kw == code for kw in slot["theaters"]):
            targets[code] = name
    for kw in slot["theaters"]:
        if re.fullmatch(r"\d{4}", kw) and kw not in targets:
            targets[kw] = f"CGV({kw})"

    if not targets:
        return False

    updated = False
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        context = browser.new_context(
            locale="ko-KR",
            timezone_id="Asia/Seoul",
            user_agent=HEADERS["User-Agent"],
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()

        for site_no, site_nm in targets.items():
            for play_de in slot["dates"]:
                captured_jsons = []

                def on_resp(resp):
                    if "/api/v1/booking/" in resp.url and resp.status == 200:
                        try:
                            captured_jsons.append((resp.url, resp.json()))
                        except Exception:
                            pass

                page.on("response", on_resp)
                try:
                    url = (
                        f"{CGV_BOOKING_URL}?coCd=A420&scnYmd={play_de}"
                        f"&siteNo={site_no}&siteNm={quote(site_nm)}"
                    )
                    page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(4500)

                    # 브라우저 세션 내부에서 오픈된 날짜 목록 API 직접 확인 (미오픈 가짜 알림 완벽 차단)
                    ymd_api_data = page.evaluate(
                        """async (siteNo) => {
                            try {
                                const r = await fetch(`/api/v1/booking/searchSiteScnscYmdListByMov?coCd=A420&siteNo=${siteNo}`);
                                return r.ok ? await r.json() : null;
                            } catch (e) { return null; }
                        }""",
                        site_no,
                    )
                    if ymd_api_data:
                        captured_jsons.append(("ymd_check", ymd_api_data))

                    body_text = page.inner_text("body")
                    if ("잠시만 기다려" in body_text or "Access Denied" in body_text) and not captured_jsons:
                        print(f"[경고] CGV 대기열/해외IP 제한 감지 ({site_nm}/{play_de})")
                        continue

                    open_ymds, schedules = parse_cgv_jsons(captured_jsons, site_no, play_de)

                    # 오픈된 날짜 목록이 확인되었는데 목표 날짜가 없다면 아직 미오픈 상태!
                    if open_ymds and play_de not in open_ymds:
                        print(f"[CGV {site_nm}] {play_de} 미오픈 (현재 오픈일: {sorted(open_ymds)[-3:]})")
                        continue

                    if "scnYmd=" in page.url and f"scnYmd={play_de}" not in page.url:
                        print(f"[CGV {site_nm}] {play_de} 미오픈 리다이렉트 감지")
                        continue

                    if not schedules:
                        schedules = parse_cgv_dom_text(body_text, site_no, play_de)

                    # 중복 제거
                    dedup = {}
                    for sc in schedules:
                        dedup[sc["id"]] = sc

                    newly_opened = []
                    for sc_id, sc in dedup.items():
                        if sc_id in seen_set:
                            continue
                        if matches_slot(sc["movieNm"], sc["theaterNm"], slot):
                            newly_opened.append(sc)
                            seen_set.add(sc_id)

                    if newly_opened:
                        date_str = f"{play_de[:4]}-{play_de[4:6]}-{play_de[6:]}"
                        direct_link = f"{CGV_BOOKING_URL}?coCd=A420&scnYmd={play_de}&siteNo={site_no}"
                        lines = [f"🔥 [CGV {site_nm}] 예매 오픈! ({date_str})\n"]
                        for it in newly_opened:
                            end_part = f"~{it['endTime']}" if it["endTime"] else ""
                            lines.append(
                                f"▪ {it['movieNm']}\n"
                                f"  └ {it['theaterNm']} | {it['startTime']}{end_part} | {it['seatInfo']}"
                            )
                        lines.append(f"\n👉 빠른 예매 이동: {direct_link}")
                        send_telegram("\n".join(lines))
                        updated = True

                except Exception as e:
                    print(f"[경고] CGV 조회 오류 ({site_nm}/{play_de}): {e}")
                finally:
                    try:
                        page.remove_listener("response", on_resp)
                    except Exception:
                        pass

                time.sleep(random.uniform(1.5, 2.5))

        browser.close()
    return updated


def main() -> None:
    state = load_state()
    session = requests.Session()
    mega_branches = fetch_mega_branches(session)

    cmd_changed = process_telegram_commands(state, mega_branches)
    if cmd_changed:
        save_state(state)

    seen_set = set(state.get("seen_ids", []))
    mega_updated = False
    cgv_updated = False

    try:
        mega_updated = check_megabox(session, mega_branches, state, seen_set)
    except Exception as e:
        print(f"[오류] 메가박스 모듈 예외: {e}")

    try:
        cgv_updated = check_cgv(state, seen_set)
    except Exception as e:
        print(f"[오류] CGV 모듈 예외: {e}")

    if mega_updated or cgv_updated:
        state["seen_ids"] = list(seen_set)
        save_state(state)


if __name__ == "__main__":
    main()
