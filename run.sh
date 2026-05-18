#!/usr/bin/env bash
# run.sh — 语音助手启动脚本
# 用法:
#   bash run.sh                        # 持续语音记录（默认）
#   bash run.sh ambient                # 同上
#   bash run.sh chat                   # 语音对话模式
#   bash run.sh display                # 语音显示窗口
#   bash run.sh memory <命令>          # 查看/搜索记忆
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# ─── 确认 Whisper 模型存在 ─────────────────────
WHISPER_MODEL="${WHISPER_MODEL:-base}"
MODEL_DIR="$HOME/.cache/whisper/models--Systran--faster-whisper-$WHISPER_MODEL"
if [ ! -d "$MODEL_DIR" ]; then
    echo "📥 下载 Whisper $WHISPER_MODEL 模型..."
    python3 -c "
from faster_whisper import WhisperModel
WhisperModel('$WHISPER_MODEL', device='cpu', compute_type='int8',
             download_root='$HOME/.cache/whisper')
print('✅ 模型下载完成')
"
fi

case "${1:-ambient}" in
    chat|dialog)
        shift 2>/dev/null || true
        echo "🎙️ 语音对话模式..."
        python3 voice_chat.py "$@"
        ;;

    ambient|listen|monitor|record)
        shift 2>/dev/null || true
        echo "🎙️ 持续语音记录（唤醒词「助手」触发对话）..."
        python3 ambient_logger.py "$@"
        ;;

    display|show|window)
        shift 2>/dev/null || true
        echo "🪟 语音显示窗口..."
        python3 voice_display.py "$@"
        ;;

    memory|recall)
        shift 2>/dev/null || true
        python3 voice_memory.py "$@"
        ;;

    test)
        echo "🔊 测试麦克风（说句话）..."
        python3 -c "
from recorder import Recorder
r = Recorder()
pcm, dur = r.record_until_silence(timeout=10)
if pcm:
    out = '/tmp/test_recording.wav'
    r.save_wav(pcm, out)
    print(f'✅ 录音成功: {out} ({dur:.1f}s)')
else:
    print('❌ 没有录到声音')
"
        echo ""
        echo "🔊 测试 TTS 播放..."
        python3 -c "
from speaker import Speaker
s = Speaker()
s.say('测试成功，麦克风和喇叭都正常工作。')
"
        ;;

    help|--help|-h)
        echo "🎙️ 语音助手"
        echo "用法:"
        echo "  bash run.sh                持续记录（默认）"
        echo "  bash run.sh chat           语音对话"
        echo "  bash run.sh display        显示窗口"
        echo "  bash run.sh memory         查看最近记忆"
        echo "  bash run.sh memory search <关键词>"
        echo "  bash run.sh test           测试麦克风/喇叭"
        echo ""
        echo "环境: WHISPER_MODEL=base|small|medium  TTS_VOICE=zh-CN-XiaoxiaoNeural"
        ;;

    *)
        python3 ambient_logger.py "$@"
        ;;
esac
