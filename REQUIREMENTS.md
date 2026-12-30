# 會議記錄整理系統 - 完整需求文件

## 一、核心功能模組

### 1.1 視頻轉音檔模組
- **功能：** 將視頻文件（video file）轉換為 MP3 音檔格式
- **實現方式：** 使用 `ffmpeg` 進行轉換
- **輸出：** `{影片檔名}.mp3`

### 1.2 音檔轉錄與聲紋辨識模組
- **功能：** 將 MP3 音檔透過 Gemini API 處理
- **任務：**
  - 轉錄為逐字稿
  - 進行聲紋辨識，區分不同的發言者
- **輸出：** `{影片檔名}-逐字稿.txt`

### 1.3 逐字稿整理與會議記錄生成模組
- **功能：** 將逐字稿整理為一份完整的會議記錄
- **規則來源：** 遵循 `rule.md` 檔案中定義的規則
- **實現方式：** 透過 Gemini API 完成
- **輸出：** `{影片檔名}-會議記錄.md`

### 1.4 執行與配置
- **執行方式：** 程式將被打包成一個可執行的應用程式
- **檔案讀取：** 啟動應用程式後，自動讀取當前目錄下的檔案，包括影片檔案與 `rule.md`
- **API Key 配置：** 程式會讀取當前目錄下的 `config.yaml` 檔案，以獲取所需的 API Key

## 二、網頁服務系統 (service.py)

### 2.1 基本架構
- **框架：** Flask
- **主要功能：** 提供網頁服務介面，支援用戶上傳影片並處理

### 2.2 用戶管理系統

#### 2.2.1 註冊功能
- **輸入：** uid（用戶識別碼）
- **密碼驗證：** 使用加鹽的 scrypt 雜湊
- **資料庫：** 使用 SQLite 儲存
- **Token 管理：** 登入後 token 永久有效

#### 2.2.2 登入功能
- **驗證方式：** uid + 密碼
- **Token 機制：** 登入後分配永久有效的 token
- **密碼驗證：** 比對 scrypt 雜湊，舊的 SHA256 在登入成功後自動更新

### 2.3 影片上傳與處理流程

#### 2.3.1 上傳介面
- **權限：** 需登入後才能使用
- **功能：** 提供影片上傳 UI
- **支援格式：** 支援常見的影片與音訊格式

#### 2.3.2 處理流程
1. 用戶上傳影片檔案
2. 執行上述 1.1-1.3 的核心處理 pipeline
3. 生成會議記錄與逐字稿
4. 透過 Telegram Bot 傳送結果給用戶

#### 2.3.3 Telegram 整合
- **Telegram Chat ID 綁定：** 用戶可設定 Telegram chat_id
- **自動通知：** 處理完成後自動傳送會議記錄與逐字稿
- **傳送內容：**
  - 會議記錄（以文字訊息傳送）
  - 逐字稿（以檔案傳送）

## 三、Telegram Web App 整合

### 3.1 Telegram 頁面功能

#### 3.1.1 頁面規格
- **路徑：** `/telegram`
- **權限：** 進入該頁不需要註冊與登入
- **JavaScript 庫：** 使用 `https://telegram.org/js/telegram-web-app.js` 獲取 chat_id

#### 3.1.2 用戶資訊顯示
頁面需顯示以下資訊：
- **用戶名：** Telegram 用戶名（username）
- **Chat ID：** 透過 Telegram Web App JS 獲取的 chat_id
- **源 IP：** 用戶的真實 IP 地址

### 3.2 訪問驗證機制

#### 3.2.1 雙重驗證
系統需要進行以下兩項確認：
1. **IP 白名單驗證：** 檢查用戶 IP 是否在白名單中
2. **Chat ID 驗證：** 確認該 chat_id 是否已在系統中註冊

#### 3.2.2 驗證規則
- **身分：** chat_id 必須來自 Telegram 簽章的 `initData`，簽章無效或超過 24 小時一律拒絕
- **OR 邏輯：** 身分確認後，IP 白名單與 chat_id 驗證，**任意一個通過即可執行**
- **白名單配置：** IP 白名單儲存在 `ip_whitelist.json` 檔案中
- **驗證觸發時機：**
  - 頁面載入時驗證權限
  - 上傳檔案時再次驗證

### 3.3 檔案上傳功能

#### 3.3.1 上傳介面
- **功能：** 提供檔案上傳表單
- **支援格式：** 與網頁服務系統相同的檔案格式
- **上傳方式：** 透過 Telegram Web App 頁面上傳

#### 3.3.2 處理流程
1. 驗證用戶權限（IP 白名單或 chat_id）
2. 接收檔案並儲存
3. 執行處理 pipeline
4. 透過 Telegram Bot 傳送結果給用戶（使用 chat_id）

## 四、輸出檔案規格

### 4.1 檔案結構
處理完成後，產出以下檔案：
```
output/
  └── {uid}_{timestamp}/
      ├── {uid}_{timestamp}.mp3              # 音檔
      ├── {uid}_{timestamp}.mp4              # 原始影片（或保留原檔名）
      ├── {uid}_{timestamp}-逐字稿.txt      # 逐字稿
      └── {uid}_{timestamp}-會議記錄.md      # 會議記錄
```

### 4.2 命名規則
- **目錄名稱：** `{uid}_{timestamp}` 格式
  - uid: 用戶識別碼
  - timestamp: 時間戳記（格式：YYYY_MM_DD_HH_MM_SS）
- **檔案命名：** 統一使用上述 timestamp 格式命名

## 五、系統架構圖

```
用戶端
  ├── Web Browser → Flask Service (service.py)
  │     ├── 註冊/登入
  │     ├── 影片上傳
  │     └── 查看結果
  │
  └── Telegram Web App → /telegram 頁面
        ├── Chat ID 驗證
        ├── IP 白名單驗證
        ├── 影片上傳
        └── 接收 Telegram 通知
            │
            └── Telegram Bot → 傳送會議記錄

後端處理
  ├── Pipeline Processing
  │     ├── 視頻轉音檔 (ffmpeg)
  │     ├── 音檔轉錄 (Gemini API)
  │     ├── 聲紋辨識 (Gemini API)
  │     └── 生成會議記錄 (Gemini API + rule.md)
  │
  └── 儲存
        ├── SQLite (用戶資料)
        └── output/ (處理結果)
```

## 六、技術規格

### 6.1 依賴項目
- Python
- Flask
- SQLite
- ffmpeg
- Gemini API
- Telegram Bot API

### 6.2 配置檔案
- `config.yaml` - API Key 配置
- `rule.md` - 會議記錄整理規則
- `ip_whitelist.json` - IP 白名單配置

### 6.3 資料庫結構
```sql
CREATE TABLE users (
    uid TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    telegram_chat_id TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
```

## 七、安全機制

### 7.1 密碼安全
- 使用加鹽的 scrypt 雜湊密碼
- 不會以明文方式儲存密碼

### 7.2 訪問控制
- 註冊需要 IP 白名單驗證
- Telegram Web App 需要 IP 白名單或 chat_id 驗證
- 上傳功能需要登入或通過 Telegram 驗證

### 7.3 IP 追蹤
- 系統記錄用戶的真實 IP 地址
- 只在設定 `trusted_proxy_count` 後才採信 X-Forwarded-For
- 用於白名單驗證和安全性檢查

