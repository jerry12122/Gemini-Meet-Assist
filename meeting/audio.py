from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


SEGMENT_SECONDS = 20 * 60


def _run_ffmpeg(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        msg = e.stderr.decode(errors="ignore") if isinstance(e.stderr, (bytes, bytearray)) else str(e)
        raise FFmpegError(f"ffmpeg failed: {msg}") from e


def ensure_ffmpeg_available() -> None:
    if shutil.which("ffmpeg") is None:
        raise FFmpegError(
            "ffmpeg not found. Please install ffmpeg and ensure it is on your PATH."
        )


def video_to_mp3(input_video: Path | str, output_mp3: Path | str, overwrite: bool = True) -> Path:
    """
    Convert a video file to MP3. If the input is already an audio file, skip ffmpeg
    conversion and return the original audio path so downstream steps can continue.
    """
    in_path = Path(input_video)

    # If input is already an audio file, skip ffmpeg and return original path
    audio_exts = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".opus", ".m4b"}
    if in_path.suffix.lower() in audio_exts:
        return in_path

    ensure_ffmpeg_available()
    out_path = Path(output_mp3)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg",
        "-y" if overwrite else "-n",
        "-i",
        str(in_path),
        "-vn",
        "-acodec",
        "libmp3lame",
        "-ab",
        "192k",
        "-ar",
        "44100",
        str(out_path),
    ]

    _run_ffmpeg(cmd)
    return out_path


def split_for_transcription(audio: Path | str, out_dir: Path | str) -> list[Path]:
    """
    Re-encode audio to small speech-quality MP3 segments and return them in order.
    Inline requests are limited to 20 MB; a 20-minute segment is about 13 MB in base64.
    Short segments also keep each transcript below the model's output limit.
    """
    ensure_ffmpeg_available()
    out = Path(out_dir)
    _run_ffmpeg([
        "ffmpeg",
        "-nostdin",
        "-i",
        str(audio),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "64k",
        "-f",
        "segment",
        "-segment_time",
        str(SEGMENT_SECONDS),
        str(out / "part-%04d.mp3"),
    ])
    return sorted(out.glob("part-*.mp3"))
