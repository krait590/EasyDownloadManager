"""HLS VOD parsing and downloading with AES-128, maps, byte ranges and tracks."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .downloader import CHUNK
from .httpclient import DownloadError, open_http

QUALITY_ORDER = ["2160p", "1440p", "1080p", "720p", "480p", "360p", "240p", "audio"]
_ATTR_RE = re.compile(r"([A-Za-z0-9-]+)=(\"[^\"]*\"|[^,]*)")
_BYTERANGE_RE = re.compile(r"^(\d+)(?:@(\d+))?$")


@dataclass
class HlsKey:
    method: str = "NONE"
    uri: str = ""
    iv: bytes = b""
    keyformat: str = "identity"


@dataclass
class ByteRange:
    length: int
    offset: Optional[int] = None


@dataclass
class InitMap:
    uri: str
    key: HlsKey = field(default_factory=HlsKey)
    byte_range: Optional[ByteRange] = None


@dataclass
class HlsSegment:
    uri: str
    sequence: int
    key: HlsKey = field(default_factory=HlsKey)
    byte_range: Optional[ByteRange] = None
    init_map: Optional[InitMap] = None
    duration: float = 0.0


@dataclass
class MediaPlaylist:
    url: str
    segments: List[HlsSegment] = field(default_factory=list)
    media_sequence: int = 0
    has_map: bool = False
    subtitle: bool = False


@dataclass
class Rendition:
    kind: str
    group_id: str
    name: str
    url: str
    language: str = ""
    default: bool = False
    autoselect: bool = False


@dataclass
class Variant:
    url: str
    bandwidth: int
    width: int
    height: int
    codecs: str
    audio_group: str
    subtitle_groups: List[str] = field(default_factory=list)


@dataclass
class MasterPlaylist:
    variants: List[Variant] = field(default_factory=list)
    renditions: List[Rendition] = field(default_factory=list)


def find_ffmpeg() -> Optional[str]:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    candidates = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
        "/usr/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg",
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None


def parse_attributes(text: str) -> Dict[str, str]:
    attrs: Dict[str, str] = {}
    for match in _ATTR_RE.finditer(text or ""):
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        attrs[match.group(1).upper()] = value
    return attrs


def parse_byte_range(value: str) -> Optional[ByteRange]:
    match = _BYTERANGE_RE.match((value or "").strip())
    if not match:
        return None
    return ByteRange(int(match.group(1)), int(match.group(2)) if match.group(2) else None)


def parse_iv(value: str) -> bytes:
    raw = (value or "").strip()
    if raw.lower().startswith("0x"):
        raw = raw[2:]
    if not raw:
        return b""
    if len(raw) > 32:
        raise DownloadError("HLS AES IV is too long", permanent=True)
    raw = raw.zfill(32)
    try:
        return bytes.fromhex(raw)
    except ValueError as exc:
        raise DownloadError("HLS AES IV is invalid", permanent=True) from exc


def _key_from_attrs(attrs: Dict[str, str], base_url: str) -> HlsKey:
    method = attrs.get("METHOD", "NONE").upper()
    if method == "NONE":
        return HlsKey()
    keyformat = attrs.get("KEYFORMAT", "identity").strip().lower()
    if method != "AES-128":
        raise DownloadError(
            f"HLS encryption method {method} is not supported (DRM is not supported)",
            permanent=True)
    if keyformat not in {"", "identity"}:
        raise DownloadError("HLS DRM key formats are not supported", permanent=True)
    uri = attrs.get("URI", "").strip()
    if not uri:
        raise DownloadError("HLS AES-128 key is missing URI", permanent=True)
    return HlsKey(method=method, uri=urllib.parse.urljoin(base_url, uri),
                  iv=parse_iv(attrs.get("IV", "")), keyformat=keyformat or "identity")


def parse_master(content: str, base_url: str) -> MasterPlaylist:
    lines = [line.strip() for line in (content or "").splitlines() if line.strip()]
    master = MasterPlaylist()
    pending: Optional[Dict[str, str]] = None
    for line in lines:
        if line.startswith("#EXT-X-MEDIA:"):
            attrs = parse_attributes(line.split(":", 1)[1])
            kind = attrs.get("TYPE", "").upper()
            if kind not in {"AUDIO", "SUBTITLES"}:
                continue
            uri = attrs.get("URI", "")
            master.renditions.append(Rendition(
                kind=kind,
                group_id=attrs.get("GROUP-ID", ""),
                name=attrs.get("NAME", ""),
                url=urllib.parse.urljoin(base_url, uri) if uri else "",
                language=attrs.get("LANGUAGE", ""),
                default=attrs.get("DEFAULT", "").upper() == "YES",
                autoselect=attrs.get("AUTOSELECT", "").upper() == "YES",
            ))
            continue
        if line.startswith("#EXT-X-STREAM-INF:"):
            pending = parse_attributes(line.split(":", 1)[1])
            continue
        if line.startswith("#") or pending is None:
            continue
        width = height = 0
        resolution = pending.get("RESOLUTION", "")
        match = re.match(r"(\d+)x(\d+)", resolution)
        if match:
            width, height = int(match.group(1)), int(match.group(2))
        groups = [g.strip() for g in pending.get("SUBTITLES", "").split(",") if g.strip() and g.strip() != "NONE"]
        master.variants.append(Variant(
            url=urllib.parse.urljoin(base_url, line),
            bandwidth=int(pending.get("BANDWIDTH", "0") or 0),
            width=width, height=height,
            codecs=pending.get("CODECS", ""),
            audio_group=pending.get("AUDIO", ""),
            subtitle_groups=groups,
        ))
        pending = None
    if not master.variants:
        raise DownloadError("HLS master playlist has no variants", permanent=True)
    return master


def _quality_height(quality: str) -> int:
    value = (quality or "auto").lower()
    match = re.match(r"(\d{3,4})p", value)
    return int(match.group(1)) if match else 0


def select_variant(master: MasterPlaylist, quality: str = "auto") -> Variant:
    if not master.variants:
        raise DownloadError("HLS master playlist has no variants", permanent=True)
    target = _quality_height(quality)
    ranked = sorted(master.variants, key=lambda v: (v.height, v.width, v.bandwidth), reverse=True)
    if target <= 0:
        return ranked[0]
    within = [v for v in ranked if v.height and v.height <= int(target * 1.15)]
    return within[0] if within else min([v for v in ranked if v.height], key=lambda v: v.height, default=ranked[-1])


def select_audio_rendition(master: MasterPlaylist, variant: Variant) -> Optional[Rendition]:
    group = [r for r in master.renditions if r.kind == "AUDIO" and r.group_id == variant.audio_group and r.url]
    if not group:
        return None
    defaults = [r for r in group if r.default]
    autos = [r for r in group if r.autoselect]
    return (defaults or autos or group)[0]


def select_subtitle_renditions(master: MasterPlaylist, variant: Variant) -> List[Rendition]:
    groups = set(variant.subtitle_groups)
    return [r for r in master.renditions
            if r.kind == "SUBTITLES" and r.group_id in groups and r.url]


def _parse_map(attrs: Dict[str, str], base_url: str, key: HlsKey) -> InitMap:
    uri = attrs.get("URI", "").strip()
    if not uri:
        raise DownloadError("EXT-X-MAP is missing URI", permanent=True)
    return InitMap(urllib.parse.urljoin(base_url, uri), key,
                   parse_byte_range(attrs.get("BYTERANGE", "")))


def parse_media(content: str, base_url: str, subtitle: bool = False) -> MediaPlaylist:
    lines = [line.strip() for line in (content or "").splitlines() if line.strip()]
    if any(line.startswith("#EXT-X-STREAM-INF:") for line in lines):
        raise DownloadError("Expected a media playlist, got another master playlist", permanent=True)
    if not any(line == "#EXT-X-ENDLIST" for line in lines):
        raise DownloadError("HLS live playlists are not supported; wait for the VOD to finish", permanent=True)
    playlist = MediaPlaylist(base_url, subtitle=subtitle)
    key = HlsKey()
    init_map: Optional[InitMap] = None
    pending_range: Optional[ByteRange] = None
    duration = 0.0
    sequence = 0
    last_range_uri = ""
    last_offset = 0
    for line in lines:
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                sequence = int(line.split(":", 1)[1])
            except ValueError:
                raise DownloadError("Invalid EXT-X-MEDIA-SEQUENCE", permanent=True)
            playlist.media_sequence = sequence
            continue
        if line.startswith("#EXT-X-KEY:"):
            key = _key_from_attrs(parse_attributes(line.split(":", 1)[1]), base_url)
            continue
        if line.startswith("#EXT-X-MAP:"):
            attrs = parse_attributes(line.split(":", 1)[1])
            init_map = _parse_map(attrs, base_url, key)
            playlist.has_map = True
            continue
        if line.startswith("#EXT-X-BYTERANGE:"):
            pending_range = parse_byte_range(line.split(":", 1)[1])
            if pending_range is None:
                raise DownloadError("Invalid EXT-X-BYTERANGE", permanent=True)
            continue
        if line.startswith("#EXTINF:"):
            try:
                duration = float(line.split(":", 1)[1].split(",", 1)[0])
            except ValueError:
                duration = 0.0
            continue
        if line.startswith("#"):
            continue
        byte_range = pending_range
        if byte_range:
            if byte_range.offset is None:
                byte_range = ByteRange(byte_range.length,
                                       last_offset if last_range_uri == line else 0)
            last_range_uri = line
            last_offset = int(byte_range.offset or 0) + byte_range.length
        playlist.segments.append(HlsSegment(
            uri=urllib.parse.urljoin(base_url, line),
            sequence=sequence,
            key=key,
            byte_range=byte_range,
            init_map=init_map,
            duration=duration,
        ))
        sequence += 1
        pending_range = None
        duration = 0.0
    if not playlist.segments:
        raise DownloadError("HLS media playlist has no segments", permanent=True)
    return playlist


def _remove_pkcs7(data: bytes) -> bytes:
    if not data:
        raise DownloadError("HLS AES decrypted segment is empty", permanent=True)
    pad = data[-1]
    if pad < 1 or pad > 16 or data[-pad:] != bytes([pad]) * pad:
        raise DownloadError("HLS AES-128 padding is invalid", permanent=True)
    return data[:-pad]


def decrypt_aes128(data: bytes, key: bytes, iv: bytes) -> bytes:
    if len(key) != 16:
        raise DownloadError("HLS AES-128 key must be 16 bytes", permanent=True)
    if len(iv) != 16:
        raise DownloadError("HLS AES-128 IV must be 16 bytes", permanent=True)
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except Exception as exc:
        raise DownloadError("AES-128 requires the cryptography package", permanent=True) from exc
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return _remove_pkcs7(decryptor.update(data) + decryptor.finalize())


class _HlsFetcher:
    def __init__(self, headers: Dict[str, str], timeout: int, proxy: str,
                 proxy_user: str, proxy_pass: str, stop_event=None):
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.proxy = proxy
        self.proxy_user = proxy_user
        self.proxy_pass = proxy_pass
        self.stop_event = stop_event
        self.keys: Dict[str, bytes] = {}

    def _check_stop(self):
        if self.stop_event is not None and self.stop_event.is_set():
            raise DownloadError("HLS download paused", permanent=True)

    def fetch(self, url: str, byte_range: Optional[ByteRange] = None) -> bytes:
        self._check_stop()
        request_headers = dict(self.headers)
        if byte_range:
            offset = int(byte_range.offset or 0)
            request_headers["Range"] = (
                f"bytes={offset}-{offset + byte_range.length - 1}")
        resp = open_http(url, headers=request_headers, timeout=self.timeout,
                         proxy=self.proxy, proxy_user=self.proxy_user,
                         proxy_pass=self.proxy_pass)
        try:
            if resp.status >= 400:
                raise DownloadError(f"HLS request returned HTTP {resp.status}",
                                    status_code=resp.status)
            data = resp.read(256 * 1024 * 1024 + 1)
            if len(data) > 256 * 1024 * 1024:
                raise DownloadError("HLS 响应过大，已中止", permanent=True)
        finally:
            resp.close()
        if byte_range:
            offset = int(byte_range.offset or 0)
            expected_end = offset + byte_range.length
            if resp.status == 206:
                if len(data) < byte_range.length:
                    raise DownloadError("HLS byte range response ended early", permanent=True)
                data = data[:byte_range.length]
            else:
                if len(data) < expected_end:
                    raise DownloadError("HLS byte range is outside the resource", permanent=True)
                data = data[offset:expected_end]
        return data

    def fetch_text(self, url: str) -> str:
        try:
            return self.fetch(url).decode("utf-8", errors="replace")
        except UnicodeError as exc:
            raise DownloadError("HLS playlist encoding is invalid", permanent=True) from exc

    def key_bytes(self, key: HlsKey) -> bytes:
        if key.method != "AES-128" or not key.uri:
            return b""
        value = self.keys.get(key.uri)
        if value is None:
            value = self.fetch(key.uri)
            if len(value) != 16:
                raise DownloadError("HLS AES-128 key is not 16 bytes", permanent=True)
            self.keys[key.uri] = value
        return value


@dataclass
class _TrackJob:
    name: str
    playlist: MediaPlaylist
    subtitle: bool = False
    language: str = ""


def _iv_for(key: HlsKey, sequence: int) -> bytes:
    return key.iv if key.iv else int(sequence).to_bytes(16, "big")


def _download_track(fetcher: _HlsFetcher, job: _TrackJob, temp_dir: Path,
                    progress: Callable[[], None]) -> Tuple[Path, str]:
    raw_path = temp_dir / f"{job.name}.part"
    last_map: Optional[InitMap] = None
    first = b""
    with open(raw_path, "xb") as output:
        for index, segment in enumerate(job.playlist.segments):
            fetcher._check_stop()
            if segment.init_map and (last_map is None or
                    (segment.init_map.uri, segment.init_map.byte_range) !=
                    (last_map.uri, last_map.byte_range)):
                init = fetcher.fetch(segment.init_map.uri, segment.init_map.byte_range)
                if segment.init_map.key.method == "AES-128":
                    init = decrypt_aes128(
                        init, fetcher.key_bytes(segment.init_map.key),
                        _iv_for(segment.init_map.key, segment.sequence))
                output.write(init)
                first = first or init[:188]
                last_map = segment.init_map
            data = fetcher.fetch(segment.uri, segment.byte_range)
            if segment.key.method == "AES-128":
                data = decrypt_aes128(data, fetcher.key_bytes(segment.key),
                                      _iv_for(segment.key, segment.sequence))
            output.write(data)
            first = first or data[:188]
            progress()
    if job.subtitle:
        suffix = ".vtt" if job.playlist.url.lower().split("?")[0].endswith(".vtt") else ".vtt"
    elif job.playlist.has_map or job.name.startswith("audio") and first[4:8] == b"ftyp":
        suffix = ".m4a" if job.name.startswith("audio") else ".mp4"
    elif first and first[0] == 0x47:
        suffix = ".ts"
    elif first and first[0] == 0xFF:
        suffix = ".aac"
    else:
        suffix = ".mp4" if job.playlist.has_map else ".bin"
    final = temp_dir / f"{job.name}{suffix}"
    os.replace(raw_path, final)
    return final, suffix


def _run_ffmpeg(cmd: List[str], timeout: int = 3600) -> Tuple[bool, str]:
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=timeout,
                                creationflags=0x08000000 if os.name == "nt" else 0)
    except Exception as exc:
        return False, str(exc)
    detail = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace")
    return result.returncode == 0, detail


def _remux(ffmpeg: str, source: Path, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    ok, detail = _run_ffmpeg([ffmpeg, "-y", "-i", str(source), "-map", "0",
                              "-c", "copy", str(output)])
    if not ok:
        raise DownloadError(f"FFmpeg remux failed: {detail[-600:]}", permanent=True)
    return output


def _mux(ffmpeg: str, video: Path, audio: Path, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    ok, detail = _run_ffmpeg([
        ffmpeg, "-y", "-i", str(video), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", str(output)
    ])
    if not ok:
        raise DownloadError(f"FFmpeg audio/video merge failed: {detail[-600:]}", permanent=True)
    return output


def _save_external_subtitles(fetcher: _HlsFetcher, urls: List[str], output_path: Path) -> List[Path]:
    saved = []
    for index, url in enumerate(urls[:30]):
        try:
            data = fetcher.fetch(url)
            suffix = Path(urllib.parse.urlsplit(url).path).suffix.lower()
            if suffix not in {".vtt", ".srt", ".ass"}:
                suffix = ".vtt"
            target = output_path.parent / f"{output_path.stem}.subtitle{index + 1}{suffix}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            saved.append(target)
        except Exception:
            continue
    return saved


def download_hls(m3u8_url: str, output_path: Path, quality: str = "auto",
                 headers: Optional[Dict[str, str]] = None, timeout: int = 30,
                 progress_cb: Optional[Callable[[int, int], None]] = None,
                 stop_event=None, referer: str = "", proxy: str = "",
                 subtitles: bool = False, subtitle_urls: Optional[List[str]] = None,
                 ffmpeg_path: Optional[str] = None, proxy_user: str = "",
                 proxy_pass: str = "", temp_dir: Optional[Path] = None,
                 secure_temp: bool = False) -> Path:
    """Download a completed HLS VOD, decrypt AES-128, and merge tracks."""
    headers = dict(headers or {})
    if referer:
        headers.setdefault("Referer", referer)
    fetcher = _HlsFetcher(headers, timeout, proxy, proxy_user, proxy_pass, stop_event)
    output_path = Path(output_path)
    quality = (quality or "auto").lower()
    master_text = fetcher.fetch_text(m3u8_url)
    master: Optional[MasterPlaylist] = None
    main_playlist: MediaPlaylist
    audio_playlist: Optional[MediaPlaylist] = None
    subtitle_playlists: List[Tuple[MediaPlaylist, str]] = []
    video_job = True
    if "#EXT-X-STREAM-INF" in master_text:
        master = parse_master(master_text, m3u8_url)
        if quality == "audio":
            audio_rend = next((r for r in master.renditions
                               if r.kind == "AUDIO" and r.url and (r.default or r.autoselect)), None)
            if audio_rend is None:
                audio_rend = next((r for r in master.renditions if r.kind == "AUDIO" and r.url), None)
            if audio_rend is None:
                raise DownloadError("This HLS master has no separate audio rendition", permanent=True)
            main_playlist = parse_media(fetcher.fetch_text(audio_rend.url), audio_rend.url)
            video_job = False
        else:
            variant = select_variant(master, quality)
            main_playlist = parse_media(fetcher.fetch_text(variant.url), variant.url)
            audio_rend = select_audio_rendition(master, variant)
            if audio_rend:
                audio_playlist = parse_media(fetcher.fetch_text(audio_rend.url), audio_rend.url)
            if subtitles:
                for rendition in select_subtitle_renditions(master, variant):
                    try:
                        subtitle_playlists.append((
                            parse_media(fetcher.fetch_text(rendition.url), rendition.url, subtitle=True),
                            rendition.language or rendition.name))
                    except Exception:
                        continue
    else:
        main_playlist = parse_media(master_text, m3u8_url)
        audio_rend = None
    if not video_job and not main_playlist.segments:
        raise DownloadError("HLS audio playlist is empty", permanent=True)
    # None=自动探测；""=调用方显式禁用 ffmpeg（测试/无 ffmpeg 环境）
    ffmpeg = find_ffmpeg() if ffmpeg_path is None else (ffmpeg_path or None)
    needs_mux = video_job and audio_playlist is not None
    if needs_mux and not ffmpeg:
        raise DownloadError(
            "This HLS stream has separate audio and video. Install FFmpeg before downloading.",
            permanent=True)
    jobs: List[_TrackJob] = []
    if video_job:
        jobs.append(_TrackJob("video", main_playlist))
    else:
        jobs.append(_TrackJob("audio", main_playlist, language=""))
    if audio_playlist:
        jobs.append(_TrackJob("audio-track", audio_playlist,
                              language=audio_rend.language if audio_rend else ""))
    for playlist, language in subtitle_playlists:
        jobs.append(_TrackJob("subtitle", playlist, subtitle=True, language=language))
    total = sum(len(job.playlist.segments) for job in jobs)
    done = 0

    def progress():
        nonlocal done
        done += 1
        if progress_cb:
            progress_cb(done, total)

    temp_parent = Path(temp_dir) if temp_dir is not None else None
    if temp_parent is not None:
        temp_parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="edm_hls_", dir=temp_parent))
    try:
        downloaded = [_download_track(fetcher, job, tmp_dir, progress) for job in jobs]
        main_path, main_suffix = downloaded[0]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        saved_subtitles: List[Path] = []
        if subtitles and subtitle_urls:
            saved_subtitles.extend(_save_external_subtitles(fetcher, subtitle_urls, output_path))
        subtitle_index = 0
        for (path, suffix), job in zip(downloaded[1:], jobs[1:]):
            if job.subtitle:
                subtitle_index += 1
                suffix = ".vtt"
                suffix = Path(job.playlist.url.split("?")[0]).suffix.lower() or ".vtt"
                if suffix not in {".vtt", ".srt", ".ass"}:
                    suffix = ".vtt"
                lang = re.sub(r"[^A-Za-z0-9_-]+", "", job.language or "")
                target = output_path.parent / (
                    f"{output_path.stem}.{lang}.{subtitle_index}{suffix}" if lang else
                    f"{output_path.stem}.subtitle{subtitle_index}{suffix}")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(path, target)
                saved_subtitles.append(target)
        if not video_job:
            target = output_path.with_suffix(".m4a" if main_suffix in {".m4a", ".mp4"} else main_suffix)
            os.replace(main_path, target)
            return target
        video_path = main_path
        audio_path = None
        for (path, suffix), job in zip(downloaded[1:], jobs[1:]):
            if not job.subtitle:
                audio_path = path
                break
        if needs_mux:
            target = output_path.with_suffix(".mp4")
            return _mux(str(ffmpeg), video_path, audio_path, target)
        if not ffmpeg:
            target = output_path.with_suffix(main_suffix)
            os.replace(video_path, target)
            return target
        if main_suffix == ".mp4":
            target = output_path.with_suffix(".mp4")
            os.replace(video_path, target)
            return target
        if main_suffix == ".ts":
            return _remux(str(ffmpeg), video_path, output_path.with_suffix(".mp4"))
        target = output_path.with_suffix(main_suffix)
        os.replace(video_path, target)
        return target
    finally:
        if secure_temp:
            from .vault import _secure_delete
            for path in sorted(tmp_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if path.is_file() and not path.is_symlink():
                    _secure_delete(path, passes=1)
        shutil.rmtree(tmp_dir, ignore_errors=True)
