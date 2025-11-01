#!/usr/bin/env python3
"""
Flask web service for meeting minutes processing
- User registration and login
- Video upload and processing
- Telegram bot integration
"""

import os
import json
import hashlib
import secrets
import threading
from pathlib import Path
from typing import Optional, Dict
from datetime import datetime

import sqlite3
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, g
from werkzeug.utils import secure_filename
import requests

# Import existing modules
from meeting.pipeline import process
from meeting.config import load_config
from meeting.gemini_client import GeminiClient


# Flask app
app = Flask(__name__)
app.secret_key = secrets.token_hex(32)


def get_real_ip():
    """
    获取真实的客户端 IP 地址
    优先检查 X-Forwarded-For 头，然后是 X-Real-IP，最后是直接连接
    """
    # 检查 X-Forwarded-For 头（可能包含多个 IP，取第一个）
    forwarded_for = request.headers.get('X-Forwarded-For')
    if forwarded_for:
        # X-Forwarded-For 可能包含多个 IP，用逗号分隔，取第一个
        real_ip = forwarded_for.split(',')[0].strip()
        if real_ip and real_ip.lower() != 'unknown':
            return real_ip
    
    # 检查 X-Real-IP 头
    real_ip = request.headers.get('X-Real-IP')
    if real_ip and real_ip.lower() != 'unknown':
        return real_ip
    
    # 检查 X-Forwarded-Proto 头（用于 HTTPS 检测）
    forwarded_proto = request.headers.get('X-Forwarded-Proto')
    if forwarded_proto:
        g.forwarded_proto = forwarded_proto
    
    # 检查 X-Forwarded-Host 头
    forwarded_host = request.headers.get('X-Forwarded-Host')
    if forwarded_host:
        g.forwarded_host = forwarded_host
    
    # 最后使用直接连接的 IP
    return request.remote_addr


@app.before_request
def before_request():
    """在每个请求之前执行，设置真实的客户端 IP"""
    g.real_ip = get_real_ip()
    g.user_agent = request.headers.get('User-Agent', '')
    
    # 记录请求信息（可选）
    print(f"Request from IP: {g.real_ip}, User-Agent: {g.user_agent[:50]}...")

# Configuration
UPLOAD_FOLDER = Path("uploads")
ALLOWED_EXTENSIONS = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.m4v', 
                      '.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.wma', '.opus', '.m4b'}
DB_PATH = Path("users.db")

# Load configuration from config.yaml
config = load_config(Path.cwd())
TELEGRAM_BOT_TOKEN = config.telegram_bot_token
OUTPUT_BASE_DIR = Path("output")
IP_WHITELIST_PATH = Path("ip_whitelist.json")


def load_ip_whitelist() -> list:
    """加载 IP 白名单"""
    try:
        if IP_WHITELIST_PATH.exists():
            with open(IP_WHITELIST_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data.get('registration_whitelist', [])
    except Exception as e:
        print(f"Error loading IP whitelist: {e}")
    return []


def is_ip_allowed(ip: str) -> bool:
    """检查 IP 是否在白名单中"""
    whitelist = load_ip_whitelist()
    
    # 如果白名单为空，不限制任何 IP
    if not whitelist:
        return True
    
    # 检查 IP 是否在白名单中
    return ip in whitelist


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


def verify_telegram_access(ip: str, chat_id: Optional[str]) -> tuple[bool, str]:
    """
    验证 Telegram 访问权限
    返回 (是否通过, 错误消息)
    IP 白名单和 chat_id 验证任意一个通过即可
    """
    if chat_id:
        if is_chat_id_registered(chat_id):
            return True, "chat_id 验证通过"
    
    if is_ip_allowed(ip):
        return True, "IP 白名单验证通过"
    
    error_msg = []
    if chat_id:
        error_msg.append("chat_id 未註冊")
    error_msg.append("IP 不在白名單中")
    
    return False, "、".join(error_msg)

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


def hash_password(password: str) -> str:
    """Hash password using SHA256"""
    return hashlib.sha256(password.encode('utf-8')).hexdigest()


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
        password_hash = hash_password(password)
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
        if hash_password(password) == password_hash:
            return token
        
        return None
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


def get_user_by_chat_id(chat_id: str) -> Optional[Dict]:
    """Get user information by Telegram chat ID"""
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT * FROM users WHERE telegram_chat_id = ?', (chat_id,))
        user = cursor.fetchone()
        
        if user:
            return dict(user)
        return None
    finally:
        conn.close()


def send_telegram_message(chat_id: str, message: str, document_path: Optional[Path] = None) -> bool:
    """Send message or document to Telegram user"""
    if not TELEGRAM_BOT_TOKEN:
        return False
    
    if document_path:
        # Send document
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
        with open(document_path, 'rb') as f:
            files = {'document': f}
            data = {'chat_id': chat_id, 'caption': message}
            response = requests.post(url, files=files, data=data)
            return response.status_code == 200
    else:
        # Send text message
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        data = {'chat_id': chat_id, 'text': message}
        response = requests.post(url, json=data)
        return response.status_code == 200


def process_video_async(video_path: Path, token: str = None, chat_id: str = None,uid: str = None):
    """Process video in background thread"""
    try:
        import shutil
        
        # Get user info
        if token:
            user = get_user_by_token(token)
        elif chat_id and uid:
            user = {'uid': uid, 'telegram_chat_id': chat_id}
        else:
            return
        
        if not user:
            return
        
        uid = user['uid']
        telegram_chat_id = user.get('telegram_chat_id') or chat_id
        
        # Send notification when task is received
        if telegram_chat_id:
            try:
                message = f"✅ 已收到您的影片處理請求！\n\n"
                message += f"用戶: {uid}\n"
                message += f"文件名: {video_path.name}\n\n"
                message += f"⏳ 正在處理中，請稍候..."
                send_telegram_message(telegram_chat_id, message)
            except Exception as e:
                print(f"Failed to send notification: {e}")
        
        # Process video using existing pipeline
        print(f"Processing video: {video_path}")
        
        # Create output folder with uid_timestamp format
        timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
        folder_name = f"{uid}_{timestamp}"
        output_folder = OUTPUT_BASE_DIR / folder_name
        output_folder.mkdir(parents=True, exist_ok=True)
        
        # Copy video to output folder with uid_timestamp format
        new_filename = f"{uid}_{timestamp}{video_path.suffix}"
        new_video_path = output_folder / new_filename
        shutil.copy2(video_path, new_video_path)
        
        # Run pipeline
        result = process(
            video_file=new_video_path,
            base_dir=Path.cwd(),
            diarize=True
        )
        
        # Delete temporary upload file
        try:
            video_path.unlink()
        except Exception as e:
            print(f"Warning: Failed to delete uploaded file: {e}")
        
        # Send to Telegram if chat_id is set
        if telegram_chat_id:
            try:
                # Send completion notification
                message = f"📝 會議記錄已完成！\n\n"
                message += f"用戶: {uid}\n"
                message += f"時間: {folder_name}\n"
                message += "─" * 20 + "\n\n"
                send_telegram_message(telegram_chat_id, message)
                
                # Read and send meeting minutes content (not file)
                if result['minutes'].exists():
                    minutes_content = result['minutes'].read_text(encoding='utf-8')
                    send_telegram_message(
                        telegram_chat_id,
                        f"📄 會議記錄\n\n{minutes_content}"
                    )
                else:
                    send_telegram_message(telegram_chat_id, "⚠️ 會議記錄文件未找到")
                
                # Send transcript as file
                if result['transcript'].exists():
                    send_telegram_message(
                        telegram_chat_id,
                        "📄 逐字稿",
                        document_path=result['transcript']
                    )
                else:
                    send_telegram_message(telegram_chat_id, "⚠️ 逐字稿文件未找到")
                
            except Exception as e:
                print(f"Failed to send Telegram message: {e}")
        
        print(f"Processing completed: {video_path}")
        
    except Exception as e:
        print(f"Error processing video: {e}")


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
        # 检查 IP 是否在白名单中
    real_ip = g.get('real_ip', get_real_ip())
    if not is_ip_allowed(real_ip):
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
    
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': '沒有選擇文件'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'error': '文件名為空'}), 400
    
    if not allowed_file(file.filename):
        return jsonify({'success': False, 'error': '不支援的文件格式'}), 400
    
    # Save file
    filename = secure_filename(file.filename)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{timestamp}_{filename}"
    filepath = UPLOAD_FOLDER / filename
    file.save(filepath)
    
    # Process video in background
    threading.Thread(
        target=process_video_async,
        args=(filepath, session['token'])
    ).start()
    
    return jsonify({'success': True, 'message': '文件上傳成功，正在處理中...'})


@app.route('/api/telegram', methods=['POST'])
def update_telegram():
    """Update Telegram chat ID"""
    if 'token' not in session:
        return jsonify({'success': False, 'error': '未登入'}), 401
    
    data = request.get_json()
    chat_id = data.get('chat_id')
    
    if not chat_id:
        return jsonify({'success': False, 'error': '請提供 chat_id'}), 400
    
    update_telegram_chat_id(session['token'], chat_id)
    return jsonify({'success': True, 'message': 'Telegram chat ID 已更新'})


@app.route('/telegram')
def telegram_upload():
    """Telegram Web App upload page (no login required)"""
    return render_template('telegram.html')


@app.route('/api/telegram/verify', methods=['POST'])
def telegram_verify():
    """Verify Telegram Web App access"""
    data = request.get_json()
    chat_id = data.get('chat_id')
    
    real_ip = g.real_ip
    allowed, message = verify_telegram_access(real_ip, chat_id)
    
    if allowed:
        return jsonify({
            'success': True,
            'message': message
        })
    else:
        return jsonify({
            'success': False,
            'error': message
        }), 403


@app.route('/api/telegram/upload', methods=['POST'])
def telegram_upload_file():
    """Handle file upload from Telegram Web App"""
    data = request.form
    chat_id = data.get('chat_id')
    uid = data.get('uid')
    
    # Verify access
    real_ip = g.real_ip
    allowed, message = verify_telegram_access(real_ip, chat_id)
    
    if not allowed:
        return jsonify({
            'success': False,
            'error': message
        }), 403
    
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': '沒有選擇文件'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'success': False, 'error': '文件名為空'}), 400
    
    if not allowed_file(file.filename):
        return jsonify({'success': False, 'error': '不支援的文件格式'}), 400
    
    # Save file
    filename = secure_filename(file.filename)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{timestamp}_{filename}"
    filepath = UPLOAD_FOLDER / filename
    file.save(filepath)
    
    # Process video in background using chat_id
    threading.Thread(
        target=process_video_async,
        args=(filepath, None, chat_id, uid)
    ).start()
    
    return jsonify({'success': True, 'message': '文件上傳成功，正在處理中...'})


@app.route('/api/ip-info')
def ip_info():
    """显示客户端 IP 信息（用于测试 X-Forwarded-For 中间件）"""
    ip_info = {
        'real_ip': g.real_ip,
        'remote_addr': request.remote_addr,
        'user_agent': g.user_agent,
        'headers': {
            'X-Forwarded-For': request.headers.get('X-Forwarded-For'),
            'X-Real-IP': request.headers.get('X-Real-IP'),
            'X-Forwarded-Proto': getattr(g, 'forwarded_proto', None),
            'X-Forwarded-Host': getattr(g, 'forwarded_host', None),
        }
    }
    return jsonify(ip_info)


if __name__ == '__main__':
    # Initialize database
    init_db()
    
    # Run Flask app
    app.run(host='0.0.0.0', port=5000, debug=False)

