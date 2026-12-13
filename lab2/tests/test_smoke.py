"""Smoke tests: the environment starts, and the starter agent sees the raw API."""

from strands import Agent

import agent as starter
from labkit import Env, trace


def test_environment_starts_and_answers():
    env = Env.local(seed=0)
    try:
        assert env.call("orders_list_v2", date="2026-11-03")["total_count"] > 0
        assert isinstance(env.describe(), dict)
    finally:
        env.close()


def test_starter_builds_tools(tmp_path):
    trace.configure(tmp_path / "trace.jsonl", echo=False)
    env = Env.local(seed=0)
    try:
        tools = starter.build_tools(env, "baseline")
        agent = Agent(tools=tools, hooks=list(starter.build_hooks(env, "baseline")), callback_handler=None)
        assert agent.tool_names
        agent.cleanup()
    finally:
        env.close()
