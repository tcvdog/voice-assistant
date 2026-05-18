# 桌面语音助手

电脑麦克风持续监听环境语音 → Whisper 转文字 → 保存记录 + 实时显示窗口。  
说唤醒词「助手」触发 Hermes Agent 智能对话 + TTS 语音回复。

## 功能

| 功能 | 说明 |
|------|------|
| 持续语音记录 | 麦克风 VAD 检测，有人说话自动转录，保存文本 + WAV 音频 |
| 实时显示窗口 | 桌面右下角小窗口，显示最近 10 句转录文本（始终置顶） |
| 唤醒词对话 | 说「助手」→ 自动调用 Hermes Agent (DeepSeek) → TTS 朗读回复 |
| 记忆系统 | 所有对话自动归档，支持搜索、按日期查看、导出 |
| 每日归档 | 日志按天分文件 `logs/ambient_YYYY-MM-DD.log`，音频存 `logs/audio/` |

## 环境要求

- Linux 桌面环境（X11 + PulseAudio）
- 麦克风（内置或 USB）
- 扬声器
- Python 3.10+

## 安装

```bash
# 克隆
git clone https://github.com/tcvdog/voice-assistant.git
cd voice-assistant

# 安装依赖
pip install faster-whisper edge-tts sounddevice webrtcvad zhconv
```

### 首次使用

Whisper 模型首次运行自动下载（约 1.4GB）：

```bash
python3 -c "
from faster_whisper import WhisperModel
WhisperModel('base', device='cpu', compute_type='int8',
             download_root='~/.cache/whisper')
"
```

如果需要中文字体支持（tkinter 显示窗口），安装文泉驿点阵字体：

```bash
sudo apt-get install xfonts-wqy
```

### 接入 Hermes Agent（可选）

唤醒词对话需要 [Hermes Agent](https://hermes-agent.nousresearch.com)，配置好后会自动读取 `~/.hermes/config.yaml` 和 `~/.hermes/.env`。  
不配 Hermes 也能纯记录，只是唤醒词不会回复。

## 使用

```bash
# 持续语音记录（默认模式，唤醒词「助手」触发对话）
bash run.sh

# 显示窗口（独立运行，实时显示最近10句）
bash run.sh display

# 语音对话模式（手动触发，不自动记录）
bash run.sh chat

# 查看/搜索记忆
bash run.sh memory            # 最近10条
bash run.sh memory search 知识  # 搜索关键词
bash run.sh memory view 2026-05-18  # 查看某天
bash run.sh memory stats      # 统计

# 测试麦克风和喇叭
bash run.sh test
```

## 文件结构

```
voice-assistant/
├── ambient_logger.py    # 核心：持续监听 + 唤醒词对话
├── voice_chat.py        # 交互式语音对话（备用）
├── voice_display.py     # 桌面显示窗口（tkinter）
├── voice_memory.py      # 记忆系统（搜索/查看/导出）
├── recorder.py          # 麦克风采集 + VAD
├── transcriber.py       # Whisper 语音识别
├── speaker.py           # edge-tts TTS 输出
├── run.sh               # 启动脚本
├── logs/                # 运行时数据（gitignore）
│   ├── ambient_YYYY-MM-DD.log    # 文本日志
│   ├── ambient_YYYY-MM-DD.jsonl  # 结构化日志
│   └── audio/                    # WAV 录音文件
└── memory/              # 记忆存储（gitignore）
    └── voice_memories.jsonl
```

## 工作流程

```
麦克风 → VAD检测 → Whisper转录 → 简体转换 → 保存文本+WAV
                                        ↓
                                  记忆系统（可查询）
                                        ↓
                                  显示窗口（最近10句）
                                        ↓
                               ┌── 有「助手」 → Hermes → TTS回复
                               └── 无唤醒词 → 继续监听
```

## 技术栈

- **语音识别**: faster-whisper (base, CPU int8)
- **语音合成**: edge-tts (Microsoft Azure, 免费)
- **VAD**: webrtcvad + RMS 能量门控
- **简繁转换**: zhconv
- **GUI**: tkinter (wenquanyi bitmap song 字体)
- **对话 AI**: Hermes Agent / DeepSeek（可选）
