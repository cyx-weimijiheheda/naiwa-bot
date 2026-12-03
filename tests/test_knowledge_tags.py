import asyncio
import json
import sqlite3

import pytest

from knowledge_tags import describe_document
from rag import scan_docs, search_knowledge
from state_db import StateDB


def write_topic(path, ident, aliases, tags, body):
    path.write_text("---\n" + "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in {
        "id": ident, "title": ident, "aliases": aliases, "tags": tags,
        "evidence_status": "传播样本可核，首创待核实",
    }.items()) + "\n---\n" + body)


def test_unknown_keyword_routes_to_topic_and_reads_full_body(tmp_path):
    body = "# 司凤音乐\n\n稀碎编曲与反差演唱。\n\n" + "具体出处与语境说明。" * 600
    write_topic(tmp_path / "sifeng.md", "meme:sifeng-music", ["邦吧邦吧", "司凤版"], ["系列:司凤", "形式:AI二创"], body)
    db = StateDB(tmp_path / "state.db")
    asyncio.run(scan_docs([tmp_path], db))
    topics = db.find_knowledge_topics("邦吧邦吧是什么意思？")
    assert topics[0]["topic_id"] == "meme:sifeng-music"
    assert "邦吧邦吧" in topics[0]["matched_keywords"]
    page = db.read_knowledge_topic(topics[0]["topic_id"], limit=100)
    assert page["content"] == body[:100]
    assert page["next_offset"] == 100
    assert db.read_knowledge_topic(topics[0]["topic_id"], offset=100)["content"].startswith(body[100:150])
    assert "条目 meme:sifeng-music" in search_knowledge(db, "邦吧邦吧")
    assert db.read_knowledge_topic("/etc/passwd") is None


def test_tags_intersect_and_count_documents_not_chunks(tmp_path):
    write_topic(tmp_path / "a.md", "a", ["滚木"], ["系列:滚木", "平台:B站"], "空白不可观测。" * 300)
    write_topic(tmp_path / "b.md", "b", [], ["系列:滚木", "平台:贴吧"], "空白与二创。")
    db = StateDB(tmp_path / "state.db")
    asyncio.run(scan_docs([tmp_path], db))
    tags = {row["tag"]: row["documents"] for row in db.list_knowledge_tags("系列:")}
    assert tags["系列:滚木"] == 2
    hits = db.search_documents("", tags=["系列:滚木", "平台:B站"])
    assert len(hits) == 1
    assert hits[0]["title"] == "a"
    assert all(hit["title"] == "a" for hit in db.search_documents("空白", tags=["平台:B站"]))
    assert db.search_documents("空白", tags=["不存在的标签"]) == []
    assert "本地知识库没有找到" in search_knowledge(db, "滚木", tags=["不存在的标签"])


def test_shared_alias_stays_ambiguous_but_duplicate_topic_id_is_rejected(tmp_path):
    write_topic(tmp_path / "a.md", "mj:trigger", ["MJ"], ["系列:蜘蛛侠彩蛋"], "MJ 彩蛋讨论。")
    write_topic(tmp_path / "b.md", "mj:universe", ["MJ"], ["系列:MJ宇宙"], "AI校园二创。")
    db = StateDB(tmp_path / "state.db")
    asyncio.run(scan_docs([tmp_path], db))
    assert {row["topic_id"] for row in db.find_knowledge_topics("ｍｊ")} == {"mj:trigger", "mj:universe"}
    write_topic(tmp_path / "b.md", "mj:trigger", [], [], "错误的重复条目。")
    with pytest.raises(sqlite3.IntegrityError):
        asyncio.run(scan_docs([tmp_path], db))
    # 原子替换失败时旧的完整索引/正文/标签都还在。
    assert db.read_knowledge_topic("mj:universe")["content"] == "AI校园二创。"
    assert any(row["tag"] == "系列:MJ宇宙" for row in db.list_knowledge_tags())


def test_latin_aliases_respect_word_boundaries_next_to_chinese(tmp_path):
    write_topic(tmp_path / "a.md", "clannad", ["AS", "MJ"], [], "名称说明。")
    db = StateDB(tmp_path / "state.db")
    asyncio.run(scan_docs([tmp_path], db))
    assert not db.find_knowledge_topics("please explain the task")
    assert db.find_knowledge_topics("ｍｊ是什么")[0]["topic_id"] == "clannad"
    assert db.find_knowledge_topics("Tell me about MJ, please")[0]["topic_id"] == "clannad"
    assert not db.find_knowledge_topics("mjextra")


def test_overlapping_roots_do_not_duplicate_and_navigation_is_not_indexed(tmp_path):
    nested = tmp_path / "sub"
    nested.mkdir()
    write_topic(nested / "entry.md", "one", [], [], "唯一条目。")
    (tmp_path / "nav.md").write_text('---\nindex: false\n---\n# 导航\n唯一条目。')
    db = StateDB(tmp_path / "state.db")
    assert asyncio.run(scan_docs([tmp_path, nested], db)) == 1
    assert len(db.search_documents("唯一条目")) == 1


def test_metadata_does_not_invent_origin_year_or_execute_yaml(tmp_path):
    path = tmp_path / "未核实.md"
    metadata, body = describe_document(path, "# 一个梗\n抓取日期 2026-12-03；原始出处尚未核实。", tmp_path)
    assert not any("年份" in tag for tag in metadata["tags"])
    assert metadata["evidence_status"] == "出处待核实"
    assert body.startswith("# 一个梗")


def test_catalog_audit_separates_duplicate_content_from_ambiguous_aliases(tmp_path):
    from tools.tag_knowledge import audit_documents, build_catalog

    write_topic(tmp_path / "a.md", "a", ["MJ"], [], "内容一。")
    write_topic(tmp_path / "b.md", "b", ["MJ"], [], "内容二。")
    audit = audit_documents(tmp_path)
    assert audit["ambiguous_aliases"] == {"mj": ["a.md", "b.md"]}
    assert not audit["duplicate_ids"]
    assert len(build_catalog(tmp_path)["documents"]) == 2
    # 完全相同的正文即使换了文件名/ID，也不能再生成一份目录。
    write_topic(tmp_path / "b.md", "b", [], [], "内容一。")
    with pytest.raises(ValueError, match="重复"):
        build_catalog(tmp_path)
    (tmp_path / "b.md").write_text("[失效链接](missing.md)")
    assert audit_documents(tmp_path)["broken_links"] == [{"document": "b.md", "target": "missing.md"}]
