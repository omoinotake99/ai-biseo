"""AI 비서 — 설정, 키 보관, 기록, 사용량, 소리 장치. (구조는 도깨비 목소리 core.py 를 따름)"""
import collections
import ctypes
import ctypes.wintypes as wt
import base64
import datetime
import json
import os
import sys
import threading
import time

import numpy as np
import sounddevice as sd

APP_NAME = "AI 비서"
APP_ID = "AIBiseo"
VERSION = "1.2.1"
APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_ID)
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
FEATURE_DIR = os.path.join(APP_DIR, "내 기능")
PICTURE = os.path.join(APP_DIR, "내 캐릭터.png")
BACKUP_DIR = os.path.join(APP_DIR, "보드 백업")
for _d in (APP_DIR, FEATURE_DIR, BACKUP_DIR):
    os.makedirs(_d, exist_ok=True)


class Refused(Exception):
    """사용자에게 그대로 보여 줄 안내."""


def resource_path(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


# ───────────────────────── 설정 ─────────────────────────
MODELS = [("gemini-live-1", "제미나이 라이브 1"), ("gemini-4-live", "제미나이 4 라이브")]
VOICES = ["Kore", "Zephyr", "Puck", "Charon", "Fenrir", "Leda", "Orus", "Aoede"]

MOODS = [("", "기본"), ("차분하고 낮은 톤으로 또박또박", "차분하게"), ("밝고 활기차게", "밝고 활기차게"),
         ("다정하고 부드럽게", "다정하게"), ("단호하고 간결하게", "단호하게")]

DEFAULTS = {
    "key_enc": "",
    "model": "gemini-live-1",
    "voice": "Kore",
    "name": "비서",
    "user_title": "",
    "persona": "친절하고 똑똑한 한국어 비서. 핵심부터 짧게 말하고, 모르면 모른다고 말한다.",
    "speed": 90,             # 말 속도(%)
    "pitch": 0,              # 목소리 높낮이(반음)
    "mood": "",              # 말투 분위기
    "board_key_enc": "",     # 보드와 나눈 비밀 값
    "board_ip": "",
    "search": True,
    "region": "서울",
    "character": "ttoro",
    "quiz_lang": "en",
    "quiz_wait": 3.0,        # 문제를 읽은 뒤 대답을 기다리는 시간(초)
    "brain": "gemini",       # 두뇌: gemini · claude
    "claude_key_enc": "",
    "claude_model": "claude-opus-5-5",
    "claude_effort": "low",
    "claude_daily_usd": 1.0,  # 클로드 하루 요금 한도(달러). 0 = 제한 없음
    "claude_usage": {},
    "tts_voice": "en-US-AvaMultilingualNeural",
    "voice_v2": True,        # 1.2.0 에서 대화용 목소리로 바꿈
    "quiz_level": "초급",
    "double_gap": 0.5,       # 가운데 단추: 이 시간(초) 안에 또 누르면 두 번 누른 것
    "patience": 1.8,         # 계속 듣기: 말이 이만큼(초) 끊기면 대답
    "features": {"time": True, "weather": True, "web": True, "pc": True, "memory": True, "quiz": True, "memo": True, "reminder": True},
    "input_device": "",
    "output_device": "",
    "volume": 80,
    "daily_limit": 20,       # 하루 사용 한도(분, 듣기+말하기). 0 = 제한 없음
    "close_to_tray": True,
    "usage": {},             # 날짜 → [듣기 초, 말하기 초]
}


def load_settings():
    s = json.loads(json.dumps(DEFAULTS))
    s["voice_v2"] = False
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError):  # 깨진 설정은 지우지 않고 옆에 남겨 둠
        try:
            os.replace(SETTINGS_PATH, SETTINGS_PATH + ".broken")
        except OSError:
            pass
    if not s["voice_v2"]:
        s["voice_v2"], s["tts_voice"] = True, DEFAULTS["tts_voice"]
    for k, v in DEFAULTS["features"].items():   # 새 버전에서 생긴 기능은 켜 둠
        s["features"].setdefault(k, v)
    return s


_lock = threading.RLock()


def write_json(path, obj):
    with _lock:
        for left in (4, 3, 2, 1, 0):
            try:
                data = json.dumps(obj, ensure_ascii=False, indent=2)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(data)
                os.replace(tmp, path)
                return
            except (RuntimeError, PermissionError):   # 다른 스레드가 바꾸는 중이거나 백신이 잠깐 잡고 있음
                if not left:
                    raise
                time.sleep(0.05)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


settings = load_settings()


def save_settings():
    write_json(SETTINGS_PATH, settings)


# ───────────────────────── 키 보관 (Windows DPAPI: 이 PC·이 사용자만 풀 수 있음) ─────────────────────────
class _Blob(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("pb", ctypes.POINTER(ctypes.c_char))]


def _crypt(data, protect):
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    dll = ctypes.windll.crypt32
    fn = dll.CryptProtectData if protect else dll.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise OSError("키를 암호화하지 못했습니다")
    try:
        return ctypes.string_at(dst.pb, dst.cb)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.pb, ctypes.c_void_p))


def save_secret(name, value):
    settings[name] = base64.b64encode(_crypt(value.encode(), True)).decode() if value else ""
    save_settings()


def load_secret(name):
    try:
        return _crypt(base64.b64decode(settings[name]), False).decode() if settings[name] else ""
    except Exception:
        return ""


def save_key(key):
    save_secret("key_enc", key)


def load_key():
    return load_secret("key_enc")


# ───────────────────────── 기록 · 사용량 ─────────────────────────
history = collections.deque(maxlen=100)  # 프로그램을 끄면 지워짐


def note(who, text):
    history.append({"time": datetime.datetime.now().strftime("%H:%M"), "who": who, "text": text})


def usage_today():
    return settings["usage"].get(datetime.date.today().isoformat(), [0, 0])


def add_usage(listen=0.0, speak=0.0):
    with _lock:
        day = datetime.date.today().isoformat()
        a, b = usage_today()
        settings["usage"][day] = [round(a + listen, 1), round(b + speak, 1)]
        for old in sorted(settings["usage"])[:-60]:
            del settings["usage"][old]
        save_settings()


def over_limit():
    lim = settings["daily_limit"]
    return bool(lim) and sum(usage_today()) >= lim * 60


def loudness(x):
    """볼륨 적용. 한 칸(10)마다 차이가 들리도록 제곱 곡선을 쓰고, 큰 소리는 부드럽게 눌러 찢어지지 않게."""
    y = x / 32768 * 1.6 * (settings["volume"] / 100) ** 2
    a = np.abs(y)
    y = np.where(a > 0.7, np.sign(y) * (0.7 + 0.3 * np.tanh((a - 0.7) / 0.3)), y)
    return (y * 32767).astype("<i2")


# ───────────────────────── 소리 장치 (MME 만: 같은 장치가 여러 번 보이지 않게) ─────────────────────────
def _mme(kind):
    try:
        mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
        return [(i, d["name"]) for i, d in enumerate(sd.query_devices())
                if d["hostapi"] == mme and d[f"max_{kind}_channels"] > 0 and "Mapper" not in d["name"] and "매퍼" not in d["name"]]
    except Exception:
        return []


def devices(kind):
    return [n for _, n in _mme(kind)]


def device_index(name, kind):
    return next((i for i, n in _mme(kind) if name and n == name), None)   # None = Windows 기본 장치
