"""가짜 보드로 와이파이 연결 규격을 점검 (진짜 보드·키·요금 필요 없음)."""
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import zlib

os.environ["APPDATA"] = tempfile.mkdtemp()
import numpy as np  # noqa: E402
import assistant  # noqa: E402
import boardlink  # noqa: E402
import core  # noqa: E402
from google.genai import types as T  # noqa: E402

boardlink.PORT = 18770
KEY = os.urandom(32)
core.settings.update(hands_idle=0, volume=100, speed=100, board_ip="127.0.0.1")
got = {k: [] for k in "DALBFp"}
frame = np.zeros((240, 240), ">u2")
srv = socket.create_server(("127.0.0.1", 18770))
box = {}


def rd(c, n):
    b = b""
    while len(b) < n:
        x = c.recv(n - len(b))
        if not x:
            raise OSError
        b += x
    return b


def msg(c):
    h = rd(c, 5)
    return h[:1], rd(c, struct.unpack("<I", h[1:])[0])


def put(kind, data):
    box["c"].sendall(kind + struct.pack("<I", len(data)) + data)


def board(key, name):
    c, _ = srv.accept()
    box["c"] = c
    nb = os.urandom(16)
    put(b"H", nb + b"0.2.0")
    k, d = msg(c)
    if d[16:] != boardlink.sign(key, b"pc", nb, d[:16]):
        c.close()
        box[name] = "거절"
        return
    put(b"a", boardlink.sign(key, b"board", d[:16], nb))
    box[name] = "연결"
    try:
        while True:
            k, d = msg(c)
            got[k.decode()].append((time.time(), len(d), d[:1]))
            if k == b"D":
                x, y, w, h = d[:4]
                frame[y:y + h, x:x + w] = np.frombuffer(zlib.decompress(d[4:]), ">u2").reshape(h, w)
    except OSError:
        pass


def until(f, sec=8):
    end = time.time() + sec
    while not f():
        assert time.time() < end, (a.state, a.error, link.connected, {k: len(v) for k, v in got.items()})
        time.sleep(0.03)


a = assistant.Assistant()
threading.Thread(target=board, args=(os.urandom(32), "틀린 키"), daemon=True).start()
core.save_secret("board_key_enc", KEY.hex())
link = boardlink.BoardLink(a)
until(lambda: box.get("틀린 키"))
assert box["틀린 키"] == "거절" and not link.connected
threading.Thread(target=board, args=(KEY, "맞는 키"), daemon=True).start()
until(lambda: link.connected, 12)
print("비밀 값 확인: 틀리면 거절, 맞으면 연결")
put(b"b", struct.pack("<HB", 3900, 1))
until(lambda: link.battery == 70 and link.charging and got["D"])
time.sleep(0.5)
assert got["D"][0][1] > 1000 and (frame == link.frame).mean() > 0.9
print("화면 전송: 첫 화면", got["D"][0][1], "바이트")

def tap(x=80, y=80):
    time.sleep(0.45)
    put(b"T", bytes([1, x, y]))
    put(b"T", bytes([0, x, y]))


# 키 없이 누르면 보드 화면에 안내
tap()
until(lambda: "키" in a.error)

sent = []


class S:
    def __init__(self):
        import asyncio
        self.q = asyncio.Queue()

    async def send_realtime_input(self, **kw):
        k, v = next(iter(kw.items()))
        sent.append((k, getattr(v, "mime_type", ""), len(getattr(v, "data", b"") or b"")))
        if k == "activity_end":
            def c(**kw):
                self.q.put_nowait(T.LiveServerMessage(server_content=T.LiveServerContent(**kw)))
            c(output_transcription=T.Transcription(text="오늘은 맑아요."))
            pcm = (np.sin(np.arange(24000 * 3) / 24000 * 2 * np.pi * 200) * 8000).astype("<i2").tobytes()
            c(model_turn=T.Content(parts=[T.Part(inline_data=T.Blob(data=pcm, mime_type="audio/pcm"))]))
            c(turn_complete=True)

    async def receive(self):
        while True:
            m = await self.q.get()
            yield m
            if m.server_content.turn_complete:
                return


class Conn:
    async def __aenter__(self):
        return S()

    async def __aexit__(self, *x):
        pass


class Client:
    class aio:
        class live:
            connect = staticmethod(lambda model, config: Conn())


core.save_key("x")
a._client = lambda: Client


def talk():
    tap()
    until(lambda: a.state == "listening" and got["L"] and got["L"][-1][2] == b"\1")
    for _ in range(10):
        put(b"M", b"\x10\x20" * 480)
        time.sleep(0.02)
    until(lambda: sum(k == "audio" for k, _, _ in sent) >= 10)
    tap()
    until(lambda: a.state == "speaking")


talk()
assert ("audio", "audio/pcm;rate=16000", 640) in sent and got["L"][-1][2] == b"\0"
t0 = time.time()
until(lambda: a.state == "idle")
total = sum(n for _, n, _ in got["A"]) / 2 / 24000
spread = got["A"][-1][0] - got["A"][0][0]
print(f"소리: {total:.2f}초 분량을 {spread:.2f}초에 걸쳐 전송, 말하기 상태 {time.time() - t0:.1f}초")
assert 2.95 < total < 3.1 and 2.2 < spread < 3 and a.last_reply == "오늘은 맑아요."

talk()
n = len(got["A"])
put(b"K", b"\0\1")          # 말하는 중 가운데 단추 → 끼어들기
until(lambda: a.state == "listening" and got["F"])
put(b"K", b"\1\1")
until(lambda: core.settings["volume"] == 100)
put(b"K", b"\2\1")
until(lambda: core.settings["volume"] == 90)
print("끼어들기·음량 단추 통과")

# 계속 듣기: 말소리 비슷한 신호 → 조용해지면 스스로 답해야 함
a._run(a.set_hands(""))
time.sleep(1.3)
put(b"K", b"\0\1")
until(lambda: not a.listening)
until(lambda: a.state == "idle" and not a.out.busy)
rng = np.random.default_rng(1)
t = np.arange(24000 * 2) / 24000
voice = sum(np.sin(2 * np.pi * 140 * k * t) / k ** 0.7 for k in range(1, 20)) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t)) * 2500


def speak(x):
    for i in range(0, len(x) - 479, 480):
        put(b"M", x[i:i + 480].astype("<i2").tobytes())
        time.sleep(0.018)


hush = lambda sec: rng.normal(0, 25, int(24000 * sec))
put(b"K", b"\0\2")
until(lambda: a.hands == "board" and got["L"][-1][2] == b"\1")
until(lambda: not a.out.busy)
n0, u0 = len(sent), sum(k == "activity_start" for k, _, _ in sent)
speak(hush(1.2))
assert len(sent) == n0 and a.state == "idle", "조용할 때는 아무것도 보내면 안 됨"
# 말하다가 1.4초 쉬어도 끊지 않고 한 번의 말로 이어져야 함
speak(voice[:24000])
speak(hush(1.4))
assert a.state == "listening", "쉬는 동안 끊으면 안 됨: " + a.state
speak(voice[:24000])
speak(hush(2.2))
until(lambda: a.state == "speaking")
until(lambda: a.state == "idle" and not a.out.busy)
speak(hush(0.6))
assert sum(k == "activity_start" for k, _, _ in sent) == u0 + 1
u0 += 1
print("말하다가 1.4초 쉬어도 이어서 들음")
for turn in (1, 2):
    speak(voice[:36000])
    assert a.state == "listening", a.state
    speak(hush(2.2))
    until(lambda: a.state == "speaking")
    speak(voice[:24000])               # 말하는 동안 들어온 소리(자기 목소리)는 무시
    assert a.state == "speaking"
    until(lambda: a.state == "idle" and not a.out.busy)
    speak(hush(0.6))
    assert sum(k == "activity_start" for k, _, _ in sent) == u0 + turn
assert got["L"][-1][2] == b"\1", "계속 듣기 중에는 마이크가 켜져 있어야 함"
tap()
tap(1, 106)
time.sleep(0.3)
assert a.hands == "board", "계속 듣기는 터치로 꺼지면 안 됨"
put(b"K", b"\0\1")
until(lambda: not a.hands and got["L"][-1][2] == b"\0")
tap(1, 106)
time.sleep(0.3)
assert not a.listening, "가장자리 스침은 무시해야 함"
print("계속 듣기 통과: 조용할 땐 전송 없음, 두 번 이어 대답, 한 번 눌러 끄기")
put(b"K", b"\0\2")
until(lambda: a.hands == "board")


# 가운데 단추: 누르는 속도를 바꿔 가며 한 번·두 번 구분
a._run(a.set_hands(""))
down, up = b"\0\3", b"\0\1"


def press(gap=None, hold=0.09):
    """gap 이 있으면 두 번 (손 뗀 뒤 gap 초 만에 다시 누름)"""
    put(b"K", down)
    time.sleep(hold)
    put(b"K", up)
    if gap is not None:
        time.sleep(gap)
        put(b"K", down)
        time.sleep(hold)
        put(b"K", up)


def rest():
    a._run(a._stop())
    link.single_at = 0
    time.sleep(0.8)


for gap in (0.06, 0.15, 0.3, 0.42, 0.7, 0.95):     # 0.5초를 넘겨 살짝 놓친 것까지
    press(gap)
    until(lambda: a.hands == "board", 2)
    time.sleep(0.7)
    assert a.hands == "board" and not a.listening, gap
    rest()
press(0.2, hold=0.35)                                # 길게 눌러 가며 두 번
until(lambda: a.hands == "board", 2)
rest()
t = time.time()
press()                                              # 한 번 → 듣기
until(lambda: a.listening == "board" and not a.hands, 2)
print(f"두 번 누르기 7가지 속도 통과, 한 번 누르기는 {time.time() - t:.2f}초 뒤 반응")
time.sleep(1.4)
press()                                              # 충분히 지난 뒤 한 번 → 말하기 끝
until(lambda: not a.listening and not a.hands, 2)
rest()
for gap in (0.4, 0.9):                               # 예전 보드 프로그램: 뗄 때마다 한 번씩만 알려 줌
    put(b"K", up)
    time.sleep(gap)
    put(b"K", up)
    until(lambda: a.hands == "board", 2)
    time.sleep(0.7)
    assert a.hands == "board"
    rest()
put(b"K", b"\0\2")                                  # 예전 보드 프로그램의 두 번 신호
until(lambda: a.hands == "board", 2)
press()                                              # 계속 듣기 중 한 번 → 끔
until(lambda: not a.hands, 2)
rest()
put(b"K", b"\0\2")
until(lambda: a.hands == "board", 2)
print("가운데 단추 통과")


# 말이 없으면 계속 듣기가 저절로 꺼짐 (시험에서는 2초로)
rest()
core.settings["hands_idle"] = 2
put(b"K", b"\0\2")
until(lambda: a.hands == "board", 2)
t = time.time()
speak(hush(1.2))
speak(voice[:36000])                 # 2초가 되기 전에 말하면 꺼지지 않고, 답하는 동안에도 꺼지지 않음
speak(hush(2.2))
until(lambda: a.state == "speaking")
assert a.hands == "board"
until(lambda: a.state == "idle" and not a.out.busy)
t = time.time()
threading.Thread(target=speak, args=(hush(3),), daemon=True).start()
until(lambda: not a.hands, 5)
assert 1.5 < time.time() - t < 3 and "껐어요" in link.toast[1] and got["L"][-1][2] == b"\0" and not a.error, time.time() - t
print(f"대답이 끝나고 {time.time() - t:.1f}초 조용하면 저절로 꺼짐 (정한 시간 2초)")
core.settings["hands_idle"] = 0
time.sleep(2)
put(b"K", b"\0\2")
until(lambda: a.hands == "board", 2)


def cut(wait):
    """보드 연결을 끊고 wait 초 뒤 다시 붙음"""
    old = link.writer
    box["c"].close()
    until(lambda: link.writer is not old)
    time.sleep(wait)
    threading.Thread(target=board, args=(KEY, "다시"), daemon=True).start()
    until(lambda: link.connected, 15)


threading.Thread(target=lambda: None).start()
put(b"M", b"\0\0" * 480)
time.sleep(0.1)
cut(0)
until(lambda: a.hands == "board", 3)
print("와이파이가 잠깐 끊기면 계속 듣기를 이어 감")
a.error, a.last_reply = "예전 오류", "예전 대답"
a.brain.history.append([{"role": "user", "content": "x"}])
cut(5.2)
time.sleep(0.5)
assert not a.hands and not a.error and not a.last_reply and not a.brain.history and a.handle is None and a.state == "idle" and not a.runner, (a.hands, a.error)
print("보드를 껐다 켜면 처음 상태로 돌아감")
sys.stdout.flush()
os._exit(0)
