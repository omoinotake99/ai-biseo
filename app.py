"""AI 비서 — 시작점 (창 + 알림 영역 아이콘). 구조는 도깨비 목소리 app.py 를 따름.

  AIBiseo.exe            창을 띄우고 실행
  AIBiseo.exe --tray     창 없이 알림 영역에서만 (자동 실행용)
  AIBiseo.exe --selftest [결과 파일]
"""
import asyncio
import base64
import ctypes
import datetime
import io
import os
import socket
import sys
import threading
import time
import traceback
import webbrowser
import winreg

if len(sys.argv) > 2 and sys.argv[1] == "--esptool":  # 보드 백업용으로 자기 자신을 다시 부른 경우
    import board
    os._exit(board.run_esptool(sys.argv[2], sys.argv[3:]))

import assistant
import board
import boardlink
import claude
import core
import features
import quiz
import screens
import speech
import vad

kernel32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
kernel32.CreateEventW.restype = ctypes.c_void_p
kernel32.CreateMutexW.restype = ctypes.c_void_p
ERROR_LOG = os.path.join(core.APP_DIR, "error.log")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

_window = _tray = _bot = _link = None
_quitting = False
_hidden = "--tray" in sys.argv     # 창이 숨겨져 있으면 화면 갱신을 쉼


def setup_error_log():
    try:
        if os.path.exists(ERROR_LOG) and os.path.getsize(ERROR_LOG) > 1_000_000:
            os.replace(ERROR_LOG, ERROR_LOG + ".old")
        f = open(ERROR_LOG, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    f.write(f"=== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} 시작 {core.VERSION} ===\n")
    if sys.stdout is None:
        sys.stdout = sys.stderr = f


# ───────────────────────── 자동 실행 ─────────────────────────
def launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    return f'"{os.path.join(os.path.dirname(sys.executable), "pythonw.exe")}" "{os.path.abspath(__file__)}" --tray'


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, core.APP_ID, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, core.APP_ID)
            except FileNotFoundError:
                pass


def autostart_on():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, core.APP_ID)
            return True
    except OSError:
        return False


# ───────────────────────── 화면이 부르는 함수 ─────────────────────────
def _result(fn):
    try:
        return {"ok": True, **(fn() or {})}
    except core.Refused as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:
        traceback.print_exc()
        return {"ok": False, "message": f"문제가 생겼어요: {type(e).__name__} {e}"[:200]}


SAFE = ("model", "voice", "name", "user_title", "persona", "search", "input_device", "output_device",
        "volume", "daily_limit", "close_to_tray", "speed", "pitch", "mood", "region", "patience", "hands_idle", "double_gap", "character", "quiz_lang", "quiz_level",
        "quiz_wait", "claude_model", "claude_effort", "claude_daily_usd", "tts_voice")
RECONNECT = ("model", "voice", "name", "user_title", "persona", "search", "output_device", "mood", "region")


def use_picture(path):
    """사용자가 고른 그림을 캐릭터로. 투명 배경은 그대로, 배경이 있으면 둥글게 오림."""
    from PIL import Image, ImageDraw, ImageOps
    try:
        with Image.open(path) as im:
            if im.width * im.height > 60_000_000:
                raise core.Refused("그림이 너무 커요.")
            im = ImageOps.exif_transpose(im).convert("RGBA")
    except (OSError, ValueError):
        raise core.Refused("열 수 없는 그림이에요. png 나 jpg 를 골라 주세요.")
    if im.getextrema()[3][0] < 250:
        im = im.crop(im.getchannel("A").getbbox() or (0, 0, *im.size))
        im.thumbnail((480, 480), Image.LANCZOS)
    else:
        im = ImageOps.fit(im, (480, 480), Image.LANCZOS)
        m = Image.new("L", (960, 960), 0)
        ImageDraw.Draw(m).ellipse((0, 0, 959, 959), fill=255)
        im.putalpha(m.resize((480, 480), Image.LANCZOS))
    im.save(core.PICTURE)
    core.settings["character"] = "mine"
    core.save_settings()


class Api:
    def init(self):
        s = core.settings
        return {"version": core.VERSION, "settings": {k: s[k] for k in SAFE}, "models": core.MODELS, "moods": core.MOODS, "voices": core.VOICES,
                "langs": list(quiz.LANGS.items()), "levels": quiz.LEVELS,
                "claude_models": [(k, v[0]) for k, v in claude.MODELS.items()], "efforts": claude.EFFORTS, "tts_voices": speech.VOICES, "inputs": core.devices("input"),
                "outputs": core.devices("output"), "autostart": autostart_on(), "has_key": bool(core.load_key())}

    def state(self):
        if _hidden:
            return {"hidden": True}
        listen, speak = core.usage_today()
        return {"hands": _bot.hands, "state": _bot.state, "error": _bot.error, "level": _bot.level, "you": _bot.you, "reply": _bot.reply,
                "name": core.settings["name"], "has_key": bool(core.settings["key_enc"]), "history": list(core.history),
                "brain": core.settings["brain"], "has_claude": bool(core.settings["claude_key_enc"]), "claude_usd": claude.today(), "claude_month": claude.month(), "progress": speech.progress,
                "listen": listen, "speak": speak, "volume": core.settings["volume"]}

    def talk(self):
        return _result(_bot.toggle)

    def hands(self):
        return _result(_bot.toggle_hands)

    def say(self, text):
        return _result(lambda: _bot.say(str(text)[:2000]))

    def stop(self):
        return _result(_bot.stop)

    def save(self, data):
        def do():
            s = core.settings
            new = {k: data[k] for k in SAFE if k in data}
            for k in ("name", "user_title", "persona", "region"):
                if k in new:
                    new[k] = str(new[k]).strip()[:1500 if k == "persona" else 20]
            if new.get("name") == "":
                new["name"] = core.DEFAULTS["name"]
            if "model" in new and new["model"] not in dict(core.MODELS):
                raise core.Refused("모르는 모델이에요.")
            if "voice" in new and new["voice"] not in core.VOICES:
                raise core.Refused("모르는 목소리예요.")
            if "volume" in new:
                new["volume"] = max(0, min(100, int(new["volume"])))
            if "speed" in new:
                new["speed"] = max(60, min(140, int(new["speed"])))
            if "pitch" in new:
                new["pitch"] = max(-4, min(4, float(new["pitch"])))
            if "mood" in new and new["mood"] not in dict(core.MOODS):
                raise core.Refused("모르는 말투예요.")
            if "character" in new and new["character"] not in [c[0] for c in screens.CHARACTERS] + ["mine"]:
                raise core.Refused("모르는 캐릭터예요.")
            for k, ok in (("claude_model", claude.MODELS), ("claude_effort", dict(claude.EFFORTS)), ("tts_voice", dict(speech.VOICES))):
                if k in new and new[k] not in ok:
                    raise core.Refused("고를 수 없는 값이에요.")
            if "claude_daily_usd" in new:
                new["claude_daily_usd"] = max(0.0, min(100.0, float(new["claude_daily_usd"])))
            if "quiz_wait" in new:
                new["quiz_wait"] = max(2.0, min(10.0, float(new["quiz_wait"])))
            if "hands_idle" in new:
                new["hands_idle"] = max(0, min(120, int(new["hands_idle"])))
            if "double_gap" in new:
                new["double_gap"] = max(0.3, min(1.0, float(new["double_gap"])))
            if "patience" in new:
                new["patience"] = max(0.8, min(4.0, float(new["patience"])))
            if "daily_limit" in new:
                new["daily_limit"] = max(0, min(600, int(new["daily_limit"])))
            if new.get("quiz_lang", "en") not in quiz.LANGS or new.get("quiz_level", "초급") not in quiz.LEVELS:
                raise core.Refused("모르는 언어나 수준이에요.")
            if ("quiz_lang" in new or "quiz_level" in new) and _bot.runner:
                raise core.Refused("시험을 멈춘 뒤에 바꿔 주세요.")
            if any(k in new and new[k] != s[k] for k in RECONNECT):
                _bot.settings_changed()
            s.update(new)
            core.save_settings()
            if "quiz_lang" in new or "quiz_level" in new:
                quiz.fill_later()
        return _result(do)

    def reset(self):
        return _result(_bot.reset)

    def quiz(self):
        return quiz.status()

    def quiz_go(self, on):
        """화면의 시작·멈춤 단추. 보드가 연결돼 있으면 보드에서 진행."""
        def do():
            where = "board" if _link.connected else "pc"
            _bot.quiz(bool(on), where)
        return _result(do)

    def save_key(self, key):
        def do():
            old = core.settings["key_enc"]
            k = str(key or "").strip()
            if not k:
                raise core.Refused("키를 붙여 넣어 주세요.")
            core.save_key(k)
            try:
                _bot.check()
            except core.Refused:
                core.settings["key_enc"] = old  # 안 되는 키는 저장하지 않음
                core.save_settings()
                raise
            _bot.settings_changed()
        return _result(do)

    def try_claude_voice(self):
        return _result(_bot.sample)

    def set_brain(self, brain):
        return _result(lambda: _bot.set_brain(str(brain)))

    def save_claude_key(self, key):
        def do():
            old, k = core.settings["claude_key_enc"], str(key or "").strip()
            if not k:
                raise core.Refused("키를 붙여 넣어 주세요.")
            core.save_secret("claude_key_enc", k)
            try:
                asyncio.run(claude.check())
            except Exception as e:
                core.settings["claude_key_enc"] = old   # 안 되는 키는 저장하지 않음
                core.save_settings()
                raise core.Refused(claude.friendly(e) or f"키를 확인하지 못했어요: {type(e).__name__}")
            speech.prepare_later()
        return _result(do)

    def clear_claude_key(self):
        def do():
            if core.settings["brain"] == "claude":
                raise core.Refused("먼저 제미나이 모드로 바꿔 주세요.")
            core.save_secret("claude_key_enc", "")
        return _result(do)

    def clear_key(self):
        def do():
            _bot.stop()
            core.save_key("")
        return _result(do)

    # ── 기능 · 메모 · 알림 ──
    def features(self):
        return features.listing()

    def set_feature(self, fid, on):
        core.settings["features"][str(fid)] = bool(on)
        core.save_settings()
        _bot.settings_changed()
        return features.listing()

    def notes(self):
        return {"memories": features.memories()[::-1], "memos": features.memos()[::-1], "reminders": features.reminders()}

    def add_memo(self, text):
        return _result(lambda: features.add_memo(text))

    def add_memory(self, text):
        def do():
            features.add_memory(text)
            _bot.settings_changed()
        return _result(do)

    def remove_memory(self, mid):
        features.remove_memory(mid)
        _bot.settings_changed()

    def remove_memo(self, mid):
        features.remove_memo(mid)

    def remove_reminder(self, rid):
        features.remove_reminder(rid)

    # ── 캐릭터 ──
    def characters(self):
        def png(who):
            b = io.BytesIO()
            screens.preview(who, core.PICTURE).save(b, "PNG")
            return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
        lst = [{"id": i, "name": n, "desc": t, "image": png(i)} for i, n, t in screens.CHARACTERS]
        mine = os.path.exists(core.PICTURE)
        lst.append({"id": "mine", "name": "내 그림", "desc": "가지고 있는 그림 파일", "image": png("mine") if mine else "", "empty": not mine})
        return {"list": lst, "now": core.settings["character"]}

    def pick_picture(self):
        import webview
        got = _window.create_file_dialog(webview.FileDialog.OPEN, file_types=("그림 (*.png;*.jpg;*.jpeg;*.webp;*.gif;*.bmp)",))
        return _result(lambda: use_picture(got[0])) if got else {"ok": True}

    # ── 보드 ──
    def board(self):
        return {"port": board.port(), "job": dict(board.job), "backups": board.backups(), "new": board.firmware_version(),
                "wifi": _link.connected, "version": _link.version, "battery": _link.battery, "charging": _link.charging,
                "message": _link.message, "paired": bool(core.settings["board_key_enc"])}

    def board_backup(self):
        return _result(board.backup)

    def board_install(self):
        return _result(board.install)

    def board_restore(self, name):
        return _result(lambda: board.restore(str(name)))

    def board_ssid(self):
        return board.current_ssid()

    def board_wifi(self, ssid, password):
        return _result(lambda: board.set_wifi(str(ssid), str(password)))

    # ── 실행 ──
    def set_autostart(self, on):
        return _result(lambda: set_autostart(bool(on)))

    def open(self, what):
        dirs = {"data": core.APP_DIR, "features": core.FEATURE_DIR, "backups": core.BACKUP_DIR}
        urls = {"key": "https://aistudio.google.com/apikey", "usage": "https://aistudio.google.com/usage",
                "spend": "https://aistudio.google.com/spend", "claude": "https://platform.claude.com/"}
        if what in dirs:
            os.startfile(dirs[what])
        elif what in urls:
            webbrowser.open(urls[what])

    def hide(self):
        hide_to_tray()

    def quit(self):
        quit_app()


# ───────────────────────── 창 · 알림 영역 ─────────────────────────
def show_window():
    global _hidden
    if _window:
        _hidden = False
        _window.show()
        _window.restore()
        hwnd = user32.FindWindowW(None, core.APP_NAME)
        if hwnd:
            user32.SetForegroundWindow(hwnd)


def hide_to_tray():
    global _hidden
    if _window:
        _hidden = True
        _window.hide()
        if not core.settings.get("tray_notice_shown"):
            notify("시계 옆 아이콘을 누르면 창이 다시 열려요. 알림도 계속 울립니다.")
            core.settings["tray_notice_shown"] = True
            core.save_settings()


def notify(text):
    try:
        if _tray:
            _tray.notify(text[:250], core.APP_NAME)
    except Exception:
        pass


def quit_app():
    global _quitting
    _quitting = True
    try:
        _bot.stop()
    except Exception:
        pass
    if _tray:
        _tray.stop()
    if _window:
        _window.destroy()


def start_tray():
    global _tray
    import pystray
    from PIL import Image
    from pystray import Menu, MenuItem as Item
    _tray = pystray.Icon(core.APP_ID, Image.open(core.resource_path("assets", "icon.ico")), core.APP_NAME, menu=Menu(
        Item("열기", lambda: show_window(), default=True),
        Item("말하기 시작 / 마치기", lambda: _result(_bot.toggle)),
        Item("계속 듣기", lambda: _result(_bot.toggle_hands), checked=lambda i: bool(_bot.hands)),
        Item("멈추기", lambda: _result(_bot.stop)),
        Item("처음 상태로", lambda: _result(_bot.reset)),
        Menu.SEPARATOR,
        Item("끝내기", lambda: quit_app())))
    threading.Thread(target=_tray.run, name="tray", daemon=True).start()


def reminder_loop():
    while True:
        time.sleep(1)
        try:
            for r in features.pop_due():
                notify("⏰ " + r["text"])
                core.note("알림", r["text"])
                if _bot.state == "idle" and not _bot.listening:  # 말하는 중이면 화면 알림만
                    _result(lambda: _bot.say(f"예약한 알림 시간이 되었어. 이 내용을 한 문장으로 알려 줘: {r['text']}", "board"))
        except Exception:
            traceback.print_exc()


def selftest():
    out = []

    def t(name, fn):
        try:
            r = fn()
            out.append(f"ok   {name}" + (f" — {r}" if r is not None else ""))
        except Exception as e:
            out.append(f"FAIL {name}: {type(e).__name__}: {e}")

    def files():
        for p in (("ui", "app.html"), ("ui", "style.css"), ("assets", "icon.ico")):
            assert os.path.exists(core.resource_path(*p)), p

    def tools():
        import esptool
        return "esptool " + esptool.__version__

    def ui_parts():
        import webview, pystray, PIL  # noqa: F401,E401

    t("화면 부품", ui_parts)
    t("파일", files)
    t("키 암호화", lambda: None if core._crypt(core._crypt(b"abc", True), False) == b"abc" else 1 / 0)
    t("제미나이 설정 만들기", lambda: f"기능 {len(features.declarations())}개" if _bot._config() else None)
    t("시간 기능", lambda: features.call("get_time", {})["now"])
    t("소리 장치", lambda: f"마이크 {len(core.devices('input'))}개, 스피커 {len(core.devices('output'))}개")
    t("보드 도구", tools)
    t("클로드 연결 부품", lambda: "기능 %d개" % len(claude.tools()))
    t("목소리 부품", lambda: "%d바이트" % len(asyncio.run(speech.say("시험"))))
    t("음성 인식", lambda: repr(speech.hear(vad.to16k_bytes(asyncio.run(speech.say("안녕하세요"))))) if speech.ready() else "파일은 처음 쓸 때 받음")
    t("보드 프로그램", lambda: board.firmware_version() or 1 / 0)
    t("보드 화면", lambda: None if screens.render("speaking", "시험").size == (240, 240) else 1 / 0)
    t("보드", lambda: board.port() or "연결 안 됨")
    text = "\n".join(out) + "\n"
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text, flush=True)
    os._exit(1 if "FAIL" in text else 0)


def main():
    global _window, _bot, _link
    if "--selftest" in sys.argv:
        _bot = assistant.Assistant()
        selftest()
    show_event = kernel32.CreateEventW(None, False, False, "Local\\AIBiseo.Show")
    kernel32.CreateMutexW(None, False, "Local\\AIBiseo.Single")
    if kernel32.GetLastError() == 183:  # 이미 실행 중 → 그 창을 앞으로
        kernel32.SetEvent(ctypes.c_void_p(show_event))
        return
    setup_error_log()
    features.ensure_example()
    _bot = assistant.Assistant()
    _link = boardlink.BoardLink(_bot)
    import webview
    _window = webview.create_window(core.APP_NAME, core.resource_path("ui", "app.html"), js_api=Api(), width=900, height=760,
                                    min_size=(720, 560), background_color="#ECECEE", hidden="--tray" in sys.argv)

    def on_closing():
        if not _quitting and core.settings["close_to_tray"]:
            hide_to_tray()
            return False
        return True

    def wait_show():
        while True:
            kernel32.WaitForSingleObject(ctypes.c_void_p(show_event), 0xFFFFFFFF)
            show_window()

    _window.events.closing += on_closing
    start_tray()
    threading.Thread(target=wait_show, daemon=True).start()
    threading.Thread(target=reminder_loop, daemon=True).start()
    if core.settings["features"].get("quiz"):
        quiz.fill_later()
    if core.settings["brain"] == "claude" or speech.ready():
        speech.prepare_later()
    # pywebview 기본 번호(42001)는 도깨비 목소리·발표자막과 겹쳐 남의 화면이 뜸 → 빈 번호를 골라 씀
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        free = sk.getsockname()[1]
    webview.start(http_port=free, private_mode=False, storage_path=os.path.join(core.APP_DIR, "webview"))
    if _tray:
        _tray.stop()
    os._exit(0)


if __name__ == "__main__":
    main()
