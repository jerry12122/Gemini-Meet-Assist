# 會議記錄 Web Service

這是一個基於 Flask 的網頁服務，提供用戶註冊、登入、影片上傳和會議記錄自動處理功能。

## 功能特色

1. **用戶註冊與登入系統**
   - 需要輸入 UID 進行註冊
   - 登入後 token 永久有效
   - 密碼使用加鹽的 scrypt 雜湊存儲
   - 使用 SQLite 資料庫存儲用戶數據

2. **影片上傳與處理**
   - 現代化的拖放上傳 UI
   - 支援多種影片格式 (MP4, AVI, MOV, MKV 等)
   - 支援多種音訊格式 (MP3, WAV, M4A 等)
   - 自動執行 pipeline 處理

3. **Telegram Bot 整合**
   - 處理完成後自動發送會議記錄
   - 支援發送會議記錄和逐字稿文件

## 安裝步驟

### 1. 安裝依賴套件

```bash
pip install -r requirements.txt
```

### 2. 設定 Telegram Bot

1. 前往 [@BotFather](https://t.me/botfather) 創建一個新的 Telegram Bot
2. 獲取 Bot Token
3. 設置環境變數：

```bash
# Windows PowerShell
$env:TELEGRAM_BOT_TOKEN="your_bot_token_here"

# Linux/Mac
export TELEGRAM_BOT_TOKEN="your_bot_token_here"
```

### 3. 獲取用戶的 Chat ID

用戶可以通過以下方式獲取他們的 Chat ID：

1. 在 Telegram 中搜尋 `@userinfobot`
2. 發送任何訊息給這個 bot
3. 它會回覆您的 Chat ID

## 運行服務

```bash
python service.py
```

服務將在 `http://localhost:5000` 上運行。

## 使用方式

### 1. 註冊帳號

1. 訪問 `http://localhost:5000/register`
2. 輸入 UID（用戶ID）
3. 設定密碼
4. 完成註冊後自動登入

### 2. 登入

1. 訪問 `http://localhost:5000/login`
2. 輸入 UID 和密碼
3. 登入成功後進入上傳頁面

### 3. 上傳並處理影片

1. 在登入後的頁面中，點擊或拖放影片文件到上傳區域
2. 系統會自動開始處理影片
3. 處理完成後，會議記錄會通過 Telegram 發送給用戶

## API 端點

### POST /api/upload

上傳影片文件

- 需要登入（session token）
- Content-Type: multipart/form-data
- 參數：`file` (影片文件)

**回應範例：**
```json
{
  "success": true,
  "message": "文件上傳成功，正在處理中..."
}
```

### POST /api/telegram

更新用戶的 Telegram Chat ID

- 需要登入（session token）
- Content-Type: application/json
- 參數：`chat_id` (Telegram Chat ID)

**請求範例：**
```json
{
  "chat_id": "123456789"
}
```

**回應範例：**
```json
{
  "success": true,
  "message": "Telegram chat ID 已更新"
}
```

## 目錄結構

```
.
├── service.py              # Flask web 服務主程式
├── templates/              # HTML 模板
│   ├── base.html          # 基礎模板
│   ├── login.html         # 登入頁面
│   ├── register.html      # 註冊頁面
│   └── upload.html        # 上傳頁面
├── uploads/                # 上傳的影片文件
├── output/                 # 處理後的輸出文件
├── users.db                # SQLite 用戶資料庫
└── requirements.txt        # Python 依賴套件
```

## 數據庫結構

### users 表

| 欄位 | 類型 | 說明 |
|------|------|------|
| uid | TEXT PRIMARY KEY | 用戶ID |
| password_hash | TEXT | 密碼雜湊值 (scrypt；舊的 SHA256 會在登入時自動更新) |
| token | TEXT UNIQUE | 永久有效令牌 |
| telegram_chat_id | TEXT | Telegram Chat ID |
| created_at | TIMESTAMP | 創建時間 |

## 安全性考量

1. **密碼加密**：密碼使用加鹽的 scrypt 雜湊存儲，舊版的 SHA256 會在下次登入時自動更新
2. **Session 管理**：使用 Flask session 管理用戶登入狀態，簽章金鑰存放在 `secret_key.txt`
3. **Token 永久有效**：用戶登入後 token 永久有效，無需重新登入
4. **文件驗證**：只接受特定格式的影片和音訊文件
5. **Telegram 身分**：驗證 `initData` 的簽章，不採信頁面自行填寫的 chat_id
6. **IP 白名單**：預設不採信 `X-Forwarded-For`，使用反向代理時需設定 `trusted_proxy_count`

## 注意事項

1. 確保已安裝 `ffmpeg` 以便進行影片格式轉換
2. 確保已配置 Gemini API Key（在 `config.yaml` 或環境變數中）
3. 確保已配置 Telegram Bot Token（在環境變數中）
4. 處理大檔案時可能需要較長時間，請耐心等待

## 故障排除

### 無法上傳文件

- 確認文件格式是否支援
- 確認文件大小是否在合理範圍內
- 檢查服務器日誌以獲取詳細錯誤信息

### Telegram 未收到訊息

- 確認已設定 `TELEGRAM_BOT_TOKEN` 環境變數
- 確認用戶的 `chat_id` 是否正確
- 確認 bot 已發送訊息給用戶（用戶需要先啟動與 bot 的對話）

### Pipeline 處理失敗

- 確認 `config.yaml` 中的 Gemini API Key 是否有效
- 確認 `rule.md` 文件是否存在
- 檢查服務器日誌以獲取詳細錯誤信息

