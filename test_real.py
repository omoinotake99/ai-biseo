"""진짜 보드 + 진짜 제미나이 점검 (소리 0, 설정은 저장하지 않음). 마이크 소리 자리에 준비한 한국어 음성을 넣음.
사용: test_real.py <16kHz wav 폴더>   — 설치된 AI 비서는 먼저 꺼야 함"""
import glob
import os
import sys
import time
import wave

import numpy as np

import assistant
import boardlink
import core

core.save_settings = lambda: None
core.settings["volume"] = 0
core.settings["daily_limit"] = 0
clips = []
for f in sorted(glob.glob(os.path.join(sys.argv[1], "*.wav"))):
    with wave.open(f) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float)
    n = len(x) * 3 // 2
    clips.append(np.interp(np.arange(n) / 1.5, np.arange(len(x)), x).astype("<i2"))

a = assistant.Assistant()
link = boardlink.BoardLink(a)
link._later = lambda c: c.close()      # 시험 중 실제 단추·터치는 무시
feed = {"x": np.zeros(0, "<i2"), "n": 0}
real = a.board_audio
rng = np.random.default_rng(0)


def fake_audio(data):
    """보드에서 온 조각의 크기·박자는 그대로, 내용만 바꿈."""
    n = len(data) // 2
    feed["n"] += 1
    y = rng.normal(0, 20, n)
    c, feed["x"] = feed["x"][:n], feed["x"][n:]
    y[:len(c)] += c
    real(y.astype("<i2").tobytes())


a.board_audio = fake_audio
T0 = time.time()
say = lambda *m: print(f"{time.time() - T0:6.1f}s", *m, flush=True)


def until(f, sec, what):
    end = time.time() + sec
    while not f():
        if time.time() > end:
            say("실패:", what, "| 상태", a.state, "오류", a.error, "연결", link.connected, "계속듣기", a.hands)
            os._exit(1)
        time.sleep(0.02)


def click(n):
    a._run(link._key(0, n))


def answered(before):
    until(lambda: a.state == "speaking", 25, "답 시작")
    t = time.time()
    until(lambda: a.state == "idle" and not a.out.busy and a.last_reply != before, 60, "답 끝")
    say("   답:", a.last_reply[:70])
    return t


until(lambda: link.connected, 25, "보드 연결")
say("보드 연결됨", link.version, "전지", link.battery)
for round_ in range(2):
    say("— 한 번 눌러 말하기")
    old = a.last_reply
    a.last_reply = ""
    click(1)
    until(lambda: a.state == "listening", 5, "듣기")
    feed["x"] = clips[0]
    until(lambda: not len(feed["x"]), 20, "말 다 보내기")
    click(1)
    t = time.time()
    say("   답까지", round(answered("") - t, 1), "초")
    say("— 두 번 눌러 계속 듣기")
    click(2)
    until(lambda: a.hands == "board", 5, "계속 듣기 켜짐")
    for c in clips[1:]:
        time.sleep(1.5)
        a.last_reply = ""
        feed["x"] = c
        until(lambda: a.state == "listening", 8, "말 시작 알아채기")
        until(lambda: not len(feed["x"]), 20, "말 다 보내기")
        t = time.time()
        say("   말이 끝나고 답까지", round(answered("") - t, 1), "초")
    say("— 답하는 중에 한 번 눌러 끊기")
    time.sleep(1)
    feed["x"] = clips[1]
    until(lambda: a.state == "speaking", 25, "답 시작")
    click(1)
    until(lambda: a.state == "idle" and a.hands == "board", 3, "끊고 다시 듣기")
    time.sleep(1)
    click(1)
    until(lambda: not a.hands, 3, "계속 듣기 꺼짐")
say("— 계속 듣기를 켜고 60초 조용히 두기")
click(2)
n, t = feed["n"], time.time()
while time.time() - t < 60:
    if not link.connected or not a.hands:
        say("실패: 조용한 동안 끊김")
        os._exit(1)
    time.sleep(0.2)
say(f"보드에서 온 소리 {(feed['n'] - n) * 0.02:.1f}초 / 60초")
a._run(a.set_hands(""))
say("모두 통과")
os._exit(0)
