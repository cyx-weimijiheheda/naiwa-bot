"""从真实梗词找资料正文，防止整理目录时丢失别名、拆出重复条目或破坏链接。"""

import asyncio
from pathlib import Path

import pytest

from rag import scan_docs
from state_db import StateDB
from tools.tag_knowledge import audit_documents

KNOWLEDGE = Path(__file__).resolve().parent.parent / "knowledge"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    db = StateDB(tmp_path_factory.mktemp("corpus") / "state.db")
    asyncio.run(scan_docs([KNOWLEDGE], db))
    yield db
    db.close()


@pytest.mark.parametrize(("keyword", "topic_id"), [
    ("滚木怎么来的", "meme:gunmu"),
    ("飞8分钱", "meme:fei-eight-cents"),
    ("邦吧邦吧", "meme:sifeng-music"),
    ("司凤忍者", "meme:sifeng-wall"),
    ("十八码", "meme:old-pastor"),
    ("老牧师乐队", "meme:pastor-band"),
    ("灭建国", "meme:mj-universe"),
    ("钢塞侠", "meme:gangsai-67"),
    ("团子大家族", "work:clannad"),
    ("El Psy Kongroo", "work:steins-gate"),
    ("届不到", "work:white-album-2"),
    ("好船", "work:school-days"),
    ("麻婆", "work:fate-stay-night"),
    ("高性能机器人", "work:atri"),
    ("柚子厨四书五经", "franchise:yuzusoft"),
    ("Just Monika", "work:ddlc"),
    ("良穗", "work:the-hungry-lamb"),
    ("应急食品", "game:genshin"),
    ("王下一桶", "game:star-rail"),
    ("博士还不能休息哦", "game:arknights"),
    ("根本没有这种邦布", "game:zenless"),
    ("上朝要称陛下", "game:wuthering"),
    ("银行不妙曲", "game:blue-archive"),
    ("过劳孔明", "game:fgo"),
    ("接头霸王", "game:priconne"),
    ("Doro", "game:nikke"),
    ("404小队", "game:girls-frontline"),
    ("猫车", "game:monster-hunter"),
    ("犹豫就会败北", "game:sekiro"),
    ("苦力怕", "game:minecraft"),
    ("呀哈哈", "game:zelda"),
    ("蒜头王八", "game:pokemon"),
    ("考全押", "game:rhythm"),
    ("手牌事故", "game:yugioh"),
    ("皮蛋", "game:valorant"),
    ("曼波", "franchise:umamusume"),
])
def test_keyword_finds_readable_canonical_topic(corpus, keyword, topic_id):
    candidates = corpus.find_knowledge_topics(keyword)
    assert topic_id in {row["topic_id"] for row in candidates}
    topic = corpus.read_knowledge_topic(topic_id)
    assert len(topic["content"]) > 200
    assert topic["sources"]


def test_corpus_has_no_duplicate_identity_body_or_broken_local_links():
    audit = audit_documents(KNOWLEDGE)
    for key in ("duplicate_ids", "duplicate_titles", "duplicate_bodies", "broken_links"):
        assert not audit[key], (key, audit[key])
