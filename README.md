# Gemini-Meet-Assist 會議記錄整理系統

本系統提供一套完整的解決方案，用於自動化會議記錄的生成。它不僅能將影片轉換為音檔、進行逐字稿轉錄與聲紋辨識，還能根據預設規則自動整理會議記錄。此外，系統還包含一個基於 Flask 的網頁服務，支援用戶上傳影片、管理用戶，並與 Telegram 進行深度整合，提供便捷的通知與檔案上傳功能。

## 核心功能

- **長會議支援**： 音檔會自動切成 20 分鐘一段轉錄，再合併成一份逐字稿。
- **影片轉音檔**： 將影片文件 (如 MP4) 轉換為 MP3 音檔，使用 `ffmpeg` 進行高效處理。
- **音檔轉錄與聲紋辨識**： 透過 Gemini API 將 MP3 音檔轉錄為逐字稿，並區分不同發言者。
- **會議記錄生成**： 根據 `rule.md` 中定義的規則，利用 Gemini API 將逐字稿整理成結構化的會議記錄。
- **網頁服務**： 提供用戶友好的網頁介面，支援用戶註冊、登入、影片上傳與處理進度查詢。
- **Telegram 整合**： 整合 Telegram Web App，只要用戶註冊過，或是在 IP 白名單內，不須登入，即可透過 Telegram Bot 開啟 Web App 來上傳會議影片，完成後自動通過 Telegram Bot 發送會議記錄。

## 需求

- Python 3.10+
- `ffmpeg`
- **設定 Gemini API Key**: Google AI Studio 生成
- **設定 Telegram Bot Token**: Bot Father 生成
- **資料庫**： 系統使用 SQLite 儲存用戶資料。
- **IP 白名單**： 編輯 `ip_whitelist.json` 配置允許訪問的 IP 地址。
- **會議記錄規則**： 編輯 `rule.md` 定義會議記錄的整理規則。

## 部署與使用

### 1. 環境準備

1. **安裝依賴**：
   ```bash
   pip install -r requirements.txt
   ```
2. **配置 `ffmpeg`**： 確保 `ffmpeg` 已安裝並可在系統 PATH 中找到。
3. **配置 API Key**：
   - 複製 `config.yaml.example` 為 `config.yaml`。
   - 編輯 `config.yaml`，填寫你的 Gemini API Key 及 Telegram Bot Token。
4. **配置 IP 白名單**：
   - 複製 `ip_whitelist.json.example` 為 `ip_whitelist.json`，添加允許註冊與使用 Telegram 頁面的 IP 地址。
   - **沒有這個檔案或清單為空時，不限制任何 IP。**
   - 服務前方有反向代理 (如 nginx) 時，必須在 `config.yaml` 設定 `trusted_proxy_count`，否則白名單會拒絕所有人。設定後可以打開 `/api/ip-info` 確認顯示的是自己的 IP。
5. **配置會議記錄規則**：
   - 編輯 `rule.md`，定義會議記錄的整理規則。

### 2. 啟動服務

- **啟動網頁服務**：
  ```bash
  python service.py
  ```
  或使用 `start.bat` (Windows) 啟動。

### 3. 功能使用

#### 3.1 網頁介面

1. **註冊 / 登入**： 訪問網頁服務，進行用戶註冊與登入，並對註冊介面做白名單管控。
2. **上傳影片**： 登入後，透過上傳介面提交影片文件。
3. **查看結果**： 系統處理完成後，結果將透過 Telegram Bot 發送給綁定的用戶。

#### 3.2 Telegram Web App

1. **訪問 `/telegram` 頁面**： 在 Telegram 應用中打開本系統的 `/telegram` 頁面。此頁面無需登入，系統會先驗證 Telegram 的簽章確認身分，再檢查 IP 白名單或 Chat ID 是否已註冊。
2. **綁定 Chat ID**： 頁面會顯示你的 Telegram 用戶名、Chat ID 和源 IP。
3. **上傳檔案**： 透過 Telegram Web App 頁面上傳影片，系統將自動處理並將結果發送至你的 Telegram。

## 產出

所有處理完成的檔案將儲存在 `output/` 目錄下，並以 `{uid}_{timestamp}` 格式的資料夾進行分類：

```
output/
  └── {uid}_{timestamp}/
      ├── {uid}_{timestamp}.mp3              # 音檔
      ├── {uid}_{timestamp}.mp4              # 原始影片(或保留原檔名)
      ├── {uid}_{timestamp}-逐字稿.txt      # 逐字稿
      └── {uid}_{timestamp}-會議記錄.md      # 會議記錄
```

- **uid**: 用戶識別碼
- **timestamp**: 時間戳記 (格式：YYYY\_MM\_DD\_HH\_MM\_SS)

## 備註

- 若未安裝 `ffmpeg` 或未設定 API Key，系統將提示錯誤。
- 實際轉錄與摘要需可用的網路與 Gemini 服務。
- 確保 `rule.md` 檔案存在於專案根目錄，以便會議記錄生成模組使用。

## 安全性

- `config.yaml`、`users.db`、`secret_key.txt` 與 `ip_whitelist.json` 含有敏感資訊，請勿公開。`secret_key.txt` 會在首次啟動時自動產生，刪除後所有人需要重新登入。
- 對外開放時請放在反向代理後方並使用 HTTPS，同時在代理限制上傳大小與登入頻率，本服務沒有內建這些限制。
- 會議內容會傳送到 Gemini API 與 Telegram，請先確認符合您的保密要求。

## 開發

```bash
pip install -r requirements.txt pytest ruff
ruff check .
pytest
```

測試使用假的 Gemini 與 Telegram，不需要 API Key，但需要 `ffmpeg`。

## 授權

[MIT](LICENSE)
