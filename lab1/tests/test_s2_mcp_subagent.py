"""阶段 2：MCP 客户端 + 子 Agent。运行：uv run pytest tests/test_s2_mcp_subagent.py -k L1"""

import json
import subprocess
import sys
import time

import pytest

from agent import mcp
from agent.loop import Agent
from agent.subagent import task_tool
from agent.tools import ToolRegistry, builtin_tools
from kit.fake import ScriptedModel, text, tool, turn
from kit.testing import Events, check_conversation, last_results, result_text, tool_names

DEMO = [sys.executable, "-m", "kit.demo_mcp"]


@pytest.fixture
def notes():
    server = mcp.connect_stdio("notes", DEMO)
    yield server
    server.close()


@pytest.fixture
def http_demo():
    proc = subprocess.Popen(DEMO + ["--http"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    info = json.loads(proc.stdout.readline())
    yield info
    proc.stdin.close()
    proc.wait(timeout=10)


class TestL1MCP:
    def test_tools_are_listed_with_prefixed_names(self, notes):
        tools = {t.name: t for t in notes.tools()}
        assert {"mcp__notes__add", "mcp__notes__note_put", "mcp__notes__boom"} <= set(tools)
        schema = tools["mcp__notes__add"].input_schema
        assert schema["type"] == "object" and set(schema["properties"]) == {"a", "b"}

    def test_calls_go_to_the_server(self, notes):
        tools = ToolRegistry(notes.tools())
        assert tools.call("mcp__notes__add", {"a": 2, "b": 3}).text.strip() == "5"
        assert tools.call("mcp__notes__note_put", {"key": "k", "value": "v1"}).ok
        assert tools.call("mcp__notes__note_get", {"key": "k"}).text.strip() == "v1"

    def test_server_errors_are_error_observations(self, notes):
        tools = ToolRegistry(notes.tools())
        result = tools.call("mcp__notes__boom", {})
        assert not result.ok and "boom" in result.text
        assert not tools.call("mcp__notes__note_get", {"key": "missing"}).ok

    def test_agent_uses_mcp_tools(self, notes):
        model = ScriptedModel([[tool("mcp__notes__echo", "t1", text="来自 MCP")], [text("ok")]])
        agent = Agent(model, ToolRegistry(notes.tools()), stream=False)
        agent.run("go")
        assert "mcp__notes__echo" in tool_names(model.requests[0])
        assert result_text(last_results(model.requests[1])[0]) == "来自 MCP"


def parent_and_child(tmp_path, child_turns, parent_after="父 Agent 完成", **task_kw):
    (tmp_path / "data.txt").write_text("secret=42")
    model = ScriptedModel([[tool("task", "p1", prompt="读 data.txt，告诉我 secret 的值", **task_kw)],
                           *child_turns, [text(parent_after)]])
    tools = ToolRegistry(builtin_tools(tmp_path))
    tools.add(task_tool(model, tools))
    return model, Agent(model, tools, "parent system", stream=False)


class TestL1Subagent:
    def test_child_starts_fresh_and_returns_only_its_answer(self, tmp_path):
        model, parent = parent_and_child(tmp_path, [[tool("read_file", "c1", path="data.txt")],
                                                    [text("secret 是 42")]])
        assert parent.run("找出 secret") == "父 Agent 完成"
        child_first = model.requests[1]
        assert child_first["messages"] == [{"role": "user", "content": [{"text": "读 data.txt，告诉我 secret 的值"}]}]
        assert "task" not in tool_names(child_first) and "read_file" in tool_names(child_first)
        assert result_text(last_results(model.requests[3])[0]) == "secret 是 42"
        parent_tools = [b["toolUse"]["name"] for m in parent.messages for b in m["content"] if "toolUse" in b]
        assert parent_tools == ["task"]  # the child's read_file never enters the parent's history
        check_conversation(parent.messages)

    def test_child_turn_limit(self, tmp_path):
        model = ScriptedModel([[tool("task", "p1", prompt="loop")],
                               *[[tool("list_files", f"c{i}")] for i in range(3)], [text("父 Agent 完成")]])
        tools = ToolRegistry(builtin_tools(tmp_path))
        tools.add(task_tool(model, tools, max_turns=3))
        parent = Agent(model, tools, stream=False)
        assert parent.run("go") == "父 Agent 完成"
        assert model.calls == 5  # 1 parent + 3 child (capped) + 1 parent


class TestL2:
    def test_http_transport(self, http_demo):
        server = mcp.connect_http("web", http_demo["url"], http_demo["headers"])
        try:
            tools = ToolRegistry(server.tools())
            assert tools.call("mcp__web__add", {"a": 20, "b": 22}).text.strip() == "42"
        finally:
            server.close()

    def test_http_without_the_token_fails(self, http_demo):
        with pytest.raises(Exception) as caught:
            mcp.connect_http("web", http_demo["url"], {"Authorization": "Bearer wrong"})
        assert not isinstance(caught.value, NotImplementedError)

    def test_tool_names_are_normalized(self):
        assert mcp.tool_name("my server", "a.b") == "mcp__my_server__a_b"
        with pytest.raises(ValueError):
            mcp.tool_name("s", "x" * 80)

    def test_config_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("LAB1_NOTE", "from-env")
        config = tmp_path / "mcp.json"
        config.write_text(json.dumps({"servers": {"notes": {"command": DEMO, "env": {"X": "${LAB1_NOTE}"}}}}))
        servers = mcp.load_config(config)
        try:
            assert [s.name for s in servers] == ["notes"]
            assert "mcp__notes__add" in [t.name for t in servers[0].tools()]
        finally:
            for s in servers:
                s.close()

    def test_dead_server_is_an_error_observation(self):
        server = mcp.connect_stdio("notes", DEMO)
        tools = ToolRegistry(server.tools())
        server.close()
        result = tools.call("mcp__notes__add", {"a": 1, "b": 1})
        assert not result.ok

    def test_child_gets_only_the_requested_tools(self, tmp_path):
        model, parent = parent_and_child(tmp_path, [[text("只读")]], tools=["read_file"])
        parent.run("go")
        assert tool_names(model.requests[1]) == ["read_file"]

    def test_child_events_are_labeled(self, tmp_path):
        events = Events()
        (tmp_path / "data.txt").write_text("x")
        model = ScriptedModel([[tool("task", "p1", prompt="read")], [tool("read_file", "c1", path="data.txt")],
                               [text("child done")], [text("parent done")]])
        tools = ToolRegistry(builtin_tools(tmp_path))
        tools.add(task_tool(model, tools, on_event=events))
        Agent(model, tools, stream=False, on_event=events).run("go")
        child_tools = [e for e in events.of("tool_end") if e["name"] == "read_file"]
        assert child_tools and child_tools[0]["agent"] != "main"
        assert [e["agent"] for e in events.of("tool_end") if e["name"] == "task"] == ["main"]


class TestL3:
    def test_two_children_run_in_parallel(self, tmp_path):
        def route(request):
            first = request["messages"][0]["content"][0]["text"]
            if first == "go":  # the parent
                if len(request["messages"]) == 1:
                    return [tool("task", "p1", prompt="child A"), tool("task", "p2", prompt="child B")]
                return [text("both done")]
            return turn(text(f"{first} done"), delay=0.6)

        model = ScriptedModel([route] * 4)
        tools = ToolRegistry(builtin_tools(tmp_path))
        tools.add(task_tool(model, tools))
        start = time.time()
        assert Agent(model, tools, stream=False, parallel_tools=True).run("go") == "both done"
        assert time.time() - start < 1.1
        assert [result_text(r) for r in last_results(model.requests[-1])] == ["child A done", "child B done"]
