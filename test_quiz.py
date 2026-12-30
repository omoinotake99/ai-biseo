"""시험 엔진 점검: 가짜 단어로 여러 회차를 돌려 중복·오답 재출제·이어 하기를 확인. 임시 폴더를 씀."""
import os
import random
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp()
import core  # noqa: E402
import features  # noqa: E402
import quiz  # noqa: E402

core.save_key("x")
made = [0]


def fake(code, level, avoid):
    out = []
    for _ in range(quiz.BATCH):
        made[0] += 1
        n = made[0] if random.random() > 0.15 else random.randint(1, made[0])   # 가끔 이미 낸 단어를 또 줌
        out.append({"term": f"Word{n}", "reading": "", "meaning": f"뜻{n}", "sentence": f"I use Word{n}.", "translation": f"나는 뜻{n}을 쓴다."})
    return out


quiz._generate = fake
quiz.fill_later = quiz.fill
random.seed(3)
seen, wrong_at, back = {}, {}, []
for rnd in range(1, 13):
    r = features.call("quiz_start", {})
    assert r["round"] == rnd and not r["resumed"], r
    q, terms = r["question"], []
    for n in range(1, 21):
        assert q["question_id"] == f"{n}-단어" and q["say_first"] == f"{n}번 단어"
        t = q["ask"]
        terms.append(t)
        if rnd == 2 and n == 7:      # 중간에 끄고 다시 켬 → 같은 자리에서 이어져야 함
            features.call("quiz_stop", {})
            quiz._data = None
            r2 = features.call("quiz_start", {})
            assert r2["resumed"] and r2["question"] == q
        ok1, ok2 = random.random() > 0.2, random.random() > 0.2
        a = features.call("quiz_answer", {"question_id": q["question_id"], "correct": ok1})
        assert t in a["question"]["ask"] and a["question"]["question_id"] == f"{n}-문장"
        dup = features.call("quiz_answer", {"question_id": q["question_id"], "correct": ok1})
        assert "not_recorded" in dup and dup["question"] == a["question"]
        a = features.call("quiz_answer", {"question_id": f"{n}-문장", "correct": ok2})
        if t in seen:                # 다시 나온 단어는 반드시 1~2회 전(밀렸으면 그 뒤)에 틀린 것이어야 함
            assert t in wrong_at, f"맞힌 단어가 또 나옴: {t}"
            back.append(rnd - wrong_at.pop(t))
        seen[t] = rnd
        if not (ok1 and ok2):
            wrong_at[t] = rnd
        q = a.get("question")
    assert len(set(terms)) == 20, "한 회 안에서 겹침"
    assert set(a["finished"]["wrong_words"]) == {t for t in terms if wrong_at.get(t) == rnd}
assert min(back) >= 1 and all(rnd - w <= 6 for w in wrong_at.values()), (back, wrong_at)
print(f"12회 240문항: 서로 다른 단어 {len(seen)}개, 틀려서 다시 나온 것 {len(back)}번 (나온 간격 {sorted(set(back))}회)")
b = quiz.book()
assert len({quiz._key(p['term']) for p in b['pool']} | {quiz._key(t) for t in b['items']}) == len(b['pool']) + len(b['items'])
features.call("quiz_start", {"language": "ja"})
assert quiz.book("en")["round"] == 12 and quiz.book("ja")["round"] == 1
print("언어별로 따로 기록 통과")

m = features.call("memory_add", {"text": "커피를 마시지 않는다"})
assert m["saved"] and features.call("memory_add", {"text": "커피를 마시지 않는다"})["saved"] and len(features.memories()) == 1
for bad in ("카드번호는 1234-5678-9012-3456", "비밀번호는 abcd1234", "주민번호 900101-1234567"):
    assert "error" in features.call("memory_add", {"text": bad}), bad
assert "커피" in features.memory_prompt()
assert features.call("memory_remove", {"number": 1})["removed"] and not features.memories() and not features.memory_prompt()
for said, want in (("나는 매운 음식을 못 먹어. 기억해 줘.", "나는 매운 음식을 못 먹어"), ("매주 토요일에 골프 연습한다는 거 기억해 둬", "매주 토요일에 골프 연습한"),
                   ("내가 한 말 기억해?", None), ("비밀번호는 abcd야 기억해 줘", None)):
    n = len(features.memories())
    features.memory_check(said, set())
    assert (features.memories()[-1]["text"] if len(features.memories()) > n else None) == want, (said, features.memories())
features.memory_check("차는 흰색이야 기억해 줘", {"memory_add"})
assert "차" not in features.memories()[-1]["text"]
print("기억하기 통과")
