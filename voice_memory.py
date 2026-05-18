"""
voice_memory.py — 语音记忆系统
===============================
将语音对话内容结构化保存为可查询的记忆文件。
每条记忆包含：时间、用户说了什么、助手回复了什么、标签。

支持：
  - save(user_text, assistant_text) — 保存一段对话记忆
  - search(query) — 按关键词搜索记忆
  - view(date) — 查看某天的记忆
  - recent(n) — 查看最近 n 条
  - stats() — 统计概览
"""

import os
import re
import json
import time
from datetime import datetime, date
from pathlib import Path
from typing import Optional, List


class VoiceMemory:
    """语音对话记忆管理"""

    def __init__(self, memory_dir: str = None):
        if memory_dir is None:
            memory_dir = os.path.join(os.path.dirname(__file__), "memory")
        self.memory_dir = Path(memory_dir)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self._memories_file = self.memory_dir / "voice_memories.jsonl"
        self._index_file = self.memory_dir / "index.json"

    # ─── 保存 ───────────────────────────────────────────

    def save(
        self,
        user_text: str,
        assistant_text: str,
        tags: list = None,
        context: str = "",
    ) -> dict:
        """保存一条语音对话记忆

        Args:
            user_text: 用户说的话（语音识别结果）
            assistant_text: 助手回复（TTS 播报内容）
            tags: 标签列表，如 ["知识", "待办", "灵感"]
            context: 额外上下文描述

        Returns:
            保存的记忆记录 dict
        """
        now = datetime.now()
        entry = {
            "id": now.strftime("%Y%m%d_%H%M%S_%f")[:21],
            "timestamp": now.isoformat(),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "user": user_text.strip(),
            "assistant": assistant_text.strip(),
            "tags": tags or [],
            "context": context,
            "type": "voice_conversation",
        }

        # 追加到 JSONL
        with open(self._memories_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        # 更新索引
        self._update_index(entry)

        print(f"💾 记忆已保存 [{entry['id']}]")
        return entry

    def _update_index(self, entry: dict):
        """更新快速索引"""
        index = {"total": 0, "dates": {}, "tags": {}}
        if self._index_file.exists():
            try:
                index = json.loads(self._index_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, KeyError):
                pass

        index["total"] = index.get("total", 0) + 1
        date_str = entry["date"]
        index.setdefault("dates", {})[date_str] = index["dates"].get(date_str, 0) + 1

        for tag in entry.get("tags", []):
            index.setdefault("tags", {})[tag] = index["tags"].get(tag, 0) + 1

        self._index_file.write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ─── 查询 ───────────────────────────────────────────

    def search(self, keyword: str, limit: int = 10) -> List[dict]:
        """按关键词搜索记忆

        匹配 user、assistant、tags 字段
        """
        if not self._memories_file.exists():
            return []

        results = []
        kw = keyword.lower()

        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    text = (
                        entry.get("user", "")
                        + " "
                        + entry.get("assistant", "")
                        + " "
                        + " ".join(entry.get("tags", []))
                    ).lower()
                    if kw in text:
                        results.append(entry)
                        if len(results) >= limit:
                            break
                except json.JSONDecodeError:
                    continue

        return results

    def view(self, date_str: str = None) -> List[dict]:
        """查看某天的记忆，默认今天"""
        if date_str is None:
            date_str = date.today().isoformat()

        if not self._memories_file.exists():
            return []

        results = []
        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    if entry.get("date") == date_str:
                        results.append(entry)
                except json.JSONDecodeError:
                    continue

        return results

    def recent(self, n: int = 10) -> List[dict]:
        """获取最近 n 条记忆"""
        if not self._memories_file.exists():
            return []

        lines = []
        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    lines.append(line)

        results = []
        for line in lines[-n:]:
            try:
                results.append(json.loads(line))
            except json.JSONDecodeError:
                continue

        return list(reversed(results))  # 最新的在前面

    def get_by_id(self, mem_id: str) -> Optional[dict]:
        """按 ID 获取某条记忆"""
        if not self._memories_file.exists():
            return None

        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    if entry.get("id") == mem_id:
                        return entry
                except json.JSONDecodeError:
                    continue
        return None

    # ─── 统计 ───────────────────────────────────────────

    def stats(self) -> dict:
        """获取记忆统计"""
        if not self._index_file.exists():
            return {"total": 0, "dates": {}, "tags": {}}

        try:
            return json.loads(self._index_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, FileNotFoundError):
            return {"total": 0, "dates": {}, "tags": {}}

    # ─── 导出 ───────────────────────────────────────────

    def export(self, output_path: str = None) -> str:
        """导出全部记忆为可读文本"""
        if output_path is None:
            output_path = self.memory_dir / "voice_memories.txt"

        if not self._memories_file.exists():
            with open(output_path, "w", encoding="utf-8") as f:
                f.write("（暂无记忆）\n")
            return str(output_path)

        lines = []
        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    tags_str = (
                        f" [{', '.join(entry['tags'])}]" if entry.get("tags") else ""
                    )
                    lines.append(
                        f"[{entry['time']}]{tags_str}\n"
                        f"  用户: {entry['user']}\n"
                        f"  助手: {entry['assistant']}\n"
                    )
                except json.JSONDecodeError:
                    continue

        with open(output_path, "w", encoding="utf-8") as f:
            f.write("📋 语音对话记忆\n")
            f.write(f"{'='*50}\n")
            f.writelines(lines)

        print(f"📤 已导出到: {output_path}")
        return str(output_path)

    # ─── 删除 ───────────────────────────────────────────

    def delete(self, mem_id: str) -> bool:
        """按 ID 删除一条记忆"""
        if not self._memories_file.exists():
            return False

        remaining = []
        deleted = False
        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    if entry.get("id") == mem_id:
                        deleted = True
                        continue
                    remaining.append(line)
                except json.JSONDecodeError:
                    continue

        if deleted:
            with open(self._memories_file, "w", encoding="utf-8") as f:
                f.write("\n".join(remaining) + "\n")
            # 重建索引
            self._rebuild_index()
            print(f"🗑️ 已删除记忆 [{mem_id}]")

        return deleted

    def _rebuild_index(self):
        """重建索引"""
        index = {"total": 0, "dates": {}, "tags": {}}
        if not self._memories_file.exists():
            self._index_file.write_text(json.dumps(index))
            return

        with open(self._memories_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    index["total"] += 1
                    d = entry.get("date", "unknown")
                    index["dates"][d] = index["dates"].get(d, 0) + 1
                    for tag in entry.get("tags", []):
                        index["tags"][tag] = index["tags"].get(tag, 0) + 1
                except json.JSONDecodeError:
                    continue

        self._index_file.write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )


# ─── CLI 接口（可直接调用查看记忆） ─────────────────

def print_memories(memories: List[dict], title: str = ""):
    """打印记忆列表"""
    if not memories:
        print("（无匹配记忆）")
        return

    if title:
        print(f"\n📖 {title}")
        print("=" * 50)

    for i, mem in enumerate(memories, 1):
        tags_str = f" [{', '.join(mem['tags'])}]" if mem.get("tags") else ""
        print(f"\n{i}. [{mem['time']}]{tags_str}  [{mem['id']}]")
        print(f"   用户: {mem['user']}")
        print(f"   助手: {mem['assistant'][:100]}{'...' if len(mem['assistant']) > 100 else ''}")


def main():
    """命令行接口"""
    import sys
    import argparse

    mem = VoiceMemory()

    parser = argparse.ArgumentParser(
        description="🎙️ 语音记忆系统 — 查看和检索语音对话记忆"
    )
    parser.add_argument("action", nargs="?", default="recent",
                        choices=["recent", "search", "view", "stats", "export", "delete"],
                        help="操作")
    parser.add_argument("query", nargs="?", default=None,
                        help="搜索关键词或日期")
    parser.add_argument("-n", type=int, default=10,
                        help="返回条数 (默认 10)")
    parser.add_argument("--id", dest="mem_id",
                        help="记忆 ID (用于 delete)")

    args = parser.parse_args()

    if args.action == "recent":
        results = mem.recent(args.n)
        print_memories(results, f"最近 {args.n} 条记忆")

    elif args.action == "search":
        if not args.query:
            print("❌ 请提供搜索关键词")
            return
        results = mem.search(args.query, limit=args.n)
        print_memories(results, f"搜索「{args.query}」({len(results)}条)")

    elif args.action == "view":
        results = mem.view(args.query)  # query = 日期字符串
        date_label = args.query or "今天"
        print_memories(results, f"{date_label} 的记忆 ({len(results)}条)")

    elif args.action == "stats":
        s = mem.stats()
        print("\n📊 语音记忆统计")
        print("=" * 30)
        print(f"总条数: {s.get('total', 0)}")
        print(f"活动天数: {len(s.get('dates', {}))}")
        if s.get("tags"):
            print(f"\n🏷️  标签:")
            for tag, count in sorted(s["tags"].items(), key=lambda x: -x[1])[:10]:
                print(f"  {tag}: {count}条")

    elif args.action == "export":
        path = mem.export()
        print(f"📤 已导出到: {path}")

    elif args.action == "delete":
        mem_id = args.mem_id or args.query
        if not mem_id:
            print("❌ 请提供 --id 参数")
            return
        if mem.delete(mem_id):
            print("✅ 已删除")
        else:
            print("❌ 未找到该记忆")


if __name__ == "__main__":
    main()
