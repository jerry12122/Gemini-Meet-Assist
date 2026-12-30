from __future__ import annotations

import base64
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple
from openai import OpenAI
from functools import wraps

from .audio import split_for_transcription
from .config import AppConfig


class GeminiUnavailable(RuntimeError):
    pass


def retry_on_error(max_retries: int = 3, initial_delay: float = 1.0, backoff_factor: float = 2.0):
    """
    重试装饰器，使用指数退避策略处理临时性错误
    
    Args:
        max_retries: 最大重试次数
        initial_delay: 初始延迟时间（秒）
        backoff_factor: 退避因子（每次重试延迟时间 = initial_delay * backoff_factor ^ retry_count）
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            delay = initial_delay
            
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exception = e
                    error_msg = str(e).lower()
                    
                    # 判断是否为需要重试的错误
                    retryable = any(keyword in error_msg for keyword in [
                        '503',  # Service Unavailable
                        '429',  # Too Many Requests
                        '500',  # Internal Server Error
                        'overloaded',
                        'temporarily unavailable',
                        'rate limit',
                        'timeout',
                        'connection error',
                    ])
                    
                    # 如果不是可重试的错误，或者已经重试到最大次数，直接抛出异常
                    if not retryable or attempt == max_retries:
                        raise
                    
                    # 指数退避等待
                    print(f"⚠️  遇到临时错误，{delay:.1f} 秒後重試 (嘗試 {attempt + 1}/{max_retries + 1}): {type(e).__name__}")
                    time.sleep(delay)
                    delay *= backoff_factor
            
            # 如果所有重试都失败了，抛出最后一个异常
            if last_exception:
                raise last_exception
        return wrapper
    return decorator


@dataclass
class GeminiClient:
    api_key: Optional[str]
    model: str

    @classmethod
    def from_config(cls, cfg: AppConfig) -> "GeminiClient":
        return cls(api_key=cfg.gemini_api_key, model=cfg.model)

    def _client(self) -> OpenAI:
        if not self.api_key:
            raise GeminiUnavailable(
                "Gemini API key not configured. Set GEMINI_API_KEY or config.yaml."
            )
        return OpenAI(
            api_key=self.api_key,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        )

    def _read_audio_b64_and_format(self, audio_path: Path) -> tuple[str, str]:
        data = audio_path.read_bytes()
        b64 = base64.b64encode(data).decode("utf-8")
        fmt = audio_path.suffix.lower().lstrip(".") or "mp3"
        return b64, fmt

    @retry_on_error(max_retries=5, initial_delay=2.0, backoff_factor=2.0)
    def _call_api_with_retry(self, messages, model=None):
        """内部方法，用于包装 API 调用并自动重试"""
        client = self._client()
        return client.chat.completions.create(
            model=model or self.model,
            messages=messages,
        )

    def transcribe(
        self,
        audio_path: Path | str,
        diarize: bool = True,
        language_hint: Optional[str] = None,
    ) -> Tuple[str, str]:
        """
        Returns (raw_transcript, diarized_transcript). If diarize=False, both entries are the same.
        """
        prompt = "Transcribe this audio"
        if language_hint:
            prompt += f" in {language_hint}"

        with tempfile.TemporaryDirectory() as tmp:
            parts = split_for_transcription(audio_path, tmp)
            texts = []
            for i, part in enumerate(parts, 1):
                print(f"Transcribing part {i}/{len(parts)}")
                texts.append(self._transcribe_part(part, prompt))
        raw_text = "\n".join(t for t in texts if t)

        # Without this check the model would invent minutes for an empty transcript
        if not raw_text:
            raise RuntimeError("Transcription returned no text")

        if not diarize:
            return raw_text, raw_text

        # Diarization as a second pass over the raw transcript
        dia_prompt = (
            "Diarize the following transcript. Group sentences by speaker changes and "
            "label as 'Speaker 1:', 'Speaker 2:' etc. Return only the diarized transcript.\n\n"
            f"Transcript:\n{raw_text}"
        )
        dia_messages = [{"role": "user", "content": dia_prompt}]
        choice = self._call_api_with_retry(dia_messages).choices[0]
        if choice.finish_reason == "length":
            print("⚠️  逐字稿過長，無法標示說話人，改用未標示的版本")
            return raw_text, raw_text
        diarized_text = (choice.message.content or raw_text).strip()
        return raw_text, diarized_text

    def _transcribe_part(self, audio_path: Path, prompt: str) -> str:
        b64, fmt = self._read_audio_b64_and_format(audio_path)
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "input_audio", "input_audio": {"data": b64, "format": fmt}},
                ],
            }
        ]

        choice = self._call_api_with_retry(messages).choices[0]
        if choice.finish_reason == "length":
            print("⚠️  此段逐字稿超過模型輸出上限，內容可能不完整")
        return (choice.message.content or "").strip()

    def summarize_to_minutes(self, transcript: str, rule_text: str) -> str:
        prompt = (
            "You are a meeting minutes assistant. Given a transcript and formatting rules, "
            "produce a clean, concise meeting minutes markdown. Follow the rules strictly.\n\n"
            f"Rules (markdown):\n{rule_text}\n\n"
            f"Transcript:\n{transcript}"
        )
        messages = [{"role": "user", "content": prompt}]
        resp = self._call_api_with_retry(messages)
        return (getattr(resp.choices[0].message, "content", "") or "").strip()
