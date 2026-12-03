#!/usr/bin/env python3
"""重建 knowledge/catalog.json 和标签导航；不覆盖知识正文或原署名。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge_tags import describe_document  # noqa: E402


def build_catalog(root: Path) -> dict:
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
    args = parser.parse_args()
    result = build_catalog(args.root)
    print(f"Tagged {len(result['documents'])} knowledge documents")
