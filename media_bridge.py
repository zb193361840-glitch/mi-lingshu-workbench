#!/usr/bin/env python3

import json
import math
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


HOST = "127.0.0.1"
PORT = int(os.environ.get("MEDIA_BRIDGE_PORT", "8766"))
MAX_UPLOAD_BYTES = 8 * 1024 * 1024 * 1024
MAX_DETAIL_FRAMES = int(os.environ.get("MEDIA_BRIDGE_MAX_FRAMES", "20000"))
MAX_SYNC_SAMPLES = int(os.environ.get("MEDIA_BRIDGE_MAX_SYNC_SAMPLES", "5000"))
FFPROBE = shutil.which("ffprobe") or "ffprobe"
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
ALLOWED_URL_SCHEMES = {"http", "https"}
ALLOWED_ORIGINS = {
    "http://127.0.0.1:8765",
    "http://localhost:8765",
    "http://127.0.0.1:8766",
    "http://localhost:8766",
    "null",
}

FRAME_FIELDS = (
    "pts_time",
    "pkt_pts_time",
    "pkt_dts_time",
    "best_effort_timestamp_time",
    "pkt_duration_time",
    "pkt_size",
    "key_frame",
    "pict_type",
    "pkt_pos",
)
PACKET_FIELDS = (
    "stream_index",
    "pts_time",
    "pkt_pts_time",
    "pkt_dts_time",
    "pkt_duration_time",
    "size",
    "flags",
)
AUDIO_FRAME_FIELDS = (
    "pts_time",
    "pkt_pts_time",
    "pkt_dts_time",
    "pkt_duration_time",
    "pkt_size",
    "nb_samples",
)


def run_json(arguments):
    process = subprocess.run(arguments, capture_output=True, text=True, timeout=180)
    if process.returncode != 0:
        raise RuntimeError(process.stderr.strip() or "ffprobe 执行失败")
    return json.loads(process.stdout or "{}")


def parse_compact_line(raw_line):
    text = raw_line.decode("utf-8", errors="replace").strip()
    if not text or "=" not in text:
        return None
    values = {}
    items = text.split("|")
    if items and items[0] in {"frame", "packet"}:
        items = items[1:]
    for item in items:
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        values[key] = value
    return values


def as_float(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def first_float(values, *keys):
    for key in keys:
        value = as_float(values.get(key))
        if value is not None:
            return value
    return None


def frame_from_values(index, values):
    pts = first_float(values, "pts_time", "pkt_pts_time", "best_effort_timestamp_time")
    dts = first_float(values, "pkt_dts_time")
    duration = first_float(values, "pkt_duration_time")
    size = as_int(values.get("pkt_size"))
    keyframe = values.get("key_frame") == "1"
    return {
        "index": index,
        "type": values.get("pict_type") or ("I" if keyframe else "N"),
        "pts": pts,
        "dts": dts,
        "duration": duration,
        "size": size or 0,
        "keyframe": keyframe,
        "position": as_int(values.get("pkt_pos")),
    }


def percentile(values, ratio):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * ratio
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - position) + ordered[upper] * (position - lower)


def collect_video_frames(source):
    command = [
        FFPROBE,
        "-v", "error",
        "-select_streams", "v:0",
        "-threads", "0",
        "-show_entries", "frame=" + ",".join(FRAME_FIELDS),
        "-of", "compact=p=0:nk=0",
        source,
    ]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    detail_frames = []
    frame_index = []
    total_frames = 0
    type_counts = {}
    gop_lengths = []
    gop_durations = []
    gop_count = 0
    current_gop_frames = 0
    current_gop_start = None
    current_gop_end = None
    duration_sum = 0.0
    duration_min = None
    duration_max = None
    first_pts = None
    last_end = None

    for raw_line in process.stdout:
        values = parse_compact_line(raw_line)
        if not values:
            continue
        frame = frame_from_values(total_frames, values)
        total_frames += 1
        frame_type = frame["type"]
        type_counts[frame_type] = type_counts.get(frame_type, 0) + 1
        frame_pts = frame["pts"] if frame["pts"] is not None else frame["dts"]
        frame_duration = frame["duration"] or 0.0
        frame_end = frame_pts + frame_duration if frame_pts is not None else None

        if frame["keyframe"]:
            if current_gop_frames > 0:
                gop_lengths.append(current_gop_frames)
                if current_gop_start is not None and current_gop_end is not None:
                    gop_durations.append(max(0.0, current_gop_end - current_gop_start))
            gop_count += 1
            current_gop_frames = 1
            current_gop_start = frame_pts
            current_gop_end = frame_end
        else:
            if current_gop_frames == 0:
                gop_count += 1
                current_gop_start = frame_pts
            current_gop_frames += 1
            current_gop_end = frame_end if frame_end is not None else current_gop_end

        duration_sum += frame_duration
        if frame_duration > 0:
            duration_min = frame_duration if duration_min is None else min(duration_min, frame_duration)
            duration_max = frame_duration if duration_max is None else max(duration_max, frame_duration)
        if frame_pts is not None:
            first_pts = frame_pts if first_pts is None else min(first_pts, frame_pts)
            if frame_end is not None:
                last_end = frame_end if last_end is None else max(last_end, frame_end)

        frame_index.append({
            "index": frame["index"],
            "pts": frame["pts"],
            "dts": frame["dts"],
            "duration": frame["duration"],
        })
        if len(detail_frames) < MAX_DETAIL_FRAMES:
            detail_frames.append(frame)

    if current_gop_frames > 0:
        gop_lengths.append(current_gop_frames)
        if current_gop_start is not None and current_gop_end is not None:
            gop_durations.append(max(0.0, current_gop_end - current_gop_start))
    stderr = process.stderr.read().decode("utf-8", errors="replace").strip()
    returncode = process.wait(timeout=30)
    if returncode != 0 and not total_frames:
        raise RuntimeError(stderr or "帧解析失败")
    if not total_frames:
        raise RuntimeError(stderr or "未读取到视频帧")

    span = (last_end - first_pts) if first_pts is not None and last_end is not None else duration_sum
    average_fps = total_frames / span if span and span > 0 else None
    variable_frame_rate = bool(
        duration_min is not None
        and duration_max is not None
        and duration_max - duration_min > 0.001
    )
    return {
        "frames": detail_frames,
        "frameIndex": frame_index,
        "totalFrames": total_frames,
        "detailFrameCount": len(detail_frames),
        "truncated": total_frames > len(detail_frames),
        "typeCounts": type_counts,
        "averageFps": average_fps,
        "videoSpan": span,
        "frameDuration": {
            "min": duration_min,
            "average": duration_sum / total_frames if total_frames else None,
            "max": duration_max,
        },
        "variableFrameRate": variable_frame_rate,
        "gop": {
            "count": gop_count,
            "min": min(gop_lengths) if gop_lengths else None,
            "max": max(gop_lengths) if gop_lengths else None,
            "average": sum(gop_lengths) / len(gop_lengths) if gop_lengths else None,
            "minDuration": min(gop_durations) if gop_durations else None,
            "averageDuration": sum(gop_durations) / len(gop_durations) if gop_durations else None,
            "maxDuration": max(gop_durations) if gop_durations else None,
            "hasBFrames": type_counts.get("B", 0) > 0,
        },
    }


def collect_audio_frames(source):
    command = [
        FFPROBE,
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "frame=" + ",".join(AUDIO_FRAME_FIELDS),
        "-of", "compact=p=0:nk=0",
        source,
    ]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    audio_frames = []
    first_audio_frame = None
    for raw_line in process.stdout:
        values = parse_compact_line(raw_line)
        if not values:
            continue
        frame = {
            "pts": first_float(values, "pts_time", "pkt_pts_time"),
            "dts": first_float(values, "pkt_dts_time"),
            "duration": first_float(values, "pkt_duration_time"),
            "size": as_int(values.get("pkt_size")) or 0,
            "samples": as_int(values.get("nb_samples")),
        }
        if first_audio_frame is None:
            first_audio_frame = frame
        audio_frames.append(frame)
    stderr = process.stderr.read().decode("utf-8", errors="replace").strip()
    returncode = process.wait(timeout=30)
    if returncode != 0 and not audio_frames:
        if "Output file is empty" in stderr or "does not contain any stream" in stderr:
            return [], None
        raise RuntimeError(stderr or "音频帧解析失败")
    return audio_frames, first_audio_frame


def packet_stats(source):
    command = [
        FFPROBE,
        "-v", "error",
        "-show_entries", "packet=" + ",".join(PACKET_FIELDS),
        "-of", "compact=p=0:nk=0",
        source,
    ]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    total_bytes = 0
    stream_bytes = {}
    buckets = {}
    first_timestamp = None
    last_timestamp = None
    for raw_line in process.stdout:
        values = parse_compact_line(raw_line)
        if not values:
            continue
        timestamp = first_float(values, "pts_time", "pkt_pts_time", "pkt_dts_time")
        duration = first_float(values, "pkt_duration_time")
        size = as_int(values.get("size")) or 0
        stream_index = values.get("stream_index", "unknown")
        total_bytes += size
        stream_bytes[stream_index] = stream_bytes.get(stream_index, 0) + size
        if timestamp is not None:
            first_timestamp = timestamp if first_timestamp is None else min(first_timestamp, timestamp)
            end_timestamp = timestamp + duration if duration else timestamp
            last_timestamp = end_timestamp if last_timestamp is None else max(last_timestamp, end_timestamp)
            bucket = int(timestamp)
            buckets[bucket] = buckets.get(bucket, 0) + size * 8 / 1000
    stderr = process.stderr.read().decode("utf-8", errors="replace").strip()
    returncode = process.wait(timeout=30)
    if returncode != 0 and not total_bytes:
        raise RuntimeError(stderr or "封包解析失败")
    span = (last_timestamp - first_timestamp) if first_timestamp is not None and last_timestamp is not None else 0.0
    return {
        "totalBytes": total_bytes,
        "streamBytes": stream_bytes,
        "span": span,
        "averageKbps": total_bytes * 8 / 1000 / span if span > 0 else None,
        "chart": [{"time": second, "kbps": round(value, 2)} for second, value in sorted(buckets.items())],
    }


def nearest_offsets(video_frames, audio_frames):
    video_points = sorted(frame["pts"] for frame in video_frames if frame["pts"] is not None)
    audio_points = sorted(frame["pts"] for frame in audio_frames if frame["pts"] is not None)
    if not video_points or not audio_points:
        return None
    if len(video_points) > MAX_SYNC_SAMPLES:
        step = max(1, len(video_points) // MAX_SYNC_SAMPLES)
        video_points = video_points[::step]
    offsets = []
    audio_cursor = 0
    for video_pts in video_points:
        while audio_cursor + 1 < len(audio_points) and audio_points[audio_cursor + 1] <= video_pts:
            audio_cursor += 1
        candidates = [audio_points[audio_cursor]]
        if audio_cursor + 1 < len(audio_points):
            candidates.append(audio_points[audio_cursor + 1])
        nearest_audio = min(candidates, key=lambda audio_pts: abs(audio_pts - video_pts))
        offsets.append(nearest_audio - video_pts)
    return offsets


def build_sync(video_frames, audio_frames):
    if not audio_frames:
        return {"status": "无音频流", "samples": 0}
    if not video_frames:
        return {"status": "无视频帧", "samples": 0}
    offsets = nearest_offsets(video_frames, audio_frames)
    if not offsets:
        return {"status": "时间戳不可用", "samples": 0}
    p95_absolute = percentile([abs(offset) for offset in offsets], 0.95)
    if p95_absolute <= 0.02:
        status = "正常"
    elif p95_absolute <= 0.05:
        status = "轻微偏差"
    elif p95_absolute <= 0.12:
        status = "偏差明显"
    else:
        status = "严重偏差"
    return {
        "status": status,
        "samples": len(offsets),
        "mean": sum(offsets) / len(offsets),
        "median": percentile(offsets, 0.5),
        "p95Absolute": p95_absolute,
        "maxAbsolute": max(abs(offset) for offset in offsets),
        "first": offsets[0],
        "last": offsets[-1],
    }


def analyze(source):
    metadata = run_json([
        FFPROBE,
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        source,
    ])
    with ThreadPoolExecutor(max_workers=3) as executor:
        video_future = executor.submit(collect_video_frames, source)
        audio_future = executor.submit(collect_audio_frames, source)
        packet_future = executor.submit(packet_stats, source)
        frame_analysis = video_future.result()
        audio_frames, first_audio_frame = audio_future.result()
        packets = packet_future.result()
    frame_analysis["bitrateChart"] = packets["chart"]
    frame_analysis["bitrate"] = {
        "source": "ffprobe-packets",
        "totalBytes": packets["totalBytes"],
        "streamBytes": packets["streamBytes"],
        "span": packets["span"],
        "averageKbps": packets["averageKbps"],
    }
    frame_analysis["sync"] = build_sync(frame_analysis["frameIndex"], audio_frames)
    frame_analysis["audioStart"] = first_audio_frame
    return {
        "ok": True,
        "format": metadata.get("format", {}),
        "streams": metadata.get("streams", []),
        "analysis": frame_analysis,
        "capabilities": {
            "analysis": "FFprobe 真实帧/封包分析",
            "remotePlaybackProxy": bool(shutil.which("ffmpeg")),
            "remoteContainers": ["HLS", "MPEG-DASH", "FLV"],
        },
    }


def safe_suffix(filename):
    suffix = Path(unquote(filename or "")).suffix.lower()
    return suffix if suffix in {
        ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".ts", ".m2ts", ".flv",
        ".avi", ".mp3", ".aac", ".ogg", ".oga", ".flac", ".m4a", ".wav",
    } else ".media"


def validated_remote_url(payload):
    url = str(payload.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
        raise ValueError("仅支持 http / https 地址")
    if not parsed.hostname:
        raise ValueError("远程地址缺少主机名")
    if parsed.username or parsed.password:
        raise ValueError("远程地址不允许携带用户名或密码")
    return url


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format_string, *args):
        print(f"[media-bridge] {self.address_string()} {format_string % args}")

    def cors_origin(self):
        origin = self.headers.get("Origin")
        return origin if origin in ALLOWED_ORIGINS else "http://127.0.0.1:8765"

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", self.cors_origin())
        self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.cors_origin())
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename")
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self.send_json(200, {
                "ok": True,
                "service": "media-bridge",
                "ffprobe": bool(shutil.which("ffprobe")),
                "ffmpeg": bool(shutil.which("ffmpeg")),
            })
            return
        if parsed.path == "/play-url":
            self.stream_remote_media(parse_qs(parsed.query).get("url", [""])[0])
            return
        self.send_json(404, {"ok": False, "error": "not found"})

    def stream_remote_media(self, url):
        if not shutil.which("ffmpeg"):
            self.send_json(503, {"ok": False, "error": "本地 FFmpeg 不可用"})
            return
        try:
            remote_url = validated_remote_url({"url": url})
            run_json([
                FFPROBE,
                "-v", "error",
                "-show_entries", "format=format_name,duration",
                "-of", "json",
                remote_url,
            ])
        except ValueError as error:
            self.send_json(400, {"ok": False, "error": str(error)})
            return
        except Exception as error:
            self.send_json(502, {"ok": False, "error": f"远程媒体预检失败：{error}"})
            return
        command = [
            FFMPEG,
            "-hide_banner",
            "-loglevel", "error",
            "-i", url,
            "-map", "0:v:0?",
            "-map", "0:a:0?",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-f", "mp4",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof",
            "pipe:1",
        ]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", self.cors_origin())
        self.send_header("Vary", "Origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        try:
            for chunk in iter(lambda: process.stdout.read1(1024 * 64), b""):
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def read_json_body(self, maximum_bytes):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            raise ValueError("请求缺少内容")
        if length > maximum_bytes:
            raise ValueError("请求过大")
        return json.loads(self.rfile.read(length) or b"{}")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/probe-url":
                payload = self.read_json_body(1024 * 1024)
                url = validated_remote_url(payload)
                self.send_json(200, analyze(url))
                return
            if path != "/probe":
                self.send_json(404, {"ok": False, "error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                raise ValueError("缺少文件内容")
            if length > MAX_UPLOAD_BYTES:
                raise ValueError("文件超过 8 GB")
            filename = self.headers.get("X-Filename", "")
            handle = tempfile.NamedTemporaryFile(suffix=safe_suffix(filename), delete=False)
            try:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError("文件读取中断")
                    handle.write(chunk)
                    remaining -= len(chunk)
                handle.close()
                self.send_json(200, analyze(handle.name))
            finally:
                if not handle.closed:
                    handle.close()
                Path(handle.name).unlink(missing_ok=True)
        except Exception as error:
            self.send_json(200, {"ok": False, "error": str(error)})


def main():
    if not shutil.which("ffprobe"):
        raise SystemExit("未找到 ffprobe，请先安装 FFmpeg")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Media bridge listening on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
