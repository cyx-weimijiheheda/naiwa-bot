#!/usr/bin/env python3
"""知识库补全工具：自动补元数据头 + 合并新正文（原文完整留档）。

两种用法：

1. 自动补标签（不动正文）::

       .venv/bin/python tools/kb_enrich.py autotag
       .venv/bin/python tools/kb_enrich.py autotag --dry-run

   只为「没有 json 头部」的 Markdown 生成头部：类型、用途、平台、索引年份、
   年代、别名。已有头部的文件一律不动。

2. 合并补全稿（正文重写，原文进附录）::

       .venv/bin/python tools/kb_enrich.py merge batch.json

   batch.json 是记录数组，每条::

       {
         "path": "梗详解/顶.md",              // 相对 knowledge/ 的路径
         "title": "顶：把帖子顶上去的纯动作",   // 必填
         "aliases": ["顶", "顶帖"],
         "tags": ["类型:网络梗", "用途:接梗"],
         "evidence_status": "社群用法明确，首创不可考",
         "sources": ["https://..."],
         "body": "## 词义与用法\\n..."
       }

   写出结构 = 头部 + `# title` + 新正文 + 原文附录。原文附录由旧文件正文
   （去掉旧头部与三句通用模板填充段）逐字搬运，重复执行不会叠加。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "knowledge"
ARCHIVE_HEADING = "## 历史资料与署名（原文保留）"

# 旧资料里的三句通用填充模板，只在这些段落被原样命中时从附录剔除。
FILLER = (
    "这个词在脱离原作品/平台后，可能只剩下表情、口头禅、身份识别或夸张语气",
    "先回应对方刚说的对象，再用一次相关变体；笑声与",
    "目前未获得与这个词直接对应的可核对百科段落",
    "这部分是本项目的群聊语用整理，不代表原作台词或官方人物评价",
    "本文是来源摘编和群聊用法整理。下列百科摘编可能同时包含原作",
)

INDEX_HINTS = {
    "二次元与B站梗": ["平台:B站", "圈层:二次元"],
    "贴吧梗-老梗": ["平台:贴吧", "圈层:贴吧"],
    "贴吧梗-新梗": ["平台:贴吧", "圈层:贴吧"],
    "网络热梗": ["平台:综合"],
    "网络梗年代图鉴": ["平台:综合"],
    "番剧二十年图鉴": ["平台:B站", "圈层:番剧"],
    "番剧详解": ["平台:B站"],
    "游戏圈": ["圈层:游戏圈"],
}


def split_frontmatter(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end < 0:
        return "", text
    return text[: end + 5], text[end + 5 :]


def split_aliases(stem: str) -> list[str]:
    """文件名里的 ` _ ` 是早年把 `／` 落盘成下划线的产物，拆回别名。"""
    parts = [p.strip() for p in re.split(r"\s_\s|／|/", stem)]
    return [p for p in parts if p]


def year_of(body: str) -> str:
    found = re.search(r"原索引标注年份[：:]\s*((?:19|20)\d{2})", body)
    return found[1] if found else ""


def decade(year: str) -> str:
    if not year:
        return ""
    return f"{year[:3]}0s"


def relative_tags(rel: str, body: str, stem: str) -> list[str]:
    tags: list[str] = []
    if "梗详解" in rel:
        tags += ["类型:网络梗", "用途:接梗"]
    elif "番剧详解" in rel:
        tags += ["类型:番剧", "用途:作品讨论", "媒介:动画"]
    elif "作品详解" in rel:
        tags += ["类型:作品", "用途:作品讨论"]
        if "视觉小说" in rel:
            tags.append("媒介:视觉小说")
        if "游戏与动画" in rel:
            tags.append("媒介:跨媒介")
    elif "游戏圈详解" in rel:
        tags += ["类型:游戏圈", "用途:游戏讨论"]
        if "二游" in rel:
            tags.append("媒介:手游")
    elif any(w in stem for w in ("人设", "奶蛙", "语气", "正反例", "骂人", "性话题")):
        tags += ["类型:人设", "用途:说话风格"]
    else:
        tags += ["类型:资料索引"]
    index_hit = re.search(r"原索引[：:]\s*([^\s，,、）)]+)", body)
    if index_hit:
        for key, extra in INDEX_HINTS.items():
            if key in index_hit[1]:
                tags += extra
                break
    year = year_of(body)
    if year:
        tags += [f"索引年份:{year}", f"年代:{decade(year)}"]
    return list(dict.fromkeys(tags))


def evidence(body: str) -> str:
    if re.search(r"源头尚未核实|原始出处尚未核实|未找到可核实|尚未核实", body):
        return "旧资料未逐项复核"
    return "旧资料未逐项复核"


def render_frontmatter(record: dict) -> str:
    lines = ["---"]
    if record.get("id"):
        lines.append(f'id: {json.dumps(record["id"], ensure_ascii=False)}')
    lines.append(f'title: {json.dumps(record["title"], ensure_ascii=False)}')
    lines.append(f'aliases: {json.dumps(record.get("aliases") or [], ensure_ascii=False)}')
    lines.append(f'tags: {json.dumps(record.get("tags") or [], ensure_ascii=False)}')
    lines.append(f'evidence_status: {json.dumps(record.get("evidence_status") or "传播样本可核，首创待核实", ensure_ascii=False)}')
    lines.append(f'sources: {json.dumps(record.get("sources") or [], ensure_ascii=False)}')
    lines.append("---")
    return "\n".join(lines) + "\n"


def strip_filler(body: str) -> str:
    kept = []
    for block in body.split("\n\n"):
        if any(marker in block for marker in FILLER):
            continue
        kept.append(block)
    text = "\n\n".join(kept)
    # 空别名行在旧资料里是抓取失败产物，留档无信息量。
    text = re.sub(r"\n检索别名：。\n", "\n", text)
    return text.strip("\n")


def archive_of(text: str) -> str:
    _, body = split_frontmatter(text)
    if ARCHIVE_HEADING in body:
        return body.split(ARCHIVE_HEADING, 1)[1].strip("\n")
    body = re.sub(r"^#\s+.+\n+", "", body, count=1)
    return strip_filler(body)


def merge_one(record: dict, *, dry_run: bool = False, create: bool = False) -> str:
    rel = record["path"].strip()
    path = KNOWLEDGE / rel
    if not path.exists():
        if not create:
            return f"MISS {rel}"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not dry_run:
            path.write_text("\n".join([render_frontmatter(record), f"# {record['title']}", "",
                                        record["body"].strip(), ""]), encoding="utf-8")
        return f"NEW  {rel} ({len(record['body'])} 字)"
    original = path.read_text(encoding="utf-8")
    archive = archive_of(original)
    heading = f"# {record['title']}\n"
    parts = [render_frontmatter(record), heading, record["body"].strip(), "", ARCHIVE_HEADING, "", archive, ""]
    output = "\n".join(parts)
    if not dry_run:
        path.write_text(output, encoding="utf-8")
    return f"OK   {rel} ({len(output)} 字)"


def autotag(*, dry_run: bool = False, root: Path = KNOWLEDGE) -> tuple[int, int]:
    added = skipped = 0
    for path in sorted(root.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        if text.startswith("---\n"):
            skipped += 1
            continue
        rel = path.relative_to(root).as_posix()
        body = text
        title = path.stem
        heading = re.search(r"^#\s+(.+)$", body, re.M)
        if heading:
            title = heading[1].strip()
        title = title.split("：")[0].strip() or path.stem
        aliases = split_aliases(path.stem)
        if heading:
            alias_line = re.search(r"检索别名[：:]([^\n]+)", body)
            if alias_line:
                aliases += [p.strip(" 。") for p in re.split(r"[；;]", alias_line[1]) if p.strip(" 。")]
        record = {
            "title": title,
            "aliases": list(dict.fromkeys(aliases)),
            "tags": relative_tags(rel, body, path.stem),
            "evidence_status": evidence(body),
            "sources": [],
        }
        if not dry_run:
            path.write_text(render_frontmatter(record) + text, encoding="utf-8")
        added += 1
    return added, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["autotag", "merge"])
    parser.add_argument("payload", nargs="?", help="merge 模式的 JSON 文件")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--create", action="store_true", help="merge 模式下允许新建不存在的条目")
    args = parser.parse_args()
    if args.mode == "autotag":
        added, skipped = autotag(dry_run=args.dry_run)
        print(f"补头部 {added} 篇，已有头部跳过 {skipped} 篇{'（演练）' if args.dry_run else ''}")
        return 0
    if not args.payload:
        parser.error("merge 模式需要 JSON 文件")
    records = json.loads(Path(args.payload).read_text(encoding="utf-8"))
    fails = 0
    for record in records:
        line = merge_one(record, dry_run=args.dry_run, create=args.create)
        print(line)
        fails += line.startswith("MISS")
    print(f"合计 {len(records)} 条，缺失 {fails} 条")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
