"""
voice_display.py — 语音实时显示窗口
===================================
显示最近 10 句语音转文字，始终可见。
自动读取 voice_memories.jsonl，每秒刷新。
支持显示全部记忆（环境监听 + 对话）+ 每天的存档。

用法:
  python3 voice_display.py              # 显示当前记忆文件
  python3 voice_display.py --day 2026-05-18  # 显示某天的存档
  python3 voice_display.py --watch logs/ambient_2026-05-18.log  # 监听指定日志文件
"""

import os
import json
import time
import threading
import tkinter as tk
from tkinter import font as tkfont
from datetime import datetime, date
from pathlib import Path

from zhconv import convert as zh2simple


# ─── 配置 ──────────────────────────────────────────

MEMORY_FILE = os.path.join(os.path.dirname(__file__), "memory", "voice_memories.jsonl")
MAX_LINES = 10
REFRESH_MS = 1000  # 1秒刷新一次

# 窗口样式
WINDOW_WIDTH = 520
WINDOW_HEIGHT = 380
FONT_SIZE = 13
FONT_FAMILY = "wenquanyi bitmap song"
MONO_FONT = "wenquanyi bitmap song"
BG_COLOR = "#1a1a2e"
FG_COLOR = "#e0e0e0"
TIME_COLOR = "#4fc3f7"   # 时间戳颜色
USER_COLOR = "#81c784"   # 用户文本颜色
LABEL_COLOR = "#888888"  # 标签颜色


class VoiceDisplay:
    """语音转文字实时显示窗口"""

    def __init__(self, watch_file=None, day=None, always_on_top=True):
        self.watch_file = watch_file
        self.day = day
        self._entries = []
        self._last_mtime = 0
        self._last_size = 0

        self.root = tk.Tk()
        self.root.title("🎙️ 语音记录")
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.root.configure(bg=BG_COLOR)

        if always_on_top:
            self.root.attributes("-topmost", True)

        # 窗口置右下角
        self._place_at_corner()

        # 标题栏
        title_frame = tk.Frame(self.root, bg=BG_COLOR)
        title_frame.pack(fill=tk.X, padx=10, pady=(8, 2))

        title_label = tk.Label(
            title_frame,
            text="🎙️ 语音记录",
            font=(FONT_FAMILY, 14, "bold"),
            fg=TIME_COLOR,
            bg=BG_COLOR,
        )
        title_label.pack(side=tk.LEFT)

        self.info_label = tk.Label(
            title_frame,
            text="",
            font=(FONT_FAMILY, 10),
            fg=LABEL_COLOR,
            bg=BG_COLOR,
        )
        self.info_label.pack(side=tk.RIGHT)

        # 分隔线
        sep = tk.Frame(self.root, height=1, bg="#333355")
        sep.pack(fill=tk.X, padx=10)

        # 文本显示区域（带滚动）
        text_frame = tk.Frame(self.root, bg=BG_COLOR)
        text_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(5, 10))

        self.text_widget = tk.Text(
            text_frame,
            font=(FONT_FAMILY, FONT_SIZE),
            bg=BG_COLOR,
            fg=FG_COLOR,
            wrap=tk.WORD,
            bd=0,
            highlightthickness=0,
            state=tk.DISABLED,
            cursor="arrow",
        )
        self.text_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        scrollbar = tk.Scrollbar(
            text_frame,
            command=self.text_widget.yview,
            bg="#2a2a4e",
            troughcolor="#1a1a2e",
        )
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.text_widget.configure(yscrollcommand=scrollbar.set)

        # 底部状态栏
        self.status_label = tk.Label(
            self.root,
            text="监控中...",
            font=(FONT_FAMILY, 9),
            fg=LABEL_COLOR,
            bg=BG_COLOR,
        )
        self.status_label.pack(fill=tk.X, padx=10, pady=(0, 6), anchor=tk.W)

        # 文本显示用的 tag
        self.text_widget.tag_configure("time", foreground=TIME_COLOR)
        self.text_widget.tag_configure("user", foreground=USER_COLOR)
        self.text_widget.tag_configure("label", foreground=LABEL_COLOR)
        self.text_widget.tag_configure("assistant", foreground="#ce93d8")
        self.text_widget.tag_configure("separator", foreground="#333355")

        # 启动刷新
        self._refresh()
        self.root.after(REFRESH_MS, self._auto_refresh)

    def _place_at_corner(self):
        """把窗口放到屏幕右下角"""
        try:
            screen_w = self.root.winfo_screenwidth()
            screen_h = self.root.winfo_screenheight()
            x = screen_w - WINDOW_WIDTH - 20
            y = screen_h - WINDOW_HEIGHT - 60
            self.root.geometry(f"+{x}+{y}")
        except Exception:
            pass

    def _auto_refresh(self):
        """自动刷新"""
        self._refresh()
        self.root.after(REFRESH_MS, self._auto_refresh)

    def _read_entries(self):
        """读取最近的记忆条目"""
        if self.watch_file:
            return self._read_log_file(self.watch_file)

        if self.day:
            return self._read_day_archive(self.day)

        return self._read_memory_file(MEMORY_FILE)

    def _read_memory_file(self, path):
        """从 JSONL 记忆文件读取"""
        if not os.path.exists(path):
            return []

        entries = []
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        entries.append(entry)
                    except json.JSONDecodeError:
                        continue
        except Exception:
            return []

        return entries

    def _read_log_file(self, path):
        """从 .log 文本日志读取（ambient 模式）"""
        if not os.path.exists(path):
            return []

        entries = []
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("==") or line.startswith("📖"):
                        continue
                    # 格式: [HH:MM:SS] text
                    if line.startswith("[") and "]" in line:
                        bracket_end = line.index("]")
                        timestamp = line[1:bracket_end]
                        text = line[bracket_end + 1:].strip()
                        entries.append({
                            "time": timestamp,
                            "user": text,
                            "type": "ambient",
                        })
        except Exception:
            return []

        return entries

    def _read_day_archive(self, day_str):
        """读取某天的存档"""
        # 读主记忆文件中当天的条目
        entries = self._read_memory_file(MEMORY_FILE)
        day_entries = [e for e in entries if e.get("date") == day_str]

        # 也读 ambient log
        log_dir = os.path.join(os.path.dirname(__file__), "logs")
        log_path = os.path.join(log_dir, f"ambient_{day_str}.log")
        if os.path.exists(log_path):
            log_entries = self._read_log_file(log_path)
            day_entries.extend(log_entries)

        # 按时间排序
        day_entries.sort(key=lambda e: e.get("time", ""))
        return day_entries

    def _refresh(self):
        """刷新显示"""
        entries = self._read_entries()
        if not entries:
            self._show_empty()
            return

        # 最近 N 条
        recent = entries[-MAX_LINES:]

        self.text_widget.config(state=tk.NORMAL)
        self.text_widget.delete("1.0", tk.END)

        for i, entry in enumerate(recent):
            timestamp = entry.get("time", entry.get("timestamp", ""))
            if len(timestamp) > 8:
                # ISO格式 → 截取时分秒
                try:
                    ts = datetime.fromisoformat(timestamp)
                    timestamp = ts.strftime("%H:%M:%S")
                except (ValueError, TypeError):
                    pass

            user_text = entry.get("user", entry.get("text", ""))
            user_text = zh2simple(user_text, 'zh-hans')
            assistant_text = entry.get("assistant", "")
            assistant_text = zh2simple(assistant_text, 'zh-hans')
            tags = entry.get("tags", [])
            tags_str = f"[{','.join(tags)}]" if tags else ""

            # 时间戳
            self.text_widget.insert(tk.END, f"[{timestamp}] ", "time")

            # 标签
            if tags_str:
                self.text_widget.insert(tk.END, f"{tags_str} ", "label")

            # 说话内容
            self.text_widget.insert(tk.END, f"{user_text}\n", "user")

            # 助手回复（如果有且不是环境录音标记）
            if assistant_text and "环境录音" not in assistant_text:
                display_asst = assistant_text[:80]
                if len(assistant_text) > 80:
                    display_asst += "…"
                self.text_widget.insert(tk.END, f"  → {display_asst}\n", "assistant")

            # 条目间分隔
            if i < len(recent) - 1:
                self.text_widget.insert(tk.END, "─" * 50 + "\n", "separator")

        self.text_widget.config(state=tk.DISABLED)
        self.text_widget.see(tk.END)

        # 更新信息
        total = len(entries)
        source = self.watch_file or self.day or "实时"
        self.info_label.config(text=f"共 {total} 条")
        self.status_label.config(text=f"📂 {os.path.basename(str(source))}")

    def _show_empty(self):
        """显示空状态"""
        self.text_widget.config(state=tk.NORMAL)
        self.text_widget.delete("1.0", tk.END)

        self.text_widget.insert(tk.END, "等待语音...\n\n", "label")
        self.text_widget.insert(tk.END, "说点什么吧，语音记录会自动显示在这里。\n", "label")
        self.text_widget.insert(tk.END, "支持：语音对话 / 环境监听，全部归档到此窗口。\n", "label")

        self.text_widget.config(state=tk.DISABLED)
        self.info_label.config(text="0 条")
        self.status_label.config(text="⏳ 等待数据...")

    def run(self):
        """启动窗口"""
        self.root.mainloop()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="🎙️ 语音实时显示窗口")
    parser.add_argument("--day", help="显示某天的存档 (格式: 2026-05-18)")
    parser.add_argument("--watch", help="监听指定的 .log 文件")
    parser.add_argument("--no-top", action="store_true", help="不置顶")

    args = parser.parse_args()

    display = VoiceDisplay(
        watch_file=args.watch,
        day=args.day,
        always_on_top=not args.no_top,
    )
    display.run()


if __name__ == "__main__":
    main()
