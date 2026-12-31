"""시험 진행 점검: 진짜 보드 + 진짜 목소리·음성 인식 (소리 0, 진도는 임시 파일, 인공지능 채점은 끔).
사용: test_quizrun.py [pc]   — pc 를 붙이면 보드 없이. 설치된 AI 비서는 먼저 꺼야 함"""
import asyncio
import os
import sys
import tempfile
import time

import numpy as np

import assistant
import boardlink
import core
import quiz
import speech

core.save_settings = lambda: None
core.settings.update(volume=0, quiz_lang="en", quiz_level="초급", quiz_wait=3.0, patience=1.0, speed=100, pitch=0, brain="gemini")
quiz.PATH = os.path.join(tempfile.mkdtemp(), "quiz.json")
quiz.fill_later = lambda: None
quiz._ask = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("인공지능 끔"))
quiz.SIZE = 2
WORDS = [("water", "물", "I drink water every morning.", "나는 매일 아침 물을 마십니다."), ("book", "책", "This book is very interesting.", "이 책은 아주 재미있습니다.")]
quiz.book("en")["pool"] = [{"term": t, "reading": "", "meaning": m, "sentence": s, "translation": k, "level": "초급"} for t, m, s, k in WORDS]

a = assistant.Assistant()
T0 = time.time()
say = lambda *m: print(f"{time.time() - T0:6.1f}s", *m, flush=True)


def until(f, sec, what):
    end = time.time() + sec
    while not f():
        if time.time() > end:
            say("실패:", what, "| 상태", a.state, "| 오류", a.error)
            os._exit(1)
        time.sleep(0.01)


where = "pc" if "pc" in sys.argv else "board"
if where == "board":
    link = boardlink.BoardLink(a)
    link._later = lambda c: c.close()
    until(lambda: link.connected, 25, "보드 연결")
else:
    class Mic:
        def close(self):
            pass
    a._open_mic = lambda use: Mic()

rng = np.random.default_rng(0)
voice = {"x": np.zeros(0, "<i2")}


def mic(n):
    y = rng.normal(0, 20, n)
    c, voice["x"] = voice["x"][:n], voice["x"][n:]
    y[:len(c)] += c
    return y.astype("<i2").tobytes()


def board_audio(data):          # 보드 소리의 박자는 그대로, 내용만 바꿈
    if a.hands == "board":
        a.hands_q.put_nowait((mic(len(data) // 2), 24000))


a.board_audio = board_audio


async def pump():
    while True:
        await asyncio.sleep(0.02)
        if a.hands == "pc":
            a.hands_q.put_nowait((mic(480), 24000))
if where == "pc":
    asyncio.run_coroutine_threadsafe(pump(), a.loop)

records = []
real = quiz.record


def record(qid, ok):
    records.append((qid.split("-", 1)[1], ok, time.time()))
    return real(qid, ok)


quiz.record = record
plan = {"1-1": "맞음", "1-2": "맞음", "1-3": "맞음", "1-4": "맞음", "2-1": "틀림", "2-2": "침묵", "2-3": "다시", "2-4": "모름"}
want = {"1-1": True, "1-2": True, "1-3": True, "1-4": True, "2-1": False, "2-2": False, "2-3": True, "2-4": False}
# 답은 미리 만들어 둠 (목소리를 만드는 사이 3초가 지나지 않게)
answers = {(t, l): asyncio.run(speech.say(t, l, exact=True)) for w in WORDS for t, l in ((w[0], "en"), (w[1], "ko"), (w[2], "en"), (w[3], "ko"))}
answers.update({(t, "ko"): asyncio.run(speech.say(t, exact=True)) for t in ("자동차", "다시 말해 줘", "모르겠어요")})
a.quiz(True, where)
order, asked_again = [], False
while len(records) < 8:
    until(lambda: a.runner and a.runner.listening and not len(voice["x"]), 40, "문제 읽고 기다리기")
    q = quiz.question()
    t = time.time()
    how = plan[q["number"]]
    if how == "다시" and asked_again:
        how = "맞음"
    if not order or order[-1] != q["number"]:
        order.append(q["number"])
    text, lang = {"맞음": (q["want"], q["want_lang"]), "틀림": ("자동차", "ko"), "다시": ("다시 말해 줘", "ko"), "모름": ("모르겠어요", "ko"), "침묵": ("", "")}[how]
    if text:
        pcm = answers[text, lang]
        time.sleep(0.8)
        voice["x"] = np.frombuffer(pcm, "<i2")
    n, had = len(records), a.runner
    if how == "다시":
        asked_again = True
        until(lambda: not had.listening, 15, "다시 말해 달라는 부탁")
        until(lambda: had.listening, 25, "다시 읽기")
        assert len(records) == n, "다시 읽을 때는 채점하면 안 됨"
        say(q["number"], "다시 읽어 줌")
        continue
    until(lambda: len(records) > n, 30, "채점")
    say(q["number"], q["title"], "|", q["ask"], "|", how, "→", "맞음" if records[-1][1] else "틀림", f"({records[-1][2] - t:.1f}초)")
    if how == "침묵":
        assert 3.0 <= records[-1][2] - t <= 4.2, "3초쯤 기다린 뒤 틀림 처리해야 함"
assert order == list(plan) and {n: ok for n, ok, _ in records} == want, (order, records)
until(lambda: a.runner is None and a.state == "idle", 40, "끝내기")
time.sleep(0.5)
assert not a.hands and not quiz.active and not a.error, (a.hands, a.error)
last = quiz.book("en")
assert last["last"] == {"round": 1, "right": 1, "total": 2} and sum(bool(i["due"]) for i in last["items"].values()) == 1
say("성적·다시 낼 단어 기록 확인:", a.last_reply[:60])

quiz.book("en")["pool"] = [{"term": f"{t}{i}", "reading": "", "meaning": m, "sentence": s, "translation": k, "level": "초급"} for i in range(2) for t, m, s, k in WORDS]
a.quiz(True, where)
until(lambda: a.runner and a.runner.listening, 40, "다음 회차")
first = quiz.question()["id"]
a.quiz(False, where)
until(lambda: a.runner is None and not a.hands and a.state == "idle", 5, "멈추기")
a.quiz(True, where)
until(lambda: a.runner and a.runner.listening, 40, "이어 하기")
assert quiz.question()["id"] == first
a.quiz(False, where)
say("멈추고 이어 하기 통과")
say("시험 진행 점검 통과")
os._exit(0)
