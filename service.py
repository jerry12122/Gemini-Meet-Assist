#!/usr/bin/env python3
"""
Flask web service for meeting minutes processing
- User registration and login
- Video upload and processing
- Telegram bot integration
"""

import json
import hashlib
import hmac
import re
import secrets
import shutil
import threading
import time
from itertools import count
from pathlib import Path
from typing import Optional, Dict
from datetime import datetime
from urllib.parse import parse_qsl

import sqlite3
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
import requests

# Import existing modules
from meeting.pipeline import process
from meeting.config import load_config


def load_secret_key(path: Path) -> str:
    """讀取 session 簽章金鑰，首次啟動時建立；固定金鑰才不會在重啟後登出所有人"""
    try:
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(secrets.token_hex(32), encoding='utf-8')
    except FileExistsError:
        pass
    key = path.read_text(encoding='utf-8').strip()
    if not key:
        raise RuntimeError(f"{path} 是空的，請刪除後重新啟動")
    return key


# Flask app
app = Flask(__name__)
app.secret_key = load_secret_key(Path("secret_key.txt"))
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'


@app.before_request
def before_request():
    """記錄請求來源"""
    print(f"Request from IP: {request.remote_addr}, User-Agent: {request.headers.get('User-Agent', '')[:50]}...")

# Configuration
UPLOAD_FOLDER = Path("uploads")
ALLOWED_EXTENSIONS = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.m4v', 
                      '.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.wma', '.opus', '.m4b'}
DB_PATH = Path("users.db")

# Load configuration from config.yaml
config = load_config(Path.cwd())
TELEGRAM_BOT_TOKEN = config.telegram_bot_token
TRUSTED_PROXY_COUNT = config.trusted_proxy_count
if TRUSTED_PROXY_COUNT > 0:
    # 只採信自己的代理所加上的位址，使用者自行填寫的部分會被忽略
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUSTED_PROXY_COUNT)
OUTPUT_BASE_DIR = Path("output")
IP_WHITELIST_PATH = Path("ip_whitelist.json")
# Telegram 頁面開啟後可用的時間，需涵蓋上傳大檔所需的時間
INIT_DATA_MAX_AGE = 24 * 60 * 60
# 上限為 4096 字，保留空間給以兩個字計算的 emoji
TELEGRAM_MESSAGE_LIMIT = 4000
TELEGRAM_TIMEOUT = 60


def is_ip_allowed() -> bool:
    """檢查目前請求的 IP 是否在白名單中"""
    if not IP_WHITELIST_PATH.exists():
        return True
    try:
        whitelist = json.loads(IP_WHITELIST_PATH.read_text(encoding='utf-8')).get('registration_whitelist', [])
    except (OSError, ValueError, AttributeError) as e:
        # 設定檔寫錯時拒絕存取，不可變成對所有人開放
        print(f"Error loading IP whitelist, denying access: {e}")
        return False

    # 如果白名單為空，不限制任何 IP
    if not whitelist:
        return True

    if TRUSTED_PROXY_COUNT == 0 and 'X-Forwarded-For' in request.headers:
        # 此時看到的是代理的 IP（常為 127.0.0.1），不能用來比對白名單
        print("X-Forwarded-For received but trusted_proxy_count is 0, denying access. "
              "Set trusted_proxy_count in config.yaml if the service is behind a proxy.")
        return False

    return request.remote_addr in whitelist


def verify_init_data(init_data: str) -> Optional[Dict]:
    """
    驗證 Telegram Web App 的 initData 簽章，返回使用者資料；驗證失敗返回 None
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    """
    if not TELEGRAM_BOT_TOKEN:
        return None

    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = fields.pop('hash', '')
    check_string = '\n'.join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b'WebAppData', TELEGRAM_BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash.encode(), received_hash.encode()):
        return None

    try:
        if time.time() - int(fields['auth_date']) > INIT_DATA_MAX_AGE:
            return None
        user = json.loads(fields['user'])
        return {'chat_id': str(user['id']), 'uid': user.get('username') or user['first_name']}
    except (KeyError, TypeError, ValueError):
        return None


def is_chat_id_registered(chat_id: str) -> bool:
    """检查 chat_id 是否已注册"""
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT uid FROM users WHERE telegram_chat_id = ?', (chat_id,))
        result = cursor.fetchone()
        return result is not None
    finally:
        conn.close()


def verify_telegram_access() -> tuple[Optional[Dict], str]:
    """
    驗證 Telegram 訪問權限
    返回 (使用者資料, 錯誤消息)，未通過時使用者資料為 None
    身分必須由 Telegram 簽章證明，並且 IP 在白名單中或 chat_id 已註冊
    """
    user = verify_init_data(request.headers.get('X-Telegram-Init-Data', ''))
    if not user:
        return None, "無法確認 Telegram 身分，請從 Telegram 重新開啟此頁面"

    if is_chat_id_registered(user['chat_id']) or is_ip_allowed():
        return user, ""

    return None, "chat_id 未註冊、IP 不在白名單中"

# Initialize upload folder and output directory
UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
OUTPUT_BASE_DIR.mkdir(parents=True, exist_ok=True)


def init_db():
    """Initialize SQLite database for users"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            uid TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
            token TEXT UNIQUE NOT NULL,
            telegram_chat_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()


def get_db():
    """Get database connection"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def verify_password(password: str, password_hash: str) -> bool:
    """驗證密碼，相容舊版未加鹽的 SHA256"""
    if is_legacy_hash(password_hash):
        legacy = hashlib.sha256(password.encode('utf-8')).hexdigest()
        return hmac.compare_digest(legacy, password_hash)
    return check_password_hash(password_hash, password)


def is_legacy_hash(password_hash: str) -> bool:
    return re.fullmatch(r'[0-9a-f]{64}', password_hash) is not None


def generate_token() -> str:
    """Generate a permanent token"""
    return secrets.token_urlsafe(32)


def allowed_file(filename: str) -> bool:
    """Check if file extension is allowed"""
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def register_user(uid: str, password: str) -> Optional[str]:
    """
    Register a new user
    Returns token on success, None on failure
    """
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # Check if user already exists
        cursor.execute('SELECT uid FROM users WHERE uid = ?', (uid,))
        if cursor.fetchone():
            return None
        
        # Create new user
        password_hash = generate_password_hash(password)
        token = generate_token()
        
        cursor.execute(
            'INSERT INTO users (uid, password_hash, token) VALUES (?, ?, ?)',
            (uid, password_hash, token)
        )
        conn.commit()
        return token
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def login_user(uid: str, password: str) -> Optional[str]:
    """
    Login user with uid and password
    Returns token on success, None on failure
    """
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT password_hash, token FROM users WHERE uid = ?', (uid,))
        user = cursor.fetchone()
        
        if not user:
            return None
        
        password_hash = user['password_hash']
        token = user['token']
        
        # Verify password
        if not verify_password(password, password_hash):
            return None

        if is_legacy_hash(password_hash):
            cursor.execute(
                'UPDATE users SET password_hash = ? WHERE uid = ?',
                (generate_password_hash(password), uid)
            )
            conn.commit()

        return token
    finally:
        conn.close()


def get_user_by_token(token: str) -> Optional[Dict]:
    """Get user information by token"""
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT * FROM users WHERE token = ?', (token,))
        user = cursor.fetchone()
        
        if user:
            return dict(user)
        return None
    finally:
        conn.close()


def update_telegram_chat_id(token: str, chat_id: str):
    """Update user's Telegram chat ID"""
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        cursor.execute(
            'UPDATE users SET telegram_chat_id = ? WHERE token = ?',
            (chat_id, token)
        )
        conn.commit()
    finally:
        conn.close()


def send_telegram_message(chat_id: str, message: str, document_path: Optional[Path] = None) -> bool:
    """Send message or document to Telegram user"""
    if not TELEGRAM_BOT_TOKEN:
        return False

    base_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
    try:
        if document_path:
            with open(document_path, 'rb') as f:
                response = requests.post(
                    f"{base_url}/sendDocument",
                    files={'document': f},
                    data={'chat_id': chat_id, 'caption': message},
                    timeout=TELEGRAM_TIMEOUT
                )
        else:
            response = requests.post(
                f"{base_url}/sendMessage",
                json={'chat_id': chat_id, 'text': message},
                timeout=TELEGRAM_TIMEOUT
            )
    except requests.RequestException as e:
        # 例外訊息中的網址含有 Bot Token，不可寫入日誌
        print(f"Failed to send Telegram message: {type(e).__name__}")
        return False

    if response.status_code != 200:
        print(f"Telegram rejected the message: {response.status_code} {response.text[:200]}")
    return response.status_code == 200


def split_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """將長訊息分成多則，盡量在換行處分段"""
    parts = []
    while len(text) > limit:
        cut = text.rfind('\n', 1, limit + 1)
        if cut == -1:
            cut = limit
        parts.append(text[:cut])
        text = text[cut:].lstrip('\n')
    if text.strip():
        parts.append(text)
    return parts


def create_output_folder(uid: str) -> Path:
    """建立 uid_timestamp 格式的輸出資料夾，同名時加上數字後綴"""
    # uid 由使用者提供，只保留文字、數字、底線與連字號，避免跳出 output 目錄
    safe_uid = re.sub(r'[^\w-]+', '_', uid)[:64]
    base = f"{safe_uid}_{datetime.now().strftime('%Y_%m_%d_%H_%M_%S')}"
    for i in count():
        folder = OUTPUT_BASE_DIR / (f"{base}_{i}" if i else base)
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue


def save_upload(file) -> Path:
    """以隨機檔名儲存上傳的檔案，避免同時上傳的同名檔案互相覆蓋"""
    path = UPLOAD_FOLDER / f"{secrets.token_hex(16)}{Path(file.filename).suffix.lower()}"
    file.save(path)
    return path


def process_video_async(video_path: Path, uid: str, telegram_chat_id: Optional[str], original_name: str):
    """Process video in background thread"""
    def notify(message: str, document_path: Optional[Path] = None):
        if telegram_chat_id:
            send_telegram_message(telegram_chat_id, message, document_path)

    try:
        notify(
            "✅ 已收到您的影片處理請求！\n\n"
            f"用戶: {uid}\n"
            f"文件名: {original_name[:200]}\n\n"
            "⏳ 正在處理中，請稍候..."
        )

        print(f"Processing video: {video_path}")
        output_folder = create_output_folder(uid)
        new_video_path = output_folder / f"{output_folder.name}{video_path.suffix}"
        shutil.move(video_path, new_video_path)

        # Run pipeline
        result = process(
            video_file=new_video_path,
            base_dir=Path.cwd(),
            diarize=True
        )

        notify(
            "📝 會議記錄已完成！\n\n"
            f"用戶: {uid}\n"
            f"時間: {output_folder.name}\n"
            + "─" * 20
        )
        minutes_content = result['minutes'].read_text(encoding='utf-8')
        for part in split_message(f"📄 會議記錄\n\n{minutes_content}"):
            notify(part)
        notify("📄 逐字稿", result['transcript'])

        print(f"Processing completed: {output_folder}")

    except Exception as e:
        print(f"Error processing video: {e}")
        notify(f"❌ 處理失敗，請稍後再試或聯絡管理員。\n\n文件名: {original_name[:200]}")
    finally:
        video_path.unlink(missing_ok=True)


# Flask Routes

@app.route('/')
def index():
    """Redirect to login if not authenticated"""
    if 'token' in session:
        return redirect(url_for('upload'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    """Login page"""
    if request.method == 'POST':
        uid = request.form.get('uid')
        password = request.form.get('password')
        
        if not uid or not password:
            return render_template('login.html', error='請填寫所有欄位')
        
        token = login_user(uid, password)
        
        if token:
            session['token'] = token
            return redirect(url_for('upload'))
        else:
            return render_template('login.html', error='登入失敗：用戶名或密碼錯誤')
    
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    """Register page with IP whitelist check"""
    if not is_ip_allowed():
        return jsonify({'success': False, 'error': '您的 IP 地址不在允許列表中'}), 403

    if request.method == 'POST':
        uid = request.form.get('uid')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        
        if not uid or not password:
            return render_template('register.html', error='請填寫所有欄位')
        
        if password != confirm_password:
            return render_template('register.html', error='密碼不一致')
        
        token = register_user(uid, password)
        
        if token:
            session['token'] = token
            return redirect(url_for('upload'))
        else:
            return render_template('register.html', error='註冊失敗：用戶名已存在')
    
    return render_template('register.html')


@app.route('/logout')
def logout():
    """Logout and clear session"""
    session.pop('token', None)
    return redirect(url_for('login'))


@app.route('/upload')
def upload():
    """Upload page"""
    if 'token' not in session:
        return redirect(url_for('login'))
    
    user = get_user_by_token(session['token'])
    if not user:
        session.pop('token', None)
        return redirect(url_for('login'))
    
    return render_template('upload.html', uid=user['uid'], telegram_chat_id=user.get('telegram_chat_id') or '')


@app.route('/api/upload', methods=['POST'])
def upload_file():
    """Handle file upload"""
    if 'token' not in session:
        return jsonify({'success': False, 'error': '未登入'}), 401

    user = get_user_by_token(session['token'])
    if not user:
        return jsonify({'success': False, 'error': '登入已失效，請重新登入'}), 401

    if 'file' not in request.files:
        return jsonify({'success': False, 'error': '沒有選擇文件'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'error': '文件名為空'}), 400
    
    if not allowed_file(file.filename):
        return jsonify({'success': False, 'error': '不支援的文件格式'}), 400
    
    # Save file
    filepath = save_upload(file)
    
    # Process video in background
    threading.Thread(
        target=process_video_async,
        args=(filepath, user['uid'], user['telegram_chat_id'], file.filename)
    ).start()
    
    return jsonify({'success': True, 'message': '文件上傳成功，正在處理中...'})


@app.route('/api/telegram', methods=['POST'])
def update_telegram():
    """Update Telegram chat ID"""
    if 'token' not in session:
        return jsonify({'success': False, 'error': '未登入'}), 401
    
    data = request.get_json() or {}
    chat_id = data.get('chat_id')
    
    if not chat_id:
        return jsonify({'success': False, 'error': '請提供 chat_id'}), 400
    
    update_telegram_chat_id(session['token'], str(chat_id))
    return jsonify({'success': True, 'message': 'Telegram chat ID 已更新'})


@app.route('/telegram')
def telegram_upload():
    """Telegram Web App upload page (no login required)"""
    return render_template('telegram.html')


@app.route('/api/telegram/verify', methods=['POST'])
def telegram_verify():
    """Verify Telegram Web App access"""
    user, error = verify_telegram_access()
    if not user:
        return jsonify({'success': False, 'error': error}), 403
    return jsonify({'success': True})


@app.route('/api/telegram/upload', methods=['POST'])
def telegram_upload_file():
    """Handle file upload from Telegram Web App"""
    user, error = verify_telegram_access()
    if not user:
        return jsonify({'success': False, 'error': error}), 403

    if 'file' not in request.files:
        return jsonify({'success': False, 'error': '沒有選擇文件'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'error': '文件名為空'}), 400
    
    if not allowed_file(file.filename):
        return jsonify({'success': False, 'error': '不支援的文件格式'}), 400
    
    # Save file
    filepath = save_upload(file)
    
    # Process video in background using chat_id
    threading.Thread(
        target=process_video_async,
        args=(filepath, user['uid'], user['chat_id'], file.filename)
    ).start()
    
    return jsonify({'success': True, 'message': '文件上傳成功，正在處理中...'})


@app.route('/api/ip-info')
def ip_info():
    """顯示服務看到的用戶端 IP，可用來確認 trusted_proxy_count 是否正確"""
    return jsonify({'real_ip': request.remote_addr})


if __name__ == '__main__':
    # Initialize database
    init_db()
    
    # Run Flask app
    app.run(host='0.0.0.0', port=5000, debug=False)

