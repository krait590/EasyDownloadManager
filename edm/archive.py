"""下载完成后自动解压：zip 内置，7z/rar 借 7z 可执行文件；zip 成员名做穿越净化。"""
import shutil
import subprocess
import zipfile
from pathlib import Path

from .fsutil import sanitize_relpath

ARCHIVE_EXTS = {".zip", ".7z", ".rar"}


def extract_archive(path, delete: bool = False) -> Path:
    archive = Path(path)
    ext = archive.suffix.lower()
    dest = archive.with_name(archive.stem)
    if ext == ".zip":
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                rel = sanitize_relpath([info.filename])
                target = dest / rel
                if info.is_dir() or info.filename.endswith(("/", "\\")):
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
    elif ext in (".7z", ".rar"):
        seven = shutil.which("7z") or shutil.which("7za") or shutil.which("7z.exe")
        if not seven:
            raise RuntimeError("未找到 7z，无法自动解压该格式")
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run([seven, "x", "-y", f"-o{dest}", str(archive)], check=True)
    else:
        raise ValueError(f"不支持的压缩格式: {ext}")
    if delete:
        try:
            archive.unlink()
        except OSError:
            pass
    return dest
