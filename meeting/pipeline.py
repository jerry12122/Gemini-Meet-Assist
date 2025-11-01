from __future__ import annotations

from pathlib import Path
from typing import Optional

from .audio import video_to_mp3
from .config import load_config
from .gemini_client import GeminiClient


def default_outputs(media_path: Path) -> dict:
    stem = media_path.stem
    parent = media_path.parent
    return {
        "mp3": parent / f"{stem}.mp3",
        "transcript": parent / f"{stem}-逐字稿.txt",
        "minutes": parent / f"{stem}-會議記錄.md",
    }


def process(
    video_file: Path | str,
    base_dir: Path | str = ".",
    diarize: bool = True,
    language_hint: Optional[str] = None,
    model: Optional[str] = None,
    api_key_override: Optional[str] = None,
) -> dict:
    """
    Process end-to-end and return output file paths as {mp3, transcript, minutes}.
    """
    base = Path(base_dir)
    media_path = Path(video_file).resolve()
    outs = default_outputs(media_path)

    # Decide if input is audio; if so, skip ffmpeg conversion
    audio_exts = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".opus", ".m4b"}
    if media_path.suffix.lower() in audio_exts:
        mp3_path = media_path
        outs["mp3"] = mp3_path
    else:
        # 1) Video -> MP3
        mp3_path = video_to_mp3(media_path, outs["mp3"])

    # 2) Load config & Gemini client
    cfg = load_config(base)
    if model:
        cfg.model = model
    if api_key_override:
        cfg.gemini_api_key = api_key_override
    client = GeminiClient.from_config(cfg)

    # 3) Transcribe (+ diarize)
    raw, diarized = client.transcribe(mp3_path, diarize=diarize, language_hint=language_hint)
    transcript_text = diarized if diarize else raw
    outs["transcript"].write_text(transcript_text, encoding="utf-8")

    # 4) Load rule.md (from base)
    rule_md = (base / "rule.md").read_text(encoding="utf-8")

    # 5) Summarize to meeting minutes
    minutes_md = client.summarize_to_minutes(transcript_text, rule_md)
    outs["minutes"].write_text(minutes_md, encoding="utf-8")

    return outs
