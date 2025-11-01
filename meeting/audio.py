from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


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

    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        msg = e.stderr.decode(errors="ignore") if isinstance(e.stderr, (bytes, bytearray)) else str(e)
        raise FFmpegError(f"ffmpeg failed: {msg}") from e

    return out_path
