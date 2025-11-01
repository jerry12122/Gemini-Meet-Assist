from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .pipeline import process


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Meeting minutes generator pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    proc = sub.add_parser("process", help="Run full pipeline on a video or audio file")
    proc.add_argument("video", type=str, help="Path to the input media file (video/audio)")
    proc.add_argument("--base-dir", type=str, default=".", help="Project root containing config.yaml and rule.md")
    proc.add_argument("--no-diarize", action="store_true", help="Disable speaker diarization")
    proc.add_argument("--language-hint", type=str, default=None, help="Language hint for transcription (e.g., zh-TW)")
    proc.add_argument("--model", type=str, default=None, help="Gemini model name override")
    proc.add_argument("--api-key", type=str, default=None, help="Gemini API key override")

    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)

    if args.cmd == "process":
        outs = process(
            video_file=Path(args.video),
            base_dir=Path(args.base_dir),
            diarize=not args.no_diarize,
            language_hint=args.language_hint,
            model=args.model,
            api_key_override=args.api_key,
        )
        print("Generated:")
        for k, v in outs.items():
            print(f"- {k}: {v}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
