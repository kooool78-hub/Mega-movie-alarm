# megabox_alarm.py
import json, os, random, re, time
from datetime import datetime
from urllib.parse import quote
import requests

print("🚀 [1/4] 통합 영화 알림봇 가동 시작!", flush=True)

MEGA_LIST_URL = "https://www.megabox.co.kr/theater/list"
MEGA_SCHEDULE_URL = "https://www.megabox.co.kr/on/oh/ohc/Brch/schedulePage.do"
MEGA_BOOKING_URL = "https://www.megabox.co.kr/booking"
CGV_BOOKING_URL = "https://cgv.co.kr/cnm/movieBook/cinema"
STATE_FILE = "seen_schedules.json"

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

BUILTIN_MEGA = {
    "4062": "송도(트리플스트리트)", "1351": "코엑스", "0019": "남양주현대아울렛 스페이스원",
    "4421": "안성스타필드", "0028": "대전신세계 아트앤사이언스", "7011": "대구신세계(동대구)",
    "4104": "수원AK플라자(수원역)", "4651": "하남스타필드", "1372": "강남", "1581": "목동",
}
BUILTIN_CGV = {
    "0013": "용산아이파크몰", "0074": "왕십리", "0056": "강남",
    "0002": "인천", "0196": "판교", "0059": "영등포",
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
        "megabox": {"active": True, "theaters": ["송도"], "dates": [today_str], "screens": ["돌비", "dolby"], "movies": []},
        "cgv": {"active": True, "theaters": ["용산"], "dates": [today_str], "screens": ["imax", "아이맥스"], "movies": []},
        "seen_ids": [],
    }
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                if "megabox" not in d and "theaters" in d:
                    st["last_update_id"] = d.get("last_update_id", 0)
                    st["seen_ids"] = d.get("seen_ids", [])
                    st["megabox"] = {
                        "active": d.get("active", True),
                        "theaters": d.get("theaters", ["송도"]),
                        "dates": d.get("dates", [today_str]),
                        "screens": d.get("screens", ["돌비", "dolby"]),
                        "movies": d.get("movies", []),
                    }
                else:
                    st["last_update_id"] = d.get("last_update_id", 0)
                    st["seen_ids"] = d.get("seen_ids", [])
                    if isinstance(d.get("megabox"), dict):
                        st["megabox"].update(d["megabox"])
                    if isinstance(d.get("cgv"), dict):
                        st["cgv"].update(d["cgv"])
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
        print("[경고] TELEGRAM 토큰/CHAT_ID 비어 있음!", flush=True)
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    chunks, cur = [], ""
    for line in msg.split("\n"):
        if len(cur) + len(line) + 1 > 3800:
            chunks.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        chunks.append(cur)
    for c in chunks:
        try:
            r = requests.post(url, json={"chat_id": CHAT_ID, "text": c, "disable_web_page_preview": True}, timeout=10)
            r.raise_for_status()
            time.sleep(0.3)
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
    syn = {
        "돌비": ["돌비", "dolby"], "아이맥스": ["imax", "아이맥스"], "imax": ["imax", "아이맥스"],
        "포디": ["4dx", "mx4d", "4d"], "4dx": ["4dx"], "스크린x": ["screenx", "스크린x"],
    }
    res = []
    for it in str(arg).split(","):
        k = it.strip()
        res.extend(syn.get(k.lower(), syn.get(k, [k])))
    return res


def format_status(st: dict) -> str:
    def fmt(lbl, s):
        ic = "🟢 감시 중" if s.get("active", True) else "⏸️ 중지됨"
        sc = ", ".join(s["screens"]) if s["screens"] else "전체"
        mv = ", ".join(s["movies"]) if s["movies"] else "전체"
        return f"[{lbl}] {ic}\n▪ 지점: {', '.join(s['theaters'])} | 날짜: {', '.join(s['dates'])}\n▪ 상영관: {sc} | 영화: {mv}"
    return "📊 [통합 알림봇 현재 설정]\n\n" + fmt("메가박스", st["megabox"]) + "\n\n" + fmt("CGV", st["cgv"])


def process_commands(st: dict, mega_map: dict) -> bool:
    if not BOT_TOKEN or not CHAT_ID:
        return False
    offset = st.get("last_update_id", 0) + 1
    try:
        r = requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates", params={"offset": offset, "timeout": 4}, timeout=10)
        updates = r.json().get("result", [])
    except Exception as e:
        print(f"[경고] 명령어 조회 오류: {e}", flush=True)
        return False

    print(f"📩 [2/4] 새 텔레그램 메시지 {len(updates)}건 확인됨", flush=True)
    changed = False
    for u in updates:
        st["last_update_id"] = max(st.get("last_update_id", 0), u["update_id"])
        changed = True
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id", "")) != CHAT_ID:
            continue
        txt = (m.get("text") or "").strip().lstrip("/")
        if not txt or txt.lower() in ("안녕", "안녕하세요", "hi"):
            continue
        low = txt.lower()
        if low in ("도움말", "start", "help", "?"):
            send_telegram("🤖 명령어 예시:\n• 메가 송도 1206 돌비\n• CGV 용산 오늘 아이맥스\n• 상태 / 중지 / 시작")
            continue
        if txt == "상태":
            send_telegram(format_status(st))
            continue
        if low in ("중지", "메가중지", "cgv중지"):
            if low in ("중지", "메가중지"): st["megabox"]["active"] = False
            if low in ("중지", "cgv중지"): st["cgv"]["active"] = False
            send_telegram("⏸️ 일시 중지 완료!\n\n" + format_status(st))
            continue
        if low in ("시작", "메가시작", "cgv시작"):
            if low in ("시작", "메가시작"): st["megabox"]["active"] = True
            if low in ("시작", "cgv시작"): st["cgv"]["active"] = True
            send_telegram("▶️ 감시 재개 완료!\n\n" + format_status(st))
            continue

        parts = txt.split()
        brand = None
        if parts and parts[0].lower() in ("cgv", "씨지브이"):
            brand, parts = "cgv", parts[1:]
        elif parts and parts[0] in ("메가", "메가박스"):
            brand, parts = "megabox", parts[1:]

        if len(parts) < 2:
            send_telegram("⚠️ 예: '메가 송도 1206 돌비' 또는 'CGV 용산 오늘 아이맥스'")
            continue
        if not brand:
            jl = " ".join(parts).lower()
            brand = "cgv" if ("용산" in parts[0] or "아이맥스" in jl or "imax" in jl or "4dx" in jl) else "megabox"

        tkws = [x.strip() for x in parts[0].split(",") if x.strip()]
        dates = parse_dates(parts[1])
        if not dates:
            send_telegram("⚠️ 날짜 오류! 예: 오늘, 1206, 1206,1207")
            continue
        scr_lbl = parts[2] if len(parts) >= 3 else ("아이맥스" if brand == "cgv" else "전체")
        screens = expand_screens(scr_lbl)
        movies = [x.strip() for x in " ".join(parts[3:]).split(",") if x.strip()] if len(parts) >= 4 else []

        if brand == "megabox":
            matched = [nm for cd, nm in mega_map.items() if any(k in nm or k == cd for k in tkws)]
            if not matched:
                send_telegram(f"❌ 메가박스 '{parts[0]}' 지점 없음")
                continue
            st["megabox"] = {"active": True, "theaters": tkws, "dates": dates, "screens": screens, "movies": movies}
            st["seen_ids"] = [s for s in st.get("seen_ids", []) if str(s).startswith("CGV_")]
            b_nm = "메가박스"
        else:
            matched = [nm for cd, nm in BUILTIN_CGV.items() if any(k in nm or k == cd for k in tkws)]
            if not matched:
                matched = [k for k in tkws if re.fullmatch(r"\d{4}", k)]
            if not matched:
                send_telegram(f"❌ CGV '{parts[0]}' 지점 없음 (용산,왕십리,강남,인천,판교,영등포 지원)")
                continue
            st["cgv"] = {"active": True, "theaters": tkws, "dates": dates, "screens": screens, "movies": movies}
            st["seen_ids"] = [s for s in st.get("seen_ids", []) if not str(s).startswith("CGV_")]
            b_nm = "CGV"

        send_telegram(f"✅ [{b_nm}] 감시 조건 변경 완료!\n▪ 지점: {', '.join(matched)}\n▪ 날짜: {', '.join(dates)}\n▪ 상영관: {scr_lbl}")
    return changed


def matches_slot(mv: str, th: str, slot: dict) -> bool:
    if slot["movies"] and not any(k.lower() in mv.lower() for k in slot["movies"]):
        return False
    if slot["screens"]:
        comb = f"{th} {mv}".lower()
        if not any(k.lower() in comb for k in slot["screens"]):
            return False
    return True


def check_megabox(sess: requests.Session, mega_map: dict, st: dict, seen: set) -> bool:
    slot = st["megabox"]
    if not slot.get("active", True):
        return False
    upd = False
    targets = {cd: nm for cd, nm in mega_map.items() if any(k in nm or k == cd for k in slot["theaters"])}
    for code, name in targets.items():
        for dt in slot["dates"]:
            try:
                pl = {"masterType": "brch", "detailType": "area", "brchNo": code, "brchNo1": code, "brchNm": name, "firstAt": "N", "playDe": dt}
                r = sess.post(MEGA_SCHEDULE_URL, json=pl, headers=HEADERS, timeout=15)
                d = r.json()
                if "megaMap" not in d:
                    d = sess.post(MEGA_SCHEDULE_URL, data=pl, headers=HEADERS, timeout=15).json()
                schs = [x for x in (d.get("megaMap", {}).get("movieFormList", []) or []) if x.get("playDe") == dt]
                print(f"🎬 [메가박스 {name}] {dt}: {len(schs)}건 조회", flush=True)
                opened = []
                for it in schs:
                    sid = str(it.get("playSchdlNo", ""))
                    if sid and sid not in seen and matches_slot(it.get("movieNm", ""), it.get("theabExpoNm", ""), slot):
                        opened.append(it)
                        seen.add(sid)
                if opened:
                    lines = [f"🎬 [메가박스 {name}] 예매 오픈! ({dt[:4]}-{dt[4:6]}-{dt[6:]})\n"]
                    for it in opened:
                        lines.append(f"▪ {it.get('movieNm')} ({it.get('playKindNm','')})\n  └ {it.get('theabExpoNm')} | {it.get('playStartTime')}~{it.get('playEndTime')} | 잔여 {it.get('restSeatCnt')}/{it.get('totSeatCnt')}석")
                    lines.append(f"\n👉 예매: {MEGA_BOOKING_URL}")
                    send_telegram("\n".join(lines))
                    upd = True
            except Exception as e:
                print(f"[경고] 메가박스 오류: {e}", flush=True)
    return upd


def check_cgv(st: dict, seen: set) -> bool:
    slot = st["cgv"]
    if not slot.get("active", True):
        return False
    from playwright.sync_api import sync_playwright
    targets = {cd: nm for cd, nm in BUILTIN_CGV.items() if any(k in nm or k == cd for k in slot["theaters"])}
    for k in slot["theaters"]:
        if re.fullmatch(r"\d{4}", k) and k not in targets:
            targets[k] = f"CGV({k})"
    if not targets:
        return False

    upd = False
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = br.new_context(locale="ko-KR", timezone_id="Asia/Seoul", user_agent=HEADERS["User-Agent"])
        page = ctx.new_page()

        for site_no, site_nm in targets.items():
            for dt in slot["dates"]:
                jsons = []
                def on_resp(resp):
                    if resp.status == 200 and ("/api/" in resp.url or "json" in resp.headers.get("content-type", "")):
                        try: jsons.append(resp.json())
                        except Exception: pass
                page.on("response", on_resp)
                try:
                    url = f"{CGV_BOOKING_URL}?coCd=A420&scnYmd={dt}&siteNo={site_no}&siteNm={quote(site_nm)}"
                    page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(4500)
                    nd = page.evaluate("() => { const e = document.getElementById('__NEXT_DATA__'); return e ? JSON.parse(e.textContent) : null; }")
                    if nd: jsons.append(nd)
                    body = page.inner_text("body")
                    print(f"🔥 [CGV {site_nm}] {dt} 접속완료 | JSON {len(jsons)}개 | 텍스트 {len(body)}자", flush=True)

                    open_ymds, items = set(), []
                    def walk(node, c):
                        if isinstance(node, dict):
                            nc = dict(c)
                            for k in ("scnYmd", "playYmd", "playDe"):
                                if node.get(k):
                                    ym = re.sub(r"\D", "", str(node[k]))
                                    if len(ym) == 8: open_ymds.add(ym); nc["ymd"] = ym
                            for k in ("movNm", "expoMovNm", "korMovNm", "movieNm", "prodNm"):
                                if isinstance(node.get(k), str) and node[k].strip(): nc["mv"] = node[k].strip()
                            for k in ("scnsNm", "expoScnsNm", "hallNm", "thallNm", "scrnNm"):
                                if isinstance(node.get(k), str) and node[k].strip(): nc["hl"] = node[k].strip()
                            for k in ("scnsKindNm", "movKindNm", "screenTypeNm", "spclHallNm"):
                                if isinstance(node.get(k), str) and node[k].strip(): nc["kd"] = node[k].strip()
                            st_tm = None
                            for k in ("scnStartTm", "scnsStartTm", "startTm", "strtTm", "playStartTime"):
                                if node.get(k):
                                    dg = re.sub(r"\D", "", str(node[k]))
                                    if len(dg) >= 4: st_tm = f"{dg[:2]}:{dg[2:4]}"; break
                            if st_tm and (nc.get("hl") or nc.get("mv")):
                                if nc.get("ymd", dt) == dt:
                                    hl = f"{nc.get('hl','')} {nc.get('kd','')}".strip() or "상영관"
                                    mv = nc.get("mv", "제목미상")
                                    rest = node.get("frSeatCnt", node.get("remSeatCnt", node.get("restSeatCnt", "?")))
                                    tot = node.get("totSeatCnt", node.get("seatCnt", "?"))
                                    rid = node.get("scnscNo") or node.get("scnSchdlNo") or f"{hl}_{st_tm}_{mv}"
                                    items.append({"id": f"CGV_{site_no}_{dt}_{rid}", "mv": mv, "hl": hl, "tm": st_tm, "st": f"잔여 {rest}/{tot}석"})
                            for v in node.values():
                                if isinstance(v, (dict, list)): walk(v, nc)
                        elif isinstance(node, list):
                            for el in node: walk(el, c)
                    for j in jsons: walk(j, {})

                    if open_ymds and dt not in open_ymds:
                        print(f"[CGV {site_nm}] {dt} 미오픈 (열린날짜: {sorted(open_ymds)[-3:]})", flush=True)
                        continue
                    print(f"🔥 [CGV {site_nm}] {dt} 추출 회차: {len(items)}건", flush=True)
                    if not items and body:
                        print("[CGV 텍스트 미리보기]", " / ".join([x.strip() for x in body.splitlines() if x.strip()][:12])[:250], flush=True)

                    dedup = {x["id"]: x for x in items}
                    opened = []
                    for sid, sc in dedup.items():
                        if sid not in seen and matches_slot(sc["mv"], sc["hl"], slot):
                            opened.append(sc)
                            seen.add(sid)
                    if opened:
                        lines = [f"🔥 [CGV {site_nm}] 예매 오픈! ({dt[:4]}-{dt[4:6]}-{dt[6:]})\n"]
                        for it in opened:
                            lines.append(f"▪ {it['mv']}\n  └ {it['hl']} | {it['tm']} | {it['st']}")
                        lines.append(f"\n👉 예매: {CGV_BOOKING_URL}?coCd=A420&scnYmd={dt}&siteNo={site_no}")
                        send_telegram("\n".join(lines))
                        upd = True
                except Exception as e:
                    print(f"[경고] CGV 오류 ({site_nm}/{dt}): {e}", flush=True)
                finally:
                    try: page.remove_listener("response", on_resp)
                    except Exception: pass
        br.close()
    return upd


def main() -> None:
    st = load_state()
    sess = requests.Session()
    mega_map = dict(BUILTIN_MEGA)
    cmd_ok = process_commands(st, mega_map)
    if cmd_ok:
        save_state(st)
    seen = set(st.get("seen_ids", []))
    print("🔎 [3/4] 극장 시간표 조회 시작...", flush=True)
    m_up = check_megabox(sess, mega_map, st, seen)
    c_up = check_cgv(st, seen)
    if m_up or c_up:
        st["seen_ids"] = list(seen)
        save_state(st)
    print("✅ [4/4] 점검 완료!", flush=True)


if __name__ == "__main__":
    main()
