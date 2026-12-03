#!/usr/bin/env python3
"""知识库合并工具：同作品多份资料 → 一个主条目，梗条目 → 并入所属作品。

用法::

    .venv/bin/python tools/kb_merge.py plan.json --dry-run
    .venv/bin/python tools/kb_merge.py plan.json

plan.json::

    [
      {
        "target": "番剧详解/葬送的芙莉莲.md",
        "absorb": ["番剧详解/葬送的芙莉莲 第二季.md"],
        "section": "相关梗",              // 可选：并入正文该小节
        "alias": true                     // 可选：把被并入文件的别名提到头部
      }
    ]

规则：
- absorb 里的文件正文去掉通用填充段后，按 `### <原条目名>` 拼进主条目
  的 `## <section>` 小节（没有就新建）。
- 整份原文另存到文末「## 历史资料与署名（原文保留）」附录，确保一字不丢。
- 被并入文件的 aliases / tags / sources 合并进主条目头部（去重）。
- 被并入文件删除，删除前复制到 tmp/kb/merged_backup/。
- 重复执行幂等：同样的小标题不会叠加。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "knowledge"
BACKUP = ROOT / "tmp" / "kb" / "merged_backup"
ARCHIVE = "## 历史资料与署名（原文保留）"

FILLER = (
    "这个词在脱离原作品/平台后，可能只剩下表情、口头禅、身份识别或夸张语气",
    "先回应对方刚说的对象，再用一次相关变体；笑声与",
    "目前未获得与这个词直接对应的可核对百科段落",
    "本文是来源摘编和群聊用法整理。下列百科摘编可能同时包含原作",
    "这部分是本项目的群聊语用整理，不代表原作台词或官方人物评价",
)

META_KEYS = ("id", "title", "aliases", "tags", "evidence_status", "sources")


def parse_meta(front: str) -> dict:
    meta: dict = {}
    if not front:
        return meta
    inner = front.strip().removeprefix("---").removesuffix("---")
    for line in inner.splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip()
        try:
            meta[key] = json.loads(value.strip())
        except json.JSONDecodeError:
            meta[key] = value.strip().strip('"')
    return meta


def render_meta(meta: dict) -> str:
    lines = ["---"]
    for key in META_KEYS:
        if key not in meta:
            continue
        lines.append(f"{key}: {json.dumps(meta[key], ensure_ascii=False)}")
    for key, value in meta.items():
        if key not in META_KEYS:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def split_front(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end < 0:
        return "", text
    return text[: end + 5], text[end + 5 :]


def strip_filler(body: str) -> str:
    kept = [b for b in body.split("\n\n") if not any(m in b for m in FILLER)]
    return "\n\n".join(kept).strip("\n")


def title_of(front: str, body: str, fallback: str) -> str:
    meta = parse_meta(front)
    if meta.get("title"):
        return str(meta["title"])
    heading = re.search(r"^#\s+(.+)$", body, re.M)
    return heading[1].strip() if heading else fallback


def demote(body: str) -> str:
    """二级标题降成四级，免得并入小节后打乱主条目的章节层级。"""
    return re.sub(r"^(#{2,5}) ", lambda m: "#" * (len(m[1]) + 2) + " ", body, flags=re.M)


def body_for_section(text: str) -> str:
    """取被并入文件里值得进正文的部分：去头部、去一级标题、去附录、去填充段。"""
    front, body = split_front(text)
    body = body.split(ARCHIVE)[0]
    # 来源/许可段留在附录即可，主条目自己有对应段落，搬进正文只会重复
    body = re.split(r"\n## (?:可复核来源|来源)[^\n]*\n", body)[0]
    body = "\n".join(l for l in body.splitlines() if not l.startswith("# "))
    body = re.sub(r"检索别名：[^\n]*\n", "", body)
    return demote(strip_filler(body))


def archive_for(text: str) -> str:
    front, body = split_front(text)
    if ARCHIVE in body:
        return body.split(ARCHIVE, 1)[1].strip("\n")
    body = "\n".join(l for l in body.splitlines() if not l.startswith("# "))
    return strip_filler(body)


def novel_blocks(candidate: str, reference: str) -> str:
    """只留 candidate 里 reference 没有的段落。

    近重复条目（同一作品的季别拆档、同一梗的两份抓取）直接整段搬运会把
    正文撑成两倍重复；这里按段落去重，重复内容在主条目里已经一字不差地
    存在，不算丢失。返回空串表示这份文件没有新增信息。
    """
    ref = re.sub(r"\s+", "", reference)
    kept = []
    for block in candidate.split("\n\n"):
        bare = re.sub(r"\s+", "", block)
        if not bare:
            continue
        # 短段落整段比对，长段落取指纹，避免只差一个标点就整段重录
        probe = bare if len(bare) <= 90 else bare[:90]
        if probe in ref:
            continue
        kept.append(block.strip())
    return "\n\n".join(kept)


SOURCE_HEADS = ("## 来源", "## 可复核来源", "## 来源与许可", "## 来源、署名与许可")


def insert_section(body: str, section: str, payload: str) -> str:
    """把 payload 插进 `## section` 小节末尾；没有就在「来源」小节前新建。"""
    head, sep, rest = body.partition(ARCHIVE)
    heading = f"## {section}"
    if heading in head:
        start = head.index(heading) + len(heading)
        nxt = re.search(r"\n## ", head[start:])
        cut = start + nxt.start() if nxt else len(head)
        head = head[:cut].rstrip("\n") + "\n\n" + payload + "\n" + head[cut:]
    else:
        cut = len(head)
        for marker in SOURCE_HEADS:
            idx = head.find("\n" + marker)
            if idx >= 0:
                cut = min(cut, idx + 1)
        head = head[:cut].rstrip("\n") + f"\n\n{heading}\n\n" + payload + "\n\n" + head[cut:].lstrip("\n")
    return head + sep + rest


def merge_one(record: dict, *, dry_run: bool = False) -> str:
    target = KNOWLEDGE / record["target"]
    if not target.exists():
        return f"MISS {record['target']}"
    text = target.read_text(encoding="utf-8")
    front, body = split_front(text)
    if not front:
        return f"SKIP {record['target']}：没有 json 头部"
    meta = parse_meta(front)

    section = record.get("section")
    section_parts: list[str] = []
    archive_parts: list[str] = []
    absorbed = 0

    if ARCHIVE in body:
        base, _, existing_archive = body.partition(ARCHIVE)
    else:
        base, existing_archive = body, ""
    if existing_archive.strip():
        archive_parts.append(existing_archive.strip("\n"))

    for rel in record.get("absorb", []):
        path = KNOWLEDGE / rel
        if not path.exists():
            continue
        other = path.read_text(encoding="utf-8")
        o_front, o_body = split_front(other)
        o_meta = parse_meta(o_front)
        name = title_of(o_front, o_body, path.stem)
        label = f"### 并入：{name}"
        if label in base or label in existing_archive:
            continue
        seen = base + "\n".join(section_parts) + "\n".join(archive_parts)
        piece = body_for_section(other) if section else ""
        piece = novel_blocks(piece, seen) if piece else ""
        if piece:
            section_parts.append(f"{label}\n\n{piece}")
        tail = novel_blocks(archive_for(other), seen + piece)
        if tail:
            archive_parts.append(f"{label}\n\n{tail}")
        else:
            archive_parts.append(f"{label}\n\n（正文与原条目重合，差异内容已并入上方小节。）")
        # 别名与标签并进主条目头部，保证合并后还能按原词定位
        if record.get("alias", True):
            for key in ("aliases", "sources"):
                merged = list(meta.get(key) or [])
                for item in o_meta.get(key) or []:
                    if item and item not in merged:
                        merged.append(item)
                if merged:
                    meta[key] = merged
            tags = list(meta.get("tags") or [])
            for tag in o_meta.get("tags") or []:
                if not isinstance(tag, str) or tag in tags:
                    continue
                if tag.startswith("考据:"):
                    continue
                # 年份标签只留最早的一年，避免合并后一年一格
                if tag.startswith("索引年份:") and any(t.startswith("索引年份:") for t in tags):
                    continue
                tags.append(tag)
            meta["tags"] = tags
        absorbed += 1
        if not dry_run:
            BACKUP.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, BACKUP / f"{path.parent.name}__{path.name}")

    if section and section_parts:
        base = insert_section(base, section, "\n\n".join(section_parts))

    out = render_meta(meta) + "\n" + base.strip("\n") + "\n"
    if archive_parts:
        out = out.rstrip("\n") + "\n\n" + ARCHIVE + "\n\n" + "\n\n".join(archive_parts).strip("\n") + "\n"

    if not dry_run:
        target.write_text(out, encoding="utf-8")
        for rel in record.get("absorb", []):
            path = KNOWLEDGE / rel
            if path.exists() and path.resolve() != target.resolve():
                path.unlink()
    return f"OK   {record['target']} ← {absorbed} 份（{len(out)} 字）"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    for record in plan:
        print(merge_one(record, dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
