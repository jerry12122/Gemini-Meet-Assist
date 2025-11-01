#!/usr/bin/env python3
"""
會議記錄自動化處理主程式
- 自動檢測當前目錄下的影片文件
- 預設啟用說話人辨識
- 輸出到以影片名命名的資料夾
"""

import os
import sys
import time
from pathlib import Path
from typing import Optional, List
import shutil

# 添加 meeting 模組到路徑
sys.path.insert(0, str(Path(__file__).parent))

from meeting.pipeline import process
from meeting.config import load_config
from meeting.gemini_client import GeminiClient


def find_video_files(directory: Path) -> List[Path]:
    """在指定目錄中尋找影片文件"""
    video_extensions = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.m4v'}
    audio_extensions = {'.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.wma', '.opus', '.m4b'}
    video_files = []
    
    for file_path in directory.iterdir():
        if file_path.is_file() and (
            file_path.suffix.lower() in video_extensions or file_path.suffix.lower() in audio_extensions
        ):
            video_files.append(file_path)
    
    return sorted(video_files)




def create_output_folder(video_path: Path) -> Path:
    """創建以影片名命名的輸出資料夾"""
    video_name = video_path.stem
    # 輸出到 output 目錄
    base_output_dir = video_path.parent / "output"
    output_folder = base_output_dir / video_name
    
    # 如果資料夾已存在，添加數字後綴
    counter = 1
    original_folder = output_folder
    while output_folder.exists():
        output_folder = base_output_dir / f"{video_name}_{counter}"
        counter += 1
    
    output_folder.mkdir(parents=True, exist_ok=True)
    return output_folder


def move_video_to_output(video_path: Path, output_folder: Path) -> Path:
    """將影片移動到輸出資料夾"""
    new_video_path = output_folder / video_path.name
    shutil.move(str(video_path), str(new_video_path))
    return new_video_path


def format_duration(seconds: float) -> str:
    """格式化耗時為可讀格式"""
    if seconds < 60:
        return f"{seconds:.1f} 秒"
    elif seconds < 3600:
        minutes = int(seconds // 60)
        secs = seconds % 60
        return f"{minutes} 分 {secs:.1f} 秒"
    else:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = seconds % 60
        return f"{hours} 小時 {minutes} 分 {secs:.1f} 秒"


def main():
    """主程式入口"""
    print("=== 會議記錄自動化處理程式 ===")
    
    start_time = time.time()  # 記錄總開始時間
    
    # 獲取當前目錄
    current_dir = Path.cwd()
    print(f"工作目錄: {current_dir}")
    
    # 尋找影片文件
    video_files = find_video_files(current_dir)
    
    if not video_files:
        print("❌ 未找到任何影片文件！")
        print("支援的格式: .mp4, .avi, .mov, .mkv, .wmv, .flv, .webm, .m4v")
        return 1
    
    if len(video_files) > 1:
        print(f"找到 {len(video_files)} 個影片文件:")
        for i, video in enumerate(video_files, 1):
            print(f"  {i}. {video.name}")
        print("將處理第一個影片文件...")
    
    # 選擇要處理的影片
    video_path = video_files[0]
    print(f"📹 處理影片: {video_path.name}")
    
    # 創建輸出資料夾
    output_folder = create_output_folder(video_path)
    print(f"📁 輸出資料夾: {output_folder}")
    
    # 將影片移動到輸出資料夾
    new_video_path = move_video_to_output(video_path, output_folder)
    print(f"📦 影片已移動到: {new_video_path}")
    
    # 載入配置
    try:
        config = load_config(current_dir)
        client = GeminiClient.from_config(config)
    except Exception as e:
        print(f"❌ 配置載入失敗: {e}")
        return 1
    
    # 轉換影片為 MP3
    step_start = time.time()
    print("🎵 轉換影片為 MP3...")
    try:
        from meeting.audio import video_to_mp3
        mp3_path = video_to_mp3(new_video_path, output_folder / f"{video_path.stem}.mp3")
        step_duration = time.time() - step_start
        print(f"✅ MP3 已生成: {mp3_path} ({format_duration(step_duration)})")
    except Exception as e:
        print(f"❌ 影片轉換失敗: {e}")
        return 1
    
    
    # 轉錄和說話人辨識
    step_start = time.time()
    print("🎤 開始轉錄和說話人辨識...")
    try:
        raw_transcript, diarized_transcript = client.transcribe(
            mp3_path, 
            diarize=True,  # 預設啟用說話人辨識
        )
        
        step_duration = time.time() - step_start
        
        # 儲存逐字稿
        transcript_path = output_folder / f"{video_path.stem}-逐字稿.txt"
        transcript_path.write_text(diarized_transcript, encoding="utf-8")
        print(f"✅ 逐字稿已生成: {transcript_path} ({format_duration(step_duration)})")
        
    except Exception as e:
        print(f"❌ 轉錄失敗: {e}")
        return 1
    
    # 生成會議記錄
    step_start = time.time()
    print("📝 生成會議記錄...")
    try:
        # 讀取規則文件
        rule_path = current_dir / "rule.md"
        if not rule_path.exists():
            print("⚠️  未找到 rule.md 文件，將使用預設規則")
            rule_text = "請將逐字稿整理成結構化的會議記錄。"
        else:
            rule_text = rule_path.read_text(encoding="utf-8")
        
        # 生成會議記錄
        minutes = client.summarize_to_minutes(diarized_transcript, rule_text)
        
        step_duration = time.time() - step_start
        
        minutes_path = output_folder / f"{video_path.stem}-會議記錄.md"
        minutes_path.write_text(minutes, encoding="utf-8")
        print(f"✅ 會議記錄已生成: {minutes_path} ({format_duration(step_duration)})")
        
    except Exception as e:
        print(f"❌ 會議記錄生成失敗: {e}")
        return 1
    
    # 顯示總耗時
    total_duration = time.time() - start_time
    print("\n🎉 處理完成！")
    print(f"⏱️  總耗時: {format_duration(total_duration)}")
    print(f"📁 所有文件已儲存到: {output_folder}")
    print("生成的文件:")
    print(f"  - {new_video_path.name} (原始影片)")
    print(f"  - {mp3_path.name} (音頻文件)")
    print(f"  - {transcript_path.name} (逐字稿)")
    print(f"  - {minutes_path.name} (會議記錄)")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
