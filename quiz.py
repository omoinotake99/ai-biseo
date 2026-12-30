"""외국어 시험: 한 회 20개, 번호마다 단어 → 그 단어가 든 문장. 순서·중복·오답은 모두 여기(quiz.json)에 기록.

언어마다 {"round", "items"(낸 단어), "pool"(아직 안 낸 단어), "current"(진행 중인 회차)} 를 따로 둠.
틀린 단어는 다음 회차나 그다음 회차에 무작위로 다시 나오고, 단어와 문장을 모두 맞히면 졸업.
"""
import json
import os
import random
import threading
import traceback

import core

PATH = os.path.join(core.APP_DIR, "quiz.json")
SIZE, MAX_REVIEW, BATCH = 20, 8, 30
LANGS = {"en": "영어", "ja": "일본어", "zh": "중국어", "vi": "베트남어", "es": "스페인어", "fr": "프랑스어", "de": "독일어"}
LEVELS = ["초급", "중급", "고급"]
MODELS = ("gemini-flash-latest", "gemini-flash-lite-latest")
_lock = threading.RLock()
_making = threading.Lock()
_data = None
active = False       # 지금 문제를 내는 중
last_error = ""


def _load():
    global _data
    if _data is None:
        _data = core.read_json(PATH, {})
    return _data


def _save():
    core.write_json(PATH, _load())


def lang():
    return core.settings["quiz_lang"]


def book(code=None):
    return _load().setdefault(code or lang(), {"round": 0, "items": {}, "pool": [], "current": None})


def _key(term):
    return " ".join(str(term).casefold().split())


# ───────────────────────── 문제 만들기 ─────────────────────────
def _generate(code, level, avoid):
    from google import genai
    client = genai.Client(api_key=core.load_key(), http_options={"api_version": "v1beta", "timeout": 60000})
    text = (f"한국인이 배우는 {LANGS[code]} {level} 단어 {BATCH}개를 골라라. 일상과 여행, 일에서 자주 쓰는 말로 주제와 품사를 고루 섞는다. "
            f"단어마다 그 단어가 그대로 들어간 짧고 자연스러운 {LANGS[code]} 문장을 직접 새로 짓는다(노래·책·영화 문구 금지, 12단어 이내). "
            "term=단어(일본어는 표기, 중국어는 간체), reading=일본어는 히라가나·중국어는 병음·나머지는 빈칸, meaning=한국어 뜻(여럿이면 쉼표), "
            "sentence=문장, translation=문장의 한국어 뜻. 다음 단어는 이미 냈으니 절대 쓰지 않는다: " + ", ".join(avoid[-1500:]))
    schema = {"type": "ARRAY", "items": {"type": "OBJECT", "required": ["term", "reading", "meaning", "sentence", "translation"],
                                         "properties": {k: {"type": "STRING"} for k in ("term", "reading", "meaning", "sentence", "translation")}}}
    err = None
    for m in MODELS:
        try:
            r = client.models.generate_content(model=m, contents=text, config={
                "response_mime_type": "application/json", "response_schema": schema, "temperature": 1.0})
            return json.loads(r.text)
        except Exception as e:
            err = e
    raise err


def fill(code=None, level=None, need=SIZE * 2):
    """새 단어를 미리 모아 둠. 같은 단어는 넣지 않음."""
    global last_error
    code, level = code or lang(), level or core.settings["quiz_level"]
    with _making:
        for _ in range(4):
            with _lock:
                b = book(code)
                if sum(p["level"] == level for p in b["pool"]) >= need or not core.load_key():
                    return
                known = {_key(t) for t in b["items"]} | {_key(p["term"]) for p in b["pool"]}
            try:
                made = _generate(code, level, sorted(known))
                last_error = ""
            except Exception:
                traceback.print_exc()
                last_error = "새 문제를 만들지 못했어요. 인터넷이나 제미나이 한도를 확인해 주세요."
                return
            with _lock:
                for x in made:
                    x = {k: str(x.get(k, "")).strip()[:300] for k in ("term", "reading", "meaning", "sentence", "translation")}
                    k = _key(x["term"])
                    if k and x["meaning"] and x["sentence"] and x["translation"] and k not in known:
                        known.add(k)
                        book(code)["pool"].append({**x, "level": level})
                _save()


def fill_later():
    threading.Thread(target=fill, name="quiz", daemon=True).start()


# ───────────────────────── 진행 ─────────────────────────
def _new_round(b, level, rng=random):
    """틀렸던 것(때가 된 것) + 새 단어로 20개. 한 회 안에서도 겹치지 않음."""
    n = b["round"] + 1
    due = [t for t, i in b["items"].items() if i["due"] and i["due"] <= n]
    rng.shuffle(due)
    fresh = [p for p in b["pool"] if p["level"] == level]
    review = due[:max(MAX_REVIEW, SIZE - len(fresh))][:SIZE]
    fresh = fresh[:SIZE - len(review)]
    if len(review) + len(fresh) < SIZE:
        return False
    for p in fresh:
        b["pool"].remove(p)
        b["items"][p["term"]] = {**p, "due": 0, "wrong": 0, "right": 0, "first": n}
    terms = review + [p["term"] for p in fresh]
    rng.shuffle(terms)
    b["round"] = n
    b["current"] = {"round": n, "terms": terms, "pos": 0, "phase": 0, "results": {}}
    return True


def _question(b):
    c = b["current"]
    i = b["items"][c["terms"][c["pos"]]]
    kind = "문장" if c["phase"] else "단어"
    q = {"question_id": f"{c['pos'] + 1}-{kind}", "say_first": f"{c['pos'] + 1}번 {kind}", "ask": i["sentence"] if c["phase"] else i["term"],
         "expected_meaning_secret": i["translation"] if c["phase"] else i["meaning"]}
    if i["reading"] and not c["phase"]:
        q["pronunciation"] = i["reading"]
    return q


def start(code="", level=""):
    global active
    if code or level:
        if code and code not in LANGS or level and level not in LEVELS:
            return {"error": "모르는 언어나 수준", "languages": LANGS, "levels": LEVELS}
        core.settings["quiz_lang"], core.settings["quiz_level"] = code or lang(), level or core.settings["quiz_level"]
        core.save_settings()
    with _lock:
        b = book()
        resumed = bool(b["current"])
        ok = resumed or _new_round(b, core.settings["quiz_level"])
    if not ok:       # 모아 둔 새 단어가 모자람 → 지금 만들어 봄
        t = threading.Thread(target=fill, args=(None, None, SIZE), daemon=True)
        t.start()
        t.join(22)
        with _lock:
            ok = _new_round(book(), core.settings["quiz_level"])
        if not ok:
            return {"error": last_error or "문제를 준비하는 중. 30초쯤 뒤에 다시 시작해 달라고 말할 것"}
    with _lock:
        active = True
        _save()
        b = book()
        r = {"language": LANGS[lang()], "round": b["current"]["round"], "resumed": resumed, "how": HOW, "question": _question(b)}
    fill_later()
    return r


HOW = ("say_first 를 한국어로 말한 뒤 ask 를 그 언어의 발음으로 또박또박 한 번 읽고 답을 기다린다. 뜻은 절대 미리 말하지 않는다. "
       "사용자가 한국어 뜻을 말하면 뜻이 통하는지로 너그럽게 채점해 quiz_answer 를 부른다. 모르겠다·패스는 틀린 것이다. "
       "그다음 맞았는지 틀렸는지 말하고(틀리면 정답도), 바로 다음 문제를 낸다. 군말은 하지 않는다. "
       "잡음이거나 답이 아닌 말이면 quiz_answer 를 부르지 말고 문제를 다시 읽는다.")


def answer(qid, correct):
    global active
    with _lock:
        b = book()
        c = b["current"]
        if not active or not c:
            return {"error": "진행 중인 시험이 없음. quiz_start 를 부를 것"}
        q = _question(b)
        if qid != q["question_id"]:      # 같은 답을 두 번 보냈거나 순서가 어긋남 → 기록하지 않고 지금 문제를 알려 줌
            return {"not_recorded": "지금 문제와 번호가 다름", "question": q}
        term = c["terms"][c["pos"]]
        c["results"].setdefault(term, []).append(bool(correct))
        out = {"recorded": "맞음" if correct else "틀림", "correct_answer": q["expected_meaning_secret"]}
        if c["phase"] == 0:
            c["phase"] = 1
        else:
            i = b["items"][term]
            if all(c["results"][term]):
                i["right"] += 1
                i["due"] = 0
            else:
                i["wrong"] += 1
                i["due"] = c["round"] + random.randint(1, 2)
            c["phase"], c["pos"] = 0, c["pos"] + 1
        if c["pos"] >= len(c["terms"]):
            res = c["results"]
            miss = [t for t in c["terms"] if not all(res[t])]
            out["finished"] = {"round": c["round"], "words_right": sum(r[0] for r in res.values()), "sentences_right": sum(r[1] for r in res.values()),
                               "total": len(res), "wrong_words": miss, "note": "점수와 틀린 단어를 알려 주고, 다음 회차를 이어서 할지 물어본다"}
            b["current"], b["last"] = None, {"round": c["round"], "right": len(res) - len(miss), "total": len(res)}
            active = False
        else:
            out["question"] = _question(b)
        _save()
    if "finished" in out:
        fill_later()
    return out


def stop():
    global active
    active = False
    c = book()["current"]
    return {"stopped": True, "note": f"{c['pos'] + 1}번에서 멈춤. 다음에 여기서 이어짐" if c else "진행 중인 시험이 없었음"}


def run(name, a):
    if name == "quiz_start":
        return start(a.get("language", ""), a.get("level", ""))
    if name == "quiz_answer":
        return answer(a.get("question_id", ""), a.get("correct") is True)
    return stop() if name == "quiz_stop" else status()


def status():
    with _lock:
        b = book()
        c, items = b["current"], b["items"]
        return {"language": LANGS[lang()], "level": core.settings["quiz_level"], "round": c["round"] if c else b["round"], "active": active,
                "progress": f"{c['pos'] + 1}/{SIZE}" if c else "", "words_seen": len(items), "ready": sum(p["level"] == core.settings["quiz_level"] for p in b["pool"]),
                "to_review": [{"term": t, "meaning": i["meaning"]} for t, i in items.items() if i["due"]][-50:], "last": b.get("last"), "error": last_error}


def prompt():
    """대화를 새로 연결해도 시험이 이어지도록 비서에게 알려 주는 말."""
    if not active or not book()["current"]:
        return ""
    return f"\n지금 {LANGS[lang()]} 시험을 보는 중이다. 진행 방법: {HOW} 지금 문제: {json.dumps(_question(book()), ensure_ascii=False)}"


def card():
    """보드 화면용 (제목, 문제, 언어)."""
    b = book()
    if not active or not b["current"]:
        return None
    q = _question(b)
    return f"{q['say_first']}  ({b['current']['pos'] + 1}/{SIZE})", q["ask"], lang()


TOOLS = [
    {"name": "quiz_start", "description": "외국어 단어·문장 시험을 시작하거나 멈춘 곳부터 이어 간다. 돌려받은 how 대로 진행한다.",
     "parameters": {"type": "OBJECT", "properties": {"language": {"type": "STRING", "enum": list(LANGS), "description": "사용자가 언어를 말했을 때만"},
                                                       "level": {"type": "STRING", "enum": LEVELS, "description": "사용자가 수준을 말했을 때만"}}}},
    {"name": "quiz_answer", "description": "시험 답의 채점 결과를 기록하고 다음 문제를 받는다. 답 하나에 한 번만 부른다.",
     "parameters": {"type": "OBJECT", "required": ["question_id", "correct"], "properties": {"question_id": {"type": "STRING"}, "correct": {"type": "BOOLEAN"}}}},
    {"name": "quiz_stop", "description": "시험을 멈춘다. 다음에 이어서 할 수 있다", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "quiz_status", "description": "지금까지 낸 단어 수, 틀려서 다시 나올 단어, 지난 점수", "parameters": {"type": "OBJECT", "properties": {}}},
]
