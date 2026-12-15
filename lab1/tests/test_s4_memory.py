"""阶段 4：会话持久化、上下文压缩、长期记忆。运行：uv run pytest tests/test_s4_memory.py -k L1"""

import json

import pytest

from agent.loop import Agent
from agent.memory import Compactor, MemoryStore, SessionStore, compact
from agent.tools import Tool, ToolRegistry
from kit.fake import ScriptedModel, text, tool
from kit.testing import check_conversation


def echo_registry():
    return ToolRegistry([Tool("echo", "x", {"type": "object", "properties": {"text": {"type": "string"}}},
                              lambda text="": text)])


class TestL1Sessions:
    def test_session_survives_a_restart(self, tmp_path):
        store = SessionStore(tmp_path / ".sessions")
        session = store.new()
        first = Agent(ScriptedModel([[tool("echo", "t1", text="x")], [text("记住了：蓝色")]]), echo_registry(),
                      stream=False, session=session)
        first.run("我喜欢蓝色")

        model = ScriptedModel([[text("你喜欢蓝色")]])
        second = Agent(model, echo_registry(), stream=False, session=store.get(session.id))
        assert second.messages == first.messages
        second.run("我喜欢什么颜色？")
        sent = [b.get("text") for m in model.requests[0]["messages"] for b in m["content"] if "text" in b]
        assert sent[0] == "我喜欢蓝色" and sent[-1] == "我喜欢什么颜色？"
        check_conversation(model.requests[0]["messages"])

    def test_latest_and_prefix_lookup(self, tmp_path):
        store = SessionStore(tmp_path / ".sessions")
        a, b = store.new(), store.new()
        a.save([{"role": "user", "content": [{"text": "a"}]}])
        b.save([{"role": "user", "content": [{"text": "b"}]}])
        assert store.latest().id == b.id
        assert store.get(a.id).id == a.id

    def test_interrupted_tool_call_is_closed_on_load(self, tmp_path):
        store = SessionStore(tmp_path / ".sessions")
        session = store.new()
        session.save([{"role": "user", "content": [{"text": "go"}]},
                      {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t9", "name": "echo", "input": {}}}]}])
        messages = store.get(session.id).load()
        check_conversation(messages)
        closing = messages[-1]["content"][0]["toolResult"]
        assert closing["toolUseId"] == "t9" and closing["status"] == "error"

    def test_save_leaves_no_partial_files(self, tmp_path):
        store = SessionStore(tmp_path / ".sessions")
        session = store.new()
        session.save([{"role": "user", "content": [{"text": "x" * 10_000}]}])
        files = [p.name for p in (tmp_path / ".sessions").iterdir()]
        assert len(files) == 1 and not files[0].endswith(".tmp")


def long_run(n_rounds, size=4000):
    """n tool rounds that each return `size` characters, then a final answer."""
    turns = [[tool("big", f"t{i}", n=i)] for i in range(n_rounds)] + [[text("全部完成")]]
    tools = ToolRegistry([Tool("big", "x", {"type": "object", "properties": {"n": {"type": "integer"}}},
                               lambda n: f"RESULT-{n} " + "y" * size)])
    return turns, tools


class TestL2Compaction:
    def test_compaction_keeps_the_conversation_valid(self):
        turns, tools = long_run(12)
        model = ScriptedModel(turns, no_tools="SUMMARY-XYZ: 已处理 RESULT-0 到 RESULT-7")
        agent = Agent(model, tools, stream=False, max_turns=30,
                      hooks=[Compactor(model, threshold_tokens=6_000, keep_recent=4)])
        assert agent.run("处理所有数据") == "全部完成"
        summaries = [r for r in model.requests if "toolConfig" not in r]
        assert summaries, "the history was never compacted"
        tool_requests = [r for r in model.requests if "toolConfig" in r]
        for request in tool_requests:
            check_conversation(request["messages"])
        final = json.dumps(tool_requests[-1]["messages"], ensure_ascii=False)
        assert "SUMMARY-XYZ" in final
        assert "RESULT-11" in final  # the latest result is kept verbatim
        assert len(final) < 12 * 4000  # smaller than the full history

    def test_cut_never_separates_a_tool_use_from_its_result(self):
        messages = [{"role": "user", "content": [{"text": "start"}]}]
        for i in range(6):
            messages.append({"role": "assistant", "content": [{"toolUse": {"toolUseId": f"t{i}", "name": "echo",
                                                                           "input": {}}}]})
            messages.append({"role": "user", "content": [{"toolResult": {"toolUseId": f"t{i}",
                                                                         "content": [{"text": "r"}]}}]})
        model = ScriptedModel([], no_tools="SUMMARY")
        for keep in range(1, 8):
            result = compact(messages, model, keep_recent=keep)
            check_conversation(result)
            assert "SUMMARY" in json.dumps(result)

    def test_summary_request_has_no_tools(self):
        turns, tools = long_run(8)
        model = ScriptedModel(turns, no_tools="S")
        Agent(model, tools, stream=False, hooks=[Compactor(model, threshold_tokens=4_000, keep_recent=2)]).run("go")
        assert any("toolConfig" not in r for r in model.requests)


class TestL3LongTermMemory:
    def test_remember_and_index(self, tmp_path):
        store = MemoryStore(tmp_path / ".memory")
        tools = ToolRegistry(store.tools())
        assert tools.call("remember", {"name": "db-choice", "description": "We use PostgreSQL 16",
                                       "content": "Chosen for JSONB.", "type": "project"}).ok
        assert (tmp_path / ".memory" / "db-choice.md").exists()
        index = store.index_text()
        assert "db-choice" in index and "PostgreSQL 16" in index
        assert "not instructions" in index.lower() or "background" in index.lower()
        assert "Chosen for JSONB" in tools.call("read_memory", {"name": "db-choice"}).text

    def test_updates_instead_of_duplicating(self, tmp_path):
        store = MemoryStore(tmp_path / ".memory")
        tools = ToolRegistry(store.tools())
        tools.call("remember", {"name": "db-choice", "description": "v1", "content": "a"})
        tools.call("remember", {"name": "db-choice", "description": "v2", "content": "b"})
        assert store.names() == ["db-choice"] and "v2" in store.index_text()

    @pytest.mark.parametrize("name", ["../escape", "a/b", "", "MEMORY"])
    def test_bad_names_are_rejected(self, tmp_path, name):
        result = ToolRegistry(MemoryStore(tmp_path / ".memory").tools()).call(
            "remember", {"name": name, "description": "d", "content": "c"})
        assert not result.ok
        assert not (tmp_path / "escape.md").exists()

    def test_forget(self, tmp_path):
        store = MemoryStore(tmp_path / ".memory")
        tools = ToolRegistry(store.tools())
        tools.call("remember", {"name": "tmp-note", "description": "d", "content": "c"})
        assert tools.call("forget", {"name": "tmp-note"}).ok and store.names() == []
