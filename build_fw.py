"""보드 프로그램 만들기 → firmware\\ (설치 파일에 함께 들어감). 한글 경로를 못 쓰는 도구가 있어 임시 폴더에서 만듦."""
import os
import re
import shutil
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import screens  # noqa: E402

CLI = r"C:\Program Files\Arduino CLI\arduino-cli.exe"
FQBN = "esp32:esp32:esp32s3:FlashSize=16M,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc,PartitionScheme=app3M_fat9M_16MB"
SRC = os.path.join(HERE, "board_fw", "aibiseo_board")
TMP = os.path.join(os.environ["LOCALAPPDATA"], "aibiseo_fw")
OUT = os.path.join(HERE, "firmware")


def main():
    work = os.path.join(TMP, "aibiseo_board")
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(SRC, work)
    with open(os.path.join(work, "offline_screens.h"), "w") as f:
        f.write("#pragma once\n#include <stdint.h>\n")
        for name, (title, lines) in screens.OFFLINE.items():
            data = bytes([0, 0, 240, 240]) + zlib.compress(screens.rgb565(screens.offline(title, lines)).tobytes(), 9)
            f.write(f"static const uint8_t SCREEN_{name.upper()}[] = {{{','.join(map(str, data))}}};\n")
            print(name, len(data))
    b = os.path.join(TMP, "out")
    subprocess.run([CLI, "compile", "--fqbn", FQBN, "--build-path", b, work], check=True)
    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(b, "aibiseo_board.ino.")
    shutil.copy(p + "bootloader.bin", os.path.join(OUT, "bootloader.bin"))
    shutil.copy(p + "partitions.bin", os.path.join(OUT, "partitions.bin"))
    shutil.copy(p + "bin", os.path.join(OUT, "app.bin"))
    boot = os.path.join(os.environ["LOCALAPPDATA"], r"Arduino15\packages\esp32\hardware\esp32\3.2.0\tools\partitions\boot_app0.bin")
    shutil.copy(boot, os.path.join(OUT, "boot_app0.bin"))
    ver = re.search(r'FW_VERSION "([^"]+)"', open(os.path.join(SRC, "aibiseo_board.ino"), encoding="utf-8").read()).group(1)
    with open(os.path.join(OUT, "version"), "w") as f:
        f.write(ver)
    print("보드 프로그램", ver, os.path.getsize(p + "bin"))


if __name__ == "__main__":
    main()
