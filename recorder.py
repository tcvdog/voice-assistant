"""
recorder.py — 麦克风采集 + VAD 语音活动检测
==========================================
从麦克风录制音频，检测到人声时返回音频数据。
支持两种模式：
  - record_until_silence(): 等待人声开始→录制→静音结束→返回音频
  - record_ambient(): 持续监听，每次检测到人声片段就回调
"""

import wave
import time
import struct
import numpy as np
from pathlib import Path

SAMPLE_RATE = 16000      # Whisper 需要 16kHz
CHANNELS = 1
SAMPLE_WIDTH = 2          # 16-bit
FRAME_DURATION_MS = 30    # VAD 帧长度（ms）
FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)

# VAD 参数
VAD_MODE = 3              # 0~3, 越大越敏感。3=最敏感，此处用3配合能量门控
SILENCE_TIMEOUT_MS = 1200 # 连续静音多久算结束
MIN_SPEECH_MS = 300       # 最少说话时长才有效
MAX_RECORD_MS = 20000     # 最长录制时间
ENERGY_THRESHOLD = 300    # RMS 能量门限，低于此不算语音（过滤环境噪音）


class Recorder:
    """麦克风录制器，基于 sounddevice + webrtcvad"""

    def __init__(self, device=None):
        import sounddevice as sd
        self.sd = sd
        self.device = device
        self._list_devices()

    def _list_devices(self):
        """列出可用录音设备，优先选择 USB 摄像头麦克风"""
        import sounddevice as sd
        try:
            devices = sd.query_devices()
            input_devices = [d for d in devices if d['max_input_channels'] > 0]

            # 优先选择 USB 摄像头麦克风（如 HIK Camera）
            for d in input_devices:
                if 'camera' in d['name'].lower() or 'usb audio' in d['name'].lower() or 'hik' in d['name'].lower():
                    self.device = d['index']
                    print(f"🎤 自动选择: [{d['index']}] {d['name']}")
                    return

            # 其次 PulseAudio 默认
            if input_devices:
                default = sd.default.device
                if default and len(default) > 1 and default[1] is not None:
                    self.device = default[1]
                    print(f"🎤 使用默认设备: [{self.device}]")
                else:
                    self.device = input_devices[0]['index']
                    print(f"🎤 使用首个设备: [{self.device}] {input_devices[0]['name']}")
        except Exception:
            pass

    def record_until_silence(self, timeout=30):
        """等待语音开始→录制→语音结束→返回 16kHz PCM bytes
        
        Returns:
            (bytes, float) — (pcm_data, duration_seconds) 或 (None, 0) 超时
        """
        import webrtcvad
        vad = webrtcvad.Vad(VAD_MODE)

        audio_buffer = bytearray()
        speech_started = False
        silence_frames = 0
        total_silence_ms = 0
        total_frames = 0
        max_frames = int(MAX_RECORD_MS / FRAME_DURATION_MS)
        silence_limit = int(SILENCE_TIMEOUT_MS / FRAME_DURATION_MS)
        min_speech_frames = int(MIN_SPEECH_MS / FRAME_DURATION_MS)

        print("🎤 等待语音...（说点什么吧）")

        def callback(indata, frames, time_info, status):
            nonlocal speech_started, silence_frames, total_silence_ms, total_frames
            nonlocal audio_buffer

            if status:
                return

            pcm = indata.copy()
            # 转为 16-bit int
            pcm_int16 = (pcm * 32767).astype(np.int16)
            frame_bytes = pcm_int16.tobytes()

            # RMS 能量检查（过滤环境噪音，如风扇/空调）
            rms = np.sqrt(np.mean(pcm_int16.astype(np.float32) ** 2))

            # VAD 判断 + 能量门控
            is_speech = vad.is_speech(frame_bytes, SAMPLE_RATE) and rms > ENERGY_THRESHOLD

            if is_speech:
                if not speech_started:
                    speech_started = True
                    print("🔴 检测到语音，开始录制...")
                silence_frames = 0
                total_silence_ms = 0
            else:
                if speech_started:
                    silence_frames += 1
                    total_silence_ms += FRAME_DURATION_MS

            if speech_started:
                audio_buffer.extend(frame_bytes)
                total_frames += 1

        stream = self.sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype='float32',
            device=self.device,
            blocksize=FRAME_SIZE,
            callback=callback,
        )

        with stream:
            import sys
            start_time = time.time()
            while True:
                time.sleep(0.05)
                elapsed = time.time() - start_time

                # 超时
                if elapsed > timeout:
                    print("⏰ 等待超时")
                    return None, 0.0

                # 语音开始后静音超时 → 结束
                if speech_started and total_silence_ms >= SILENCE_TIMEOUT_MS:
                    duration = total_frames * FRAME_DURATION_MS / 1000
                    if total_frames >= min_speech_frames:
                        print(f"✅ 录制完成 ({duration:.1f}s)")
                        return bytes(audio_buffer), duration
                    else:
                        print(f"⏳ 语音太短 ({duration:.1f}s)，继续等待...")
                        speech_started = False
                        silence_frames = 0
                        total_silence_ms = 0
                        audio_buffer = bytearray()
                        total_frames = 0

                # 超长录制强制结束
                if speech_started and total_frames >= max_frames:
                    duration = total_frames * FRAME_DURATION_MS / 1000
                    print(f"⚠️ 达到最大录制时长 ({duration:.1f}s)")
                    return bytes(audio_buffer), duration

    def save_wav(self, pcm_data: bytes, filepath: str):
        """将 PCM 数据保存为 WAV 文件"""
        with wave.open(filepath, 'wb') as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(SAMPLE_WIDTH)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm_data)
        return filepath


def main():
    """测试录音功能"""
    import sys
    r = Recorder()
    print("录音测试 — 说话后自动停止")
    pcm, dur = r.record_until_silence(timeout=15)
    if pcm:
        out = "/tmp/test_recording.wav"
        r.save_wav(pcm, out)
        print(f"已保存: {out} ({dur:.1f}s)")


if __name__ == "__main__":
    main()
