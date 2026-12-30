"""설치 프로그램 (한 파일 exe). 관리자 권한 없이 현재 사용자에게 설치하고, Windows '앱' 목록에 등록합니다.

  설치.exe            물어보고 설치
  설치.exe --silent   묻지 않고 설치 (끝난 뒤 실행하지 않음)
"""
import ctypes
import os
import subprocess
import sys
import time
import winreg
import zipfile

NAME, ID = "AI 비서", "AIBiseo"
DST = os.path.join(os.environ["LOCALAPPDATA"], "Programs", ID)
EXE = os.path.join(DST, ID + ".exe")
UNKEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{ID}"
SILENT = "--silent" in sys.argv

UNINSTALL = r"""# AI 비서 제거 (설정·메모·보드 백업은 %APPDATA%\AIBiseo 에 남겨 둠)
Get-Process AIBiseo -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1
foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    Remove-Item -LiteralPath (Join-Path $d 'AI 비서.lnk') -ErrorAction SilentlyContinue
}
Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name AIBiseo -ErrorAction SilentlyContinue
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AIBiseo' -Recurse -ErrorAction SilentlyContinue
Set-Location $env:TEMP
Remove-Item -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\AIBiseo') -Recurse -Force -ErrorAction SilentlyContinue
"""

SHORTCUT = r"""$w = New-Object -ComObject WScript.Shell
foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $l = $w.CreateShortcut((Join-Path $d 'AI 비서.lnk'))
    $l.TargetPath = Join-Path $env:LOCALAPPDATA 'Programs\AIBiseo\AIBiseo.exe'
    $l.WorkingDirectory = Join-Path $env:LOCALAPPDATA 'Programs\AIBiseo'
    $l.Save()
}
"""


def box(text, flags=0x40):
    return 1 if SILENT else ctypes.windll.user32.MessageBoxW(None, text, NAME + " 설치", flags | 0x10000)


def ps(path):
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
                   creationflags=subprocess.CREATE_NO_WINDOW, check=True)


def main():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(base, "version"), encoding="utf-8") as f:
        ver = f.read().strip()
    if box(f"{NAME} {ver} 을(를) 설치할까요?\n\n실행 중이면 잠시 끄고 설치합니다. 설정과 메모는 그대로 남습니다.", 0x21) != 1:
        return 1
    subprocess.run(["taskkill", "/F", "/IM", ID + ".exe"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    new, old = DST + ".new", DST + ".old"
    ps_file = os.path.join(os.environ["TEMP"], ID + "-shortcut.ps1")
    import shutil
    for p in (new, old):
        shutil.rmtree(p, ignore_errors=True)
    with zipfile.ZipFile(os.path.join(base, "payload.zip")) as z:
        z.extractall(new)
    with open(os.path.join(new, "uninstall.ps1"), "w", encoding="utf-8-sig") as f:
        f.write(UNINSTALL)
    if os.path.exists(DST):  # 새 파일을 다 푼 뒤에 바꿔치기 → 중간에 실패해도 예전 것이 남음
        for i in range(10):
            try:
                os.rename(DST, old)
                break
            except OSError:
                if i == 9:
                    raise
                time.sleep(0.5)
    try:
        os.rename(new, DST)
    except OSError:
        if os.path.exists(old):
            os.rename(old, DST)
        raise
    shutil.rmtree(old, ignore_errors=True)
    with open(ps_file, "w", encoding="utf-8-sig") as f:
        f.write(SHORTCUT)
    ps(ps_file)
    os.remove(ps_file)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNKEY) as k:
        un = os.path.join(DST, "uninstall.ps1")
        for n, v in (("DisplayName", NAME), ("DisplayVersion", ver), ("DisplayIcon", EXE), ("InstallLocation", DST),
                     ("UninstallString", f'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{un}"')):
            winreg.SetValueEx(k, n, 0, winreg.REG_SZ, v)
        for n in ("NoModify", "NoRepair"):
            winreg.SetValueEx(k, n, 0, winreg.REG_DWORD, 1)
    if not SILENT:
        box("설치했습니다. 바탕화면의 [AI 비서]로 언제든 열 수 있어요.\n확인을 누르면 바로 실행합니다.")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen([EXE], cwd=DST, env=env)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as e:
        box(f"설치하지 못했습니다.\n{e}", 0x10)
        code = 2
    sys.exit(code)
