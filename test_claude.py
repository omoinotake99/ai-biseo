"""클로드 모드 점검: 진짜 SDK 를 가짜 클로드 서버에 연결 (키·요금 필요 없음, 목소리에만 인터넷 사용)."""
import http.server
import json
import os
import sys
import tempfile
import threading
import time

real_app = os.path.join(os.environ["APPDATA"], "AIBiseo", "models")
os.environ["APPDATA"] = tempfile.mkdtemp()
asked, state = [], []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        got = self.headers["x-api-key"] or (self.headers["authorization"] or "").removeprefix("Bearer ")
        ok = got == "good"
        state.append("맞음" if ok else "없음" if not got else "다름")     # 값은 남기지 않음
        body = json.dumps({"type": "model", "id": "claude-opus-5-5", "display_name": "x", "created_at": "2026-01-01T00:00:00Z"} if ok else
                          {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["content-length"])))
        asked.append(b)
        last = b["messages"][-1]["content"]
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def ev(t, **k):
            self.wfile.write(f"event: {t}\ndata: {json.dumps({'type': t, **k}, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
        use = {"input_tokens": 1000, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        ev("message_start", message={"id": "m", "type": "message", "role": "assistant", "model": b["model"], "content": [], "stop_reason": None,
                                     "stop_sequence": None, "usage": use})
        if isinstance(last, str) and "몇 시인지" in last:       # 기능을 부르는 답
            ev("content_block_start", index=0, content_block={"type": "tool_use", "id": "t1", "name": "get_time", "input": {}})
            ev("content_block_delta", index=0, delta={"type": "input_json_delta", "partial_json": "{}"})
            ev("content_block_stop", index=0)
            stop = "tool_use"
        else:
            ev("content_block_start", index=0, content_block={"type": "text", "text": ""})
            slow = isinstance(last, str) and "긴 이야기" in last
            for t in (["첫 문장이에요. "] + ["다음 문장이 계속 이어져요. "] * 30 if slow else ["네, **알겠", "습니다**. ", "더 도와", "드릴까요?"]):
                try:
                    ev("content_block_delta", index=0, delta={"type": "text_delta", "text": t})
                except OSError:
                    return
                time.sleep(0.05)
            ev("content_block_stop", index=0)
            stop = "end_turn"
        ev("message_delta", delta={"stop_reason": stop, "stop_sequence": None}, usage={"output_tokens": 500})
        ev("message_stop")


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{srv.server_port}"

import app  # noqa: E402
import assistant  # noqa: E402
import claude  # noqa: E402
import core  # noqa: E402
import features  # noqa: E402
import speech  # noqa: E402

core.settings.update(volume=0, search=True)
a = app._bot = assistant.Assistant()
api = app.Api()


def wait(f, sec=20):
    end = time.time() + sec
    while not f():
        assert time.time() < end, (a.state, a.error, a.reply)
        time.sleep(0.02)


assert not api.set_brain("claude")["ok"], "키 없이 바뀌면 안 됨"
speech.prepare_later = lambda: None
r = api.save_claude_key("bad")
assert not r["ok"] and "맞지 않아요" in r["message"] and not core.settings["claude_key_enc"], r
r = (api.save_claude_key("good"), api.set_brain("claude"))
assert all(x["ok"] for x in r), (r, state)
assert core.settings["brain"] == "claude"
print("키 확인·저장, 모드 바꾸기 통과")

a.say("안녕")
wait(lambda: a.state == "speaking")
wait(lambda: a.state == "idle")
assert a.last_reply == "네, **알겠습니다**. 더 도와드릴까요?" and speech.clean(a.last_reply) == "네, 알겠습니다 . 더 도와드릴까요?", (a.last_reply, speech.clean(a.last_reply))
b = asked[-1]
assert b["model"] == "claude-opus-5-5" and b["output_config"] == {"effort": "low"} and b["fallbacks"] == "default" and "thinking" not in b
names = [t["name"] for t in b["tools"]]
assert {"mode_change", "get_weather", "memory_add", "pc_open", "quiz", "web_search"} <= set(names) and len(names) == len(set(names)) <= 15
assert b["system"][0]["cache_control"] and "cache_control" not in b, "첫 질문에서는 늘 같은 앞부분만 저장"
assert all(t["input_schema"]["type"] == "object" for t in b["tools"] if "input_schema" in t)

a.say("몇 시인지 보고 인사해 줘")
wait(lambda: a.state == "speaking")
wait(lambda: a.state == "idle")
m = asked[-1]["messages"]
assert [x["role"] for x in m] == ["user", "assistant", "user", "assistant", "user"], m
assert m[0]["content"] == "안녕" and m[-1]["content"][0]["type"] == "tool_result" and "오" in m[-1]["content"][0]["content"]
print("대화 기억·기능 부르기 통과, 요금 계산", claude.today(), "달러")
assert abs(claude.today() - 3 * (1000 * 4 + 500 * 20) / 1e6) < 1e-4

last = a.brain.history[-1]            # 부른 기능도 기억에 남아야 같은 일을 또 하지 않음
assert [x["role"] for x in last] == ["user", "assistant", "user", "assistant"] and last[1]["content"][0]["name"] == "get_time", last
n = len(a.brain.history)
a.say("긴 이야기 해 줘")
wait(lambda: a.state == "speaking")
a.say("안녕")                       # 답하는 중에 새로 물음 → 앞의 답은 멈추고 기억하지 않음
wait(lambda: len(a.brain.history) == n + 1)
assert a.brain.history[-1][0]["content"] == "안녕"
wait(lambda: a.state == "idle")
print("끼어들기 통과")

k = len(asked)
a.say("지금 몇 시야?")               # 뻔한 말은 클로드에게 묻지 않음
wait(lambda: a.state == "speaking")
wait(lambda: a.state == "idle")
assert len(asked) == k and "시" in a.last_reply
a.brain.history[:] = [[{"role": r, "content": "x"} for r in ("user", "assistant")] for _ in range(13)]
a.say("안녕")
wait(lambda: len(asked) > k)
assert len(asked[-1]["messages"]) == claude.SHORT * 2 + 1 and asked[-1]["cache_control"], "길어진 대화는 한꺼번에 덜어 냄"
wait(lambda: a.state == "idle")
a.brain.last = time.time() - claude.REST - 1
a.say("안녕")
wait(lambda: len(asked) > k + 1)
assert len(asked[-1]["messages"]) == 5, "오래 쉬었으면 최근 두 번만"
wait(lambda: a.state == "idle")
print("요금 줄이기(바로 답하기, 대화 덜어 내기) 통과")

core.settings["claude_daily_usd"] = 0.01
r = api.say("안녕")
assert not r["ok"] and "요금 한도" in r["message"], r
core.settings["claude_daily_usd"] = 0
core.save_key("x")
a.say("제미나이 모드로 바꿔 줘")     # 클로드에게 묻지 않고 바로
k = len(asked)
wait(lambda: core.settings["brain"] == "gemini")
assert len(asked) == k
print("요금 한도·말로 모드 바꾸기 통과")

if os.path.exists(os.path.join(real_app, speech.MODEL)):        # 제미나이가 지출 한도로 멈췄을 때도 말을 알아듣고 바꿔야 함
    speech.PATH = os.path.join(real_app, speech.MODEL)
    import asyncio
    from vad import to16k_bytes
    pcm = to16k_bytes(asyncio.run(speech.say("클로드 모드로 바꿔 줘")))

    class Capped:
        class aio:
            class live:
                @staticmethod
                def connect(model, config):
                    raise RuntimeError("1011 None. Your project has exceeded its monthly spending cap.")
    a._client = lambda: Capped

    async def spoken():
        await a._ensure()
        a._aim("pc")
        a.listening, a.listen_start, a.state = "test", time.time(), "listening"
        a._put("start")
        a._put("audio", pcm)
        await asyncio.sleep(0.5)
        await a._end_listen()
    wait(lambda: a.state == "idle")
    a._run(spoken())
    wait(lambda: core.settings["brain"] == "claude")
    print("제미나이가 멈춰도 말로 클로드 모드로 바꾸기 통과")
    features.want_brain = ""
print("클로드 모드 점검 통과")
sys.stdout.flush()
os._exit(0)
