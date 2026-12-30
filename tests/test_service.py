import hashlib
import hmac
import io
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode

import pytest
import requests
from werkzeug.middleware.proxy_fix import ProxyFix

import service

OUTSIDE = {"REMOTE_ADDR": "203.0.113.9"}
INSIDE = {"REMOTE_ADDR": "192.0.2.1"}


class SyncThread:
    """讓背景工作在請求中直接執行完"""

    def __init__(self, target, args):
        self.run = lambda: target(*args)

    def start(self):
        self.run()


@pytest.fixture
def telegram(monkeypatch):
    """記錄送往 Telegram 的內容，並模擬 4096 字上限"""
    sent = []

    class Response:
        text = ""

        def __init__(self, status_code):
            self.status_code = status_code

    def post(url, json=None, data=None, files=None, timeout=None):
        assert timeout
        body = json or data
        text = body.get("text") or body.get("caption")
        sent.append((body["chat_id"], text))
        return Response(200 if len(text) <= 4096 else 400)

    monkeypatch.setattr(service.requests, "post", post)
    return sent


@pytest.fixture
def client(tmp_path, monkeypatch, telegram):
    monkeypatch.setattr(service, "DB_PATH", tmp_path / "users.db")
    monkeypatch.setattr(service, "UPLOAD_FOLDER", tmp_path / "uploads")
    monkeypatch.setattr(service, "OUTPUT_BASE_DIR", tmp_path / "output")
    monkeypatch.setattr(service, "IP_WHITELIST_PATH", tmp_path / "ip_whitelist.json")
    monkeypatch.setattr(service.threading, "Thread", SyncThread)
    service.UPLOAD_FOLDER.mkdir()
    service.IP_WHITELIST_PATH.write_text('{"registration_whitelist": ["192.0.2.1", "127.0.0.1"]}')
    service.init_db()
    return service.app.test_client()


@pytest.fixture
def pipeline(monkeypatch):
    def process(video_file, base_dir, diarize):
        video = Path(video_file)
        assert video.exists()
        outs = {"minutes": video.with_name("m.md"), "transcript": video.with_name("t.txt")}
        outs["minutes"].write_text("\n".join(f"第{i}項" for i in range(3000)), encoding="utf-8")
        outs["transcript"].write_text("逐字稿", encoding="utf-8")
        return outs

    monkeypatch.setattr(service, "process", process)


def init_data(user_id=12345, username="ming", age=0, token="123:test-token"):
    fields = {
        "auth_date": str(int(time.time()) - age),
        "query_id": "q",
        "user": json.dumps({"id": user_id, "first_name": "小明", "username": username}, ensure_ascii=False),
    }
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def tg_upload(client, data, env=INSIDE, name="會議.MP4"):
    return client.post(
        "/api/telegram/upload",
        data={"file": (io.BytesIO(b"x"), name), "chat_id": "999", "uid": "../../evil"},
        headers={"X-Telegram-Init-Data": data},
        environ_base=env,
    )


# --- IP 白名單 ---

def test_whitelist(client):
    assert client.get("/register", environ_base=INSIDE).status_code == 200
    assert client.get("/register", environ_base=OUTSIDE).status_code == 403


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP"])
def test_forged_ip_header_is_ignored(client, header):
    assert client.get("/register", environ_base=OUTSIDE, headers={header: "127.0.0.1"}).status_code == 403


def test_unconfigured_proxy_is_denied(client):
    """忘了設定 trusted_proxy_count 時，代理的 127.0.0.1 不可被當成白名單 IP"""
    env = {"REMOTE_ADDR": "127.0.0.1"}
    assert client.get("/register", environ_base=env).status_code == 200
    assert client.get("/register", environ_base=env, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 403


def test_configured_proxy(client, monkeypatch):
    monkeypatch.setattr(service, "TRUSTED_PROXY_COUNT", 1)
    monkeypatch.setattr(service.app, "wsgi_app", ProxyFix(service.app.wsgi_app, x_for=1))
    env = {"REMOTE_ADDR": "127.0.0.1"}
    get = lambda xff: client.get("/register", environ_base=env, headers={"X-Forwarded-For": xff}).status_code
    assert get("192.0.2.1") == 200
    # 使用者自行加上的位址會排在代理加上的真實位址之前
    assert get("192.0.2.1, 203.0.113.9") == 403


def test_broken_whitelist_denies_everyone(client):
    service.IP_WHITELIST_PATH.write_text("{oops")
    assert client.get("/register", environ_base=INSIDE).status_code == 403


# --- Telegram 身分 ---

def test_telegram_rejects_unproven_identity(client, pipeline):
    good = init_data()
    for bad in ("", "user=%7B%22id%22%3A12345%7D", good.replace("12345", "54321"),
                init_data(token="123:other"), init_data(age=25 * 3600)):
        assert client.post("/api/telegram/verify", headers={"X-Telegram-Init-Data": bad},
                           environ_base=INSIDE).status_code == 403
        assert tg_upload(client, bad).status_code == 403
    assert not list(service.UPLOAD_FOLDER.iterdir())


def test_telegram_needs_whitelist_or_registration(client):
    verify = lambda env: client.post("/api/telegram/verify", headers={"X-Telegram-Init-Data": init_data()},
                                     environ_base=env).status_code
    assert verify(INSIDE) == 200
    assert verify(OUTSIDE) == 403
    service.update_telegram_chat_id(service.register_user("ming", "pw"), "12345")
    assert verify(OUTSIDE) == 200


def test_telegram_upload_uses_signed_identity(client, pipeline, telegram):
    assert tg_upload(client, init_data()).status_code == 200
    assert {chat_id for chat_id, _ in telegram} == {"12345"}
    folder, = service.OUTPUT_BASE_DIR.iterdir()
    assert folder.name.startswith("ming_")
    assert (folder / f"{folder.name}.mp4").exists()


# --- 處理結果 ---

def test_long_minutes_are_split(client, pipeline, telegram):
    tg_upload(client, init_data())
    texts = [text for _, text in telegram]
    assert all(len(t) <= 4096 for t in texts)
    joined = "\n".join(texts)
    assert re.findall(r"第(\d+)項", joined) == [str(i) for i in range(3000)]
    assert texts[-1] == "📄 逐字稿"


def test_split_message():
    assert service.split_message("短") == ["短"]
    assert service.split_message("a" * 25, 10) == ["a" * 10, "a" * 10, "a" * 5]
    assert service.split_message("aaa\nbbb\nccc", 8) == ["aaa\nbbb", "ccc"]


def test_failure_notifies_user_and_cleans_up(client, telegram, monkeypatch):
    def broken(**kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(service, "process", broken)
    tg_upload(client, init_data())
    assert "處理失敗" in telegram[-1][1]
    assert "secret detail" not in telegram[-1][1]
    assert not list(service.UPLOAD_FOLDER.iterdir())


def test_output_folder_stays_inside_and_is_unique(client):
    names = ["../../evil", "..", "a/b\\c", "小明", "小明", "小明"]
    folders = [service.create_output_folder(n) for n in names]
    assert len(set(folders)) == len(names)
    assert all(f.resolve().parent == service.OUTPUT_BASE_DIR.resolve() for f in folders)
    assert folders[3].name.startswith("小明_")


def test_telegram_error_does_not_leak_token(monkeypatch, capsys):
    def fail(url, **kwargs):
        raise requests.ConnectionError(f"cannot reach {url}")

    monkeypatch.setattr(service.requests, "post", fail)
    assert service.send_telegram_message("1", "hi") is False
    assert "test-token" not in capsys.readouterr().out


# --- 帳號 ---

def test_password_hash_and_legacy_upgrade(client):
    token = service.register_user("new", "pw")
    assert service.login_user("new", "pw") == token
    assert service.login_user("new", "bad") is None

    conn = service.get_db()
    conn.execute("INSERT INTO users (uid, password_hash, token) VALUES (?, ?, ?)",
                 ("old", hashlib.sha256(b"pw").hexdigest(), "old-token"))
    conn.commit()
    stored = lambda: conn.execute("SELECT password_hash FROM users WHERE uid = 'old'").fetchone()[0]

    assert service.login_user("old", "bad") is None
    assert service.is_legacy_hash(stored())
    assert service.login_user("old", "pw") == "old-token"
    assert not service.is_legacy_hash(stored())
    assert service.login_user("old", "pw") == "old-token"
    assert service.login_user("old", "bad") is None
    conn.close()


def test_web_upload(client, pipeline, telegram):
    upload = lambda: client.post("/api/upload", data={"file": (io.BytesIO(b"x"), "a.mp3")})
    assert upload().status_code == 401
    form = {"uid": "ming", "password": "pw", "confirm_password": "pw"}
    assert client.post("/register", data=form, environ_base=INSIDE).status_code == 302
    assert client.get("/upload").status_code == 200
    assert client.post("/api/telegram", json={"chat_id": 777}).status_code == 200
    assert upload().status_code == 200
    assert {chat_id for chat_id, _ in telegram} == {"777"}


def test_secret_key_is_kept(tmp_path):
    path = tmp_path / "key"
    key = service.load_secret_key(path)
    assert len(key) == 64
    assert service.load_secret_key(path) == key
