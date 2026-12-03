#!/usr/bin/env python3
"""重建 knowledge/catalog.json 和标签导航；不覆盖知识正文或原署名。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge_tags import describe_document, normalize_keyword  # noqa: E402


def audit_documents(root: Path) -> dict:
    """同一正文/ID 禁止重复；共享别名只列消歧候选，不能按词相同就合并。"""
    ids, titles, hashes, aliases = (defaultdict(list) for _ in range(4))
    broken_links = []
    for path in sorted(root.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        metadata, body = describe_document(path, text, root)
        key = path.relative_to(root).as_posix()
        if metadata["index"]:
            ids[metadata["id"]].append(key)
            titles[normalize_keyword(metadata["title"])].append(key)
            digest = hashlib.sha256(re.sub(r"\s+", "", body).encode()).hexdigest()
            hashes[digest].append(key)
            for alias in metadata["aliases"]:
                aliases[normalize_keyword(alias)].append(key)
        for target in re.findall(r"\]\(([^\n)]+)\)", text):
            url = urlsplit(target.strip("<>"))
            if url.scheme or url.netloc or not url.path:
                continue
            if not (path.parent / unquote(url.path)).exists():
                broken_links.append({"document": key, "target": target})

    def duplicates(mapping):
        return {key: sorted(set(paths)) for key, paths in mapping.items() if len(set(paths)) > 1}

    return {"duplicate_ids": duplicates(ids), "duplicate_titles": duplicates(titles),
            "duplicate_bodies": duplicates(hashes), "ambiguous_aliases": duplicates(aliases),
            "broken_links": broken_links}


def build_catalog(root: Path) -> dict:
    audit = audit_documents(root)
    if audit["duplicate_ids"] or audit["duplicate_bodies"]:
        raise ValueError("知识库存在重复 ID 或完全相同正文，请先运行 --check 处理")
    documents = {}
    facets = defaultdict(list)
    for path in sorted(root.rglob("*.md")):
        if path.name == "标签索引.md":
            continue
        metadata, _ = describe_document(path, path.read_text(encoding="utf-8"), root)
        key = path.relative_to(root).as_posix()
        documents[key] = metadata
        for tag in metadata["tags"]:
            facets[tag].append(key)
    catalog = {"schema_version": 1, "documents": documents}
    (root / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["---", 'index: false', "---", "# 知识库标签索引", "",
             "人工头部标签与旧文档的规则标签分别标记；规则命中只表示文档涉及该主题，不证明起源或年代。完整条目、别名和来源见同目录 catalog.json。",
             "", f"共 {len(documents)} 篇资料，{len(facets)} 个标签。多个标签同时筛选时取交集。", ""]
    for tag, paths in sorted(facets.items()):
        lines += [f"## {tag}（{len(paths)} 篇）", ""]
        lines += [f"- [{documents[key]['title']}]({quote(key)})" for key in paths[:12]]
        if len(paths) > 12:
            lines.append(f"- 其余 {len(paths) - 12} 篇可用 Web 标签检索或 catalog.json 查阅。")
        lines.append("")
    (root / "标签索引.md").write_text("\n".join(lines), encoding="utf-8")
    return catalog


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "knowledge")
    parser.add_argument("--check", action="store_true", help="检查重复 ID/标题/正文、共享别名和失效本地链接，不写文件")
    args = parser.parse_args()
    if args.check:
        report = audit_documents(args.root)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        sys.exit(int(any(report[key] for key in ("duplicate_ids", "duplicate_titles", "duplicate_bodies", "broken_links"))))
    result = build_catalog(args.root)
    print(f"Tagged {len(result['documents'])} knowledge documents")
