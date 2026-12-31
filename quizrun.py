"""외국어 시험 진행: 읽기 → 기다리기(3초) → 듣기 → 채점 → 정답 말하기 → 다음. 순서는 프로그램만 정함."""
import asyncio
import time

import core
import quiz
import speech
from vad import Vad

GIVE_UP = 4          # 연달아 이만큼 대답이 없으면 자리를 비운 것으로 보고 멈춤
MAX_ANSWER = 20      # 답 하나의 최대 길이(초)


class QuizRun:
    def __init__(self, bot, where):
        self.bot, self.where = bot, where
        self.q = asyncio.Queue()
        self.listening = False
        self.before = bot.hands
        self.task = bot.loop.create_task(self._run())

    def feed(self, data, rate):
        if self.listening:
            self.q.put_nowait((data, rate))

    async def stop(self):
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
            await asyncio.wait({self.task}, timeout=1)

    # ── 말하기 ──
    async def _say(self, *parts):
        """(글, 언어) 를 이어서 읽고 끝날 때까지 기다림."""
        b = self.bot
        sounds = await asyncio.gather(*(speech.say(t, l) for t, l in parts))
        b.state = "speaking"
        b.reply = " ".join(t for t, _ in parts)
        for i, pcm in enumerate(sounds):
            b._play((b"\0\0" * 5000 if i else b"") + pcm)
        b._play(b"", last=True)
        while b.out.busy:
            b.last = time.time()
            await asyncio.sleep(0.03)
        b.last_reply, b.reply = b.reply, ""

    # ── 듣기 ──
    async def _hear(self):
        """대답한 소리(16kHz). 정한 시간 안에 말을 시작하지 않으면 None."""
        b, vad, pcm = self.bot, Vad(), bytearray()
        vad.patience = core.settings["patience"]
        while not self.q.empty():
            self.q.get_nowait()
        self.listening, b.state = True, "listening"
        limit = time.time() + 0.3 + core.settings["quiz_wait"]      # 0.3초 = 스피커 여운이 가시는 시간
        start = 0.0
        try:
            while True:
                try:
                    data, rate = await asyncio.wait_for(self.q.get(), 0.1)
                except asyncio.TimeoutError:
                    data = b""
                now = b.last = time.time()
                for kind, x in vad.feed(data, rate) if data else ():
                    if kind == "start":
                        start = now
                    pcm += x
                    if kind == "end":
                        return bytes(pcm)
                b.level = vad.level
                if start and now - start > MAX_ANSWER:
                    return bytes(pcm)
                # 막 입을 뗀 참이면(아직 시작으로 치지 않았어도) 조금 더 기다림
                if not start and now > limit + (0.5 if sum(vad.recent) >= 2 else 0):
                    return None
        finally:
            self.listening, b.level = False, 0.0
            if start:
                core.add_usage(listen=time.time() - start)

    # ── 진행 ──
    async def _run(self):
        b, end = self.bot, ""
        try:
            await b._close()
            b._finish_turn()
            b._aim(self.where)
            b.state, b.error = "thinking", ""
            why = await asyncio.to_thread(quiz.prepare)
            if why:
                raise core.Refused(why)
            if not speech.ready():
                await self._say(("음성 인식 파일을 받고 있어요. 처음 한 번만 받아요.", "ko"))
                b.state = "thinking"
            await asyncio.to_thread(speech.prepare)
            await b.set_hands(self.where, quiz=True)
            quiz.active = True
            end = await self._ask_all()
        except asyncio.CancelledError:
            raise
        except core.Refused as e:
            b.error = str(e)
        except Exception as e:
            import traceback
            traceback.print_exc()
            b.error = f"시험을 이어 가지 못했어요: {e}"[:160]
        finally:
            quiz.active = False
            if b.runner is self:
                b.runner = None
            b.reply = ""
            b.state = "idle"
            b.loop.create_task(self._release(self.before if end == "done" else ""))
            quiz.fill_later()

    async def _release(self, hands):
        if not self.bot.runner:       # 그사이 새 시험이 시작됐으면 마이크를 건드리지 않음
            try:
                await self.bot.set_hands(hands)
            except core.Refused:
                await self.bot.set_hands("")

    async def _ask_all(self):
        silent = 0
        while True:
            q = quiz.question()
            self.bot.state = "thinking"
            await self._say((q["say"], "ko"), (q["ask"], q["ask_lang"]))
            verdict, late = "", False
            while not verdict:
                pcm = await self._hear()
                if pcm is None:
                    verdict, late = "wrong", True
                    break
                self.bot.state = "thinking"
                heard = await asyncio.to_thread(speech.hear, pcm, q["want_lang"])
                if not heard and q["want_lang"] != "ko":        # 외국어로 안 들리면 "모르겠어" 같은 한국어일 수 있음
                    heard = await asyncio.to_thread(speech.hear, pcm, "ko")
                r = await asyncio.to_thread(quiz.judge, q, heard) if heard else "repeat"
                if r == "wrong" and q["want_lang"] != "ko":
                    ko = await asyncio.to_thread(speech.hear, pcm, "ko")
                    if quiz.quick({**q, "want": "", "reading": ""}, ko) in ("stop", "repeat", "pass"):
                        r, heard = quiz.quick({**q, "want": "", "reading": ""}, ko).replace("pass", "wrong"), ko
                core.note("나", f"[{q['number']}] {heard or '(알아듣지 못함)'}")
                if r == "stop":
                    await self._say(("여기서 멈출게요. 다음에 이어서 해요.", "ko"))
                    return "stop"
                if r == "repeat":
                    await self._say(("다시 읽을게요.", "ko"), (q["ask"], q["ask_lang"]))
                else:
                    verdict = r
            silent = silent + 1 if late else 0
            done = quiz.record(q["id"], verdict == "right")
            if verdict == "right":
                say = [("맞았어요.", "ko")]
            else:
                say = [("시간이 지났어요. 정답은" if late else "틀렸어요. 정답은", "ko"), (q["want"], q["want_lang"])]
            core.note(core.settings["name"], f"[{q['number']}] {q['ask']} → " + ("맞음" if verdict == "right" else f"{'시간 초과' if late else '틀림'}, 정답: {q['want']}"))
            await self._say(*say)
            if done:
                await self._say((f"{done['round']}회차가 끝났어요. {done['asked']}문제 가운데 {done['right']}개를 맞혔고, 네 문제를 모두 맞힌 단어는 {done['perfect']}개예요. "
                                 + ("틀린 단어는 다음에 다시 낼게요." if done["missed"] else "정말 잘했어요!"), "ko"))
                return "done"
            if silent >= GIVE_UP:
                await self._say(("대답이 없어서 멈출게요. 다시 시작하면 이어서 할 수 있어요.", "ko"))
                return "stop"
