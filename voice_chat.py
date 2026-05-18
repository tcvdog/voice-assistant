"""
voice_chat.py — 语音对话助手（接入 Hermes Agent）
=================================================
完整的双向语音对话循环，底层用 Hermes Agent 做智能回复。
Hermes 保持完整的对话上下文，可以用工具（搜索、文件等）。

流程：
  1. 听你说话（麦克风 + VAD）
  2. 转文字（faster-whisper）
  3. → Hermes Agent 处理（带上下文、工具）
  4. TTS 朗读（edge-tts）
  5. 保存到语音记忆

语音命令（本地处理，不走 Hermes）:
  - "退出" / "结束" → 退出
  - "查看记忆" → 显示最近记忆
  - "搜索记忆 xxx" → 搜索关键词
  - "统计" → 记忆统计
"""

import os
import re
import sys
import time
import json
import yaml
import signal
import threading
from datetime import datetime
from pathlib import Path

from zhconv import convert as zh2simple

from recorder import Recorder
from transcriber import Transcriber
from speaker import Speaker
from voice_memory import VoiceMemory, print_memories

# ─── 配置 ─────────────────────────────────────────

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "base")
TTS_VOICE = os.environ.get("TTS_VOICE", "zh-CN-XiaoxiaoNeural")
USE_LOCAL = os.environ.get("VOICE_LOCAL", "0") == "1"  # true=不用 Hermes


class VoiceChat:
    """语音对话助手"""

    def __init__(self, use_local=False):
        print("🎙️ 初始化语音对话助手...")
        self.recorder = Recorder()
        self.transcriber = Transcriber(model_size=WHISPER_MODEL)
        self.speaker = Speaker(voice=TTS_VOICE)
        self.memory = VoiceMemory()
        self._running = False
        self._hermes_agent = None

        if use_local or USE_LOCAL:
            print("🔧 模式: 本地简单回复")
            self._hermes = None
        else:
            self._init_hermes()

        self._check_microphone()

    def _init_hermes(self):
        """初始化 Hermes Agent 会话"""
        print("🔧 连接 Hermes Agent...", end=" ", flush=True)
        try:
            # 读取 Hermes 配置（获得用户设置的 model / provider）
            config_path = os.path.expanduser("~/.hermes/config.yaml")
            hermes_config = {}
            if os.path.exists(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    hermes_config = yaml.safe_load(f) or {}

            model_cfg = hermes_config.get("model", {})
            provider = model_cfg.get("provider", "deepseek")
            model = model_cfg.get("default", "deepseek-chat")

            # 读取 .env 拿 API key
            env_path = os.path.expanduser("~/.hermes/.env")
            api_key = None
            if os.path.exists(env_path):
                with open(env_path, "r") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("DEEPSEEK_API_KEY="):
                            api_key = line.split("=", 1)[1].strip().strip("'\"")
                            break

            sys.path.insert(0, os.path.expanduser("~/.hermes/hermes-agent"))
            from run_agent import AIAgent

            self._hermes_agent = AIAgent(
                provider=provider,
                model=model,
                api_key=api_key,
                quiet_mode=True,
                max_iterations=15,
                save_trajectories=False,
            )
            self._hermes = True
            print(f"✅ ({provider}/{model})")
        except Exception as e:
            print(f"\n⚠️ Hermes 连接失败: {e}")
            print("  回退到本地简单回复模式（用 --local 也可跳过 Hermes）")
            self._hermes = None

    def _check_microphone(self):
        """检查麦克风"""
        try:
            import sounddevice as sd
            devices = sd.query_devices()
            inputs = [d for d in devices if d['max_input_channels'] > 0]
            if not inputs:
                print("⚠️ 没有检测到麦克风输入设备")
            else:
                default = sd.default.device
                dev_name = "unknown"
                if default and len(default) > 1 and default[1] is not None:
                    try:
                        dev_name = devices[default[1]]['name']
                    except (IndexError, KeyError):
                        pass
                print(f"🎤 麦克风: {dev_name}")
        except Exception:
            pass

    def start(self):
        """启动对话循环"""
        self._running = True
        self._welcome()
        self._main_loop()

    def stop(self):
        """停止"""
        self._running = False
        if self._hermes_agent:
            try:
                self._hermes_agent.cleanup()
            except Exception:
                pass
        print("\n👋 再见！")

    def _welcome(self):
        """欢迎语"""
        mode = "（正在用" if self._hermes else "（本地模式"
        welcome = f"你好，我是语音助手。{mode}，请说话。或者说「查看记忆」回顾，「退出」结束。"
        print(f"\n🤖 {welcome}")
        t = threading.Thread(target=self.speaker.say, args=(welcome,), daemon=True)
        t.start()

    def _main_loop(self):
        """主对话循环"""
        while self._running:
            try:
                self._interaction()
            except KeyboardInterrupt:
                self.stop()
                break
            except Exception as e:
                print(f"\n❌ 错误: {e}")
                time.sleep(1)

    def _interaction(self):
        """一次交互：听→识别→回应→TTS→记忆"""

        # 1. 录制语音
        pcm, duration = self.recorder.record_until_silence(timeout=30)
        if pcm is None:
            return  # 超时，继续监听

        # 2. 语音识别
        print("🧠 识别中...", end=" ", flush=True)
        user_text = self.transcriber.transcribe_pcm(pcm)
        user_text = zh2simple(user_text, 'zh-hans')
        print(f"📝 你说: {user_text}")

        if not user_text.strip():
            return

        # 3. 本地语音命令（不走 Hermes）
        cmd = user_text.strip().lower()
        if self._handle_voice_command(cmd):
            return

        # 4. 生成回复（Hermes 或本地）
        t_start = time.time()
        assistant_text = self._generate_reply(user_text)
        elapsed = time.time() - t_start
        print(f"⏱️  {elapsed:.1f}s")

        # 5. TTS 朗读
        if assistant_text.strip():
            self.speaker.say(assistant_text)

        # 6. 保存到记忆
        tags = self._auto_tag(user_text)
        self.memory.save(
            user_text=user_text,
            assistant_text=assistant_text,
            tags=tags,
            context="语音对话",
        )

        print()

    def _handle_voice_command(self, cmd: str) -> bool:
        """处理本地语音命令，返回 True 表示已处理"""
        # 退出
        if any(kw in cmd for kw in ["退出", "结束", "再见", "拜拜", "不说了", "stop"]):
            self.stop()
            return True

        # 查看记忆
        if any(kw in cmd for kw in ["查看记忆", "最近记忆", "回想", "看看记忆"]):
            self._show_recent_memories()
            return True

        # 搜索记忆
        if cmd.startswith("搜索记忆") or cmd.startswith("查找记忆"):
            keyword = cmd[4:].strip() if cmd.startswith("搜索记忆") else cmd[4:].strip()
            if keyword:
                results = self.memory.search(keyword, limit=5)
                print_memories(results, f"搜索「{keyword}」")
                if results:
                    self.speaker.say(f"找到 {len(results)} 条相关记忆")
                else:
                    self.speaker.say("没有找到相关记忆")
            return True

        # 统计
        if "统计" in cmd or "有多少记忆" in cmd:
            s = self.memory.stats()
            msg = f"共有 {s.get('total', 0)} 条语音记忆"
            print(f"📊 {msg}")
            self.speaker.say(msg)
            return True

        # 导出记忆
        if "导出记忆" in cmd or "保存记忆" in cmd:
            path = self.memory.export()
            msg = f"记忆已导出到 {path}"
            self.speaker.say(msg)
            return True

        return False

    def _generate_reply(self, user_text: str) -> str:
        """生成回复文本，优先用 Hermes"""
        if self._hermes and self._hermes_agent:
            return self._hermes_reply(user_text)
        return self._simple_reply(user_text)

    def _hermes_reply(self, user_text: str) -> str:
        """用 Hermes Agent 生成智能回复"""
        try:
            system = (
                "你是语音助手，通过语音和用户交流。"
                "回复要口语化、简洁、自然，适合 TTS 朗读。"
                "不要用 Markdown 格式，不要列点，用自然段落说话。"
            )
            result = self._hermes_agent.run_conversation(
                user_message=user_text,
                system_message=system,
            )
            text = result.get("final_response", "")
            # 清理不适合 TTS 的标记
            text = re.sub(r'```[\s\S]*?```', '', text)  # 去掉代码块
            text = re.sub(r'[*_~`#>|\[\]\(\)]', '', text)  # 去掉 markdown 符号
            text = re.sub(r'\n+', '，', text)  # 换行转逗号
            text = re.sub(r'\s+', ' ', text).strip()
            # 太长的回复截断
            if len(text) > 500:
                text = text[:497] + "..."
            return text
        except Exception as e:
            print(f"⚠️ Hermes 回复失败: {e}")
            return f"抱歉，我刚才没处理好。请再说一遍？"

    def _simple_reply(self, text: str) -> str:
        """简单本地回复（备用）"""
        text_lower = text.strip().lower()

        greetings = ["你好", "嗨", "hi", "hello", "早上好", "下午好", "晚上好", "在吗"]
        identity = ["你是谁", "你叫什么", "名字"]

        if any(kw in text_lower for kw in identity):
            return "我是语音助手，通过 Hermes Agent 工作的智能语音助手。"
        elif any(kw in text_lower for kw in greetings):
            return "你好！有什么可以帮你的？"
        elif "时间" in text_lower or "几点了" in text_lower:
            now = datetime.now().strftime("%H 点 %M 分")
            return f"现在是 {now}"
        elif "天气" in text_lower:
            return "我暂时不能查天气，不过连接 Hermes 后可以上网搜索。"
        else:
            return f"你说的是「{text[:30]}」对吧？用 bash run.sh chat 可以连接 Hermes 做智能回复。"

    def _auto_tag(self, text: str) -> list:
        """自动标签"""
        tags = []
        t = text.lower()
        if any(kw in t for kw in ["知识", "学习", "记住", "重要", "笔记"]):
            tags.append("知识")
        if any(kw in t for kw in ["要", "需要", "记得", "待办", "任务"]):
            tags.append("待办")
        if any(kw in t for kw in ["想法", "灵感", "创意", "点子", "计划"]):
            tags.append("灵感")
        if any(kw in t for kw in ["?", "吗", "什么", "怎么"]):
            tags.append("问题")
        return tags

    def _show_recent_memories(self):
        """显示最近记忆"""
        results = self.memory.recent(5)
        print_memories(results, "最近 5 条记忆")
        if results:
            self.speaker.say(f"最近有 {len(results)} 条记忆")
        else:
            self.speaker.say("还没有保存任何记忆")


def main():
    """入口"""
    import argparse

    parser = argparse.ArgumentParser(description="🎙️ 语音对话助手（Hermes Agent 驱动）")
    parser.add_argument("--local", action="store_true", help="使用本地简单回复（不连 Hermes）")
    parser.add_argument("--voice", default=TTS_VOICE, help="TTS 语音名称")
    parser.add_argument("--model", default=WHISPER_MODEL, help="Whisper 模型大小")

    args = parser.parse_args()

    if args.voice:
        os.environ["TTS_VOICE"] = args.voice
    if args.model:
        os.environ["WHISPER_MODEL"] = args.model

    chat = VoiceChat(use_local=args.local)
    try:
        chat.start()
    except KeyboardInterrupt:
        chat.stop()


if __name__ == "__main__":
    main()
