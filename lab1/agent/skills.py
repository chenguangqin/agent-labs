"""Skills。规格：docs/spec-s3-skills-sandbox.md「Skills」。

目录结构：``skills/<名字>/SKILL.md``，可选的 frontmatter::

    ---
    name: release-notes
    description: Write release notes from git history
    ---
    正文……

没有 frontmatter 时，名字用目录名，描述用正文第一行。
"""

from __future__ import annotations

from pathlib import Path

from agent.tools import Tool


class SkillLibrary:
    def __init__(self, root: Path) -> None:
        raise NotImplementedError  # TODO 阶段 3

    def names(self) -> list[str]:
        raise NotImplementedError

    def catalog(self) -> str:
        """放进系统提示的目录：每个 skill 的名字和描述，不含正文。"""
        raise NotImplementedError

    def tools(self) -> list[Tool]:
        """``load_skill(name)``；阶段 3 L2 再加 ``load_skill_file(name, path)``。"""
        raise NotImplementedError
