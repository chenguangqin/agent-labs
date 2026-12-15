"""Smoke tests: the environment starts, answers over MCP, and the starter agent imports."""

import inspect

import agent as starter
from labkit import Env


def test_environment_starts_and_answers():
    env = Env.local(seed=0)
    try:
        client = env.mcp_client()
        client.start()
        try:
            assert client.list_tools_sync()
        finally:
            client.stop(None, None, None)
        assert isinstance(env.describe(), dict)
    finally:
        env.close()


def test_starter_agent_imports():
    assert starter.MODES and inspect.isfunction(starter.build_agent)
