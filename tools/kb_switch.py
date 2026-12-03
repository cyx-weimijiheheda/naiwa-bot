#!/usr/bin/env python3
"""把「接话开关」插入知识条目的 `## 奶娃接法` 之前。

用法::

    .venv/bin/python tools/kb_switch.py tmp/adj/m1.json [m2.json ...]
    .venv/bin/python tools/kb_switch.py --dry-run tmp/adj/*.json

输入 JSON 数组，每元素 ``{"path": "梗详解/顶.md", "switch": "- 默认：...\\n- 别展开：...\\n- 该展开：..."}``。

幂等：已有 `## 接话开关` 的条目直接覆盖该小节，不会叠加两份。
只动这一个位置，正文其他部分不碰。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE = ROOT / "knowledge"
SWITCH_HEAD = "## 接话开关"
ANCHOR = "## 奶娃接法"
ARCHIVE = "## 历史资料与署名（原文保留）"


def apply_one(path: Path, switch_body: str, *, dry_run: bool = False) -> str:
    text = path.read_text(encoding="utf-8")
    switch_body = switch_body.strip()
    if not switch_body:
        return f"SKIP {path.name}：switch 为空"
    section = f"{SWITCH_HEAD}\n\n{switch_body}\n\n"

    # 只改正文主体，附录里的历史原文原样保留
    if ARCHIVE in text:
        main, sep, archive = text.partition(ARCHIVE)
        tail = sep + archive
    else:
        main, tail = text, ""

    replaced = False
    if SWITCH_HEAD in main:
        # 覆盖已有小节：从标题到下一个 ## 为止（但若紧跟奶娃接法则截止到它之前）
        start = main.index(SWITCH_HEAD)
        after = main[start + len(SWITCH_HEAD):]
        nxt = re.search(r"\n## ", after)
        end = start + len(SWITCH_HEAD) + (nxt.start() if nxt else len(after))
        main = main[:start] + section.rstrip("\n") + "\n\n" + main[end:].lstrip("\n")
        replaced = True
    elif ANCHOR in main:
        idx = main.index(ANCHOR)
        main = main[:idx] + section + main[idx:]
    else:
        return f"SKIP {path.name}：找不到 ## 奶娃接法"

    out = main.rstrip("\n") + "\n\n" + tail if tail else main
    if not dry_run:
        path.write_text(out, encoding="utf-8")
    return ("REDO " if replaced else "OK   ") + f"{path.name}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payloads", nargs="+")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    total = miss = 0
    for payload in args.payloads:
        records = json.loads(Path(payload).read_text(encoding="utf-8"))
        for record in records:
            rel = record["path"].removeprefix("knowledge/").strip()
            path = KNOWLEDGE / rel
            total += 1
            if not path.exists():
                print(f"MISS {rel}")
                miss += 1
                continue
            print(apply_one(path, record.get("switch", ""), dry_run=args.dry_run))
    print(f"合计 {total} 条，缺失 {miss} 条{'（演练）' if args.dry_run else ''}")
    return 1 if miss else 0


if __name__ == "__main__":
    sys.exit(main())
