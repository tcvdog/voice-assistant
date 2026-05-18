"""
speaker.py — TTS 语音输出模块（edge-tts + PulseAudio）
====================================================
将文字转为语音并通过电脑扬声器播放。
支持：
  - say(): 文字→MP3→播放（异步）
  - play_file(): 直接播放音频文件
  - stop(): 停止当前播放
"""

import os
import re
import asyncio
import subprocess
import threading
import tempfile
from pathlib import Path


# 默认语音
VOICE = "zh-CN-XiaoxiaoNeural"  # 中文女声，温暖自然

# 播放命令
PLAY_CMD = ["paplay", "--raw"]   # PulseAudio 直接播放 PCM


class Speaker:
    """语音合成播报器"""

    def __init__(self, voice=VOICE):
        self.voice = voice
        self._current_process = None
        self._lock = threading.Lock()
        self._loop = None

    def _get_or_create_loop(self):
        """获取或创建事件循环（线程安全）"""
        try:
            return asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop

    def say(self, text: str, voice: str = None):
        """文字转语音并播放（阻塞直到播放完成）"""
        import edge_tts

        v = voice or self.voice
        if not text.strip():
            return

        # 清理文本：去掉特殊标记
        clean = re.sub(r'\{[^}]*\}', '', text)  # 去掉 {字:pinyn} 标记
        clean = re.sub(r'\[p\d+\]', '', clean)  # 去掉 [p1000] 停顿标记

        print(f"🗣️  {clean[:60]}{'...' if len(clean) > 60 else ''}")

        # 用 asyncio 运行 edge-tts
        loop = self._get_or_create_loop()

        async def _do_tts():
            # 合成到临时文件
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                mp3_path = f.name

            try:
                communicate = edge_tts.Communicate(clean, v)
                await communicate.save(mp3_path)

                # 播放 MP3（需要转成 PCM 给 paplay）
                with self._lock:
                    self._current_process = subprocess.Popen(
                        ["paplay", mp3_path],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    self._current_process.wait()
                    self._current_process = None
            finally:
                if os.path.exists(mp3_path):
                    os.unlink(mp3_path)

        loop.run_until_complete(_do_tts())

    def say_async(self, text: str, voice: str = None, callback=None):
        """文字转语音并播放（非阻塞，在后台线程播放）"""
        def _run():
            try:
                self.say(text, voice)
                if callback:
                    callback()
            except Exception as e:
                print(f"❌ TTS 错误: {e}")

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        return t

    def play_file(self, filepath: str):
        """直接播放音频文件"""
        if not os.path.exists(filepath):
            print(f"❌ 文件不存在: {filepath}")
            return

        with self._lock:
            self._current_process = subprocess.Popen(
                ["paplay", filepath],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._current_process.wait()
            self._current_process = None

    def stop(self):
        """停止当前播放"""
        with self._lock:
            if self._current_process and self._current_process.poll() is None:
                self._current_process.terminate()
                try:
                    self._current_process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self._current_process.kill()
                self._current_process = None
                print("⏹️ 播放已停止")

    def list_voices(self):
        """列出可用的中文语音"""
        voices = [
            ("zh-CN-XiaoxiaoNeural", "女声", "温暖自然"),
            ("zh-CN-XiaoyiNeural", "女声", "活泼"),
            ("zh-CN-YunjianNeural", "男声", "激情"),
            ("zh-CN-YunxiNeural", "男声", "阳光"),
            ("zh-CN-YunxiaNeural", "男声", "可爱"),
            ("zh-CN-YunyangNeural", "男声", "专业沉稳"),
        ]
        print("\n可用中文语音：")
        for name, gender, style in voices:
            print(f"  {name} ({gender}, {style})")
        return voices


def main():
    """测试 TTS"""
    import sys

    s = Speaker()
    text = " ".join(sys.argv[1:]) or "你好，我是语音助手。欢迎使用桌面语音助手。"
    s.say(text)


if __name__ == "__main__":
    main()
