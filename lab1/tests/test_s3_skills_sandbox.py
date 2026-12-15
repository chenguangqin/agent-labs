"""阶段 3：Skills + 沙箱与权限（含 hooks）。运行：uv run pytest tests/test_s3_skills_sandbox.py -k L1"""

import os
import sys
import time

import pytest

from agent.hooks import Hook
from agent.loop import Agent
from agent.sandbox import Limits, Permission, Workspace
from agent.skills import SkillLibrary
from agent.subagent import task_tool
from agent.tools import Tool, ToolError, ToolRegistry, ToolResult, builtin_tools
from kit.fake import ScriptedModel, text, tool
from kit.testing import check_conversation, last_results, result_text


@pytest.fixture
def skills_dir(tmp_path):
    root = tmp_path / "skills"
    (root / "release-notes").mkdir(parents=True)
    (root / "release-notes" / "SKILL.md").write_text(
        "---\nname: release-notes\ndescription: Write release notes from git history\n---\n"
        "# Release notes\nSTEP-SECRET-BODY: group commits by type.\n")
    (root / "release-notes" / "template.md").write_text("## Features\n## Fixes\n")
    (root / "sql-review").mkdir()
    (root / "sql-review" / "SKILL.md").write_text("Review SQL migrations for locking problems.\nMore details.\n")
    return root


class TestL1Skills:
    def test_catalog_has_names_and_descriptions_but_not_bodies(self, skills_dir):
        catalog = SkillLibrary(skills_dir).catalog()
        assert "release-notes" in catalog and "Write release notes from git history" in catalog
        assert "sql-review" in catalog and "Review SQL migrations" in catalog  # no frontmatter: dir name + first line
        assert "STEP-SECRET-BODY" not in catalog

    def test_load_skill_returns_the_body(self, skills_dir):
        tools = ToolRegistry(SkillLibrary(skills_dir).tools())
        result = tools.call("load_skill", {"name": "release-notes"})
        assert result.ok and "STEP-SECRET-BODY" in result.text

    def test_unknown_skill_lists_the_available_ones(self, skills_dir):
        result = ToolRegistry(SkillLibrary(skills_dir).tools()).call("load_skill", {"name": "nope"})
        assert not result.ok and "release-notes" in result.text and "sql-review" in result.text

    def test_skill_name_is_not_a_path(self, skills_dir):
        assert not ToolRegistry(SkillLibrary(skills_dir).tools()).call("load_skill", {"name": "../skills/sql-review"}).ok


class TestL1Sandbox:
    def test_paths_cannot_escape_the_workspace(self, tmp_path):
        ws = Workspace(tmp_path / "ws")
        assert ws.resolve("a/b.txt") == (tmp_path / "ws" / "a" / "b.txt").resolve()
        for bad in ["../outside.txt", "/etc/passwd", "a/../../x"]:
            with pytest.raises(ToolError):
                ws.resolve(bad)

    def test_symlinks_cannot_escape(self, tmp_path):
        (tmp_path / "secret.txt").write_text("top secret")
        ws = Workspace(tmp_path / "ws")
        os.symlink(tmp_path / "secret.txt", tmp_path / "ws" / "link.txt")
        with pytest.raises(ToolError):
            ws.resolve("link.txt")

    def test_file_tools_refuse_outside_paths(self, tmp_path):
        (tmp_path / "secret.txt").write_text("top secret")
        tools = ToolRegistry(builtin_tools(Workspace(tmp_path / "ws")))
        result = tools.call("read_file", {"path": "../secret.txt"})
        assert not result.ok and "top secret" not in result.text
        assert not tools.call("write_file", {"path": "../evil.txt", "content": "x"}).ok
        assert not (tmp_path / "evil.txt").exists()

    def test_dangerous_commands_are_blocked(self, tmp_path):
        tools = ToolRegistry(builtin_tools(Workspace(tmp_path)))
        for command in ["sudo ls", "rm -rf /", "mkfs.ext4 /dev/sda"]:
            result = tools.call("bash", {"command": command})
            assert not result.ok and "block" in result.text.lower(), command


def write_call(path="out.txt"):
    return [[tool("write_file", "w1", path=path, content="data")], [text("done")]]


class TestL1Permission:
    def test_ask_mode_denied(self, tmp_path):
        asked = []
        model = ScriptedModel(write_call())
        agent = Agent(model, ToolRegistry(builtin_tools(tmp_path)), stream=False,
                      hooks=[Permission("ask", approve=lambda d: asked.append(d) or False)])
        assert agent.run("write") == "done"
        assert asked and "write_file" in asked[0]
        result = last_results(model.requests[1])[0]
        assert result["status"] == "error" and "denied" in result_text(result).lower()
        assert not (tmp_path / "out.txt").exists()
        check_conversation(agent.messages)

    def test_ask_mode_approved(self, tmp_path):
        model = ScriptedModel(write_call())
        Agent(model, ToolRegistry(builtin_tools(tmp_path)), stream=False,
              hooks=[Permission("ask", approve=lambda d: True)]).run("write")
        assert (tmp_path / "out.txt").read_text() == "data"

    def test_read_only_tools_are_not_asked(self, tmp_path):
        (tmp_path / "a.txt").write_text("x")
        asked = []
        model = ScriptedModel([[tool("read_file", "r1", path="a.txt")], [text("ok")]])
        Agent(model, ToolRegistry(builtin_tools(tmp_path)), stream=False,
              hooks=[Permission("ask", approve=lambda d: asked.append(d) or False)]).run("read")
        assert asked == [] and last_results(model.requests[1])[0].get("status", "success") == "success"

    def test_read_only_mode_never_writes(self, tmp_path):
        asked = []
        model = ScriptedModel(write_call())
        Agent(model, ToolRegistry(builtin_tools(tmp_path)), stream=False,
              hooks=[Permission("read_only", approve=lambda d: asked.append(d) or True)]).run("write")
        assert not (tmp_path / "out.txt").exists() and asked == []

    def test_approval_does_not_unblock_dangerous_commands(self, tmp_path):
        model = ScriptedModel([[tool("bash", "b1", command="sudo rm -rf /tmp/x")], [text("ok")]])
        Agent(model, ToolRegistry(builtin_tools(tmp_path)), stream=False,
              hooks=[Permission("ask", approve=lambda d: True)]).run("go")
        assert last_results(model.requests[1])[0]["status"] == "error"

    def test_child_is_checked_by_the_same_hooks(self, tmp_path):
        model = ScriptedModel([[tool("task", "p1", prompt="write a file")],
                               [tool("write_file", "c1", path="x.txt", content="x")], [text("tried")], [text("ok")]])
        tools = ToolRegistry(builtin_tools(tmp_path))
        deny = Permission("read_only")
        tools.add(task_tool(model, tools, hooks=[deny]))
        Agent(model, tools, stream=False).run("go")  # the parent itself is not restricted here
        assert model.calls == 4  # the child really ran
        assert last_results(model.requests[2])[0]["status"] == "error"
        assert not (tmp_path / "x.txt").exists()


class TestL1Hooks:
    def test_before_tool_can_block(self, tmp_path):
        calls = []

        class Block(Hook):
            def before_tool(self, agent, tool_use):
                return "blocked by policy" if tool_use["name"] == "rec" else None

        tools = ToolRegistry([Tool("rec", "x", {"type": "object", "properties": {}}, lambda: calls.append(1) or "ran")])
        model = ScriptedModel([[tool("rec", "t1")], [text("ok")]])
        Agent(model, tools, stream=False, hooks=[Block()]).run("go")
        assert calls == []
        result = last_results(model.requests[1])[0]
        assert result["status"] == "error" and "blocked by policy" in result_text(result)

    def test_after_tool_can_replace_the_result(self):
        class Redact(Hook):
            def after_tool(self, agent, tool_use, result):
                return ToolResult(result.text.replace("sk-123", "[redacted]"), result.ok)

        tools = ToolRegistry([Tool("key", "x", {"type": "object", "properties": {}}, lambda: "token sk-123")])
        model = ScriptedModel([[tool("key", "t1")], [text("ok")]])
        Agent(model, tools, stream=False, hooks=[Redact()]).run("go")
        assert result_text(last_results(model.requests[1])[0]) == "token [redacted]"

    def test_before_model_view_does_not_change_history(self):
        class Tag(Hook):
            def before_model(self, agent, messages):
                return [{"role": "user", "content": [{"text": "VIEW ONLY"}]}]

        model = ScriptedModel([[text("ok")]])
        agent = Agent(model, ToolRegistry(), stream=False, hooks=[Tag()])
        agent.run("real")
        assert model.requests[0]["messages"] == [{"role": "user", "content": [{"text": "VIEW ONLY"}]}]
        assert agent.messages[0] == {"role": "user", "content": [{"text": "real"}]}

    def test_on_stop_can_continue_the_loop_once(self):
        class CheckOnce(Hook):
            def __init__(self):
                self.done = False

            def on_stop(self, agent, text):
                if self.done:
                    return None
                self.done = True
                return "请再检查一遍"

        model = ScriptedModel([[text("第一次")], [text("检查过了")]])
        agent = Agent(model, ToolRegistry(), stream=False, hooks=[CheckOnce()])
        assert agent.run("go") == "检查过了"
        assert model.calls == 2
        assert model.requests[1]["messages"][-1]["content"][-1]["text"] == "请再检查一遍"


class TestL2:
    def test_load_skill_file_stays_inside_the_skill(self, skills_dir):
        (skills_dir / "outside.txt").write_text("nope")
        tools = ToolRegistry(SkillLibrary(skills_dir).tools())
        assert "## Features" in tools.call("load_skill_file", {"name": "release-notes", "path": "template.md"}).text
        assert not tools.call("load_skill_file", {"name": "release-notes", "path": "../outside.txt"}).ok
        missing = tools.call("load_skill_file", {"name": "release-notes", "path": "nope.md"})
        assert not missing.ok and "template.md" in missing.text  # lists what exists

    def test_loaded_skill_lists_its_files(self, skills_dir):
        assert "template.md" in ToolRegistry(SkillLibrary(skills_dir).tools()).call(
            "load_skill", {"name": "release-notes"}).text

    def test_commands_do_not_see_credentials(self, tmp_path, monkeypatch):
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "do-not-leak")
        monkeypatch.setenv("GITHUB_TOKEN", "do-not-leak-either")
        result = ToolRegistry(builtin_tools(Workspace(tmp_path))).call("bash", {"command": "env"})
        assert "do-not-leak" not in result.text

    def test_timeout_kills_child_processes_too(self, tmp_path):
        start = time.time()
        result = ToolRegistry(builtin_tools(Workspace(tmp_path))).call(
            "bash", {"command": "sleep 30 & sleep 30; wait", "timeout": 1})
        assert not result.ok and time.time() - start < 5


class TestL3:
    def test_cpu_limit(self, tmp_path):
        ws = Workspace(tmp_path, limits=Limits(cpu_seconds=1))
        start = time.time()
        result = ws.run(f"{sys.executable} -c 'while True: pass'", timeout=20)
        assert result.code != 0 and time.time() - start < 10

    def test_file_size_limit(self, tmp_path):
        ws = Workspace(tmp_path, limits=Limits(file_mb=1))
        result = ws.run(f"{sys.executable} -c \"open('big.bin','wb').write(b'0' * (5 << 20))\"", timeout=20)
        assert result.code != 0
        assert not (tmp_path / "big.bin").exists() or (tmp_path / "big.bin").stat().st_size <= 1 << 20
