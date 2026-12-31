"""클로드 두뇌: 글로 묻고 답을 문장 단위로 받음. 기능(도구)은 제미나이 모드와 똑같이 씀."""
import asyncio
import datetime
import json
import re

import anthropic

import core
import features

# 모델: (이름, 입력, 출력, 저장된 입력 읽기) — 100만 토큰당 달러
MODELS = {"claude-opus-5-5": ("오퍼스 5.5 (가장 똑똑함)", 4.0, 20.0, 0.20), "claude-sonnet-5-5": ("소넷 5.5 (중간)", 2.0, 10.0, 0.10),
          "claude-haiku-5-5": ("하이쿠 5.5 (빠르고 저렴함)", 0.10, 0.50, 0.10)}
EFFORTS = [("low", "빠르게"), ("medium", "보통"), ("high", "깊게 (느리고 요금이 더 듦)")]
KEEP = 20            # 기억하는 앞 대화 수
END = re.compile(r"(?<=[.!?。！？])[\"'”’)]*\s+|\n+|(?<=[。！？])")


def client():
    key = core.load_secret("claude_key_enc")
    if not key:
        raise core.Refused("먼저 설정에서 클로드 키를 넣어 주세요.")
    return anthropic.AsyncAnthropic(api_key=key, timeout=120.0)


def friendly(e):
    """클로드 쪽 오류면 안내 문구, 아니면 빈 글."""
    if isinstance(e, anthropic.AuthenticationError):
        return "클로드 키가 맞지 않아요. 설정에서 키를 확인해 주세요."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "이 클로드 키로는 고른 모델을 쓸 수 없어요."
    if isinstance(e, anthropic.NotFoundError):
        return "고른 클로드 모델을 찾지 못했어요. 설정에서 다른 모델로 바꿔 보세요."
    if isinstance(e, anthropic.RateLimitError):
        return "클로드 사용 한도에 걸렸어요. 잠시 뒤에 다시 해 주세요."
    if isinstance(e, anthropic.BadRequestError):
        return "클로드 크레딧이 부족해요. 충전해 주세요." if "credit" in str(e).lower() else f"클로드가 요청을 거절했어요: {e.message[:120]}"
    if isinstance(e, anthropic.APIStatusError):
        return "클로드 서버가 바빠요. 잠시 뒤에 다시 해 주세요."
    if isinstance(e, anthropic.APIConnectionError):
        return "인터넷 연결을 확인해 주세요."
    return ""


async def check():
    async with client() as c:
        await c.models.retrieve(core.settings["claude_model"])


def _spent(usage):
    _, i, o, r = MODELS[core.settings["claude_model"]]
    usd = ((usage.input_tokens or 0) * i + (usage.cache_creation_input_tokens or 0) * i * 1.25
           + (usage.cache_read_input_tokens or 0) * r + (usage.output_tokens or 0) * o) / 1e6
    day = datetime.date.today().isoformat()
    core.settings["claude_usage"] = {day: round(today() + usd, 5)}
    core.save_settings()


def today():
    return core.settings["claude_usage"].get(datetime.date.today().isoformat(), 0.0)


def over_limit():
    lim = core.settings["claude_daily_usd"]
    return bool(lim) and today() >= lim


def _schema(s):
    """제미나이식 설명(대문자 종류) → 표준 JSON 스키마"""
    if isinstance(s, dict):
        return {k: v.lower() if k == "type" and isinstance(v, str) else _schema(v) for k, v in s.items()}
    return [_schema(x) for x in s] if isinstance(s, list) else s


def _request(system, messages, tools):
    model = core.settings["claude_model"]
    kw = dict(model=model, max_tokens=16000, system=system, messages=messages, output_config={"effort": core.settings["claude_effort"]},
              cache_control={"type": "ephemeral"})
    if tools:
        kw["tools"] = tools
    if model != "claude-haiku-5-5":      # 안전 장치가 잘못 거절하면 다른 모델이 이어서 답함
        kw.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    return kw


class Brain:
    def __init__(self):
        self.history = []      # 끝난 대화만, 글로만 [{"role","content"}]

    def tools(self):
        out = [{"name": d["name"], "description": d["description"], "input_schema": _schema(d.get("parameters") or {"type": "OBJECT", "properties": {}})}
               for d in features.declarations()]
        if core.settings["search"]:
            new = core.settings["claude_model"] != "claude-haiku-5-5"
            out.append({"type": "web_search_20260209" if new else "web_search_20250305", "name": "web_search", "max_uses": 3})
        # 이름이 겹치는 무료 검색 기능은 뺌
        return [t for i, t in enumerate(out) if t["name"] not in [u["name"] for u in out[i + 1:]]]

    async def ask(self, text, system, called):
        """답을 문장마다 내보냄. 중간에 취소되면 이번 말은 기억하지 않음."""
        turn = [{"role": "user", "content": text}]
        said = ""
        async with client() as c:
            for _ in range(8):
                buf = ""
                async with c.beta.messages.stream(**_request(system, self.history[-KEEP * 2:] + turn, self.tools())) as s:
                    async for t in s.text_stream:
                        buf += t
                        *done, buf = END.split(buf)
                        for x in filter(None, map(str.strip, done)):
                            said += x + " "
                            yield x
                    m = await s.get_final_message()
                _spent(m.usage)
                if buf.strip():
                    said += buf.strip() + " "
                    yield buf.strip()
                if m.stop_reason == "refusal":
                    if not said:
                        yield "그 질문에는 답하기 어려워요."
                    return
                uses = [b for b in m.content if b.type == "tool_use"]
                if m.stop_reason == "pause_turn":
                    turn.append({"role": "assistant", "content": m.content})
                    continue
                if m.stop_reason != "tool_use" or not uses:
                    break
                turn.append({"role": "assistant", "content": m.content})
                called.update(b.name for b in uses)
                rs = await asyncio.gather(*(self._run(b) for b in uses))
                turn.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(r, ensure_ascii=False), "is_error": "error" in r}
                    for b, r in zip(uses, rs)]})
        if said.strip():
            self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": said.strip()}]
            del self.history[:-KEEP * 2]

    async def _run(self, b):
        try:
            return await asyncio.wait_for(asyncio.to_thread(features.call, b.name, dict(b.input or {})), 25)
        except asyncio.TimeoutError:
            return {"error": "시간이 너무 오래 걸림"}


async def structured(prompt, schema, effort="low"):
    """정해진 모양(JSON)으로 답 받기 — 시험 채점과 문제 만들기에 씀."""
    async with client() as c:
        async with c.messages.stream(model=core.settings["claude_model"], max_tokens=16000, messages=[{"role": "user", "content": prompt}],
                                     output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}}) as s:
            m = await s.get_final_message()
    _spent(m.usage)
    return json.loads(next(b.text for b in m.content if b.type == "text"))
