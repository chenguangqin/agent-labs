"""阶段 1：ReAct 循环 + 工具 + 流式输出。运行：uv run pytest tests/test_s1_loop.py -k L1"""

import time

import pytest
from botocore.exceptions import ClientError

from agent.loop import Agent
from agent.tools import MAX_OUTPUT, Tool, ToolError, ToolRegistry, ToolResult, builtin_tools
from kit.fake import ScriptedModel, text, tool, turn
from kit.testing import Events, check_conversation, last_results, result_text


def echo_tool(calls=None):
    def echo(text: str) -> str:
        if calls is not None:
            calls.append(text)
        return text

    return Tool("echo", "Return the text.", {"type": "object", "properties": {"text": {"type": "string"}},
                                             "required": ["text"]}, echo)


def registry(*extra):
    return ToolRegistry([echo_tool(), *extra])


class TestL1:
    def test_text_only_reply_ends_the_loop(self):
        model = ScriptedModel([[text("你好")]])
        agent = Agent(model, registry(), stream=False)
        assert agent.run("hi") == "你好"
        assert model.calls == 1
        assert agent.messages == [{"role": "user", "content": [{"text": "hi"}]},
                                  {"role": "assistant", "content": [{"text": "你好"}]}]

    def test_request_has_system_prompt_and_tool_specs(self):
        model = ScriptedModel([[text("ok")]])
        Agent(model, registry(), "You are helpful.", stream=False).run("hi")
        request = model.requests[0]
        assert request["system"] == [{"text": "You are helpful."}]
        spec = request["toolConfig"]["tools"][0]["toolSpec"]
        assert spec["name"] == "echo" and spec["inputSchema"]["json"]["required"] == ["text"]

    def test_tool_result_goes_back_with_the_same_id(self):
        calls = []
        model = ScriptedModel([[tool("echo", "t1", text="ping")], [text("done")]])
        agent = Agent(model, ToolRegistry([echo_tool(calls)]), stream=False)
        assert agent.run("go") == "done"
        assert calls == ["ping"]
        results = last_results(model.requests[1])
        assert [r["toolUseId"] for r in results] == ["t1"]
        assert result_text(results[0]) == "ping" and results[0].get("status", "success") == "success"
        assert len(agent.messages) == 4
        check_conversation(agent.messages)

    def test_several_tool_uses_answered_in_one_message_in_order(self):
        model = ScriptedModel([[text("两个"), tool("echo", "a", text="1"), tool("echo", "b", text="2")], [text("ok")]])
        agent = Agent(model, registry(), stream=False)
        agent.run("go")
        assert [r["toolUseId"] for r in last_results(model.requests[1])] == ["a", "b"]
        assert [result_text(r) for r in last_results(model.requests[1])] == ["1", "2"]
        check_conversation(agent.messages)

    def test_unknown_tool_is_an_error_observation(self):
        model = ScriptedModel([[tool("nope", "t1")], [text("sorry")]])
        assert Agent(model, registry(), stream=False).run("go") == "sorry"
        result = last_results(model.requests[1])[0]
        assert result["status"] == "error" and "nope" in result_text(result)

    @pytest.mark.parametrize("error", [ValueError("bad input"), ToolError("bad input")])
    def test_tool_exception_is_an_error_observation(self, error):
        def broken(**_):
            raise error

        tools = ToolRegistry([Tool("broken", "fails", {"type": "object", "properties": {}}, broken)])
        model = ScriptedModel([[tool("broken", "t1")], [text("handled")]])
        assert Agent(model, tools, stream=False).run("go") == "handled"
        result = last_results(model.requests[1])[0]
        assert result["status"] == "error" and "bad input" in result_text(result)

    def test_non_string_tool_output_is_serialized(self):
        tools = ToolRegistry([Tool("info", "x", {"type": "object", "properties": {}}, lambda: {"a": 1, "b": [2]})])
        model = ScriptedModel([[tool("info", "t1")], [text("ok")]])
        Agent(model, tools, stream=False).run("go")
        assert '"a": 1' in result_text(last_results(model.requests[1])[0])

    def test_max_turns_stops_a_runaway_loop(self):
        model = ScriptedModel([[tool("echo", f"t{i}", text="again")] for i in range(10)])
        agent = Agent(model, registry(), stream=False, max_turns=3)
        reply = agent.run("loop forever")  # must not raise
        assert isinstance(reply, str)
        assert model.calls == 3

    def test_roles_still_alternate_after_max_turns(self):
        model = ScriptedModel([[tool("echo", "t1", text="x")], [tool("echo", "t2", text="y")], [text("ok")]])
        agent = Agent(model, registry(), stream=False, max_turns=2)
        agent.run("first")
        assert agent.run("second") == "ok"
        check_conversation(model.requests[-1]["messages"])

    def test_history_is_kept_across_runs(self):
        model = ScriptedModel([[text("A")], [text("B")]])
        agent = Agent(model, registry(), stream=False)
        agent.run("one")
        agent.run("two")
        texts = [b["text"] for m in model.requests[1]["messages"] for b in m["content"]]
        assert texts == ["one", "A", "two"]

    def test_events_report_text_and_tools(self):
        events = Events()
        model = ScriptedModel([[text("看看"), tool("echo", "t1", text="x")], [text("完成")]])
        Agent(model, registry(), stream=False, on_event=events).run("go")
        start, end = events.of("tool_start")[0], events.of("tool_end")[0]
        assert (start["id"], start["name"], start["input"]) == ("t1", "echo", {"text": "x"})
        assert (end["id"], end["ok"], end["output"]) == ("t1", True, "x")
        assert events.index(start) < events.index(end)
        assert events.text() == "看看完成"


class TestL1BuiltinTools:
    def tools(self, tmp_path):
        return ToolRegistry(builtin_tools(tmp_path))

    def test_names(self, tmp_path):
        assert set(self.tools(tmp_path).names()) >= {"read_file", "write_file", "edit_file", "list_files", "bash"}

    def test_write_read_edit(self, tmp_path):
        tools = self.tools(tmp_path)
        assert tools.call("write_file", {"path": "src/a.txt", "content": "hello world\n"}).ok
        assert (tmp_path / "src/a.txt").read_text() == "hello world\n"
        assert "hello world" in tools.call("read_file", {"path": "src/a.txt"}).text
        assert tools.call("edit_file", {"path": "src/a.txt", "old_text": "world", "new_text": "lab"}).ok
        assert (tmp_path / "src/a.txt").read_text() == "hello lab\n"
        assert "src/a.txt" in tools.call("list_files", {}).text

    def test_edit_requires_a_match(self, tmp_path):
        tools = self.tools(tmp_path)
        (tmp_path / "a.txt").write_text("abc")
        result = tools.call("edit_file", {"path": "a.txt", "old_text": "zzz", "new_text": "y"})
        assert not result.ok and (tmp_path / "a.txt").read_text() == "abc"

    def test_read_missing_file_is_an_error(self, tmp_path):
        assert not self.tools(tmp_path).call("read_file", {"path": "missing.txt"}).ok

    def test_bash_runs_in_the_workspace(self, tmp_path):
        (tmp_path / "marker.txt").write_text("x")
        result = self.tools(tmp_path).call("bash", {"command": "ls && echo err >&2"})
        assert result.ok and "marker.txt" in result.text and "err" in result.text

    def test_bash_failure_reports_exit_code(self, tmp_path):
        result = self.tools(tmp_path).call("bash", {"command": "exit 3"})
        assert not result.ok and "3" in result.text

    def test_bash_timeout(self, tmp_path):
        start = time.time()
        result = self.tools(tmp_path).call("bash", {"command": "sleep 20", "timeout": 1})
        assert not result.ok and time.time() - start < 10


class TestL2:
    def test_streaming_uses_converse_stream(self):
        class StreamOnly(ScriptedModel):
            def converse(self, **_):
                raise AssertionError("stream=True must call converse_stream")

        model = StreamOnly([[text("streamed")]])
        assert Agent(model, registry(), stream=True).run("hi") == "streamed"

    def test_streamed_text_arrives_in_pieces(self):
        events = Events()
        model = ScriptedModel([[text("a fairly long reply that is split into chunks")]], chunk=3)
        reply = Agent(model, registry(), stream=True, on_event=events).run("hi")
        assert reply == "a fairly long reply that is split into chunks"
        assert len(events.of("text")) > 5 and events.text() == reply

    def test_streaming_builds_the_same_messages(self):
        script = lambda: [[text("先查"), tool("echo", "t1", text="你好 world {\"x\": 1}")], [text("好了")]]  # noqa: E731
        plain, streamed = Agent(ScriptedModel(script()), registry(), stream=False), \
            Agent(ScriptedModel(script()), registry(), stream=True)
        plain.run("go")
        streamed.run("go")
        assert streamed.messages == plain.messages

    def test_streamed_tool_input_is_parsed(self):
        calls = []
        model = ScriptedModel([[tool("echo", "t1", text="引号\" 和 {括号}")], [text("ok")]])
        Agent(model, ToolRegistry([echo_tool(calls)]), stream=True).run("go")
        assert calls == ["引号\" 和 {括号}"]

    def test_streamed_tool_without_arguments(self):
        tools = ToolRegistry([Tool("now", "x", {"type": "object", "properties": {}}, lambda: "12:00")])
        model = ScriptedModel([[tool("now", "t1")], [text("ok")]])
        Agent(model, tools, stream=True).run("go")
        assert result_text(last_results(model.requests[1])[0]) == "12:00"

    def test_max_tokens_reply_is_continued(self):
        model = ScriptedModel([turn(text("第一部分，"), stop="max_tokens"), [text("第二部分")]])
        agent = Agent(model, registry(), stream=False)
        assert agent.run("write a lot") == "第一部分，第二部分"
        assert model.calls == 2
        check_conversation(model.requests[1]["messages"])

    def test_long_tool_output_is_truncated_keeping_both_ends(self):
        big = "HEAD-MARK" + "x" * 200_000 + "TAIL-MARK"
        tools = ToolRegistry([Tool("big", "x", {"type": "object", "properties": {}}, lambda: big)])
        model = ScriptedModel([[tool("big", "t1")], [text("ok")]])
        Agent(model, tools, stream=False).run("go")
        out = result_text(last_results(model.requests[1])[0])
        assert len(out) <= MAX_OUTPUT + 500
        assert out.startswith("HEAD-MARK") and out.endswith("TAIL-MARK")


class TestL3:
    def test_tools_in_one_reply_run_in_parallel(self):
        def slow(name: str) -> str:
            time.sleep(0.6)
            return name

        tools = ToolRegistry([Tool("slow", "x", {"type": "object", "properties": {"name": {"type": "string"}}}, slow,
                                   read_only=True)])
        model = ScriptedModel([[tool("slow", "a", name="A"), tool("slow", "b", name="B"), tool("slow", "c", name="C")],
                               [text("ok")]])
        start = time.time()
        Agent(model, tools, stream=False, parallel_tools=True).run("go")
        assert time.time() - start < 1.5
        assert [result_text(r) for r in last_results(model.requests[1])] == ["A", "B", "C"]

    def test_writes_in_one_reply_stay_in_order(self):
        log = []

        def put(key: str) -> str:
            log.append(("start", key))
            time.sleep(0.2)
            log.append(("end", key))
            return key

        tools = ToolRegistry([Tool("put", "x", {"type": "object", "properties": {"key": {"type": "string"}}}, put)])
        model = ScriptedModel([[tool("put", "a", key="1"), tool("put", "b", key="2")], [text("ok")]])
        Agent(model, tools, stream=False, parallel_tools=True).run("go")
        assert log == [("start", "1"), ("end", "1"), ("start", "2"), ("end", "2")]

    def test_throttling_is_retried(self):
        throttled = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "ConverseStream")
        model = ScriptedModel([throttled, [text("ok")]])
        assert Agent(model, registry(), stream=True).run("go") == "ok"
        assert model.calls == 2

    def test_other_errors_are_not_retried(self):
        bad = ClientError({"Error": {"Code": "ValidationException", "Message": "bad request"}}, "Converse")
        model = ScriptedModel([bad, [text("never")]])
        with pytest.raises(ClientError):
            Agent(model, registry(), stream=False).run("go")
        assert model.calls == 1

    def test_tool_result_object_keeps_its_status(self):
        tools = ToolRegistry([Tool("check", "x", {"type": "object", "properties": {}},
                                   lambda: ToolResult("2 tests failed", ok=False))])
        model = ScriptedModel([[tool("check", "t1")], [text("ok")]])
        Agent(model, tools, stream=False).run("go")
        assert last_results(model.requests[1])[0]["status"] == "error"
