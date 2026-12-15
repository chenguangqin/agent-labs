"""阶段 5：计划与工作流。运行：uv run pytest tests/test_s5_workflow.py -k L1"""

import json

import pytest

from agent.loop import Agent
from agent.tools import Tool, ToolRegistry
from agent.workflow import GoalLoop, TaskBoard, TodoList, TodoReminder, run_workflow
from kit.fake import ScriptedModel, text, tool

ITEMS = [{"content": "读代码", "status": "completed"}, {"content": "改 bug", "status": "in_progress"},
         {"content": "跑测试", "status": "pending"}]


class TestL1Todo:
    def test_update_and_render(self):
        todos = TodoList()
        out = ToolRegistry([todos.tool()]).call("todo_write", {"todos": ITEMS})
        assert out.ok and "(1/3 completed)" in out.text
        assert [t["status"] for t in todos.items] == ["completed", "in_progress", "pending"]

    def test_invalid_update_keeps_the_previous_list(self):
        todos = TodoList()
        tools = ToolRegistry([todos.tool()])
        tools.call("todo_write", {"todos": ITEMS})
        two_active = [{"content": "a", "status": "in_progress"}, {"content": "b", "status": "in_progress"}]
        for bad in [two_active, [{"content": "", "status": "pending"}], [{"content": "x", "status": "done?"}],
                    [{"content": f"t{i}", "status": "pending"} for i in range(21)]]:
            assert not tools.call("todo_write", {"todos": bad}).ok
        assert todos.items == ITEMS

    def test_list_sent_as_a_string_is_accepted(self):
        todos = TodoList()
        assert ToolRegistry([todos.tool()]).call("todo_write", {"todos": json.dumps(ITEMS, ensure_ascii=False)}).ok
        assert len(todos.items) == 3

    def test_reminder_after_three_rounds_without_todo_write(self):
        todos = TodoList()
        tools = ToolRegistry([todos.tool(), Tool("work", "x", {"type": "object", "properties": {}}, lambda: "ok")])
        model = ScriptedModel([[tool("todo_write", "t0", todos=ITEMS)],
                               *[[tool("work", f"w{i}")] for i in range(3)], [text("done")]])
        Agent(model, tools, stream=False, hooks=[TodoReminder(every=3)]).run("go")
        def reminded(request):
            return any("todo" in b.get("text", "").lower() for b in request["messages"][-1]["content"])

        assert [reminded(r) for r in model.requests] == [False, False, False, False, True]


class TestL2TaskBoard:
    def ids(self, board):
        return {t["subject"]: t["id"] for t in board.all()}

    def test_dependencies(self, tmp_path):
        board = TaskBoard(tmp_path / ".tasks")
        tools = ToolRegistry(board.tools())
        tools.call("create_task", {"subject": "schema"})
        schema = self.ids(board)["schema"]
        tools.call("create_task", {"subject": "api", "blockedBy": [schema]})
        api = self.ids(board)["api"]
        blocked = tools.call("claim_task", {"task_id": api})
        assert not blocked.ok and schema in blocked.text
        assert tools.call("claim_task", {"task_id": schema}).ok
        done = tools.call("complete_task", {"task_id": schema})
        assert done.ok and api in done.text  # reports what became ready
        assert tools.call("claim_task", {"task_id": api}).ok

    def test_rules(self, tmp_path):
        board = TaskBoard(tmp_path / ".tasks")
        tools = ToolRegistry(board.tools())
        assert not tools.call("create_task", {"subject": "x", "blockedBy": ["task_00000000"]}).ok
        tools.call("create_task", {"subject": "x"})
        x = self.ids(board)["x"]
        assert not tools.call("complete_task", {"task_id": x}).ok  # not claimed
        assert not tools.call("claim_task", {"task_id": "../../etc/passwd"}).ok

    def test_tasks_persist(self, tmp_path):
        ToolRegistry(TaskBoard(tmp_path / ".tasks").tools()).call("create_task", {"subject": "persist me"})
        assert "persist me" in ToolRegistry(TaskBoard(tmp_path / ".tasks").tools()).call("list_tasks", {}).text


def fruit_model():
    def route(request):
        prompt = request["messages"][0]["content"][0]["text"]
        if prompt.startswith("List three fruits"):
            return [text('["apple", "pear", "plum"]')]
        return [text(f"about {prompt.split()[-1]}")]

    return ScriptedModel([route] * 20)


def fruit_workflow(ctx, topic="fruits"):
    names = ctx.agent(f"List three {topic}.", schema={"type": "array", "items": {"type": "string"}})
    return ctx.parallel([lambda n=n: ctx.agent(f"Describe {n}") for n in names])


class TestL3Workflow:
    def test_runs_and_resumes_from_the_journal(self, tmp_path):
        journal = tmp_path / ".workflows" / "run1.jsonl"
        model = fruit_model()
        result, _ = run_workflow(fruit_workflow, model, journal)
        assert result == ["about apple", "about pear", "about plum"]
        assert model.calls == 4

        again = fruit_model()
        result2, _ = run_workflow(fruit_workflow, again, journal)
        assert result2 == result and again.calls == 0  # everything came from the journal

    def test_changed_step_reruns_only_that_step(self, tmp_path):
        journal = tmp_path / "run.jsonl"
        run_workflow(fruit_workflow, fruit_model(), journal)

        def changed(ctx):
            names = ctx.agent("List three fruits.", schema={"type": "array", "items": {"type": "string"}})
            return [ctx.agent(f"Describe {names[0]}"), ctx.agent(f"Summarize {names[1]}")]

        model = fruit_model()
        result, _ = run_workflow(changed, model, journal)
        assert result == ["about apple", "about pear"] and model.calls == 1

    def test_invalid_json_is_retried_once(self, tmp_path):
        model = ScriptedModel([[text("sure! apples")], [text('["apple"]')]])
        result, _ = run_workflow(lambda ctx: ctx.agent("List fruits", schema={"type": "array"}), model,
                                 tmp_path / "r.jsonl")
        assert result == ["apple"] and model.calls == 2

    def test_invalid_json_twice_fails(self, tmp_path):
        model = ScriptedModel([[text("no")], [text("still no")]])
        with pytest.raises(Exception) as caught:
            run_workflow(lambda ctx: ctx.agent("List fruits", schema={"type": "array"}), model, tmp_path / "r.jsonl")
        assert not isinstance(caught.value, NotImplementedError) and model.calls == 2


class TestL3GoalLoop:
    def test_keeps_working_until_the_evaluator_agrees(self):
        worker = ScriptedModel([[text("第一版")], [text("第二版")]])
        evaluator = ScriptedModel([[text('{"ok": false, "reason": "缺少测试"}')], [text('{"ok": true, "reason": "好"}')]])
        goal = GoalLoop(evaluator, "代码有测试", max_rounds=5)
        reply = Agent(worker, ToolRegistry(), stream=False, hooks=[goal]).run("写代码")
        assert reply == "第二版" and worker.calls == 2 and goal.status == "achieved"
        assert "缺少测试" in worker.requests[1]["messages"][-1]["content"][-1]["text"]

    def test_gives_up_after_max_rounds(self):
        worker = ScriptedModel([[text(f"v{i}")] for i in range(5)])
        evaluator = ScriptedModel([[text('{"ok": false, "reason": "no"}')]] * 5)
        goal = GoalLoop(evaluator, "impossible", max_rounds=3)
        Agent(worker, ToolRegistry(), stream=False, hooks=[goal]).run("go")
        assert worker.calls == 3 and goal.status != "achieved"
