"""
transcriber.py — 语音识别模块（faster-whisper）
===============================================
将 PCM/WAV 音频转写为文字。使用 faster-whisper，本地运行无需 API。
"""

import os
import tempfile
from pathlib import Path

# 模型配置
MODEL_SIZE = "base"       # tiny/base/small/medium/large-v3
# tiny ~1GB VRAM, base ~1GB, small ~2GB, medium ~5GB, large-v3 ~10GB
DEVICE = "auto"           # "cuda", "cpu", "auto"
COMPUTE_TYPE = "auto"     # "float16", "int8_float16", "auto"
LANGUAGE = "zh"           # 自动检测用 None


class Transcriber:
    """语音转文字"""

    def __init__(self, model_size=MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model = None
        print(f"📥 加载 Whisper 模型 ({model_size})...", end=" ", flush=True)

    def _load_model(self):
        """延迟加载模型"""
        if self._model is not None:
            return
        # 强制 CPU，防止 CUDA/oneDNN 报错
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")
        os.environ.setdefault("OMP_NUM_THREADS", "4")
        from faster_whisper import WhisperModel
        self._model = WhisperModel(
            self.model_size,
            device="cpu",
            compute_type="int8",
            cpu_threads=4,
            num_workers=1,
            local_files_only=True,
            download_root=os.path.expanduser("~/.cache/whisper"),
        )
        print("✅")

    def transcribe_pcm(self, pcm_bytes: bytes) -> str:
        """转录 PCM 16kHz 16-bit 音频数据
        
        Args:
            pcm_bytes: 原始 PCM int16 字节数据
        Returns:
            识别文本
        """
        self._load_model()
        
        # faster-whisper 可以直接处理 numpy array
        import numpy as np
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        
        segments, info = self._model.transcribe(
            audio,
            language=LANGUAGE,
            beam_size=5,
            vad_filter=True,           # 自动过滤静音
            vad_parameters=dict(
                threshold=0.5,
                min_speech_duration_ms=200,
                max_speech_duration_s=30,
                min_silence_duration_ms=500,
            ),
        )
        
        text_parts = []
        for seg in segments:
            text_parts.append(seg.text.strip())
        
        return "，".join(text_parts)

    def transcribe_wav(self, wav_path: str) -> str:
        """转录 WAV 文件"""
        self._load_model()
        import numpy as np
        
        segments, info = self._model.transcribe(
            wav_path,
            language=LANGUAGE,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(
                threshold=0.5,
                min_speech_duration_ms=200,
                max_speech_duration_s=30,
                min_silence_duration_ms=500,
            ),
        )
        
        text_parts = []
        for seg in segments:
            text_parts.append(seg.text.strip())
        
        return "，".join(text_parts)

    def transcribe_with_timestamps(self, pcm_bytes: bytes):
        """转录并返回带时间戳的分段结果
        
        Returns:
            list of {start, end, text}
        """
        self._load_model()
        import numpy as np
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        
        segments, info = self._model.transcribe(
            audio,
            language=LANGUAGE,
            beam_size=5,
            word_timestamps=True,
            vad_filter=True,
        )
        
        result = []
        for seg in segments:
            result.append({
                "start": seg.start,
                "end": seg.end,
                "text": seg.text.strip(),
            })
        
        return result


def main():
    """测试转录功能"""
    import sys
    t = Transcriber(model_size="base")
    
    # 如果传入了 WAV 文件，转录它
    if len(sys.argv) > 1:
        text = t.transcribe_wav(sys.argv[1])
        print(f"\n📝 识别结果: {text}")
    else:
        print("用法: python transcriber.py <wav_file>")


if __name__ == "__main__":
    main()
