"""HLS(m3u8)/DASH 流媒体下载与合并。"""
import os, re, time, shutil, subprocess, urllib.parse, tempfile
from pathlib import Path
from typing import Optional, List, Dict, Callable, Tuple

from .httpclient import open_http, DownloadError
from .downloader import CHUNK

QUALITY_ORDER = ["2160p", "1440p", "1080p", "720p", "480p", "360p", "240p", "audio"]

def find_ffmpeg() -> Optional[str]:
    exe = shutil.which("ffmpeg")
    if exe: return exe
    candidates = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
        "/usr/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None

def _fetch_text(url: str, headers: dict, timeout: int) -> str:
    resp = open_http(url, headers=headers, timeout=timeout)
    try:
        if resp.status >= 400:
            raise DownloadError(f"服务器返回 {resp.status}", status_code=resp.status)
        data = resp.read()
        return data.decode("utf-8", errors="replace")
    finally:
        resp.close()

def _resolve(base: str, ref: str) -> str:
    return urllib.parse.urljoin(base, ref)

def _parse_variant_quality(line: str) -> int:
    m = re.search(r"RESOLUTION=(\d+)x(\d+)", line)
    if m:
        return int(m.group(2)) if m.group(1) == "1920" else max(int(m.group(1)), int(m.group(2)))
    m = re.search(r"BANDWIDTH=(\d+)", line)
    return int(m.group(1)) if m else 0

def select_variant(master_url: str, content: str, quality: str) -> str:
    """从主 m3u8 中选择最合适的分辨率流。"""
    lines = [l.strip() for l in content.splitlines() if l.strip() and not l.startswith("#")]
    if not lines:
        return master_url
    want = 1080
    for i, q in enumerate(QUALITY_ORDER):
        if q == quality:
            want = int(q.rstrip("p")) if q != "audio" else 0
            break
    best = None; best_score = -1
    for url in lines:
        score = _parse_variant_quality(url)
        if quality == "audio":
            # 音频流通常 BANDWIDTH 最低，直接返回最后一个？这里选 BANDWIDTH 最低的
            if best is None or score < best_score:
                best = url; best_score = score
            continue
        if want <= 0:
            if best is None or score < best_score:
                best = url; best_score = score
            continue
        if score <= want * 1.2 and score > best_score:
            best = url; best_score = score
    return _resolve(master_url, best or lines[0])

def _parse_media_playlist(content: str) -> List[str]:
    segs = []
    for l in content.splitlines():
        l = l.strip()
        if l and not l.startswith("#"):
            segs.append(l)
    return segs

def download_hls(m3u8_url: str, output_path: Path, quality: str = "auto",
                 headers: Optional[Dict[str, str]] = None, timeout: int = 30,
                 progress_cb: Optional[Callable[[int, int], None]] = None,
                 stop_event=None, referer: str = "", proxy: str = "") -> Path:
    """下载 HLS 流并合并。返回输出文件路径。"""
    headers = dict(headers or {})
    if referer: headers.setdefault("Referer", referer)
    master = _fetch_text(m3u8_url, headers, timeout)
    if "#EXT-X-STREAM-INF" in master:
        m3u8_url = select_variant(m3u8_url, master, quality)
        master = _fetch_text(m3u8_url, headers, timeout)
    seg_urls = _parse_media_playlist(master)
    if not seg_urls:
        raise DownloadError("未找到媒体分片")
    total = len(seg_urls)
    done = 0
    tmp_dir = Path(tempfile.mkdtemp(prefix="edm_hls_"))
    try:
        for i, u in enumerate(seg_urls):
            if stop_event is not None and stop_event.is_set():
                raise DownloadError("已暂停", permanent=True)
            url = _resolve(m3u8_url, u)
            resp = open_http(url, headers=headers, timeout=timeout, proxy=proxy)
            try:
                if resp.status >= 400:
                    raise DownloadError(f"分片 {i} 返回 {resp.status}", status_code=resp.status)
                with open(tmp_dir / f"seg_{i:06d}", "wb") as f:
                    while True:
                        b = resp.read(CHUNK)
                        if not b: break
                        f.write(b)
            finally:
                resp.close()
            done += 1
            if progress_cb: progress_cb(done, total)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg = find_ffmpeg()
        seg_files = sorted(tmp_dir.iterdir(), key=lambda p: int(p.name.split("_")[1]))
        if ffmpeg:
            out = output_path.with_suffix(".mp4")
            if not str(out).lower().endswith((".mp4", ".mkv", ".ts", ".m4a", ".aac")):
                out = output_path.with_suffix(".mp4")
            list_file = tmp_dir / "list.txt"
            list_file.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_files), encoding="utf-8")
            cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(out)]
            r = subprocess.run(cmd, capture_output=True, timeout=3600)
            if r.returncode != 0:
                # 回退：直接拼接
                out = output_path
                with open(out, "wb") as fo:
                    for p in seg_files:
                        fo.write(p.read_bytes())
            return out
        else:
            # 无 ffmpeg：TS 分片直接拼接
            first = seg_files[0].read_bytes()[:188]
            is_ts = len(first) > 0 and first[0] == 0x47
            out = output_path.with_suffix(".ts" if is_ts else ".bin")
            with open(out, "wb") as fo:
                for p in seg_files:
                    fo.write(p.read_bytes())
            return out
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
