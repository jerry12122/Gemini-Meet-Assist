import base64
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from meeting import audio, gemini_client
from meeting.config import DEFAULT_MODEL, load_config
from meeting.pipeline import process


@pytest.fixture
def gemini(monkeypatch):
    """OpenAI 相容的假伺服器；replies 依序回覆 (內容, finish_reason)"""
    requests, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            text, reason = replies.pop(0)
            data = json.dumps({
                "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                "choices": [{"index": 0, "finish_reason": reason, "message": {"role": "assistant", "content": text}}],
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = gemini_client.OpenAI
    monkeypatch.setattr(gemini_client, "OpenAI",
                        lambda api_key, base_url: real(api_key=api_key, base_url=f"http://127.0.0.1:{server.server_port}/"))
    yield requests, replies
    server.shutdown()
    server.server_close()


@pytest.fixture
def media(tmp_path):
    """5 秒、含畫面與聲音的影片"""
    path = tmp_path / "會議.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=5:size=64x64:rate=5",
                    "-f", "lavfi", "-i", "sine=duration=5", "-shortest", str(path)], check=True, capture_output=True)
    (tmp_path / "rule.md").write_text("規則", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("gemini_api_key: k\n", encoding="utf-8")
    return path


def test_long_audio_is_sent_in_order(gemini, media, tmp_path, monkeypatch):
    requests, replies = gemini
    monkeypatch.setattr(audio, "SEGMENT_SECONDS", 2)
    replies += [("一", "stop"), ("二", "stop"), ("三", "stop"), ("Speaker 1: 一二三", "stop"), ("# 記錄", "stop")]

    outs = process(media, tmp_path)

    assert outs["transcript"].read_text(encoding="utf-8") == "Speaker 1: 一二三"
    assert outs["minutes"].read_text(encoding="utf-8") == "# 記錄"
    assert {r["model"] for r in requests} == {DEFAULT_MODEL}
    parts = [r["messages"][0]["content"][1]["input_audio"] for r in requests[:3]]
    assert all(p["format"] == "mp3" and len(base64.b64decode(p["data"])) > 1000 for p in parts)
    assert "一\n二\n三" in requests[3]["messages"][0]["content"]


def test_segment_fits_request_limit():
    # 64 kbps，base64 後增加三分之一，須低於 20 MB
    assert audio.SEGMENT_SECONDS * 64_000 / 8 * 4 / 3 < 20_000_000


def test_truncated_diarization_keeps_full_transcript(gemini, media, tmp_path):
    _, replies = gemini
    replies += [("完整內容", "stop"), ("Speaker 1: 完", "length"), ("# 記錄", "stop")]
    outs = process(media, tmp_path)
    assert outs["transcript"].read_text(encoding="utf-8") == "完整內容"


def test_empty_transcript_is_an_error(gemini, media, tmp_path):
    requests, replies = gemini
    replies += [("", "stop")]
    with pytest.raises(RuntimeError, match="no text"):
        process(media, tmp_path)
    assert len(requests) == 1


def test_config(tmp_path):
    assert load_config(tmp_path).trusted_proxy_count == 0
    (tmp_path / "config.yaml").write_text("trusted_proxy_count: 1\nmodel: m\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert (cfg.trusted_proxy_count, cfg.model) == (1, "m")
