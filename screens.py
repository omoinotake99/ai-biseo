"""보드 화면(240×240)을 PC에서 그림. 캐릭터 '또로'는 이 프로그램만을 위해 새로 만든 것."""
import datetime
import math
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W = 240
K = 2  # 두 배로 그린 뒤 줄여서 매끈하게
FONT = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
_fonts = {}

BG = (14, 22, 34)
BODY, BODY_DARK, BELLY = (112, 214, 190), (72, 176, 158), (176, 240, 222)
LEAF, INK, CHEEK = (150, 205, 70), (24, 48, 56), (255, 170, 110)
RING = {"waiting": (90, 210, 130), "idle": (40, 58, 78), "connecting": (110, 120, 140), "listening": (255, 92, 82), "thinking": (250, 190, 70), "speaking": (80, 170, 255)}


def font(size, bold=False):
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(os.path.join(FONT, "malgunbd.ttf" if bold else "malgun.ttf"), size)
    return _fonts[key]


CHARACTERS = [("ttoro", "또로", "새싹이 난 물방울"), ("ddiddi", "띠띠", "안테나 달린 꼬마 로봇"), ("byeolkong", "별콩", "졸음 많은 아기 별"),
              ("buki", "부키", "안경 쓴 책벌레 부엉이")]
_picture = (None, 0, None)   # 사용자가 넣은 그림 (경로, 시각, 그림)


def character(im, d, cx, cy, s, state, t, level=0.0, who="ttoro", picture=""):
    if who == "mine":
        try:
            return _mine(im, cx, cy, s, state, t, picture)
        except (OSError, ValueError):
            pass      # 그림이 없거나 깨졌으면 또로로 대신함
    {"ddiddi": _ddiddi, "byeolkong": _byeolkong, "buki": _buki}.get(who, _ttoro)(d, cx, cy, s, state, t, level)


def _mine(im, cx, cy, s, state, t, path):
    global _picture
    mt = os.path.getmtime(path)
    if _picture[:2] != (path, mt):
        with Image.open(path) as p:
            _picture = (path, mt, p.convert("RGBA"))
    p, k = _picture[2], 1 + (0.03 * math.sin(t * 9) if state == "speaking" else 0.012 * math.sin(t * 2))
    f = 2.35 * s / max(p.size) * k
    p = p.resize((max(1, int(p.width * f)), max(1, int(p.height * f))), Image.LANCZOS)
    if state == "thinking":
        p = p.rotate(5 * math.sin(t * 1.5), Image.BICUBIC, expand=True)
    bob = math.sin(t * (6 if state == "speaking" else 2)) * s * 0.03
    im.paste(p, (int(cx - p.width / 2), int(cy - s * 0.12 - p.height / 2 + bob)), p)


def _face(d, cx, cy, s, state, t, level, gap=0.36, ink=INK, sleepy=False):
    """눈과 입. (cx, cy) = 두 눈 사이."""
    lw, er = max(2, int(s * 0.055)), s * 0.12
    blink = state in ("idle", "waiting", "speaking") and (t % 4.0) < 0.16
    dx, dy = (0.06 * s, -0.07 * s) if state == "thinking" else (0, 0)
    for side in (-1, 1):
        x = cx + side * gap * s
        if blink or sleepy and state == "idle":
            d.arc((x - er, cy - er, x + er, cy + er), 20, 160, fill=ink, width=lw)
        else:
            r = er * (1.2 if state == "listening" else 1)
            d.ellipse((x - r + dx, cy - r * 1.2 + dy, x + r + dx, cy + r * 1.2 + dy), fill=ink)
            d.ellipse((x + dx, cy - r * 0.8 + dy, x + r * 0.6 + dx, cy - r * 0.2 + dy), fill=(255, 255, 255))
    my = cy + s * 0.27
    if state == "speaking":
        o = s * (0.05 + 0.13 * abs(math.sin(t * 9)))
        d.ellipse((cx - s * 0.12, my - o * 0.4, cx + s * 0.12, my + o), fill=(190, 70, 80), outline=ink, width=lw // 2 + 1)
    elif state == "listening":
        r = s * (0.045 + 0.05 * level)
        d.ellipse((cx - r, my - r, cx + r, my + r), fill=ink)
    elif state == "thinking":
        d.line((cx - s * 0.09, my, cx + s * 0.09, my - s * 0.03), fill=ink, width=lw)
    else:
        d.arc((cx - s * 0.14, my - s * 0.14, cx + s * 0.14, my + s * 0.08), 20, 160, fill=ink, width=lw)


def _ddiddi(d, cx, cy, s, state, t, level):
    """띠띠: 산호색 네모 로봇. 안테나 불빛이 상태를 알려 줌."""
    cy += math.sin(t * (6 if state == "speaking" else 2)) * s * 0.03
    body, dark, screen = (244, 132, 108), (196, 92, 74), (255, 240, 222)
    w = max(2, int(s * 0.05))
    lean = math.sin(t * 2.4) * s * 0.08
    d.line((cx, cy - s * 0.8, cx + lean, cy - s * 1.12), fill=dark, width=w + 1)
    r = s * (0.11 + (0.05 * level if state == "listening" else 0))
    d.ellipse((cx + lean - r, cy - s * 1.2 - r, cx + lean + r, cy - s * 1.2 + r), fill=RING[state] if state != "idle" else (255, 214, 110))
    wave = math.sin(t * 7) * s * 0.12 if state in ("speaking", "waiting") else 0
    for side in (-1, 1):
        d.rounded_rectangle((cx + side * s * 1.05 - s * 0.13, cy - s * 0.12 + side * wave, cx + side * s * 1.05 + s * 0.13, cy + s * 0.34 + side * wave), s * 0.12, fill=dark)
        d.rounded_rectangle((cx + side * s * 0.38 - s * 0.19, cy + s * 0.68, cx + side * s * 0.38 + s * 0.19, cy + s * 0.94), s * 0.1, fill=dark)
    d.rounded_rectangle((cx - s * 0.94, cy - s * 0.82, cx + s * 0.94, cy + s * 0.76), s * 0.34, fill=body, outline=dark, width=w)
    d.rounded_rectangle((cx - s * 0.72, cy - s * 0.58, cx + s * 0.72, cy + s * 0.42), s * 0.24, fill=screen)
    _face(d, cx, cy - s * 0.18, s, state, t, level)
    for i in range(3):   # 배에 달린 작은 단추
        x = cx + (i - 1) * s * 0.22
        d.ellipse((x - s * 0.05, cy + s * 0.54, x + s * 0.05, cy + s * 0.64), fill=screen)


def _byeolkong(d, cx, cy, s, state, t, level):
    """별콩: 통통한 별. 쉴 때는 꾸벅꾸벅 졺."""
    cy += math.sin(t * (6 if state == "speaking" else 1.6)) * s * 0.04
    turn = math.sin(t * 1.5) * 0.12 if state in ("thinking", "waiting") else 0
    body, dark = (255, 208, 92), (222, 160, 52)
    pts = []
    for i in range(100):
        a = 2 * math.pi * i / 100
        r = s * (0.95 + 0.2 * math.cos(5 * a))
        pts.append((cx + r * math.sin(a + turn), cy - r * math.cos(a + turn)))
    d.polygon(pts, fill=body, outline=dark, width=max(2, int(s * 0.05)))
    for side in (-1, 1):
        d.ellipse((cx + side * s * 0.55 - s * 0.12, cy + s * 0.1, cx + side * s * 0.55 + s * 0.12, cy + s * 0.23), fill=(255, 150, 120))
    _face(d, cx, cy - s * 0.04, s, state, t, level, gap=0.32, ink=(84, 54, 28), sleepy=True)
    if state == "idle":
        k = (t * 0.5) % 1
        d.text((cx + s * (0.75 + 0.2 * k), cy - s * (0.75 + 0.3 * k)), "z", font=font(int(s * (0.24 + 0.14 * k)), True), fill=(170, 190, 215), anchor="mm")


def _buki(d, cx, cy, s, state, t, level):
    """부키: 책 읽는 부엉이. 남보라 몸, 둥근 안경, 노란 책갈피."""
    cy += math.sin(t * (6 if state == "speaking" else 1.8)) * s * 0.03
    body, dark, belly, gold = (126, 112, 206), (82, 70, 156), (226, 220, 250), (250, 200, 90)
    w = max(2, int(s * 0.05))
    for side in (-1, 1):      # 귀깃과 날개
        d.polygon([(cx + side * s * 0.3, cy - s * 0.82), (cx + side * s * 0.86, cy - s * 1.14), (cx + side * s * 0.82, cy - s * 0.42)], fill=dark)
        flap = math.sin(t * 8) * s * 0.1 if state == "speaking" else 0
        d.ellipse((cx + side * s * 0.92 - s * 0.24, cy - s * 0.2 - flap, cx + side * s * 0.92 + s * 0.24, cy + s * 0.62 - flap), fill=dark)
        d.ellipse((cx + side * s * 0.3 - s * 0.16, cy + s * 0.8, cx + side * s * 0.3 + s * 0.16, cy + s * 0.98), fill=gold)
    d.ellipse((cx - s * 0.96, cy - s * 0.95, cx + s * 0.96, cy + s * 0.92), fill=body, outline=dark, width=w)
    d.ellipse((cx - s * 0.56, cy + s * 0.12, cx + s * 0.56, cy + s * 0.86), fill=belly)
    for i in range(3):
        for j in range(3 - i % 2):
            x, y = cx + (j - (2 - i % 2) / 2) * s * 0.26, cy + s * (0.42 + i * 0.13)
            d.arc((x - s * 0.08, y - s * 0.08, x + s * 0.08, y + s * 0.06), 20, 160, fill=body, width=w)
    ey, blink = cy - s * 0.2, state in ("idle", "waiting", "speaking") and (t % 4.0) < 0.16
    dx, dy = (s * 0.07, -s * 0.08) if state == "thinking" else (0, 0)
    for side in (-1, 1):
        x, r = cx + side * s * 0.38, s * 0.32
        d.ellipse((x - r, ey - r, x + r, ey + r), fill=(255, 255, 255), outline=gold, width=w + 1)
        if blink:
            d.line((x - r * 0.5, ey, x + r * 0.5, ey), fill=INK, width=w)
        else:
            p = r * (0.52 if state == "listening" else 0.44)
            d.ellipse((x - p + dx, ey - p + dy, x + p + dx, ey + p + dy), fill=INK)
            d.ellipse((x + dx, ey - p * 0.7 + dy, x + p * 0.6 + dx, ey - p * 0.1 + dy), fill=(255, 255, 255))
    d.line((cx - s * 0.07, ey, cx + s * 0.07, ey), fill=gold, width=w + 1)
    o = s * (0.1 * abs(math.sin(t * 9)) if state == "speaking" else 0.05 * level if state == "listening" else 0)
    by = cy + s * 0.08
    d.polygon([(cx - s * 0.11, by), (cx + s * 0.11, by), (cx, by + s * 0.1)], fill=gold)
    if o:
        d.polygon([(cx - s * 0.08, by + s * 0.05 + o), (cx + s * 0.08, by + s * 0.05 + o), (cx, by + s * 0.15 + o)], fill=(222, 160, 52))


def preview(who, picture=""):
    im = Image.new("RGB", (240, 240), BG)
    character(im, ImageDraw.Draw(im), 120, 126, 72, "waiting", 1.0, 0.0, who, picture)
    return im


def _ttoro(d, cx, cy, s, state, t, level=0.0):
    """또로: 물방울 몸 + 새싹. s = 몸 반지름."""
    bob = math.sin(t * (6 if state == "speaking" else 2)) * s * 0.03
    cy += bob
    tilt = math.sin(t * 1.5) * 0.12 if state == "thinking" else 0
    # 물방울 윤곽: 위가 뾰족하고 아래가 통통함
    pts = []
    for i in range(72):
        a = 2 * math.pi * i / 72
        x, y = math.sin(a), -math.cos(a)
        up = max(0.0, -y)
        x *= 1.08 - 0.5 * up ** 2.2
        y = y * (1.0 + 0.28 * up ** 3) if y < 0 else y * 0.86
        pts.append((cx + s * (x + tilt * -y * 0.6), cy + s * y))
    top = (cx + s * tilt * 0.77, cy - s * 1.25)
    sway = math.sin(t * 2.2) * 0.12
    for side in (-1, 1):  # 새싹 잎 두 장
        lx = top[0] + side * s * 0.26
        ly = top[1] - s * (0.13 + sway * side)
        d.ellipse((lx - s * 0.27, ly - s * 0.13, lx + s * 0.27, ly + s * 0.13), fill=LEAF)
    d.line((top[0], top[1] + s * 0.14, top[0], top[1] - s * 0.1), fill=LEAF, width=max(2, int(s * 0.08)))
    d.polygon(pts, fill=BODY, outline=BODY_DARK, width=max(2, int(s * 0.05)))
    d.ellipse((cx - s * 0.52, cy + s * 0.2, cx + s * 0.52, cy + s * 0.78), fill=BELLY)
    # 눈
    ex, ey, er = s * 0.4, cy - s * 0.06, s * 0.13
    blink = state in ("idle", "waiting", "speaking") and (t % 4.0) < 0.16
    look = {"thinking": (0.05, -0.06)}.get(state, (0, 0))
    for side in (-1, 1):
        x = cx + side * ex + tilt * s * 0.1
        if blink:
            d.line((x - er, ey, x + er, ey), fill=INK, width=max(2, int(s * 0.06)))
            continue
        r = er * (1.2 if state == "listening" else 1.0)
        d.ellipse((x - r, ey - r * 1.15, x + r, ey + r * 1.15), fill=INK)
        hx, hy = x + s * look[0] + r * 0.25, ey + s * look[1] - r * 0.4
        d.ellipse((hx - r * 0.34, hy - r * 0.34, hx + r * 0.34, hy + r * 0.34), fill=(255, 255, 255))
        kx = cx + side * s * 0.66
        d.ellipse((kx - s * 0.12, cy + s * 0.12, kx + s * 0.12, cy + s * 0.25), fill=CHEEK)
    # 입
    my, lw = cy + s * 0.2, max(2, int(s * 0.055))
    if state == "speaking":
        o = 0.05 + 0.16 * abs(math.sin(t * 9)) * (0.6 + 0.4 * math.sin(t * 3.1))
        d.ellipse((cx - s * 0.13, my - s * 0.03, cx + s * 0.13, my + s * (0.03 + o)), fill=(190, 70, 80), outline=INK, width=lw // 2 + 1)
    elif state == "thinking":
        d.line((cx - s * 0.09, my + s * 0.05, cx + s * 0.1, my + s * 0.02), fill=INK, width=lw)
    elif state == "listening":
        r = s * (0.05 + 0.05 * level)
        d.ellipse((cx - r, my, cx + r, my + 2 * r), fill=INK)
    else:
        d.arc((cx - s * 0.15, my - s * 0.12, cx + s * 0.15, my + s * 0.12), 20, 160, fill=INK, width=lw)


TERM_FONT = {"zh": "msyh.ttc", "ja": "YuGothM.ttc", "vi": "segoeui.ttf"}


def _term_font(name, size):
    if (name, size) not in _fonts:
        try:
            _fonts[name, size] = ImageFont.truetype(os.path.join(FONT, name), size)
        except OSError:
            _fonts[name, size] = font(size)
    return _fonts[name, size]


def wrap(d, text, f, width):
    lines, cur = [], ""
    for ch in re.sub(r"\s+", " ", text).strip():
        if ch not in ".,!?。、！？，…" and d.textlength(cur + ch, font=f) > width:
            sp = cur.rfind(" ")
            if sp > len(cur) * 0.5:  # 되도록 낱말 사이에서 줄바꿈
                lines.append(cur[:sp])
                cur = cur[sp + 1:] + ch
            else:
                lines.append(cur)
                cur = ch.strip()
        else:
            cur += ch
    return lines + ([cur] if cur else [])


def battery_percent(mv):
    table = ((3450, 0), (3600, 10), (3700, 30), (3780, 50), (3900, 70), (4020, 88), (4150, 100))
    return int(np.interp(mv, [a for a, _ in table], [b for _, b in table]))


def render(state="idle", caption="", name="비서", level=0.0, t=0.0, battery=None, charging=False, error="", sleeping=False, who="ttoro", picture="", card=None, brain=""):
    im = Image.new("RGB", (W * K, W * K), BG if not sleeping else (0, 0, 0))
    d = ImageDraw.Draw(im)
    now = datetime.datetime.now()
    if sleeping:
        d.text((W, W - 30), now.strftime("%H:%M"), font=font(112, True), fill=(150, 165, 180), anchor="mm")
        d.text((W, W + 66), f"{now.month}월 {now.day}일 {'월화수목금토일'[now.weekday()]}요일", font=font(34), fill=(95, 110, 125), anchor="mm")
        return im.resize((W, W), Image.LANCZOS)
    card = None if error else card
    text = error or caption or (card and card[1])
    s, cy = (62, 142) if text else (92, 236)
    pulse = 6 + 26 * level if state == "listening" else 6 + 5 * math.sin(t * 2) if state == "waiting" else 6
    if not text:
        r = s * 1.62 + pulse
        d.ellipse((W - r, cy - r - 8, W + r, cy + r - 8), fill=(22, 34, 50), outline=RING[state], width=6)
    character(im, d, W, cy + (8 if not text else 0), s, state, t, level, who, picture)
    d.text((22, 16), name, font=font(28, True), fill=(200, 215, 228))
    d.text((W * K - 22, 16), now.strftime("%H:%M"), font=font(28), fill=(200, 215, 228), anchor="ra")
    if brain:      # 오른쪽 아래에 작게: 지금 두뇌
        d.text((W * K - 18, W * K - 10), brain, font=font(20), fill=(120, 142, 162), anchor="rs")
    if battery is not None:
        x, y = W * K - 172, 23
        d.rounded_rectangle((x, y, x + 46, y + 23), 5, outline=(120, 140, 158), width=3)
        d.rectangle((x + 47, y + 7, x + 51, y + 16), fill=(120, 140, 158))
        col = (90, 210, 120) if charging else (255, 100, 90) if battery < 15 else (170, 190, 205)
        d.rectangle((x + 5, y + 5, x + 5 + int(36 * battery / 100), y + 18), fill=col)
    if text:
        d.line((40, 226, W * K - 40, 226), fill=RING[state], width=6)
        if card and not caption:      # 외국어 시험 문제
            d.text((W, 254), card[0], font=font(27, True), fill=RING["waiting"], anchor="mm")
            size, path = 58, TERM_FONT.get(card[2], "malgunbd.ttf")
            while True:
                f = _term_font(path, size)
                lines = wrap(d, card[1], f, W * K - 40)
                if len(lines) * size * 1.25 <= 190 or size <= 26:
                    break
                size -= 4
            for i, line in enumerate(lines):
                d.text((W, 372 + (i - (len(lines) - 1) / 2) * size * 1.25), line, font=f, fill=(255, 255, 255), anchor="mm")
            return im.resize((W, W), Image.LANCZOS)
        f = font(33)
        lines = wrap(d, text, f, W * K - 48)
        for i, line in enumerate(lines[-5:] if not error else lines[:5]):  # 말하는 동안에는 마지막 줄이 보이게
            d.text((W, 262 + i * 45), line, font=f, fill=(255, 170, 160) if error else (236, 243, 248), anchor="mm")
    else:
        hint = {"waiting": "계속 듣는 중 · 말씀하세요", "idle": "화면을 눌러 말하세요", "connecting": "연결하는 중", "listening": "듣고 있어요 · 누르면 답해요",
                "thinking": "생각하는 중", "speaking": "누르면 끼어들 수 있어요"}[state]
        d.text((W, 432), hint, font=font(29), fill=(150, 170, 188), anchor="mm")
    return im.resize((W, W), Image.LANCZOS)


def rgb565(im):
    a = np.asarray(im, dtype=np.uint16)
    v = ((a[..., 0] & 0xF8) << 8) | ((a[..., 1] & 0xFC) << 3) | (a[..., 2] >> 3)
    return v.astype(">u2")


def offline(title, lines):
    """PC와 연결되기 전 보드가 스스로 보여 주는 화면 (보드 프로그램에 넣어 둠)."""
    im = Image.new("RGB", (W * K, W * K), BG)
    d = ImageDraw.Draw(im)
    character(im, d, W, 150, 74, "idle", 1.0)
    d.text((W, 284), title, font=font(38, True), fill=(236, 243, 248), anchor="mm")
    for i, line in enumerate(lines):
        d.text((W, 340 + i * 42), line, font=font(29), fill=(160, 180, 196), anchor="mm")
    return im.resize((W, W), Image.LANCZOS)


OFFLINE = {
    "setup": ("반가워요, 또로예요", ["USB로 PC에 연결하고", "AI 비서의 보드 메뉴에서", "와이파이를 넣어 주세요"]),
    "wifi": ("와이파이 연결 중", ["잠시만 기다려 주세요"]),
    "nowifi": ("와이파이가 안 돼요", ["이름과 비밀번호를", "확인해 주세요 (2.4GHz)"]),
    "pc": ("PC를 기다리는 중", ["PC에서 AI 비서를", "켜 주세요"]),
    "bye": ("안녕히 계세요", []),
}
