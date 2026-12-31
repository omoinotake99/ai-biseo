"""PC 안에서 듣기(whisper.cpp)와 말하기(Edge 목소리). 클로드 모드와 외국어 시험이 씀 — 제미나이가 멈춰도 동작함."""
import collections
import io
import os
import re
import threading
import urllib.request

import numpy as np

import core

MODEL = "ggml-small-q5_1.bin"
SIZE = 190_085_487
URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + MODEL
PATH = os.path.join(core.APP_DIR, "models", MODEL)
VOICES = [("ko-KR-SunHiNeural", "선희 (여자)"), ("ko-KR-InJoonNeural", "인준 (남자)"), ("ko-KR-HyunsuMultilingualNeural", "현수 (남자, 외국어도 자연스러움)")]
FOREIGN = {"en": "en-US-AriaNeural", "ja": "ja-JP-NanamiNeural", "zh": "zh-CN-XiaoxiaoNeural", "vi": "vi-VN-HoaiMyNeural",
           "es": "es-ES-ElviraNeural", "fr": "fr-FR-DeniseNeural", "de": "de-DE-KatjaNeural"}
# 소리가 거의 없을 때 음성 인식이 지어내는 말
GHOST = re.compile(r"^(시청해 ?주셔서 감사합니다|구독과 좋아요.*|감사합니다|thank you( for watching)?|you|ご視聴ありがとうございました|字幕.*|MBC 뉴스.*)[.! ]*$", re.I)

progress = ""          # 화면에 보여 줄 준비 상태
_lock = threading.Lock()
_model = None


def ready():
    return os.path.exists(PATH)


def prepare():
    """음성 인식 파일이 없으면 받고(한 번만), 읽어 둠."""
    global _model, progress
    with _lock:
        if _model:
            return _model
        if not ready():
            os.makedirs(os.path.dirname(PATH), exist_ok=True)
            tmp = PATH + ".part"
            try:
                with urllib.request.urlopen(URL, timeout=30) as r, open(tmp, "wb") as f:
                    total, got = int(r.headers.get("Content-Length") or SIZE), 0
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        got += len(chunk)
                        progress = f"음성 인식 파일을 받는 중… {got * 100 // total}%"
                if got != total:
                    raise OSError("덜 받음")
                os.replace(tmp, PATH)
            except OSError:
                raise core.Refused("음성 인식 파일(190MB)을 받지 못했어요. 인터넷을 확인하고 다시 해 주세요.")
            finally:
                progress = ""
        from pywhispercpp.model import Model
        _model = Model(PATH, n_threads=min(8, max(2, (os.cpu_count() or 4) // 2)), print_progress=False, print_realtime=False,
                       redirect_whispercpp_logs_to=None)
        return _model


def prepare_later():
    def run():
        try:
            prepare()
        except Exception as e:
            print("음성 인식 준비 실패:", e, flush=True)
    threading.Thread(target=run, name="speech", daemon=True).start()


def hear(pcm, lang="ko"):
    """16kHz 16비트 소리 → 글. 말이 없으면 빈 글."""
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if len(x) < 3200 or np.sqrt(np.mean(x * x)) < 0.0015:
        return ""
    x = x * min(8.0, 0.6 / max(1e-4, float(np.abs(x).max())))
    if len(x) < 24000:
        x = np.concatenate((x, np.zeros(24000 - len(x), np.float32)))
    m = prepare()
    with _lock:
        ctx = min(1500, max(768, int(len(x) / 16000 * 50) + 200))   # 짧은 말은 짧게 계산 → 빨라짐
        text = " ".join(s.text for s in m.transcribe(x, language=lang, audio_ctx=ctx, no_context=True)).strip()
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*", "", text).strip()   # [음악] 같은 표시
    return "" if GHOST.match(text) else text


# ───────────────────────── 말하기 ─────────────────────────
_cache = collections.OrderedDict()


def clean(text):
    """소리 내어 읽을 글로: 꾸밈 기호·주소·그림 글자를 뺌."""
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_`#>|~]+|^\s*[-•]\s+", " ", text, flags=re.M)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", text)
    return re.sub(r"\s+", " ", text).strip()


async def say(text, lang="ko"):
    """글 → 24kHz 16비트 소리. 같은 말은 다시 만들지 않음."""
    import edge_tts
    import soundfile as sf
    text = clean(text)
    if not re.search(r"\w", text):
        return b""
    voice = FOREIGN.get(lang) or core.settings["tts_voice"]
    key = (voice, text)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    err = None
    for _ in range(2):
        try:
            mp3 = b"".join([c["data"] async for c in edge_tts.Communicate(text, voice).stream() if c["type"] == "audio"])
            x, sr = sf.read(io.BytesIO(mp3), dtype="int16")
            if sr != 24000:
                n = int(len(x) * 24000 / sr)
                x = np.interp(np.arange(n) * sr / 24000, np.arange(len(x)), x)
            pcm = np.asarray(x).astype("<i2").tobytes()
            _cache[key] = pcm
            while len(_cache) > 80:
                _cache.popitem(last=False)
            return pcm
        except Exception as e:
            err = e
    raise core.Refused(f"목소리를 만들지 못했어요. 인터넷을 확인해 주세요. ({type(err).__name__})")
