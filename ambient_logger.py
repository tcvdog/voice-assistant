"""
ambient_logger.py — 统一语音记录器（持续监听 + 唤醒对话）
=======================================================
默认模式：持续监听环境，有人说话就转文字，保存文件 + WAV音频。
唤醒词 "助手"：触发 Hermes 对话回复 + TTS。

记录文件结构：
  logs/
  ├── ambient_YYYY-MM-DD.log        # 纯文本日志（按天）
  ├── ambient_YYYY-MM-DD.jsonl      # JSON 结构化日志
  └── audio/
      ├── seg_HHMMSS_0.wav          # 每个语音片段
      └── seg_HHMMSS_1.wav          # 命名: seg_时间_序号.wav
"""

import os
import re
import sys
import time
import json
import wave
import threading
from datetime import datetime
from pathlib import Path

import numpy as np

from zhconv import convert as zh2simple

from recorder import Recorder, SAMPLE_RATE, FRAME_DURATION_MS, FRAME_SIZE, ENERGY_THRESHOLD
from transcriber import Transcriber
from voice_memory import VoiceMemory

# ─── 唤醒词 ─────────────────────────────────────
WAKE_WORDS = ["助手", "hello助手", "hey助手", "语音助手", "小助手"]


class UnifiedLogger:
    """统一语音记录器（持续记录 + 唤醒对话）"""

    def __init__(self, log_dir="logs", model_size="base", show_live=True,
                 wake_words=None, enable_hermes=True):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        (self.log_dir / "audio").mkdir(exist_ok=True)
        self.show_live = show_live
        self.wake_words = wake_words or WAKE_WORDS
        self.enable_hermes = enable_hermes

        self._running = False
        self._thread = None

        self.recorder = Recorder()
        self.transcriber = Transcriber(model_size=model_size)
        self.voice_memory = VoiceMemory()
        self._hermes_agent = None
        self._init_hermes()

        print(f"📂 日志: {self.log_dir.resolve()}")
        print(f"🎤 唤醒词: {', '.join(self.wake_words)}")

    def _init_hermes(self):
        """初始化 Hermes（需要时再用）"""
        if not self.enable_hermes:
            print("🔧 模式: 纯记录（Hermes 已禁用）")
            return
        try:
            import yaml
            sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))
            from run_agent import AIAgent

            config_path = os.path.expanduser("~/.hermes/config.yaml")
            hermes_config = {}
            if os.path.exists(config_path):
                with open(config_path) as f:
                    hermes_config = yaml.safe_load(f) or {}
            model_cfg = hermes_config.get("model", {})
            provider = model_cfg.get("provider", "deepseek")
            model = model_cfg.get("default", "deepseek-chat")

            self._hermes_agent = AIAgent(
                provider=provider,
                model=model,
                quiet_mode=True,
                max_iterations=10,
                save_trajectories=False,
            )
            print(f"🤖 Hermes 就绪 ({provider}/{model})")
        except Exception as e:
            print(f"⚠️ Hermes 未加载: {e}")
            self._hermes_agent = None

    def start(self):
        """开始持续监听"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()
        print("🟢 持续记录中...说「助手」唤醒对话")

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
        if self._hermes_agent:
            try:
                self._hermes_agent.cleanup()
            except Exception:
                pass
        print("🔴 已停止")

    # ─── 核心监听循环 ────────────────────────

    def _monitor_loop(self):
        import webrtcvad
        vad = webrtcvad.Vad(3)  # 最敏感，用能量门控过滤噪音
        sd = self.recorder.sd

        audio_buffer = bytearray()
        speech_started = False
        silence_frames = 0
        total_speech_frames = 0
        SILENCE_LIMIT = int(1500 / FRAME_DURATION_MS)   # 1.5s 静音结束
        MIN_SPEECH_FRAMES = int(400 / FRAME_DURATION_MS) # 最少0.4s
        MAX_FRAMES = int(20000 / FRAME_DURATION_MS)      # 最长20s
        segment_count = 0

        def callback(indata, frames, time_info, status):
            nonlocal speech_started, silence_frames, total_speech_frames
            nonlocal audio_buffer, segment_count

            if status:
                return

            pcm = (indata * 32767).astype(np.int16)
            frame_bytes = pcm.tobytes()
            rms = float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2)))
            is_speech = vad.is_speech(frame_bytes, SAMPLE_RATE) and rms > ENERGY_THRESHOLD

            if is_speech:
                if not speech_started:
                    speech_started = True
                silence_frames = 0
                audio_buffer.extend(frame_bytes)
                total_speech_frames += 1
            else:
                if speech_started:
                    silence_frames += 1
                    audio_buffer.extend(frame_bytes)

            if speech_started and (
                silence_frames >= SILENCE_LIMIT or total_speech_frames >= MAX_FRAMES
            ):
                if total_speech_frames >= MIN_SPEECH_FRAMES:
                    self._process_segment(bytes(audio_buffer), segment_count)
                    segment_count += 1
                speech_started = False
                silence_frames = 0
                total_speech_frames = 0
                audio_buffer = bytearray()

        stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype='float32',
            device=self.recorder.device, blocksize=FRAME_SIZE,
            callback=callback,
        )

        with stream:
            try:
                while self._running:
                    time.sleep(0.1)
            except KeyboardInterrupt:
                pass

    # ─── 处理一段语音 ────────────────────────

    def _process_segment(self, pcm_bytes: bytes, seg_num: int):
        try:
            now = datetime.now()
            timestamp = now.strftime("%H:%M:%S")
            date_str = now.strftime("%Y-%m-%d")

            print(f"\n📝 转录中...", flush=True)
            text = self.transcriber.transcribe_pcm(pcm_bytes)
            text = zh2simple(text, 'zh-hans')
            if not text.strip():
                return

            duration = round(len(pcm_bytes) / SAMPLE_RATE / 2, 1)

            # ── 保存 WAV 音频 ──
            wav_path = self.log_dir / "audio" / f"seg_{now.strftime('%H%M%S')}_{seg_num}.wav"
            with wave.open(str(wav_path), 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm_bytes)

            # ── 保存文本日志 ──
            log_file = self.log_dir / f"ambient_{date_str}.log"
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] ({duration:.1f}s) {text}\n")

            # ── 保存 JSON 日志 ──
            entry = {
                "timestamp": now.isoformat(), "time": timestamp,
                "text": text, "duration_s": duration,
                "seg_num": seg_num, "wav": str(wav_path),
            }
            json_file = self.log_dir / f"ambient_{date_str}.jsonl"
            with open(json_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

            # ── 保存到记忆系统（给显示窗口用） ──
            self.voice_memory.save(
                user_text=text,
                assistant_text="（环境录音）",
                tags=["环境"],
                context=f"环境监听 {date_str}",
            )

            # ── 实时显示 ──
            if self.show_live:
                print(f"🟢 [{timestamp}] ({duration:.1f}s) {text}")
                print(f"   📄 {wav_path.name}")

            # ── 检查唤醒词 ──
            self._check_wake_word(text, pcm_bytes)

        except Exception as e:
            print(f"\n❌ 错误: {e}")

    # ─── 唤醒词检测 ──────────────────────────

    def _check_wake_word(self, text: str, pcm_bytes: bytes):
        """检查唤醒词，触发 Hermes 对话"""
        text_lower = text.strip().lower()
        for ww in self.wake_words:
            if ww.lower() in text_lower:
                print(f"\n🔔 唤醒词「{ww}」触发！")
                self._do_wake_response(text, pcm_bytes)
                return

    def _do_wake_response(self, text: str, pcm_bytes: bytes):
        """唤醒后：用 Hermes 回复 + TTS"""
        if not self._hermes_agent:
            print("⚠️ Hermes 未就绪，无法回复")
            return

        try:
            from speaker import Speaker
            speaker = Speaker()

            print("🤖 Hermes 思考中...", end=" ", flush=True)
            result = self._hermes_agent.run_conversation(
                user_message=text,
                system_message=(
                    "你是桌面语音助手。回复要口语化、简洁，适合 TTS 朗读。"
                    "不要用 Markdown，用自然段落。"
                ),
            )
            reply = result.get("final_response", "")
            reply = re.sub(r'```[\s\S]*?```', '', reply)
            reply = re.sub(r'[*_~`#>|\[\]\(\)]', '', reply)
            reply = re.sub(r'\n+', '，', reply).strip()

            print(f"✅ {reply[:60]}...")
            speaker.say(reply)

            # 保存这次唤醒对话到记忆
            self.voice_memory.save(
                user_text=text,
                assistant_text=reply,
                tags=["唤醒对话", "环境"],
                context="唤醒词触发对话",
            )

        except Exception as e:
            print(f"\n❌ 回复失败: {e}")


def main():
    import signal

    logger = UnifiedLogger(
        log_dir=os.path.join(os.path.dirname(__file__), "logs"),
        model_size=os.environ.get("WHISPER_MODEL", "base"),
        show_live=True,
        enable_hermes=os.environ.get("HERMES_ENABLED", "1") == "1",
    )

    def handle_sigint(sig, frame):
        print("\n⏹️  停止中...")
        logger.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sigint)

    logger.start()
    try:
        while logger._running:
            time.sleep(0.5)
    except KeyboardInterrupt:
        logger.stop()


if __name__ == "__main__":
    main()
