"""工作目录、命令执行和权限。规格：docs/spec-s3-skills-sandbox.md「沙箱」「权限」。

阶段 1 可以直接用下面这个最简单的 Workspace（它不做任何限制）；阶段 3 再把它加固。
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.hooks import Hook
from agent.tools import MAX_OUTPUT, ToolError, truncate


@dataclass
class CommandResult:
    output: str  # stdout 和 stderr 合在一起
    code: int  # 退出码


@dataclass
class Limits:
    """子进程的资源上限（阶段 3 L3）。"""

    cpu_seconds: int = 30
    memory_mb: int = 1024
    file_mb: int = 100


class Workspace:
    def __init__(self, root: Path, *, deny: list[str] | None = None, limits: Limits | None = None,
                 max_output: int = MAX_OUTPUT) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.deny = deny
        self.limits = limits
        self.max_output = max_output

    def contains(self, path: Path) -> bool:
        """path 是否在工作目录里。"""
        return True  # TODO 阶段 3

    def resolve(self, path: str) -> Path:
        """把模型给的路径解析成真实路径。阶段 3：越界（../、绝对路径、符号链接）时抛 ToolError。"""
        return self.root / path  # TODO 阶段 3：现在没有任何检查

    def run(self, command: str, timeout: int = 60) -> CommandResult:
        """在工作目录里执行 shell 命令。超时抛 ToolError。

        阶段 3：危险命令直接拒绝（抛 ToolError，信息里含 "blocked"）、清理环境变量、超时杀掉整个进程组；
        L3：按 self.limits 限制资源。
        """
        try:
            done = subprocess.run(["bash", "-c", command], cwd=self.root, capture_output=True, text=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ToolError(f"command timed out after {timeout}s") from None
        return CommandResult(truncate(done.stdout + done.stderr, self.max_output), done.returncode)


class Permission(Hook):
    """权限检查（一个 Hook）。mode：``auto``（都允许）、``ask``（非只读工具先调用 approve 询问）、
    ``read_only``（非只读工具一律拒绝，不询问）。拒绝时的说明里要有 "denied"。"""

    def __init__(self, mode: str = "ask", approve: Callable[[str], bool] | None = None) -> None:
        raise NotImplementedError  # TODO 阶段 3

    def before_tool(self, agent: Any, tool_use: dict[str, Any]) -> str | None:
        raise NotImplementedError
