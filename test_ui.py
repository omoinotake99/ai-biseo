"""화면 점검: 임시 설정으로 창을 띄워 메뉴를 하나씩 눌러 보고 값을 확인. 결과를 인수로 준 폴더에 저장."""
import json
import os
import sys
import tempfile
import threading
import time

os.environ["APPDATA"] = tempfile.mkdtemp()
import app  # noqa: E402
import assistant  # noqa: E402
import core  # noqa: E402
import features  # noqa: E402
import webview  # noqa: E402

out = sys.argv[1]
app._bot = assistant.Assistant()
app._link = app.boardlink.BoardLink(app._bot)
features.add_memo("우유 사기 <b>태그 시험</b>")
features.call("reminder_add", {"text": "약 먹기", "minutes": 30})
core.note("나", "지금 몇 시야?")
core.note("비서", "밤 열 시 십 분이에요.")
w = webview.create_window("AI 비서 점검", core.resource_path("ui", "app.html"), js_api=app.Api(), width=900, height=760)
res = {}


def run():
    time.sleep(5)
    w.evaluate_js("window.__err=[];window.onerror=m=>{__err.push(String(m))}")
    for p in ("home", "persona", "features", "quiz", "notes", "board", "settings"):
        w.evaluate_js(f"go('{p}')")
        time.sleep(1.2)
        res[p] = w.evaluate_js("document.querySelector('section.on').innerText")
        open(os.path.join(out, "ready"), "w").write(p)
        time.sleep(3)
        res[p + ' 열림'] = w.evaluate_js("document.querySelector('section.on').id")
    res['반복'] = []
    for p in ('board', 'notes', 'features', 'home') * 3:
        w.evaluate_js(f"document.querySelector('[data-p={p}]').click()")
        time.sleep(0.7)
        res['반복'].append([p, w.evaluate_js("document.querySelector('section.on').id")])
    w.evaluate_js("document.querySelector('[data-s=name]').value='도우미';document.querySelector('[data-s=name]').onchange()")
    w.evaluate_js("go('home');document.querySelector('#talk').click()")
    time.sleep(1.5)
    res["키 없이 말하기"] = w.evaluate_js("document.querySelector('#toast').textContent")
    res["이름 저장"] = core.settings["name"]
    res["이름 없는 입력"] = w.evaluate_js("[...document.querySelectorAll('input,select,textarea')].filter(i=>!i.getAttribute('aria-label')).map(i=>i.id||i.dataset.s)")
    w.evaluate_js("document.querySelector('[data-s=voice]').append(new Option('없는목소리','zzz'));document.querySelector('[data-s=voice]').value='zzz';document.querySelector('[data-s=voice]').onchange()")
    time.sleep(0.8)
    res["저장 거부 뒤 값"] = w.evaluate_js("document.querySelector('[data-s=voice]').value")
    res["화면 오류"] = w.evaluate_js("__err")
    json.dump(res, open(os.path.join(out, "ui.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os._exit(0)


threading.Thread(target=run, daemon=True).start()
webview.start(http_port=42377)
