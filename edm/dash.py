"""Static DASH VOD parsing and downloading.

DRM, dynamic/live manifests and update-based manifests are rejected. The final
container is produced by FFmpeg from the downloaded video/audio tracks.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .httpclient import DownloadError
from .hls import (ByteRange, _HlsFetcher, _mux, _remux, _run_ffmpeg,
                  _save_external_subtitles, find_ffmpeg)

MAX_SEGMENTS = 200000
DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$")


@dataclass
class DashSegment:
    url: str
    byte_range: Optional[ByteRange] = None
    init_url: str = ""
    init_range: Optional[ByteRange] = None


@dataclass
class DashTrack:
    kind: str
    name: str
    language: str
    mime: str
    bandwidth: int
    width: int
    height: int
    segments: List[DashSegment] = field(default_factory=list)


@dataclass
class DashPlan:
    url: str
    duration: float
    video: Optional[DashTrack] = None
    audio: Optional[DashTrack] = None
    subtitles: List[DashTrack] = field(default_factory=list)


def local_name(tag: str) -> str:
    return str(tag).rsplit("}", 1)[-1]


def children(element, name: str):
    return [child for child in list(element) if local_name(child.tag) == name]


def first_child(element, name: str):
    values = children(element, name)
    return values[0] if values else None


def parse_duration(value: str) -> float:
    match = DURATION_RE.match(str(value or "").strip())
    if not match:
        return 0.0
    return (int(match.group("days") or 0) * 86400 +
            int(match.group("hours") or 0) * 3600 +
            int(match.group("minutes") or 0) * 60 +
            float(match.group("seconds") or 0))


def parse_range(value: str) -> Optional[ByteRange]:
    text = str(value or "").strip().lower().replace("bytes=", "")
    match = re.match(r"^(\d+)-(\d+)$", text)
    if not match:
        return None
    start, end = int(match.group(1)), int(match.group(2))
    if end < start:
        return None
    return ByteRange(end - start + 1, start)


def join_base(base: str, element) -> str:
    result = base
    node = first_child(element, "BaseURL")
    if node is not None and (node.text or "").strip():
        result = urllib.parse.urljoin(result, node.text.strip())
    return result


def _resolution(rep, adaptation) -> Tuple[int, int]:
    raw = rep.get("width"), rep.get("height")
    try:
        width, height = int(raw[0] or 0), int(raw[1] or 0)
    except (TypeError, ValueError):
        width = height = 0
    if not width or not height:
        value = adaptation.get("maxWidth") or adaptation.get("width"), adaptation.get("maxHeight") or adaptation.get("height")
        try:
            width = width or int(value[0] or 0)
            height = height or int(value[1] or 0)
        except (TypeError, ValueError):
            pass
    return width, height


def _representation_score(rep, adaptation) -> Tuple[int, int]:
    width, height = _resolution(rep, adaptation)
    try:
        bandwidth = int(rep.get("bandwidth") or adaptation.get("bandwidth") or 0)
    except ValueError:
        bandwidth = 0
    return width * height, bandwidth


def select_representation(representations, adaptation, quality: str = "auto"):
    if not representations:
        return None
    scored = [(rep, *_representation_score(rep, adaptation)) for rep in representations]
    scored.sort(key=lambda row: (row[1], row[2]), reverse=True)
    match = re.match(r"(\d{3,4})p", str(quality or "").lower())
    if not match:
        return scored[0][0]
    target = int(match.group(1))
    eligible = [row for row in scored if 0 < row[1] ** 0.5 <= target * 1.15]
    return eligible[0][0] if eligible else min(
        [row for row in scored if row[1]], key=lambda row: row[1], default=scored[-1])[0]


def expand_template(template: str, representation_id: str, bandwidth: int,
                    number: int, time_value: int) -> str:
    value = (template or "").replace("$$", "$")
    values = {
        "RepresentationID": str(representation_id),
        "Bandwidth": str(bandwidth),
        "Number": str(number),
        "Time": str(time_value),
    }

    def replace(match):
        name = match.group(1)
        if name not in values:
            return match.group(0)
        raw = values[name]
        width = match.group(2)
        if width:
            return raw.zfill(int(width))
        return raw

    return re.sub(r"\$([A-Za-z]+)(?:%0(\d+)d)?\$", replace, value)


def _segment_ref(url: str, range_text: str = "", init_url: str = "",
                 init_range_text: str = "") -> DashSegment:
    return DashSegment(url=url, byte_range=parse_range(range_text),
                       init_url=init_url, init_range=parse_range(init_range_text))


def _template_segments(base_url: str, representation, adaptation, period_duration: float,
                       kind: str) -> List[DashSegment]:
    rep_template = first_child(representation, "SegmentTemplate")
    set_template = first_child(adaptation, "SegmentTemplate")
    template = rep_template if rep_template is not None else set_template
    if template is None:
        return []
    attrs = {}
    if set_template is not None:
        attrs.update(set_template.attrib)
    if rep_template is not None:
        attrs.update(rep_template.attrib)
    rep_id = representation.get("id", "")
    try:
        bandwidth = int(representation.get("bandwidth") or 0)
    except ValueError:
        bandwidth = 0
    init_template = attrs.get("initializationTemplate") or attrs.get("initialization", "")
    init_url = (urllib.parse.urljoin(base_url, expand_template(init_template, rep_id, bandwidth, 0, 0))
                if init_template else "")
    media_template = attrs.get("media", "")
    if not media_template:
        return []
    try:
        timescale = max(1, int(attrs.get("timescale") or 1))
        duration = max(0, int(attrs.get("duration") or 0))
        start_number = max(0, int(attrs.get("startNumber") or 1))
        pto = max(0, int(attrs.get("presentationTimeOffset") or 0))
    except ValueError as exc:
        raise DownloadError("DASH SegmentTemplate attributes are invalid", permanent=True) from exc
    timeline = first_child(template, "SegmentTimeline")
    entries: List[Tuple[int, int]] = []
    if timeline is not None:
        cursor = 0
        for node in children(timeline, "S"):
            try:
                start = int(node.get("t") or cursor)
                seg_duration = int(node.get("d") or 0)
                repeat = int(node.get("r") or 0)
            except ValueError as exc:
                raise DownloadError("DASH SegmentTimeline is invalid", permanent=True) from exc
            if seg_duration <= 0 or repeat < -1:
                raise DownloadError("DASH SegmentTimeline duration is invalid", permanent=True)
            if repeat == -1:
                if period_duration <= 0:
                    raise DownloadError("DASH SegmentTimeline has an indefinite repeat", permanent=True)
                count = max(1, int(math.ceil(
                    max(0, period_duration * timescale - start) / seg_duration)))
            else:
                count = repeat + 1
            if len(entries) + count > MAX_SEGMENTS:
                raise DownloadError("DASH manifest expands beyond the segment limit", permanent=True)
            for _ in range(count):
                entries.append((start, seg_duration))
                start += seg_duration
            cursor = start
    else:
        end_number = attrs.get("endNumber")
        if end_number is not None:
            try:
                count = max(0, int(end_number) - start_number + 1)
            except ValueError:
                count = 0
        elif duration > 0 and period_duration > 0:
            count = max(1, int(math.ceil((period_duration * timescale - pto) / duration)))
        else:
            raise DownloadError("DASH SegmentTemplate lacks SegmentTimeline or duration", permanent=True)
        if count > MAX_SEGMENTS:
            raise DownloadError("DASH manifest expands beyond the segment limit", permanent=True)
        entries = [(pto + index * duration, duration) for index in range(count)]
    if len(entries) > MAX_SEGMENTS:
        raise DownloadError("DASH manifest expands beyond the segment limit", permanent=True)
    media_range = attrs.get("mediaRange", "")
    init_range = attrs.get("initializationRange", "")
    result = []
    for index, (time_value, _) in enumerate(entries):
        number = start_number + index
        media_url = urllib.parse.urljoin(
            base_url, expand_template(media_template, rep_id, bandwidth, number, time_value))
        result.append(_segment_ref(media_url, media_range, init_url, init_range))
    return result


def _list_segments(base_url: str, representation, adaptation) -> List[DashSegment]:
    rep_list = first_child(representation, "SegmentList")
    set_list = first_child(adaptation, "SegmentList")
    node = rep_list if rep_list is not None else set_list
    if node is None:
        return []
    init = first_child(node, "Initialization")
    init_url = ""
    init_range = ""
    if init is not None:
        init_url = urllib.parse.urljoin(base_url, init.get("sourceURL") or "")
        init_range = init.get("range") or ""
    result = []
    for item in children(node, "SegmentURL"):
        media = item.get("media") or ""
        if not media:
            continue
        result.append(_segment_ref(urllib.parse.urljoin(base_url, media),
                                   item.get("mediaRange") or "", init_url, init_range))
    return result


def _base_segment(base_url: str, representation, adaptation) -> List[DashSegment]:
    rep_base = first_child(representation, "SegmentBase")
    set_base = first_child(adaptation, "SegmentBase")
    node = rep_base if rep_base is not None else set_base
    if node is None:
        return [_segment_ref(base_url)] if base_url else []
    init = first_child(node, "Initialization")
    init_url = ""
    init_range = ""
    if init is not None:
        init_url = urllib.parse.urljoin(base_url, init.get("sourceURL") or "")
        init_range = init.get("range") or ""
    return [_segment_ref(base_url, "", init_url, init_range)]


def _adaptation_kind(adaptation) -> str:
    content = str(adaptation.get("contentType") or "").lower()
    mime = str(adaptation.get("mimeType") or "").lower()
    if content in {"text", "subtitles"} or mime.startswith("text/") or "ttml" in mime or "vtt" in mime:
        return "subtitle"
    if content == "audio" or mime.startswith("audio/"):
        return "audio"
    if content == "video" or mime.startswith("video/"):
        return "video"
    return ""


def build_track(base_url: str, representation, adaptation, kind: str,
                period_duration: float, language: str) -> Optional[DashTrack]:
    segments = _template_segments(base_url, representation, adaptation, period_duration, kind)
    if not segments:
        segments = _list_segments(base_url, representation, adaptation)
    if not segments:
        segments = _base_segment(base_url, representation, adaptation)
    if not segments:
        return None
    width, height = _resolution(representation, adaptation)
    try:
        bandwidth = int(representation.get("bandwidth") or 0)
    except ValueError:
        bandwidth = 0
    return DashTrack(
        kind=kind,
        name=representation.get("id") or adaptation.get("id") or kind,
        language=language,
        mime=str(representation.get("mimeType") or adaptation.get("mimeType") or ""),
        bandwidth=bandwidth,
        width=width,
        height=height,
        segments=segments,
    )


def parse_mpd(content: str, mpd_url: str, quality: str = "auto",
              subtitles: bool = False) -> DashPlan:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise DownloadError("DASH manifest is not valid XML", permanent=True) from exc
    if local_name(root.tag) != "MPD":
        raise DownloadError("Expected a DASH MPD root element", permanent=True)
    if str(root.get("type") or "static").lower() != "static":
        raise DownloadError("DASH dynamic/live manifests are not supported", permanent=True)
    if root.get("minimumUpdatePeriod"):
        raise DownloadError("DASH update-based manifests are not supported", permanent=True)
    for element in root.iter():
        if local_name(element.tag) == "ContentProtection":
            raise DownloadError("DASH DRM/ContentProtection is not supported", permanent=True)
    total_duration = parse_duration(root.get("mediaPresentationDuration") or "")
    base = join_base(mpd_url, root)
    periods = children(root, "Period")
    if not periods:
        raise DownloadError("DASH manifest has no Period", permanent=True)
    plan = DashPlan(mpd_url, total_duration)
    audio_only = str(quality or "").lower() == "audio"
    for period in periods:
        period_duration = parse_duration(period.get("duration") or "") or total_duration
        period_base = join_base(base, period)
        for adaptation in children(period, "AdaptationSet"):
            kind = _adaptation_kind(adaptation)
            if not kind or (audio_only and kind == "video"):
                continue
            if kind == "subtitle" and not subtitles:
                continue
            set_base = join_base(period_base, adaptation)
            reps = children(adaptation, "Representation")
            chosen = reps if kind == "subtitle" else [
                select_representation(reps, adaptation, quality)] if reps else []
            language = adaptation.get("lang") or ""
            for representation in chosen:
                if representation is None:
                    continue
                rep_base = join_base(set_base, representation)
                track = build_track(rep_base, representation, adaptation,
                                    kind, period_duration, language)
                if not track:
                    continue
                if kind == "video":
                    if plan.video is None:
                        plan.video = track
                    else:
                        plan.video.segments.extend(track.segments)
                elif kind == "audio":
                    if plan.audio is None:
                        plan.audio = track
                    else:
                        plan.audio.segments.extend(track.segments)
                elif kind == "subtitle":
                    plan.subtitles.append(track)
    if not plan.video and not plan.audio:
        raise DownloadError("DASH manifest has no downloadable VOD track", permanent=True)
    return plan


def _append_track(fetcher: _HlsFetcher, track: DashTrack, target: Path,
                  progress: Callable[[], None]) -> Path:
    last_init = None
    with open(target, "xb") as output:
        for segment in track.segments:
            fetcher._check_stop()
            if segment.init_url and segment.init_url != last_init:
                output.write(fetcher.fetch(segment.init_url, segment.init_range))
                last_init = segment.init_url
            output.write(fetcher.fetch(segment.url, segment.byte_range))
            progress()
    return target


def download_dash(mpd_url: str, output_path: Path, quality: str = "auto",
                  headers: Optional[Dict[str, str]] = None, timeout: int = 30,
                  progress_cb: Optional[Callable[[int, int], None]] = None,
                  stop_event=None, referer: str = "", proxy: str = "",
                  subtitles: bool = False, subtitle_urls: Optional[List[str]] = None,
                  ffmpeg_path: Optional[str] = None, proxy_user: str = "",
                  proxy_pass: str = "", temp_dir: Optional[Path] = None,
                  secure_temp: bool = False) -> Path:
    headers = dict(headers or {})
    if referer:
        headers.setdefault("Referer", referer)
    ffmpeg = ffmpeg_path or find_ffmpeg()
    if not ffmpeg:
        raise DownloadError(
            "DASH output requires FFmpeg. Install it from the Browser Integration page first.",
            permanent=True)
    fetcher = _HlsFetcher(headers, timeout, proxy, proxy_user, proxy_pass, stop_event)
    plan = parse_mpd(fetcher.fetch_text(mpd_url), mpd_url, quality, subtitles)
    tracks: List[DashTrack] = []
    if plan.video:
        tracks.append(plan.video)
    if plan.audio:
        tracks.append(plan.audio)
    if subtitles:
        tracks.extend(plan.subtitles)
    total = sum(len(track.segments) for track in tracks)
    done = 0

    def progress():
        nonlocal done
        done += 1
        if progress_cb:
            progress_cb(done, total)

    temp_parent = Path(temp_dir) if temp_dir is not None else None
    if temp_parent is not None:
        temp_parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="edm_dash_", dir=temp_parent))
    try:
        saved: Dict[str, Path] = {}
        subtitle_files: List[Path] = []
        for index, track in enumerate(tracks):
            suffix = ".m4a" if track.kind == "audio" else ".mp4"
            if track.kind == "subtitle":
                suffix = ".vtt"
            path = _append_track(fetcher, track, tmp_dir / f"track-{index}{suffix}", progress)
            if track.kind == "subtitle":
                lang = re.sub(r"[^A-Za-z0-9_-]+", "", track.language or "")
                target = output_path.parent / (
                    f"{output_path.stem}.{lang}.{index + 1}{suffix}" if lang else
                    f"{output_path.stem}.subtitle{index + 1}{suffix}")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
                subtitle_files.append(target)
            else:
                saved[track.kind] = path
        if subtitles and subtitle_urls:
            subtitle_files.extend(_save_external_subtitles(fetcher, subtitle_urls, output_path))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if saved.get("video") and saved.get("audio"):
            return _mux(str(ffmpeg), saved["video"], saved["audio"],
                        output_path.with_suffix(".mp4"))
        if saved.get("video"):
            return _remux(str(ffmpeg), saved["video"], output_path.with_suffix(".mp4"))
        if saved.get("audio"):
            return _remux(str(ffmpeg), saved["audio"], output_path.with_suffix(".m4a"))
        if subtitle_files:
            return subtitle_files[0]
        raise DownloadError("DASH download produced no output", permanent=True)
    finally:
        if secure_temp:
            from .vault import _secure_delete
            for path in sorted(tmp_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if path.is_file() and not path.is_symlink():
                    _secure_delete(path, passes=1)
        shutil.rmtree(tmp_dir, ignore_errors=True)
