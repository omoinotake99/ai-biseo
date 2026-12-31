"""말이 시작되고 끝나는 때를 PC 안에서 알아냄 → 말할 때의 소리만 제미나이로 보냄."""
import collections

import numpy as np
import webrtcvad

FRAME = 480          # 30ms (16kHz)
START, WINDOW = 6, 9  # 최근 9칸 중 6칸이 말소리면 시작
PRE = 14             # 시작 앞 0.4초도 함께 보냄 (첫 글자가 잘리지 않게)
MIN_RMS = 90


def to16k(x):
    """24kHz → 16kHz (3칸을 2칸으로)."""
    x = x[:len(x) // 3 * 3].reshape(-1, 3)
    return np.stack(((2 * x[:, 0] + x[:, 1]) / 3, (x[:, 1] + 2 * x[:, 2]) / 3), axis=1).ravel()


def to16k_bytes(pcm):
    return to16k(np.frombuffer(pcm, dtype="<i2").astype(np.float32)).astype("<i2").tobytes()


class Vad:
    def __init__(self):
        self.v = webrtcvad.Vad(2)
        self.floor = 60.0
        self.patience = 1.8  # 이만큼(초) 조용하면 말이 끝난 것으로 봄
        self.reset()

    def reset(self):
        self.rest = np.zeros(0, dtype=np.float32)
        self.pre = collections.deque(maxlen=PRE)
        self.recent = collections.deque(maxlen=WINDOW)
        self.talking = False
        self.quiet = 0
        self.level = 0.0

    def feed(self, data, rate):
        """[(종류, 16kHz 소리)] — 종류는 start(앞부분 포함) · audio · end"""
        x = np.frombuffer(data, dtype="<i2").astype(np.float32)
        if rate == 24000:
            x = to16k(x)
        self.rest = np.concatenate((self.rest, x))
        out = []
        while len(self.rest) >= FRAME:
            f, self.rest = self.rest[:FRAME], self.rest[FRAME:]
            pcm = f.astype("<i2").tobytes()
            rms = float(np.sqrt(np.mean(f * f)))
            self.level = min(1.0, rms / 3000)
            voice = rms > max(MIN_RMS, self.floor * 2.2) and self.v.is_speech(pcm, 16000)
            if not voice:   # 주변 소음 크기를 천천히 따라감
                self.floor += (min(rms, 1500) - self.floor) * (0.2 if rms < self.floor else 0.02)
            if self.talking:
                out.append(("audio", pcm))
                self.quiet = 0 if voice else self.quiet + 1
                if self.quiet * 0.03 >= self.patience:
                    self.talking = False
                    self.recent.clear()
                    self.pre.clear()
                    out.append(("end", b""))
            else:
                self.pre.append(pcm)
                self.recent.append(voice)
                if sum(self.recent) >= START:
                    self.talking, self.quiet = True, 0
                    out.append(("start", b"".join(self.pre)))
        return out
