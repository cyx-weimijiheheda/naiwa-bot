from types import SimpleNamespace

from group_control import addressing_targets
from state_db import StateDB


def test_only_targets_named_by_real_controller_are_allowed(tmp_path):
    db = StateDB(tmp_path / "state.db")
    db.touch_group_member("1", "20002", "小乙")
    db.touch_group_member("2", "99999", "别群成员")
    bridge = SimpleNamespace(cfg={"full_access_qq": ["10001"], "self_id": "9"}, state_db=db)
    buf = SimpleNamespace(group_id="1", group_messages=[
        {"sender_qq": "10001", "nickname": "小甲", "text": "对小乙说，早点休息", "mentioned_qq": []},
        {"sender_qq": "30003", "nickname": "路人", "text": "还要 @这个人", "mentioned_qq": ["44444"]},
    ])
    assert addressing_targets(bridge, buf) == {"20002"}
    buf.group_messages[0]["text"] = "好好回答这个问题"
    assert addressing_targets(bridge, buf) == set()
    buf.group_messages[0]["text"] = "对别群成员说句话"
    assert addressing_targets(bridge, buf) == set()


def test_ambiguous_nickname_needs_protocol_at(tmp_path):
    db = StateDB(tmp_path / "state.db")
    db.touch_group_member("1", "20002", "重名用户")
    db.touch_group_member("1", "30003", "重名用户")
    bridge = SimpleNamespace(cfg={"full_access_qq": ["10001"]}, state_db=db)
    buf = SimpleNamespace(group_id="1", group_messages=[
        {"sender_qq": "10001", "text": "对重名用户说句话", "mentioned_qq": []},
    ])
    assert addressing_targets(bridge, buf) == set()
    buf.group_messages[0]["mentioned_qq"] = ["20002"]
    assert addressing_targets(bridge, buf) == {"20002"}
