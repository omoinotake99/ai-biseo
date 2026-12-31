"""제미나이 대신 가짜 서버로 대화 흐름을 점검 (키·요금 필요 없음). 설정은 임시 폴더를 씀."""
import asyncio
import os
import tempfile
import time

os.environ["APPDATA"] = tempfile.mkdtemp()
import assistant  # noqa: E402
import core  # noqa: E402
import features  # noqa: E402
from google.genai import types as T  # noqa: E402

core.settings["volume"] = 0
sent, connects = [], []


class Session:
    def __init__(self):
        self.q = asyncio.Queue()

    async def send_realtime_input(self, **kw):
        k, v = next(iter(kw.items()))
        sent.append(k)
        if k == "text" and "메모" in v:
            self.q.put_nowait(T.LiveServerMessage(tool_call=T.LiveServerToolCall(function_calls=[
                T.FunctionCall(id="1", name="memo", args={"action": "add", "text": "우유"})])))
        elif k in ("text", "activity_end"):
            self.answer()

    def answer(self):
        def c(**kw):
            self.q.put_nowait(T.LiveServerMessage(server_content=T.LiveServerContent(**kw)))
        c(output_transcription=T.Transcription(text="네, 알겠습니다."))
        c(model_turn=T.Content(parts=[T.Part(inline_data=T.Blob(data=b"\1\0" * 12000, mime_type="audio/pcm"))]))
        c(turn_complete=True)

    async def send_tool_response(self, function_responses):
        sent.append(("tool", function_responses[0].response))
        self.answer()

    async def receive(self):
        while True:
            m = await self.q.get()
            yield m
            if m.server_content and m.server_content.turn_complete:
                return


class Connect:
    def __init__(self, model, config):
        connects.append(config)
        self.config = config

    async def __aenter__(self):
        if self.config.session_resumption.handle == "expired":
            raise RuntimeError("bad handle")
        return Session()

    async def __aexit__(self, *a):
        pass


class Client:
    class aio:
        class live:
            connect = staticmethod(lambda model, config: Connect(model, config))


def wait(a, state, sec=5):
    end = time.time() + sec
    while a.state != state:
        assert time.time() < end, f"{state} 를 기다렸지만 {a.state} / {a.error}"
        time.sleep(0.05)


a = assistant.Assistant()
try:
    a.say("안녕")
    raise SystemExit("키 없이 통과함")
except core.Refused:
    pass
try:  # 진짜 서버에 엉터리 키 → 알아듣기 쉬운 안내가 나와야 함
    core.save_key("not-a-real-key")
    a.check()
    raise SystemExit("엉터리 키가 통과함")
except core.Refused as e:
    print("엉터리 키 안내:", e)

a._client = lambda: Client
a.say("우유 메모해 줘")
wait(a, "speaking")
wait(a, "idle")
assert features.memos()[0]["text"] == "우유" and ("tool", {"saved": True}) in sent
assert [h["who"] for h in core.history] == ["나", "비서"], list(core.history)
assert core.usage_today()[1] == 0.5, core.usage_today()

a.toggle()
wait(a, "listening")
time.sleep(0.6)
a.toggle()
wait(a, "idle")
assert "activity_start" in sent and "audio" in sent and "activity_end" in sent
assert len(connects) == 1, "연결을 다시 써야 함"

a.settings_changed()
a.handle, a.handle_time = "x", time.time()
a.say("안녕")
wait(a, "speaking")
assert connects[-1].session_resumption.handle is None and len(connects) == 2
a.stop()
assert a.state == "idle" and not a.out.busy

a.handle, a.handle_time = "expired", time.time()
a.say("다시")
wait(a, "speaking")
assert len(connects) == 4
a.stop()

r = features.call("reminder", {"action": "add", "text": "약", "minutes": 0})
assert r["saved"] and features.pop_due()[0]["text"] == "약" and not features.reminders()
features.ensure_example()
os.rename(os.path.join(core.FEATURE_DIR, "_예시_주사위.py"), os.path.join(core.FEATURE_DIR, "주사위.py"))
assert not [f for f in features.listing() if f["mine"]][0]["on"] and "error" in features.call("roll_dice", {})
core.settings["features"]["my:주사위.py"] = True
assert 1 <= features.call("roll_dice", {})["result"] <= 6
core.settings["daily_limit"] = 1
core.add_usage(60)
try:
    a.say("한도")
    raise SystemExit("한도를 넘었는데 통과함")
except core.Refused:
    pass
print("대화 흐름 점검 통과")
os._exit(0)
