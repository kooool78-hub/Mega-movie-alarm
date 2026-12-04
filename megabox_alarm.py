# megabox_alarm.py (깃허브 Actions 24시간 무인 메가박스 전담 알림봇 - 무음 잠복형)
import json
import os
import re
import time
from datetime import datetime
import requests

print("🚀 [1/3] 메가박스 24시간 알림봇 가동 시작!", flush=True)

MEGA_SCHEDULE_URL = "https://www.megabox.co.kr/on/oh/ohc/Brch/schedulePage.do"
MEGA_BOOKING_URL = "https://www.megabox.co.kr/booking"
STATE_FILE = "seen_schedules.json"

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

BUILTIN_MEGA = {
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
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.megabox.co.kr/booking",
    "X-Requested-With": "XMLHttpRequest",
}


def load_state() -> dict:
    today_str = datetime.now().strftime("%Y%m%d")
    st = {
        "last_update_id": 0,
        "megabox": {
            "active": True,
            "theaters": ["송도"],
            "dates": [today_str],
            "screens": ["돌비", "dolby"],
            "movies": [],
        },
        "seen_ids": [],
    }
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                st["last_update_id"] = d.get("last_update_id", 0)
                st["seen_ids"] = d.get("seen_ids", [])
                if isinstance(d.get("megabox"), dict):
                    st["megabox"].update(d["megabox"])
        except Exception as e:
            print(f"[경고] 상태 파일 로드 오류: {e}", flush=True)
    return st


def save_state(st: dict) -> None:
    st["seen_ids"] = sorted(list(set(st.get("seen_ids", []))))
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def send_telegram(msg: str) -> None:
    print(msg, flush=True)
    if not BOT_TOKEN or not CHAT_ID:
        print("[경고] TELEGRAM_BOT_TOKEN 또는 CHAT_ID가 비어 있습니다.", flush=True)
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        r = requests.post(
            url,
            json={"chat_id": CHAT_ID, "text": msg, "disable_web_page_preview": True},
            timeout=10,
        )
        r.raise_for_status()
    except Exception as e:
        print(f"[경고] 텔레그램 발송 실패: {e}", flush=True)


def parse_dates(arg: str) -> list:
    today = datetime.now()
    out = []
    for raw in str(arg).split(","):
        t = raw.strip()
        if t == "오늘":
            out.append(today.strftime("%Y%m%d"))
            continue
        dg = re.sub(r"\D", "", t)
        if len(dg) == 4:
            yr = today.year if dg >= today.strftime("%m%d") else today.year + 1
            dg = f"{yr}{dg}"
        if len(dg) == 8:
            out.append(dg)
    return out


def expand_screens(arg: str) -> list:
    if not arg or arg in ("전체", "모두", "all", "ALL"):
        return []
    syn = {"돌비": ["돌비", "dolby"], "dolby": ["돌비", "dolby"]}
    res = []
    for it in str(arg).split(","):
        k = it.strip()
        res.extend(syn.get(k.lower(), [k]))
    return res


def process_commands(st: dict) -> bool:
    if not BOT_TOKEN or not CHAT_ID:
        return False
    offset = st.get("last_update_id", 0) + 1
    try:
        r = requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
            params={"offset": offset, "timeout": 4},
            timeout=10,
        )
        updates = r.json().get("result", [])
    except Exception as e:
        print(f"[경고] 텔레그램 업데이트 조회 실패: {e}", flush=True)
        return False

    if not updates:
        return False

    changed = False
    max_id = st.get("last_update_id", 0)

    for u in updates:
        max_id = max(max_id, u["update_id"])
        st["last_update_id"] = max_id
        changed = True
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id", "")) != CHAT_ID:
            continue
        txt = (m.get("text") or "").strip().lstrip("/")
        if not txt:
            continue
        low = txt.lower()

        # 1. 도움말 / 명령어 안내
        if low in ("도움말", "명령어", "help", "start", "?"):
            help_msg = (
                "📖 [메가박스 알림봇 명령어 안내]\n\n"
                "1️⃣ 감시 조건 설정\n"
                "▪ 형식: [지점] [날짜] [상영관] [영화명(선택)]\n"
                "  • 메가 송도 1206 돌비\n"
                "  • 송도 오늘 돌비\n"
                "  • 코엑스 1206,1207 돌비 아바타\n\n"
                "2️⃣ 상태 및 제어\n"
                "▪ 상태 : 현재 감시 조건 및 가동 여부 확인\n"
                "▪ 중지 : 감시 알림 일시 정지 (예매 성공 시)\n"
                "▪ 시작 : 감시 알림 재개\n\n"
                "3️⃣ 기타 안내\n"
                "▪ 평상시에는 불필요한 알림 없이 무음 잠복하며, 예매가 열렸을 때만 알림이 울립니다."
            )
            send_telegram(help_msg)
            continue

        # 2. 상태 확인
        if low in ("상태", "메가상태"):
            s = st["megabox"]
            ic = "🟢 감시 중" if s.get("active", True) else "⏸️ 중지됨"
            sc = ", ".join(s["screens"]) if s["screens"] else "전체"
            mv = ", ".join(s["movies"]) if s["movies"] else "전체"
            send_telegram(
                f"📊 [메가박스 알림봇 현재 설정]\n"
                f"상태: {ic}\n"
                f"▪ 지점: {', '.join(s['theaters'])}\n"
                f"▪ 날짜: {', '.join(s['dates'])}\n"
                f"▪ 상영관: {sc} | 영화: {mv}"
            )
            continue

        # 3. 중지 ('상태 중지', '중단' 등 복합어 오작동 방지)
        if low in ("중지", "메가중지", "상태 중지", "상태중지", "중단", "stop"):
            st["megabox"]["active"] = False
            send_telegram("⏸️ 메가박스 감시가 일시 중지되었습니다.")
            continue

        # 4. 재개
        if low in ("시작", "메가시작", "재개", "start"):
            st["megabox"]["active"] = True
            send_telegram("▶️ 메가박스 감시가 재개되었습니다.")
            continue

        parts = txt.split()
        if parts and parts[0] in ("메가", "메가박스"):
            parts = parts[1:]

        if len(parts) >= 2:
            tkws = [x.strip() for x in parts[0].split(",") if x.strip()]
            dates = parse_dates(parts[1])
            if not dates:
                send_telegram("⚠️ 날짜 형식이 올바르지 않습니다.\n예시: 오늘, 1206, 1206,1207\n(도움말 확인: '도움말' 입력)")
                continue
            scr_lbl = parts[2] if len(parts) >= 3 else "돌비"
            screens = expand_screens(scr_lbl)
            movies = [x.strip() for x in " ".join(parts[3:]).split(",") if x.strip()] if len(parts) >= 4 else []

            matched = [nm for cd, nm in BUILTIN_MEGA.items() if any(k in nm or k == cd for k in tkws)]
            if not matched:
                send_telegram(f"❌ 메가박스 '{parts[0]}' 지점을 찾을 수 없습니다. (지원: 송도, 코엑스, 남양주 등)")
                continue

            st["megabox"] = {
                "active": True,
                "theaters": tkws,
                "dates": dates,
                "screens": screens,
                "movies": movies,
            }
            send_telegram(
                f"✅ [메가박스] 감시 조건 변경 완료!\n"
                f"▪ 지점: {', '.join(matched)}\n"
                f"▪ 날짜: {', '.join(dates)}\n"
                f"▪ 상영관: {scr_lbl}"
            )

    # [핵심] 텔레그램 서버에 확인 신호(ACK)를 보내 과거 대기열 완전 삭제
    try:
        requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
            params={"offset": max_id + 1, "limit": 1},
            timeout=5,
        )
    except Exception:
        pass

    return changed


def check_megabox(sess: requests.Session, st: dict, seen: set) -> bool:
    slot = st["megabox"]
    if not slot.get("active", True):
        print("⏸️ [메가박스] 현재 일시 중지 상태입니다.", flush=True)
        return False

    upd = False
    targets = {cd: nm for cd, nm in BUILTIN_MEGA.items() if any(k in nm or k == cd for k in slot["theaters"])}
    for code, name in targets.items():
        for dt in slot["dates"]:
            try:
                pl = {
                    "masterType": "brch",
                    "detailType": "area",
                    "brchNo": code,
                    "brchNo1": code,
                    "brchNm": name,
                    "firstAt": "N",
                    "playDe": dt,
                }
                r = sess.post(MEGA_SCHEDULE_URL, json=pl, headers=HEADERS, timeout=15)
                d = r.json()
                if "megaMap" not in d:
                    d = sess.post(MEGA_SCHEDULE_URL, data=pl, headers=HEADERS, timeout=15).json()

                schs = [x for x in (d.get("megaMap", {}).get("movieFormList", []) or []) if x.get("playDe") == dt]
                print(f"🎬 [메가박스 {name}] {dt}: {len(schs)}건 조회됨", flush=True)

                opened = []
                for it in schs:
                    sid = str(it.get("playSchdlNo", ""))
                    if sid and sid not in seen:
                        mv = it.get("movieNm", "")
                        th = it.get("theabExpoNm", "")
                        if slot["movies"] and not any(k.lower() in mv.lower() for k in slot["movies"]):
                            continue
                        if slot["screens"] and not any(k.lower() in f"{th} {mv}".lower() for k in slot["screens"]):
                            continue
                        opened.append(it)
                        seen.add(sid)

                if opened:
                    lines = [f"🎬 [메가박스 {name}] 예매 오픈! ({dt[:4]}-{dt[4:6]}-{dt[6:]})\n"]
                    for it in opened:
                        lines.append(
                            f"▪ {it.get('movieNm')} ({it.get('playKindNm','')})\n"
                            f"  └ {it.get('theabExpoNm')} | {it.get('playStartTime')}~{it.get('playEndTime')} | 잔여 {it.get('restSeatCnt')}/{it.get('totSeatCnt')}석"
                        )
                    lines.append(f"\n👉 빠른 예매 바로가기: {MEGA_BOOKING_URL}")
                    send_telegram("\n".join(lines))
                    upd = True
            except Exception as e:
                print(f"[경고] 메가박스 조회 오류: {e}", flush=True)
    return upd


def main() -> None:
    st = load_state()
    sess = requests.Session()
    cmd_ok = process_commands(st)
    if cmd_ok:
        save_state(st)

    seen = set(st.get("seen_ids", []))
    print("🔎 [2/3] 메가박스 상영시간표 조회 중...", flush=True)
    m_up = check_megabox(sess, st, seen)
    if m_up:
        st["seen_ids"] = list(seen)
        save_state(st)

    print("✅ [3/3] 메가박스 점검 완료!", flush=True)


if __name__ == "__main__":
    main()
