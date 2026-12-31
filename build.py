r"""설치 파일 만들기:  ..\.venv\Scripts\python.exe build.py  →  ..\AIBiseo_Setup_<버전>.exe"""
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core import APP_ID, VERSION  # noqa: E402

ICON = os.path.join(HERE, "assets", "icon.ico")
WORK = os.path.join(HERE, "build")


PARTS = ("esptool", "pystray", "pywebview", "google-genai", "webrtcvad-wheels", "sounddevice", "pyserial", "pillow", "numpy", "anthropic", "edge-tts", "soundfile", "pywhispercpp")   # 라이선스 원문을 함께 넣을 부품


def make_icon():
    from PIL import Image, ImageDraw
    os.makedirs(os.path.dirname(ICON), exist_ok=True)
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 248, 248), radius=56, fill=(24, 95, 165, 255))
    d.rounded_rectangle((52, 72, 204, 190), radius=34, fill=(255, 255, 255, 255))
    d.rectangle((123, 44, 133, 74), fill=(255, 255, 255, 255))
    d.ellipse((114, 30, 142, 58), fill=(255, 255, 255, 255))
    for x in (88, 144):
        d.ellipse((x, 108, x + 24, 138), fill=(24, 95, 165, 255))
    d.rounded_rectangle((104, 156, 152, 166), radius=5, fill=(24, 95, 165, 255))
    img.save(ICON, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


def pyi(*args):
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--icon", ICON,
                    "--specpath", WORK, "--workpath", os.path.join(WORK, "work"), "--distpath", os.path.join(WORK, "dist"), *args],
                   check=True, cwd=HERE)


def main():
    make_icon()
    pyi("--name", APP_ID, "--add-data", f"{HERE}\\ui;ui", "--add-data", f"{ICON};assets", "--add-data", f"{HERE}\\firmware;firmware",
        "--collect-data", "webview", "--collect-binaries", "webview", "--hidden-import", "pystray._win32",
        "--collect-all", "esptool", "--collect-all", "pywhispercpp", "--collect-binaries", "_pywhispercpp", "--collect-all", "soundfile", "--collect-data", "_soundfile_data", *[a for n in PARTS for a in ("--copy-metadata", n)], "--exclude-module", "tkinter", "--exclude-module", "matplotlib", "--exclude-module", "scipy",
        os.path.join(HERE, "app.py"))
    out = os.path.join(WORK, "dist", APP_ID)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.ko.md"):
        shutil.copy(os.path.join(HERE, name), out)
    payload = os.path.join(WORK, "payload.zip")
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _d, files in os.walk(out):
            for f in files:
                full = os.path.join(folder, f)
                z.write(full, os.path.relpath(full, out))
    with open(os.path.join(WORK, "version"), "w", encoding="utf-8") as f:
        f.write(VERSION)
    pyi("--onefile", "--name", "setup", "--add-data", f"{payload};.", "--add-data", f"{WORK}\\version;.", os.path.join(HERE, "setup.py"))
    dst = os.path.join(os.path.dirname(HERE), f"AIBiseo_Setup_{VERSION}.exe")
    shutil.copy(os.path.join(WORK, "dist", "setup.exe"), dst)
    print("완료:", dst, f"{os.path.getsize(dst) / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
