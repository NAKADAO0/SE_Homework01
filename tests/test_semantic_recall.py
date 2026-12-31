"""Retrieval must work with a model, without one, and with an unrelated question."""

from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest

from code_analyzer.core.memory import ConversationMemory
from code_analyzer.core.recall import RecallHit, retrieve
from code_analyzer.core.semantic import SemanticIndex, read_verified


def history(query, earlier, index):
    m = ConversationMemory(max_messages=4)
    m.semantic = index
    for question in [*earlier, "检查脚本入口"]:
        m.add_user_message(question)
        m.add_assistant_message("回答不会进入语义索引")
    m.add_user_message(query)
    m.get_messages()
    return m


def test_vectors_find_a_paraphrase_and_reuse_only_session_embeddings():
    enc = Mock(side_effect=lambda batch: [(1.0, 0.0) if "雪" in item or "低温" in item
                                          else (0.0, 1.0) for item in batch])
    index = SemanticIndex(encoder=enc)
    m = history("低温结冰要带什么？", ["雪天必须携带防滑链", "所有订单保留发票"], index)
    assert [r.turn for r in m.last_context.recalled] == [1]
    assert m.last_context.recalled[0].method == "vector"
    assert index.size > 0
    calls = enc.call_count
    m.get_messages()
    assert enc.call_count == calls
    assert all("回答不会" not in repr(c) for c in enc.call_args_list)
    assert "embedding" not in m.to_json()
    m.clear()
    assert index.size == 0


@pytest.mark.parametrize(("earlier", "question"), [
    ("重复记录只留一个", "数据应该如何去重？"),
    ("最高分相同时取末个位置", "并列最大值怎么办？"),
    ("时间记录使用 UTC", "时间戳按哪个时区？"),
    ("禁止使用二进制浮点数表示货款", "价格精度有什么约定？"),
])
def test_local_concepts_still_work_without_model_files(earlier, question, monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    m = history(question, [earlier, "确认工具配置"], SemanticIndex())
    assert [r.turn for r in m.last_context.recalled] == [1]
    assert m.last_context.recalled[0].method in {"concept", "lexical"}
    assert not list(tmp_path.iterdir())


def test_unrelated_or_ambiguous_neighbours_do_not_invent_a_hit():
    candidates = [RecallHit(1, "先确认表单输入"), RecallHit(2, "整型溢出应当报错")]
    index = Mock()
    index.scores.return_value = [0.35, 0.29]
    assert not retrieve("压缩比的上限是多少？", candidates, semantic=index)
    index.scores.return_value = [0.56, 0.555]
    assert not retrieve("压缩比的上限是多少？", candidates, semantic=index)


def test_identifier_and_explicit_turn_have_priority():
    index = Mock()
    index.scores.return_value = [0.93, 0.30]
    hits = [RecallHit(1, "find_max 不得修改参数"), RecallHit(2, "sum_price 精度为两位")]
    assert retrieve("sum_price 如何计算？", hits, semantic=index)[0].turn == 2
    index.reset_mock()
    assert [r.turn for r in retrieve("查看第 1 轮", hits, semantic=index)] == [1]
    index.scores.assert_not_called()


def test_no_embedding_of_raw_prompts_credentials_or_tool_outputs():
    enc = Mock(side_effect=lambda rows: [(0.0, 1.0)] * len(rows))
    m = ConversationMemory(max_messages=4)
    m.semantic = SemanticIndex(encoder=enc)
    for focus in ("订单必须按时提交", "密码=private-placeholder", "def forbidden(): pass", "介绍计时器"):
        m.add_user_message("这里是完整源码", focus=focus)
        m.add_assistant_message("不能索引的回答")
    m.add_user_message("这里是完整源码", focus="多久需要完成交易？")
    m.get_messages()
    logged = repr(enc.call_args_list)
    assert "订单" in logged
    assert not any(x in logged for x in ("完整源码", "private-placeholder", "forbidden", "不能索引"))
    m.load_from_json(m.to_json())
    assert m.semantic.size == 0


def test_failed_encoder_falls_back_to_local_lookup():
    index = SemanticIndex(encoder=Mock(side_effect=RuntimeError("unavailable")))
    m = history("陀螺仪如何调整？", ["陀螺仪需要校准"], index)
    assert m.last_context.recalled[0].turn == 1
    assert index.status == "unavailable"


def test_reject_changed_or_oversized_model_files(tmp_path):
    path = tmp_path / "weights"
    path.write_bytes(b"valid")
    stamp = sha256(b"valid").hexdigest()
    assert read_verified(path, 5, stamp) == b"valid"
    for damaged in (b"other", b"valid-more", b"sm"):
        path.write_bytes(damaged)
        with pytest.raises(ValueError):
            read_verified(path, 5, stamp)


def test_installer_validates_downloads_and_skips_verified_files(tmp_path, monkeypatch):
    from io import BytesIO
    from code_analyzer import prepare_memory

    stamp = sha256(b"valid").hexdigest()
    monkeypatch.setattr(prepare_memory, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(prepare_memory, "ASSETS", {"onnx/sample.onnx": (5, stamp)})
    response = Mock(side_effect=[BytesIO(b"wrong"), BytesIO(b"valid")])
    monkeypatch.setattr(prepare_memory, "urlopen", response)
    path = tmp_path / "sample.onnx"
    path.write_bytes(b"prior")
    with pytest.raises(ValueError):
        prepare_memory.install()
    assert path.read_bytes() == b"prior"
    assert prepare_memory.install() == tmp_path
    assert path.read_bytes() == b"valid"
    prepare_memory.install()
    assert response.call_count == 2


def test_index_is_bounded_and_invalid_vectors_never_count_as_confidence():
    enc = Mock(side_effect=lambda batch: [(1.0, 0.0) for _ in batch])
    index = SemanticIndex(encoder=enc)
    for i in range(3):
        assert len(index.scores("q", [f"{i}-{j}" for j in range(300)])) == 128
        assert index.size <= 256
    assert max(len(call.args[0]) for call in enc.call_args_list) <= 12
    for invalid in [(0, 0), (float("nan"), 1), (float("inf"), 0)]:
        index = SemanticIndex(encoder=lambda rows: [invalid for _ in rows])
        assert index.scores("q", ["a"]) == []
        assert index.status == "unavailable"
