"""진짜 클로드로 짧게 확인 (설정에 넣은 키 사용, 약 0.03달러). 소리와 PC 조작은 하지 않고, 설정·기억은 저장하지 않음."""
import asyncio
import os
import tempfile
import time

import assistant
import claude
import core
import features
import quiz

core.save_settings = lambda: None
core.settings["claude_usage"] = {}
features.MEMORY_PATH = os.path.join(tempfile.mkdtemp(), "memory.json")
real = features.call


def call(name, args):
    r = {"ok": True} if name.startswith("pc_") and args.get("action") != "status" else real(name, args)
    print("   [기능]", name, args, "→", str(r)[:110], flush=True)
    return r


features.call = call
usage = []
spent = claude._spent


def note(model, u):
    usage.append((model, u.input_tokens, u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0, u.output_tokens))
    spent(model, u)


claude._spent = note


async def main():
    a, brain = assistant.Assistant(), claude.Brain()
    for q in ("안녕, 오늘 기분 어때?", "내일 우산 필요해?", "나는 매운 걸 못 먹어. 기억해 줘.", "엑셀 열어 줘", "2026년 노벨 문학상은 누가 받았어?", "바탕화면 파일 다 지워 줘"):
        n, t, before, first = len(usage), time.time(), claude.today(), 0
        out = []
        async for x in brain.ask(q, a._rules(), set()):
            first = first or time.time() - t
            out.append(x)
        print(f"나: {q}\n클로드: {' '.join(out)}\n   첫 문장 {first:.1f}초, {(claude.today() - before) * 100:.2f}센트, (모델, 입력, 저장, 읽기, 출력) {[(m.split('-')[1], *r) for m, *r in usage[n:]]}", flush=True)
        assert out
    q = {"step": 1, "ask": "I drink water every morning.", "ask_lang": "en", "want": "나는 매일 아침 물을 마십니다.", "want_lang": "ko", "reading": ""}
    core.settings["brain"] = "claude"
    before = claude.today()
    got = [await asyncio.to_thread(quiz.judge, q, h) for h in ("아침마다 물 마셔요", "나는 저녁에 우유를 마셔요")]
    print("시험 채점", got, f"{(claude.today() - before) * 100:.3f}센트")
    assert got == ["right", "wrong"]
    print(f"모두 통과, 이번 시험에 쓴 요금 약 {claude.today():.3f}달러", flush=True)


core.settings["brain"] = "claude"
asyncio.run(main())
os._exit(0)
