"""轻量本地知识库：扫描文档 → SQLite FTS5 索引 → 搜索/作为助手工具。

第一版用 FTS5 关键词检索，接口预留向量化升级。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from knowledge_tags import describe_document
from state_db import StateDB

_CHUNK_SIZE = 1000
_CHUNK_OVERLAP = 80


def _chunk_text(text: str, size: int = _CHUNK_SIZE, overlap: int = _CHUNK_OVERLAP) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("分块大小必须大于零，重叠必须在 0 到分块大小之间")
    chunks: list[str] = []
    current = ""
    # 优先保留完整段落，避免把梗的出处与解释切成残句。
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if current and len(current) + len(paragraph) + 2 > size:
            chunks.append(current)
            current = ""
        if len(paragraph) > size:
            start = 0
            while start < len(paragraph):
                chunks.append(paragraph[start : start + size])
                if start + size >= len(paragraph):
                    break
                start += size - overlap
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    if current:
        chunks.append(current)
    return chunks


async def scan_docs(
    dirs: Iterable[str | Path],
    db: StateDB,
    extensions: tuple[str, ...] = (".md", ".txt", ".pdf"),
) -> int:
    documents = []
    visited: set[Path] = set()
    for base in dirs:
        base_path = Path(base)
        if not base_path.exists():
            continue
        for path in base_path.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in extensions:
                continue
            resolved = path.resolve()
            if resolved in visited:
                continue
            visited.add(resolved)
            try:
                if path.suffix.lower() == ".pdf":
                    from pdf_utils import extract_pdf_text

                    text = await extract_pdf_text(
                        path,
                        max_pages=10,
                        timeout=120,
                        max_chars=8000,
                    )
                else:
                    text = path.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                logging.warning("知识库索引失败：%s %s", path, exc)
                continue
            metadata, body = describe_document(path, text, base_path)
            if metadata.get("index") is False:
                continue
            label = "标签：" + "；".join(metadata["tags"])
            aliases = "检索别名：" + "；".join(metadata["aliases"]) if metadata["aliases"] else ""
            for idx, chunk in enumerate(_chunk_text(body)):
                content = "\n".join(part for part in (label, aliases, chunk) if part)
                documents.append((str(path), idx, metadata["title"], content, {**metadata, "body": body} if idx == 0 else metadata))
    db.replace_documents(documents)
    return len(documents)


def search(db: StateDB, query: str, limit: int = 5) -> list[dict[str, Any]]:
    return db.search_documents(query, limit=limit)


def search_knowledge(db: StateDB, query: str = "", limit: int = 5, *, tags: list[str] | None = None) -> str:
    topics = db.find_knowledge_topics(query, limit=min(limit, 3)) if query else []
    selected_tags = set(tags or [])
    topics = [topic for topic in topics if selected_tags.issubset(topic.get("tags", []))]
    if topics:
        parts = []
        for topic in topics:
            full = db.read_knowledge_topic(topic["topic_id"], limit=8000)
            if full:
                next_page = f"\n（正文尚有后续，可用 read_knowledge_topic 从 offset={full['next_offset']} 续读。）" if full["next_offset"] is not None else ""
                parts.append(f"【{topic['title']}｜条目 {topic['topic_id']}】\n匹配关键词：{'；'.join(topic['matched_keywords'])}\n标签：{'；'.join(topic['tags'])}\n考据：{topic['evidence_status']}\n{full['content']}{next_page}")
        if parts:
            return "\n\n".join(parts)
    hits = db.search_documents(query, limit=limit, tags=tags)
    if not hits:
        return "（本地知识库没有找到相关内容）"
    parts = []
    for hit in hits:
        # 摘要只适合预览；详细出处、人物关系需要把命中块交给模型。
        content = db.document_content(hit["path"]) or hit.get("snippet") or ""
        status = str(hit.get("evidence_status") or "未标注")
        parts.append(f"【{hit['title']}｜{status}】\n{content}")
    return "\n\n".join(parts)


class RagIndex:
    def __init__(self, db: StateDB):
        self.db = db

    async def rebuild(self, dirs: Iterable[str | Path]) -> int:
        return await scan_docs(dirs, self.db)

    def query(self, query: str = "", limit: int = 5, *, tags: list[str] | None = None) -> list[dict[str, Any]]:
        return self.db.search_documents(query, limit=limit, tags=tags)
