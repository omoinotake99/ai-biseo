"""받는 즉시 처리하는 말 속도·높낮이 조절 (WSOLA + 보간). 24kHz 16비트 한 채널."""
import numpy as np

N, H, S = 960, 480, 240                    # 조각 40ms, 간격 20ms, 이음매 찾는 범위 ±10ms
WIN = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N) / N)


class VoiceFx:
    def __init__(self):
        self.reset()

    def reset(self):
        self.x = np.zeros(0)
        self.a = 0.0            # 다음에 읽을 자리
        self.prev = None        # 바로 앞 조각의 자리
        self.tail = np.zeros(H)
        self.y = np.zeros(0)    # 높낮이용 남은 소리
        self.p = 0.0
        self.odd = b""

    def _stretch(self, tempo):
        out = []
        while True:
            a = int(self.a)
            need = max(a + S, (self.prev or 0) + H) + N
            if len(self.x) < need:
                break
            if self.prev is None:
                k, first = a, True
            else:
                first = False
                lo = max(0, a - S)
                want = self.x[self.prev + H:self.prev + H + N:2]   # 자연스럽게 이어질 소리
                area = self.x[lo:a + S + N:2]
                c = np.correlate(area, want, "valid")
                e = np.concatenate(([0.0], np.cumsum(area * area)))
                norm = np.sqrt(e[len(want):] - e[:-len(want)] + 1.0)
                k = lo + 2 * int(np.argmax(c / norm[:len(c)]))
            f = self.x[k:k + N] * WIN
            out.append(self.x[k:k + H] if first else self.tail + f[:H])
            self.tail = f[H:].copy()
            self.prev = k
            self.a += H * tempo
            cut = max(0, min(self.prev, int(self.a) - S))
            if cut > 4800:
                self.x = self.x[cut:]
                self.a -= cut
                self.prev -= cut
        return np.concatenate(out) if out else np.zeros(0)

    def _resample(self, x, r):
        y = np.concatenate((self.y, x))
        if len(y) < 2:
            self.y = y
            return np.zeros(0)
        pos = np.arange(self.p, len(y) - 1, r)
        out = np.interp(pos, np.arange(len(y)), y)
        nxt = pos[-1] + r if len(pos) else self.p
        cut = min(int(nxt), len(y) - 1)
        self.y, self.p = y[cut:], nxt - cut
        return out

    def feed(self, data, speed=1.0, semitones=0.0, last=False):
        """speed 1.0 = 원래 속도, semitones = 반음. last=True 면 남은 소리까지 모두 내보냄."""
        data = self.odd + data
        self.odd = data[len(data) - len(data) % 2:]
        x = np.frombuffer(data[:len(data) - len(data) % 2], dtype="<i2").astype(np.float64)
        if abs(speed - 1) < 0.005 and abs(semitones) < 0.05 and self.prev is None and not len(self.x):
            return x.astype("<i2").tobytes()
        self.x = np.concatenate((self.x, x))
        if last:
            self.x = np.concatenate((self.x, np.zeros(N + S + H)))
        r = 2 ** (semitones / 12)
        y = self._stretch(speed / r)
        y = self._resample(y, r)
        if last:
            self.reset()
        return np.clip(np.round(y), -32768, 32767).astype("<i2").tobytes()
