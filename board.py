"""USB 로 연결한 보드(ESP32-S3) 찾기, 백업, 전용 프로그램 넣기, 원본으로 되돌리기, 와이파이 설정."""
import base64
import datetime
import os
import re
import secrets
import subprocess
import sys
import threading

from serial.tools import list_ports

import boardlink
import core

FLASH_SIZE = 16 * 1024 * 1024
job = {"running": False, "percent": 0, "message": "", "ok": None}


def port():
    return next((p.device for p in list_ports.comports() if p.vid == 0x303A), "")


def backups():
    out = []
    for f in sorted(os.listdir(core.BACKUP_DIR), reverse=True):
        p = os.path.join(core.BACKUP_DIR, f)
        if f.endswith(".bin") and os.path.getsize(p) == FLASH_SIZE:
            out.append(f)
    return out


def run_esptool(log, args):
    """app.py --esptool <기록 파일> … 로 따로 실행된 프로세스에서 부름."""
    with open(log, "w", encoding="utf-8", buffering=1) as f:
        sys.stdout = sys.stderr = f
        import esptool
        try:
            esptool.main(args)
        except SystemExit as e:
            return int(e.code or 0) if isinstance(e.code, (int, type(None))) else 1
        except Exception as e:
            print("ERROR:", e)
            return 2
    return 0


def _start(args, doing, done, after=None):
    """보드 도구를 뒤에서 실행. after() 가 True 여야 성공."""
    if job["running"]:
        raise core.Refused("보드 작업이 이미 진행 중이에요.")
    p = port()
    if not p:
        raise core.Refused("보드를 찾지 못했어요. USB 케이블을 확인해 주세요.")
    job.update(running=True, percent=0, message="보드에 연결하는 중…", ok=None)
    threading.Thread(target=_work, args=(p, args, doing, done, after), name="board", daemon=True).start()


def backup():
    dst = os.path.join(core.BACKUP_DIR, f"보드백업_{datetime.datetime.now():%Y%m%d_%H%M%S}.bin")
    tmp = dst + ".part"

    def after():
        if os.path.exists(tmp) and os.path.getsize(tmp) == FLASH_SIZE:
            os.replace(tmp, dst)
            return True
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    _start(["read-flash", "0", "ALL", tmp], "원본을 읽는 중…", "백업했습니다: " + os.path.basename(dst), after)


def firmware(name):
    return core.resource_path("firmware", name)


def firmware_version():
    try:
        with open(firmware("version")) as f:
            return f.read().strip()
    except OSError:
        return ""


def install():
    """전용 프로그램 넣기. 설정(와이파이) 자리 0x9000 은 건드리지 않아 새 버전으로 바꿔도 그대로 남음."""
    if not backups():
        raise core.Refused("먼저 원본을 백업해 주세요. 백업이 있어야 되돌릴 수 있어요.")
    parts = [("0x0", "bootloader.bin"), ("0x8000", "partitions.bin"), ("0xe000", "boot_app0.bin"), ("0x10000", "app.bin")]
    args = ["write-flash"] + [x for a, n in parts for x in (a, firmware(n))]
    _start(args, "전용 프로그램을 넣는 중…", "넣었습니다. 이제 아래에서 와이파이를 저장해 주세요")


def restore(name):
    if name not in backups():
        raise core.Refused("백업 파일을 찾지 못했어요.")
    _start(["write-flash", "0x0", os.path.join(core.BACKUP_DIR, name)], "원본으로 되돌리는 중…", "원본으로 되돌렸습니다")


def current_ssid():
    try:
        r = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
        for enc in ("utf-8", "cp949"):
            try:
                m = re.search(r"^\s*SSID\s*:\s*(.+?)\s*$", r.stdout.decode(enc), re.M)
                return m.group(1) if m else ""
            except UnicodeDecodeError:
                continue
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def set_wifi(ssid, password):
    ssid = ssid.strip()
    if not ssid or len(ssid.encode()) > 32:
        raise core.Refused("와이파이 이름을 확인해 주세요.")
    if password and not 8 <= len(password.encode()) <= 63:
        raise core.Refused("와이파이 비밀번호는 8자 이상이에요.")
    p = port()
    if not p:
        raise core.Refused("보드를 USB로 연결해 주세요.")
    if job["running"]:
        raise core.Refused("보드 작업이 끝난 뒤에 해 주세요.")
    key = core.load_secret("board_key_enc") or secrets.token_hex(32)
    b = lambda s: base64.b64encode(s.encode()).decode() or "-"
    r = boardlink.usb_command(p, f"CFG {b(ssid)} {b(password)} {key}", 6)
    if " saved " not in r:
        raise core.Refused("보드가 대답하지 않아요. 전용 프로그램을 먼저 넣어 주세요.")
    core.save_secret("board_key_enc", key)   # 비밀번호는 PC에 저장하지 않음


def _work(p, args, doing, done, after):
    log = os.path.join(core.APP_DIR, "board.log")
    cmd = [sys.executable] + ([] if getattr(sys, "frozen", False) else [core.resource_path("app.py")])
    cmd += ["--esptool", log, "--port", p, "--baud", "921600"] + args
    try:
        if os.path.exists(log):
            os.remove(log)
        proc = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
        text = ""
        while True:
            try:
                proc.wait(0.7)
            except subprocess.TimeoutExpired:
                pass
            if os.path.exists(log):
                with open(log, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                found = re.findall(r"(\d+(?:\.\d+)?)%", text)
                if found:
                    job.update(percent=float(found[-1]), message=doing + " 케이블을 뽑지 마세요")
            if proc.poll() is not None:
                break
        good = after() if after else True
        if proc.returncode == 0 and good:
            job.update(percent=100, ok=True, message=done)
        else:
            busy = "Could not open" in text
            job.update(ok=False, message="다른 프로그램(크롬의 굽기 화면 등)이 보드를 쓰고 있어요. 닫고 다시 해 주세요." if busy
                       else "마치지 못했어요. BOOT 버튼을 누른 채 케이블을 다시 꽂고 해 보세요.")
    except Exception as e:
        job.update(ok=False, message=f"마치지 못했어요: {e}"[:200])
    finally:
        job["running"] = False
