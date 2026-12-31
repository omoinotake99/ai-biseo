"""시험 순서·기록·채점 점검 (가짜 단어, 임시 폴더, 인터넷과 키 필요 없음)."""
import os
import random
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp()
import core  # noqa: E402
import features  # noqa: E402
import quiz  # noqa: E402

made = [0]


def fake(code, level, avoid):
    out = []
    for _ in range(quiz.BATCH):
        made[0] += 1
        n = made[0] if random.random() > 0.15 else random.randint(1, made[0])   # 가끔 이미 낸 단어를 또 줌
        out.append({"term": f"Word{n}", "reading": "", "meaning": f"뜻{n}", "sentence": f"I use Word{n}.", "translation": f"나는 뜻{n}을 쓴다."})
    return out


quiz._generate = fake
random.seed(3)
seen, wrong_at, back = {}, {}, []
for rnd in range(1, 13):
    assert quiz.prepare() == ""
    terms = []
    for n in range(1, 21):
        oks = []
        for step in range(1, 5):
            q = quiz.question()
            assert q["number"] == f"{n}-{step}", (q["number"], n, step)
            i = quiz.book()["items"][q["term"]]
            assert (q["ask"], q["want"], q["ask_lang"], q["want_lang"]) == [
                (i["term"], i["meaning"], "en", "ko"), (i["sentence"], i["translation"], "en", "ko"),
                (i["meaning"], i["term"], "ko", "en"), (i["translation"], i["sentence"], "ko", "en")][step - 1]
            if step == 1:
                t = q["term"]
                terms.append(t)
            assert q["term"] == t, "네 문제는 같은 단어여야 함"
            if rnd == 2 and n == 7 and step == 3:     # 중간에 껐다 켜도 같은 문제부터
                quiz._data = None
                assert quiz.prepare() == "" and quiz.question() == q
            oks.append(random.random() > 0.1)
            done = quiz.record(q["id"], oks[-1])
            assert quiz.record(q["id"], True) is None, "같은 문제를 두 번 채점하면 안 됨"
        if t in seen:
            assert t in wrong_at, f"맞힌 단어가 또 나옴: {t}"
            back.append(rnd - wrong_at.pop(t))
        seen[t] = rnd
        if not all(oks):
            wrong_at[t] = rnd
    assert len(set(terms)) == 20 and done["asked"] == 80 and set(done["missed"]) == {t for t in terms if wrong_at.get(t) == rnd}
assert min(back) >= 1
print(f"12회 960문제: 순서·중복 이상 없음, 단어 {len(seen)}개, 다시 나온 것 {len(back)}번 (간격 {sorted(set(back))}회)")

quiz.book("en")["current"] = {"round": 13, "terms": list(seen)[:20], "pos": 0, "phase": 1, "results": {list(seen)[0]: [True]}}   # 예전 판에서 멈춘 기록
assert quiz.question()["number"] == "1-2"
print("예전 기록에서 이어 하기 통과")

Q = lambda step, ask, want, wl, reading="": {"step": step, "ask": ask, "want": want, "want_lang": wl, "reading": reading}
quiz._ask = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("두뇌 없음"))
for q, heard, want in ((Q(0, "breakfast", "아침 식사, 아침밥", "ko"), "아침밥이요.", "right"), (Q(0, "breakfast", "아침 식사", "ko"), "저녁", "wrong"),
                       (Q(0, "book", "책", "ko"), "채.", "right"), (Q(0, "book", "책", "ko"), "책이요", "right"), (Q(0, "house", "집", "ko"), "칩", "right"),
                       (Q(0, "water", "물", "ko"), "문", "wrong"), (Q(0, "money", "돈", "ko"), "산", "wrong"),
                       (Q(0, "again", "다시, 한 번 더", "ko"), "다시", "right"), (Q(0, "breakfast", "아침", "ko"), "다시 말해줘", "repeat"),
                       (Q(0, "breakfast", "아침", "ko"), "모르겠어요", "wrong"), (Q(1, "Stop.", "잠깐 멈춰 주세요.", "ko"), "잠깐 멈춰주세요", "right"),
                       (Q(0, "breakfast", "아침", "ko"), "그만하자", "stop"), (Q(2, "아침 식사", "breakfast", "en"), "Breakfast.", "right"),
                       (Q(2, "표", "切符", "ja", "きっぷ"), "キップ", "right"), (Q(3, "나는 물을 마신다.", "I drink water.", "en"), "I drink water", "right"),
                       (Q(3, "나는 물을 마신다.", "I drink water every day.", "en"), "She likes dogs", "wrong"),
                       (Q(1, "I eat at seven.", "나는 일곱 시에 먹습니다.", "ko"), "나는 7시에 먹습니다", "right")):
    assert quiz.judge(q, heard) == want, (q, heard, quiz.judge(q, heard))
print("채점 통과 (인공지능 없이)")

for said, code in (("영어 시험 시작하자", "en"), ("일본어 단어 테스트 시작해 줘", "ja"), ("오늘 시험 어땠어?", None)):
    quiz.request = None
    assert quiz.command(said) == bool(code) and (not code or quiz.request == "start" and core.settings["quiz_lang"] == code), said
for said, brain in (("클로드 모드로 바꿔줘.", "claude"), ("제미나이 모드로 변경해 줘", "gemini"), ("클로드가 뭐야?", "")):
    assert features.mode_command(said) == brain, said
assert "error" in features.call("mode_change", {"brain": "claude"}), "키가 없으면 바꾸지 않아야 함"
print("말로 시작·모드 바꾸기 통과")

m = features.call("memory_add", {"text": "커피를 마시지 않는다"})
assert m["saved"] and features.call("memory_add", {"text": "커피를 마시지 않는다"})["saved"] and len(features.memories()) == 1
for bad in ("카드번호는 1234-5678-9012-3456", "비밀번호는 abcd1234", "주민번호 900101-1234567"):
    assert "error" in features.call("memory_add", {"text": bad}), bad
assert features.call("memory_remove", {"text": "커피"})["removed"] and not features.memories()
features.memory_check("나는 매운 음식을 못 먹어. 기억해 줘.", set())
assert features.memories()[-1]["text"] == "나는 매운 음식을 못 먹어"
features.memory_check("내가 한 말 기억해?", set())
assert len(features.memories()) == 1
print("기억하기 통과")

for said, starts in (("지금 몇 시야?", "오"), ("오늘 무슨 요일이야?", "오늘은"), ("몇 시에 만날까?", ""), ("오늘 며칠 남았지", ""), ("음악 멈추는 방법 알려 줘", ""), ("시간 되면 도와줘", "")):
    got = features.local_answer(said)
    assert got.startswith(starts) and bool(got) == bool(starts), (said, got)
acts = []
features.pc.media = acts.append
assert features.local_answer("음악 멈춰줘") and features.local_answer("다음 곡") and acts == ["play_pause", "next"]
core.settings["features"]["pc"] = False
assert not features.local_answer("음악 멈춰줘"), "꺼 둔 기능은 쓰면 안 됨"
print("바로 답하기 통과")
