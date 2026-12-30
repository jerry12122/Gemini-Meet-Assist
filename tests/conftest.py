import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# service.py 匯入時會在工作目錄讀取設定並建立資料夾，因此先切換到暫存目錄
os.chdir(tempfile.mkdtemp(prefix="gemini-meet-assist-test-"))
os.environ["TELEGRAM_BOT_TOKEN"] = "123:test-token"
os.environ.pop("GEMINI_API_KEY", None)
