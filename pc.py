"""말로 PC 다루기. 되돌리기 어려운 일(파일 삭제·이동, 설치, 명령 실행, PC 끄기)은 일부러 넣지 않음."""
import ctypes
import ctypes.wintypes as wt
import datetime
import difflib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
import winreg

user32 = ctypes.windll.user32
KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
SITES = {"youtube": ("https://www.youtube.com", "https://www.youtube.com/results?search_query="),
         "google": ("https://www.google.com", "https://www.google.com/search?q="),
         "naver": ("https://www.naver.com", "https://search.naver.com/search.naver?query="),
         "naver_map": ("https://map.naver.com", "https://map.naver.com/p/search/"),
         "coupang": ("https://www.coupang.com", "https://www.coupang.com/np/search?q="),
         "gmail": ("https://mail.google.com", "https://mail.google.com/mail/u/0/#search/"),
         "calendar": ("https://calendar.google.com", "https://calendar.google.com/calendar/u/0/r/search?q=")}
ALIAS = {"크롬": "chrome", "엣지": "edge", "엑셀": "excel", "워드": "word", "파워포인트": "powerpoint", "피피티": "powerpoint", "아웃룩": "outlook",
         "카톡": "카카오톡", "포토샵": "photoshop", "탐색기": "파일 탐색기", "팀즈": "teams", "줌": "zoom", "노트패드": "메모장", "캡처": "캡처 도구"}
# 여는 것만으로 무언가 실행될 수 있는 파일은 빼고, 문서·그림·음악·영상만
OPENABLE = set("pdf doc docx xls xlsx csv ppt pptx hwp hwpx txt md jpg jpeg png gif webp bmp heic mp3 wav m4a flac mp4 mov mkv avi".split())
_apps = (0.0, [])
_found = []


def _press(vk, times=1):
    for _ in range(times):
        user32.keybd_event(vk, 0, 1, 0)
        user32.keybd_event(vk, 0, 3, 0)


def _norm(s):
    return re.sub(r"[\s\-_.]+", "", str(s)).lower()


def apps():
    """시작 메뉴에 있는 프로그램만 (이름, 실행 이름)."""
    global _apps
    if time.time() - _apps[0] > 600 or not _apps[1]:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
        lst = json.loads(r.stdout.decode("utf-8-sig", "replace") or "[]")
        lst = lst if isinstance(lst, list) else [lst]
        lst = [(a["Name"], a["AppID"]) for a in lst if not re.search(r"uninstall|제거|삭제|^https?:", a["Name"] + " " + a["AppID"], re.I)]
        _apps = (time.time(), lst)
    return _apps[1]


def open_app(name):
    q = _norm(ALIAS.get(str(name).strip(), name))
    if not q:
        return {"error": "프로그램 이름이 비어 있음"}
    lst = apps()
    hit = [a for a in lst if _norm(a[0]) == q] or sorted((a for a in lst if q in _norm(a[0])), key=lambda a: len(a[0]))
    if not hit:
        near = difflib.get_close_matches(q, [_norm(a[0]) for a in lst], 5, 0.5)
        return {"error": "그런 프로그램이 없음", "similar": [a[0] for a in lst if _norm(a[0]) in near]}
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + hit[0][1]])
    return {"opened": hit[0][0]}


def open_site(site="", query="", url=""):
    if url:
        u = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        if u.scheme not in ("http", "https") or not u.hostname or "." not in u.hostname or u.username:
            return {"error": "열 수 없는 주소"}
        target = u.geturl()
    elif site in SITES:
        target = SITES[site][1] + urllib.parse.quote(str(query)[:200]) if query else SITES[site][0]
    else:
        return {"error": "site 또는 url 이 필요함", "sites": list(SITES)}
    webbrowser.open(target)
    if query:
        return {"opened": f"{site} 검색 결과 화면", "note": "검색 결과만 열었고 재생이나 선택은 하지 않았음. 사용자가 화면에서 고르면 된다고 말할 것"}
    return {"opened": target[:150]}


def volume(action, percent=None):
    if action == "set" and percent is not None:
        p = max(0, min(100, int(percent)))
        _press(0xAE, 50)          # 한 번에 2%씩 → 끝까지 내린 뒤 올림
        _press(0xAF, round(p / 2))
        return {"pc_volume": p}
    if action in ("up", "down"):
        _press(0xAF if action == "up" else 0xAE, 5)
    elif action == "mute":
        _press(0xAD)
    else:
        return {"error": "set(percent 필요)·up·down·mute 가운데 하나"}
    return {"done": action}


def media(action):
    if action not in KEYS:
        return {"error": "모르는 동작"}
    _press(KEYS[action])
    return {"done": action}


# ── 창 ──
def windows():
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        n = user32.GetWindowTextLengthW(h)
        cloaked = wt.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
        if n and user32.IsWindowVisible(h) and not cloaked.value and not user32.GetWindow(h, 4) and not user32.GetWindowLongW(h, -20) & 0x80:
            b = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, b, n + 1)
            if b.value not in ("Program Manager", "Windows 입력 환경"):
                out.append((h, b.value))
        return True
    user32.EnumWindows(each, 0)
    return out


def window(action, title=""):
    if action == "list":
        return {"windows": [t[:80] for _, t in windows()][:20]}
    if action == "show_desktop":
        user32.keybd_event(0x5B, 0, 0, 0)
        _press(0x44)
        user32.keybd_event(0x5B, 0, 2, 0)
        return {"done": action}
    q = _norm(ALIAS.get(str(title).strip(), title))
    hit = [w for w in windows() if q and q in _norm(w[1])]
    if len(hit) != 1:
        return {"error": "해당하는 창이 없음" if not hit else "여러 창이 해당됨. 어느 것인지 물어볼 것", "windows": [t[:80] for _, t in (hit or windows())][:15]}
    h, t = hit[0]
    if action == "close":
        user32.PostMessageW(h, 0x10, 0, 0)      # 강제로 끄지 않음 → 저장 안 한 내용이 있으면 프로그램이 물어봄
    elif action == "minimize":
        user32.ShowWindow(h, 6)
    elif action == "maximize":
        user32.ShowWindow(h, 3)
    elif action == "focus":
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)
        _press(0x12)                            # Alt 를 한 번 눌러야 다른 창을 앞으로 가져올 수 있음
        user32.SetForegroundWindow(h)
    else:
        return {"error": "모르는 동작"}
    return {"done": action, "window": t[:80]}


# ── 파일 찾기·열기 ──
def _folders():
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            for n in ("Desktop", "Personal", "{374DE290-123F-4565-9164-39C4925E467B}", "My Pictures", "My Music", "My Video"):
                try:
                    out.append(os.path.expandvars(winreg.QueryValueEx(k, n)[0]))
                except OSError:
                    pass
    except OSError:
        pass
    return [p for p in dict.fromkeys(out) if os.path.isdir(p)]


def find_file(query):
    """바탕화면·문서·다운로드·사진·음악·동영상에서 이름으로 찾음."""
    global _found
    words = [w for w in re.split(r"\s+", str(query).lower().strip()) if w]
    if not words:
        return {"error": "찾을 이름이 비어 있음"}
    hits, seen, end = [], set(), time.time() + 6
    for root in _folders():
        for folder, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if not x.startswith((".", "$", "_")) and x.lower() not in ("node_modules", "venv", "build", "dist")]
            for f in files:
                p = os.path.join(folder, f)
                if f.rsplit(".", 1)[-1].lower() in OPENABLE and all(w in f.lower() for w in words) and p not in seen:
                    seen.add(p)
                    try:
                        hits.append((os.path.getmtime(p), p))
                    except OSError:
                        pass
            if time.time() > end:
                break
    _found = [p for _, p in sorted(hits, reverse=True)[:8]]
    return {"files": [{"number": i + 1, "name": os.path.basename(p), "folder": os.path.basename(os.path.dirname(p)),
                       "date": datetime.date.fromtimestamp(os.path.getmtime(p)).isoformat()} for i, p in enumerate(_found)]}


def open_file(number):
    i = int(number) - 1
    if not 0 <= i < len(_found) or not os.path.exists(_found[i]):
        return {"error": "먼저 find_file 로 찾을 것"}
    os.startfile(_found[i])
    return {"opened": os.path.basename(_found[i])}


# ── 그 밖 ──
def screenshot():
    from PIL import ImageGrab
    folder = os.path.join(os.path.expanduser("~"), "Pictures", "AI 비서 화면")
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, f"화면_{datetime.datetime.now():%Y%m%d_%H%M%S}.png")
    ImageGrab.grab(all_screens=True).save(p)
    return {"saved": os.path.basename(p), "folder": "사진 > AI 비서 화면"}


def status():
    class Mem(ctypes.Structure):
        _fields_ = [("len", wt.DWORD), ("load", wt.DWORD)] + [(n, ctypes.c_ulonglong) for n in "abcdefg"]

    class Pow(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("r", ctypes.c_ubyte), ("a", wt.DWORD), ("b", wt.DWORD)]
    m, p = Mem(), Pow()
    m.len = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p))
    d = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    return {"memory_used_percent": m.load, "disk_free_gb": d.free // 2 ** 30, "disk_total_gb": d.total // 2 ** 30,
            "battery_percent": p.pct if p.pct <= 100 else None, "plugged_in": p.ac == 1}


def lock():
    user32.LockWorkStation()
    return {"done": "locked"}


def run(name, a):
    return {"pc_open_app": lambda: open_app(a.get("name", "")),
            "pc_open_site": lambda: open_site(a.get("site", ""), a.get("query", ""), a.get("url", "")),
            "pc_volume": lambda: volume(a.get("action"), a.get("percent")), "pc_media": lambda: media(a.get("action")),
            "pc_window": lambda: window(a.get("action"), a.get("title", "")), "pc_find_file": lambda: find_file(a.get("query", "")),
            "pc_open_file": lambda: open_file(a.get("number", 0)), "pc_screenshot": screenshot, "pc_status": status, "pc_lock": lock}[name]()


def _t(name, desc, props=None, req=()):
    return {"name": name, "description": desc, "parameters": {"type": "OBJECT", "properties": props or {}, "required": list(req)}}


S, N = {"type": "STRING"}, {"type": "NUMBER"}
E = lambda *v: {"type": "STRING", "enum": list(v)}
TOOLS = [
    _t("pc_open_app", "PC에 설치된 프로그램을 연다. 비슷한 이름만 있으면 similar 를 보고 다시 부른다.", {"name": S}, ["name"]),
    _t("pc_open_site", "PC 브라우저로 사이트를 열거나 그 안에서 검색한다. 유튜브 영상·노래를 틀어 달라면 site=youtube 와 query (검색 결과까지만 열리고 저절로 재생되지는 않음).",
       {"site": E(*SITES), "query": S, "url": {"type": "STRING", "description": "사용자가 직접 말한 주소일 때만"}}),
    _t("pc_volume", "PC 자체의 소리 크기. (비서 목소리 크기가 아님)", {"action": E("set", "up", "down", "mute"), "percent": N}, ["action"]),
    _t("pc_media", "PC에서 재생 중인 음악·영상을 재생/일시정지, 다음, 이전, 정지", {"action": E(*KEYS)}, ["action"]),
    _t("pc_window", "PC의 창 목록, 앞으로, 최소화, 최대화, 닫기, 바탕화면 보기", {"action": E("list", "focus", "minimize", "maximize", "close", "show_desktop"), "title": S}, ["action"]),
    _t("pc_find_file", "PC의 문서·사진·음악·영상 파일을 이름으로 찾는다", {"query": S}, ["query"]),
    _t("pc_open_file", "pc_find_file 로 찾은 파일을 번호로 연다", {"number": N}, ["number"]),
    _t("pc_screenshot", "PC 화면을 찍어 사진 폴더에 저장한다 (사진은 이 PC에만 남음)"),
    _t("pc_status", "PC의 전지, 메모리, 디스크 남은 용량"),
    _t("pc_lock", "PC를 잠근다. 사용자가 분명히 잠그라고 했을 때만"),
]
