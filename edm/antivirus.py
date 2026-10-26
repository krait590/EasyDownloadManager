"""杀毒软件联动：Windows Defender / ClamAV（纯本地调用）。"""
import os, shutil, subprocess, time
from pathlib import Path

DEFENDER_PATHS = [
    r"C:\Program Files\Windows Defender\MpCmdRun.exe",
    r"C:\ProgramData\Microsoft\Windows Defender\Platform",
]


def find_defender() -> str:
    for p in DEFENDER_PATHS:
        if os.path.exists(p):
            return p
    base = r"C:\ProgramData\Microsoft\Windows Defender\Platform"
    if os.path.isdir(base):
        vers = sorted(os.listdir(base), reverse=True)
        for v in vers:
            cand = os.path.join(base, v, "MpCmdRun.exe")
            if os.path.exists(cand):
                return cand
    return ""


def find_clamav() -> str:
    return shutil.which("clamscan") or ""


def scan_file(path: str, engine: str = "auto") -> dict:
    """扫描文件，返回 {"engine","found","threat","detail"}。"""
    path = str(path)
    if engine in ("auto", "defender"):
        exe = find_defender()
        if exe:
            try:
                r = subprocess.run([exe, "-Scan", "-ScanType", "3", "-File", path],
                                   capture_output=True, timeout=600, text=True, errors="replace")
                out = r.stdout + r.stderr
                found = "Threat" in out and "no threats" not in out.lower()
                return {"engine": "defender", "found": found, "threat": "", "detail": out[-500:]}
            except subprocess.TimeoutExpired:
                return {"engine": "defender", "found": False, "threat": "", "detail": "扫描超时"}
            except Exception as e:
                return {"engine": "defender", "found": False, "threat": "", "detail": str(e)}
    if engine in ("auto", "clamav"):
        exe = find_clamav()
        if exe:
            try:
                r = subprocess.run([exe, "--no-summary", path], capture_output=True, timeout=600,
                                   text=True, errors="replace")
                out = r.stdout + r.stderr
                found = "FOUND" in out
                threat = ""
                for line in out.splitlines():
                    if "FOUND" in line:
                        threat = line
                return {"engine": "clamav", "found": found, "threat": threat, "detail": out[-500:]}
            except Exception as e:
                return {"engine": "clamav", "found": False, "threat": "", "detail": str(e)}
    return {"engine": "none", "found": False, "threat": "", "detail": "未找到 Defender 或 ClamAV"}
