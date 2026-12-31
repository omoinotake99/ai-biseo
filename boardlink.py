"""와이파이로 보드와 대화. PC가 보드를 찾아 먼저 접속하므로 방화벽을 열 필요가 없음.

한 덩어리 = 종류 1글자 + 길이 4바이트 + 내용.
보드 → PC : H 인사(난수16+버전)  a 확인  M 마이크 소리  T 터치(눌림,x,y)  K 단추(번호, 3 누름 · 1 뗌 · 2 두 번(예전 보드 프로그램))  b 전지(mV,충전)
PC → 보드 : h 확인(난수16+서명32)  L 마이크 켜기/끄기  A 스피커 소리  F 소리 비우기  D 화면 조각  B 밝기  p 살아 있음
두 쪽이 같은 비밀 값을 가졌는지 서로 확인한 뒤에만 연결됨 (비밀 값은 USB 로만 넣음).
"""
import asyncio
import hashlib
import hmac
import os
import re
import socket
import struct
import time
import traceback
import zlib

import numpy as np

import core
import features
import quiz
import screens

PORT = 8770
RATE = 24000
BLIP, OFF = 3.0, 5.0    # 보드 소식이 끊긴 시간(초): 이보다 짧으면 와이파이가 잠깐 끊긴 것, 이보다 길면 껐다 켠 것
LEAD = 0.45        # 보드에 미리 보내 두는 소리(초)
BLOCK = 2400       # 0.1초
DIM_AFTER, SLEEP_AFTER = 45, 90


def sign(key, who, a, b):
    return hmac.new(key, who + a + b, hashlib.sha256).digest()


class BoardSpeaker:
    """Speaker 와 같은 모양. 실제 재생 속도에 맞춰 조금씩 보냄 → 멈추면 바로 조용해짐."""

    def __init__(self, link):
        self.link = link
        self.buf = bytearray()
        self.until = 0.0     # 보드가 가진 소리가 끝나는 때

    def add(self, data):
        self.buf += data

    @property
    def busy(self):
        return bool(self.buf) or time.time() < self.until

    def clear(self):
        if self.busy:
            self.link.send(b"F")
        self.buf.clear()
        self.until = 0.0

    close = clear

    def pump(self):
        now = time.time()
        while self.buf and self.until - now < LEAD:
            chunk = bytes(self.buf[:BLOCK * 2])
            del self.buf[:BLOCK * 2]
            self.link.send(b"A", core.loudness(np.frombuffer(chunk, dtype="<i2").astype(np.float32)).tobytes())
            self.until = max(self.until, now) + len(chunk) / 2 / RATE


class BoardLink:
    def __init__(self, bot):
        self.bot = bot
        self.writer = None
        self.connected = False
        self.version = ""
        self.battery = None
        self.charging = False
        self.last_used = time.time()
        self.speaker = BoardSpeaker(self)
        self.frame = None
        self.bright = None
        self.message = ""
        self.lock = asyncio.Lock()
        self.jobs = set()
        self.resume = False      # 계속 듣기·시험 중에 끊겼음 → 곧바로 다시 이어지면 도로 켬
        self.heard = 0.0         # 보드에서 마지막으로 소식이 온 때
        bot.link = self
        asyncio.run_coroutine_threadsafe(self._run(), bot.loop)

    def send(self, kind, data=b""):
        w = self.writer
        if w and not w.is_closing():
            w.write(kind + struct.pack("<I", len(data)) + data)

    def listen(self, on):
        self.send(b"L", bytes([1 if on else 0]))

    def wake(self):
        self.last_used = time.time()

    # ── 찾기 ──
    async def _find(self):
        """같은 와이파이에 물어보고 대답한 주소를 모음."""
        loop = asyncio.get_running_loop()
        found = asyncio.Queue()

        class P(asyncio.DatagramProtocol):
            def datagram_received(self, data, addr):
                if data.startswith(b"AIBISEO!"):
                    found.put_nowait(addr[0])

        ips = {"0.0.0.0"}
        try:
            ips |= {i[4][0] for i in await loop.getaddrinfo(socket.gethostname(), None, family=socket.AF_INET)}
        except OSError:
            pass
        trans = []
        for ip in ips:
            try:
                tr, _ = await loop.create_datagram_endpoint(P, local_addr=(ip, 0), allow_broadcast=True)
                trans.append(tr)
                tr.sendto(b"AIBISEO?", ("255.255.255.255", PORT))
                if ip != "0.0.0.0" and not ip.startswith("127."):
                    tr.sendto(b"AIBISEO?", (ip.rsplit(".", 1)[0] + ".255", PORT))
            except OSError:
                pass
        try:
            return await asyncio.wait_for(found.get(), 1.2)
        except asyncio.TimeoutError:
            return ""
        finally:
            for tr in trans:
                tr.close()

    async def _run(self):
        while True:
            key = core.load_secret("board_key_enc")
            if key:
                good = await self._try(core.settings.get("board_ip"), key)
                if not good:
                    await self._try(await self._find(), key)
            await asyncio.sleep(0.5 if key and good else 3)

    async def _try(self, ip, key):
        """연결되어 있는 동안 머무름. 한 번이라도 연결됐으면 True."""
        if not ip:
            return False
        good, why = False, "닫힘"
        try:
            await self._talk(ip, bytes.fromhex(key))
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
            why = f"{type(e).__name__} {e}"
        except Exception:
            traceback.print_exc()
            why = "오류"
        finally:
            good = self.connected
            await self._lost()
        if good:
            print(f"[{time.strftime('%H:%M:%S')}] 보드 연결 끊김: {why}"[:200], flush=True)
        return good

    async def _lost(self):
        was, self.connected = self.connected, False
        w, self.writer = self.writer, None
        if w:
            w.close()
        self.frame = self.bright = None
        if self.click:
            self.click.cancel()
        self.click, self.single_at, self.skip, self.pressed = None, 0.0, False, False
        self.speaker.buf.clear()
        self.speaker.until = 0.0
        if was and self.bot.hands == "board":
            self.resume = True
            self.bot.resume_quiz = bool(self.bot.runner)
        if was and (self.bot.out is self.speaker or self.bot.hands == "board"):
            await self.bot._stop()

    async def _read(self, r, limit=65536):
        head = await asyncio.wait_for(r.readexactly(5), 10)   # 보드는 3초마다 전지 상태를 보냄
        n = struct.unpack("<I", head[1:])[0]
        if n > limit:
            raise OSError("too long")
        return head[:1], await asyncio.wait_for(r.readexactly(n), 10)

    async def _talk(self, ip, key):
        last = self.heard
        r, w = await asyncio.wait_for(asyncio.open_connection(ip, PORT), 2.5)
        self.writer = w
        w.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        kind, hello = await self._read(r, 64)
        if kind != b"H" or len(hello) < 16:
            return
        nb, np_ = hello[:16], os.urandom(16)
        self.send(b"h", np_ + sign(key, b"pc", nb, np_))
        try:
            kind, proof = await self._read(r, 64)
        except asyncio.IncompleteReadError:
            self.message = "보드의 비밀 값이 이 PC와 달라요. USB로 연결해 와이파이를 다시 저장해 주세요."
            return
        if kind != b"a" or not hmac.compare_digest(proof, sign(key, b"board", np_, nb)):
            return
        self.version, self.connected, self.message = hello[16:].decode(errors="replace"), True, ""
        if core.settings.get("board_ip") != ip:
            core.settings["board_ip"] = ip
            core.save_settings()
        self.wake()
        gap, resume, self.resume = time.time() - last if last else 0.0, self.resume, False
        if gap >= OFF and self.bot.hands != "pc" and self.bot.listening != "pc" and not self.bot.runner:
            await self.bot._reset()         # 보드를 껐다 켬 → 처음 상태로
        elif resume and gap < BLIP:
            try:
                if self.bot.resume_quiz:
                    await self.bot._quiz(True, "board")
                else:
                    await self.bot.set_hands("board")
            except core.Refused as e:        # 하루 한도 등 → 연결은 그대로 두고 안내만
                self.bot.error = str(e)
        jobs = [asyncio.create_task(self._paint(w)), asyncio.create_task(self._pump(w)), asyncio.create_task(self._listen(r))]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for j in done:
                j.result()
        finally:
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)

    # ── 받기 ──
    async def _listen(self, r):
        while True:
            kind, data = await self._read(r)
            self.heard = time.time()
            if kind == b"M":
                self.bot.board_audio(data)
            elif kind == b"b" and len(data) == 3:
                mv, chg = struct.unpack("<HB", data)
                self.battery = screens.battery_percent(mv) if mv > 2500 else None
                self.charging = bool(chg)
            elif kind == b"T" and len(data) == 3:
                if self._is_tap(*data):
                    self._later(self._tap())
            elif kind == b"K" and len(data) == 2:
                if data[0]:
                    self._later(self._key(*data))
                else:
                    self._middle(data[1])

    def _is_tap(self, down, x, y):
        """손을 뗄 때 판단: 화면 안쪽을 짧게, 움직이지 않고 눌렀을 때만 터치로 봄 (쥐다가 가장자리에 스친 것은 무시)."""
        now = time.time()
        if down:
            self.touch = (now, x, y)
            return False
        (t, x0, y0), self.touch = self.touch, (0, 0, 0)
        ok = (now - t < 0.8 and 16 <= x0 <= 224 and 16 <= y0 <= 224 and abs(x - x0) < 30 and abs(y - y0) < 30
              and now - self.tapped > 0.4)
        if ok:
            self.tapped = now
        return ok

    touch, tapped = (0, 0, 0), 0.0

    def _middle(self, what):
        """가운데 단추가 한 번인지 두 번인지 판단. 두 번째는 누르는 순간 바로 인정함."""
        now = time.time()
        waiting = self.click and not self.click.cancelled()
        # 간격을 살짝 놓쳐 막 듣기 시작했어도, 곧바로 또 누르면 두 번 누른 것으로 봄 (1.2초 안에 말을 마칠 리는 없음)
        late = now - self.single_at < 1.2 and self.bot.listening == "board" and not self.bot.hands
        if what == 2 or (waiting or late) and (what == 3 or not self.pressed):
            if waiting:
                self.click.cancel()
            self.click, self.single_at, self.skip = None, 0.0, what == 3
            self._later(self._key(0, 2))
        elif what == 1 and not self.skip:
            self.click = asyncio.get_running_loop().call_later(core.settings["double_gap"], self._single)
        elif what == 1:
            self.skip = False          # 두 번으로 인정한 누름에서 손을 뗀 것
        self.pressed = what == 3

    def _single(self):
        self.click = None
        if not self.bot.hands and not self.bot.listening and not self.bot.runner:
            self.single_at = time.time()
        self._later(self._key(0, 1))

    click, single_at, skip, pressed = None, 0.0, False, False

    def _later(self, coro):
        """단추 처리는 따로 돌려, 그동안에도 보드 소리를 계속 받음."""
        async def run():
            async with self.lock:
                try:
                    await coro
                except Exception:
                    traceback.print_exc()
        t = asyncio.create_task(run())
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)

    async def _tap(self):
        asleep = time.time() - self.last_used > DIM_AFTER and self.bot.state == "idle" and not self.bot.hands
        self.wake()
        self.bot.error = ""
        if self.bot.runner:
            return       # 시험은 가운데 단추로만 멈춤
        if self.bot.hands and self.bot.state not in ("speaking", "thinking"):
            return       # 계속 듣기는 가운데 단추로만 끔
        if asleep:   # 어두울 때 첫 터치는 화면만 켬
            return
        try:
            await self.bot.press("board")
        except core.Refused as e:
            self.bot.error = str(e)

    async def _key(self, key, clicks):
        if key == 0 and clicks == 2:   # 가운데 두 번: 계속 듣기
            self.wake()
            self.bot.error = ""
            try:
                await self.bot.set_hands("" if self.bot.hands else "board")
                self.toast = (time.time() + 1.5, "계속 듣기를 켰어요" if self.bot.hands else "계속 듣기를 껐어요")
                self._beep(880 if self.bot.hands else 440)
            except core.Refused as e:
                self.bot.error = str(e)
        elif key == 0:       # 가운데 한 번: 말하기 (단추는 화면이 어두워도 바로 동작)
            self.wake()
            self.bot.error = ""
            try:
                await self.bot.press("board")
            except core.Refused as e:
                self.bot.error = str(e)
        else:                # 양옆: 음량
            self.wake()
            core.settings["volume"] = max(0, min(100, core.settings["volume"] + (10 if key == 1 else -10)))
            core.save_settings()
            self.toast = (time.time() + 1.5, f"음량 {core.settings['volume']}")
            self._beep(660)

    toast = (0, "")

    def say_off(self):
        """말이 없어 계속 듣기가 저절로 꺼졌음을 알림."""
        self.wake()
        self.toast = (time.time() + 2.5, "말이 없어서 계속 듣기를 껐어요")
        self._beep(440)

    def _beep(self, hz):
        """지금 음량으로 짧은 확인음 (답하는 중에는 내지 않음)."""
        if not self.speaker.busy and self.bot.state == "idle":
            n = np.arange(int(RATE * 0.12))
            env = np.minimum(1, np.minimum(n, n[::-1]) / 240)
            self.speaker.add((np.sin(2 * np.pi * hz * n / RATE) * env * 9000).astype("<i2").tobytes())
            self.speaker.pump()

    # ── 보내기 ──
    async def _pump(self, w):
        n = 0
        while True:
            self.speaker.pump()
            n += 1
            if n % 40 == 0:
                self.send(b"p")
            await w.drain()
            await asyncio.sleep(0.05)

    def _caption(self, now, quiet):
        """캐릭터 아래에 보여 줄 글: 잠깐 안내 > 지금 하는 말 > 방금 한 말."""
        if self.bot.state in ("listening", "thinking", "connecting"):
            return ""
        if now < self.toast[0]:
            return self.toast[1]
        if self.bot.state == "speaking":
            return "" if quiz.active else self.bot.reply
        return self.bot.last_reply if quiet < 15 and not quiz.active else ""

    async def _paint(self, w):
        t0 = time.time()
        while True:
            now, b = time.time(), self.bot
            if b.state != "idle":
                self.wake()
            quiet = now - self.last_used
            sleeping = quiet > SLEEP_AFTER and not b.hands and not (quiz.active and quiet < 600)
            bright = 6 if sleeping else (40 if b.hands else 25) if quiet > DIM_AFTER else 90
            im = await asyncio.to_thread(
                screens.render, "waiting" if b.hands and b.state == "idle" else b.state, self._caption(now, quiet), core.settings["name"],
                b.level, now - t0, self.battery, self.charging, b.error if quiet < 15 else "", sleeping,
                core.settings["character"], core.PICTURE, quiz.card(), features.BRAINS[core.settings["brain"]])
            new = screens.rgb565(im)
            self._send_diff(new)
            if bright != self.bright:
                self.send(b"B", bytes([bright]))
                self.bright = bright
            await w.drain()
            await asyncio.sleep(2 if sleeping else 0.1 if b.state != "idle" or quiet < 15 else 0.16)

    def _send_diff(self, new):
        x0, y0, x1, y1 = 0, 0, 240, 240
        if self.frame is not None:
            ys, xs = np.nonzero(new != self.frame)
            if not len(ys):
                return
            x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        self.frame = new
        co = zlib.compressobj(3, zlib.DEFLATED, 15)
        z = co.compress(new[y0:y1, x0:x1].tobytes()) + co.flush()
        self.send(b"D", bytes([x0, y0, x1 - x0, y1 - y0]) + z)


# ───────────────────────── USB 로 첫 설정 ─────────────────────────
def usb_command(port, line, timeout=4):
    """보드 프로그램에 한 줄 보내고 답을 받음. 다른 프로그램(공장 앱)이면 빈 글."""
    import serial
    s = serial.Serial()
    s.port, s.baudrate, s.timeout, s.write_timeout = port, 115200, 0.3, 2
    s.dtr = s.rts = False
    try:
        s.open()
    except serial.SerialException:
        raise core.Refused("보드의 USB 연결을 다른 프로그램이 쓰고 있어요.")
    try:
        s.reset_input_buffer()
        end = time.time() + timeout
        while time.time() < end:
            s.write(line.encode() + b"\n")
            got = b""
            t = time.time() + 1.2
            while time.time() < t:
                got += s.read(256)
                m = re.search(rb"(AIBISEO [^\r\n]*)\r?\n", got)
                if m:
                    return m.group(1).decode(errors="replace")
    except serial.SerialException:
        pass
    finally:
        s.close()
    return ""
