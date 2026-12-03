"""知识库元数据：JSON 值的 Markdown 头部、可重建目录和保守的旧资料标签。"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

SERIES = {
    "滚木": ("滚木", "棍母", "棍木", "地棍母说"),
    "电棍": ("电棍", "OTTO", "吉吉国", "踩踩背"),
    "飞八分钱": ("飞八分钱", "飞8分钱", "飞吧分钱", "张顺飞", "干飞马"),
    "老牧师": ("老牧师", "十八码", "18码", "司老凤"),
    "司凤": ("司凤", "司鳳", "司老凤", "邦吧邦吧"),
    "MJ宇宙": ("MJ宇宙", "mj宇宙", "灭建国", "钢塞侠", "67餐厅"),
    "哈基米": ("哈基米", "哈吉拉米", "曼波"),
    "意大利脑腐": ("意大利脑腐", "Italian Brainrot", "Tralalero", "Tung Tung"),
}


def string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(item.strip() for item in value if isinstance(item, str) and item.strip()))


def normalize_keyword(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def split_metadata(text: str) -> tuple[dict[str, Any], str]:
    """头部每行 key: JSON，避免增加 YAML 依赖；正文与元数据分开索引。"""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}, text
    metadata = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        try:
            metadata[key.strip()] = json.loads(value.strip())
        except json.JSONDecodeError:
            metadata[key.strip()] = value.strip()
    return metadata, text[end + 5:]


def evidence_tier(status: str) -> str:
    """把逐条写的证据说明收敛成可筛选的档位，原文仍留在 evidence_status。"""
    if "未逐项复核" in status or "待核实" in status or "不可考" in status or "尚未核实" in status:
        return "部分待核实"
    if "可核" in status or "有直接用例" in status:
        return "有可核来源"
    return "未逐项复核"


def describe_document(path: Path, text: str, root: Path) -> tuple[dict[str, Any], str]:
    explicit, body = split_metadata(text)
    relative = path.relative_to(root).as_posix()
    heading = re.search(r"^#\s+(.+)$", body, re.M)
    title = str(explicit.get("title") or (heading[1] if heading else path.name))
    tags = []
    if "梗详解" in relative:
        tags += ["类型:网络梗", "用途:接梗"]
    elif "番剧详解" in relative:
        tags += ["类型:番剧", "用途:作品讨论"]
    elif "作品详解" in relative:
        tags += ["类型:作品", "用途:作品讨论"]
    elif "游戏圈详解" in relative:
        tags += ["类型:游戏圈", "用途:游戏讨论"]
    elif any(word in path.stem for word in ("人设", "奶蛙", "语气", "正反例", "骂人", "性话题")):
        tags += ["类型:人设", "用途:说话风格"]
    else:
        tags += ["类型:资料索引"]
    if "bilibili.com" in body or "B站" in body:
        tags.append("平台:B站")
    if "tieba.baidu.com" in body or "贴吧" in body:
        tags.append("平台:贴吧")
    if "douyin.com" in body:
        tags.append("平台:抖音")
    for series, terms in SERIES.items():
        if any(term.casefold() in body.casefold() for term in terms):
            tags.append(f"系列:{series}")
    for word, tag in (("鬼畜", "形式:鬼畜"), ("音MAD", "形式:音MAD"), ("AI生成", "形式:AI二创"), ("叠字", "形式:叠字")):
        if word in body:
            tags.append(tag)
    # 只识别旧索引明确给出的年份，不把抓取日期或百科修订时间当起源。
    year = re.search(r"原索引标注年份[：:]\s*((?:19|20)\d{2})", body)
    if year:
        tags.append(f"索引年份:{year[1]}")
    aliases = string_list(explicit.get("aliases"))
    alias_line = re.search(r"检索别名[：:]([^\n]+)", body)
    if alias_line:
        aliases += [part.strip(" 。") for part in re.split(r"[；;]", alias_line[1]) if part.strip(" 。")]
    sources = string_list(explicit.get("sources")) or list(dict.fromkeys(re.findall(r"\]\((https?://[^\s)]+)\)", body)))
    status = str(explicit.get("evidence_status") or "旧资料未逐项复核")
    if not explicit.get("evidence_status") and re.search(r"源头尚未核实|原始出处尚未核实|未找到可核实", body):
        status = "出处待核实"
    explicit_tags = string_list(explicit.get("tags"))
    if any(tag.startswith("类型:") for tag in explicit_tags):
        tags = [tag for tag in tags if not tag.startswith("类型:")]
    # 证据状态是正文说明，逐条原文放进 evidence_status；标签只保留少数标准档位，
    # 否则每条不同的描述会生成几百个只有一篇的标签，检索时反而没法筛。
    tags += [tag for tag in explicit_tags if not tag.startswith("考据:")]
    tags.append(f"考据:{evidence_tier(status)}")
    metadata = {
        "id": str(explicit.get("id") or relative.removesuffix(".md")),
        "title": title,
        "aliases": list(dict.fromkeys(aliases)),
        "tags": list(dict.fromkeys(tags)),
        "sources": sources,
        "evidence_status": status,
        "tag_method": "人工头部+规则补充" if explicit else "规则推断，未逐项人工复核",
        "index": explicit.get("index", True) is not False,
    }
    return metadata, body


def load_catalog(root: Path) -> dict[str, dict[str, Any]]:
    path = root / "catalog.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("documents", {}) if isinstance(data, dict) else {}
