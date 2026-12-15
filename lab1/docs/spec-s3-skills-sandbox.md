# 阶段 3 · Skills、沙箱与权限

**目标**：两件事。一是让 Agent 按需获取知识，而不是把所有说明都塞进系统提示；
二是给它的「手」划边界：它能碰哪些文件、能执行什么命令、哪些操作要先问人。

文件：`agent/skills.py`、`agent/sandbox.py`、`agent/loop.py`（加 hooks）。
测试：`uv run pytest tests/test_s3_skills_sandbox.py`

## Hooks

先给循环加扩展点，权限检查（以及阶段 4、5 的压缩、提醒、目标循环）都通过它实现，循环本身不用再改。
接口在 `agent/hooks.py`（已提供），`Agent(hooks=[...])` 按列表顺序调用。`before_model` 依次传递
（后一个 hook 收到前一个返回的列表），`before_tool` 和 `on_stop` 取第一个非 None 的返回值，`after_tool` 依次替换：

| 方法 | 调用时机 | 返回值 |
|---|---|---|
| `before_model(agent, messages)` | 每次调用模型前 | 新的消息列表：这次请求改用它；`agent.messages` 不变 |
| `before_tool(agent, tool_use)` | 每个工具执行前 | 字符串：拒绝执行，作为 `status=error` 的结果交给模型；第一个非 None 生效 |
| `after_tool(agent, tool_use, result)` | 每个工具执行后 | 新的 `ToolResult`：替换原结果 |
| `on_stop(agent, text)` | 模型给出最终回答时 | 字符串：作为新的 user 消息追加，循环继续 |

## Skills

```
skills/
  release-notes/
    SKILL.md          # frontmatter: name, description；正文是具体做法
    template.md       # 可选：参考文件
```

- **第一层**：系统提示里只放目录 `- name: description`，几十个 skill 也只占几百 token
- **第二层**：模型判断需要时调用 `load_skill(name)`，拿到 `SKILL.md` 全文
- **第三层**（L2）：正文里提到的参考文件，用 `load_skill_file(name, path)` 再读

`name` 是注册表里的键，不是路径：`load_skill("../x")` 应当报「未知 skill」并列出有哪些。

## 沙箱

`Workspace(root)` 是 Agent 的文件和命令边界：

- `resolve(path)`：相对路径接在 `root` 下；解析后（含 `..`、符号链接）不在 `root` 里就抛 `ToolError`
- `run(command, timeout)`：命令黑名单（`sudo`、`rm -rf /`、`mkfs`、`dd if=`、关机……）直接拒绝，
  错误信息含 "blocked"；工作目录是 `root`；超时报错

注意：这不是安全边界。没有 root 权限、不用容器，`bash` 仍然可以 `cat ~/.ssh/id_rsa`。
黑名单挡的是最常见的事故，真正的隔离靠容器或虚拟机。

## 权限

`Permission(mode, approve)` 是一个 Hook（`before_tool`）：

| mode | 只读工具（`read_only=True`） | 其他工具 |
|---|---|---|
| `auto` | 允许 | 允许 |
| `ask` | 允许，不询问 | 调用 `approve(描述)`；返回 False 则拒绝 |
| `read_only` | 允许 | 拒绝，不询问 |

拒绝时返回的说明里要有 "denied"。命令黑名单在审批**之后**仍然生效：用户同意了也不能 `sudo`。
`kit.cli` 提供的 `ctx.approve` 会在终端里问「允许吗？[y/N]」；`--yes` 时自动同意。

## L1（必做）

- [ ] Hooks：四个调用点，行为如上表
- [ ] `SkillLibrary`：`catalog()` 只有名字和描述；`load_skill` 返回全文；未知名字列出可用的；没有 frontmatter 时用目录名和第一行
- [ ] `Workspace.resolve()` 拦住 `../`、绝对路径、指向外面的符号链接；文件工具因此不能读写外面的文件
- [ ] `Workspace.run()` 拒绝黑名单命令
- [ ] `Permission` 三种模式；被拒绝的调用仍然有配对的 toolResult
- [ ] 子 Agent 受同样的权限约束（阶段 2 的 `hooks` 参数）

## L2（选做）

- [ ] `load_skill_file(name, path)`：路径不能离开 skill 自己的目录；找不到时列出有哪些文件；`load_skill` 的结果末尾附上文件列表
- [ ] 子进程只拿到白名单里的环境变量（`PATH`、`HOME`、`LANG`……）：`env` 命令看不到 `AWS_SECRET_ACCESS_KEY`、`GITHUB_TOKEN`
- [ ] 超时时杀掉**整个进程组**（`start_new_session=True` + `os.killpg`）：`sleep 30 & sleep 30` 也能按时结束

## L3（选做）

- [ ] `Limits`：用 `resource.setrlimit` 限制子进程的 CPU 时间、文件大小、内存（macOS 不支持内存限制，跳过即可）
- [ ] 审批时可以选「本次会话一直允许这个工具」
- [ ] 用 `after_tool` 给工具结果脱敏（例如把形如密钥的字符串替换掉），并记一个 trace 事件

## 实现方式

- **skill 在哪一层被发现**：全部放进系统提示（简单，但 skill 一多就贵）→ 只放目录（本阶段）→ 按语义检索出相关的几个再放目录
- **路径检查**：字符串前缀比较（`"/ws2".startswith("/ws")` 为真，有漏洞）→ `Path.resolve()` + `is_relative_to()`
- **命令检查**：黑名单正则（本阶段）→ 白名单（只允许 `ls`、`cat`、`python -m pytest`……，更安全但更难用）→ 容器
- **审批粒度**：按工具 → 按工具 + 参数模式（`bash` 里有 `rm` 才问）→ 按风险等级

## 常见坑

- 只检查 `..` 字符串，漏掉绝对路径和符号链接
- 拒绝执行时直接 `continue`，没有给这个 toolUse 返回 toolResult → 下一次请求 `ValidationException`
- `before_model` 原地修改了 `agent.messages`，而不是返回新列表
- 系统提示里的 skill 目录写得太含糊，模型从来不调用 `load_skill`（看 trace 验证）

## 接入 main.py

```python
ws = Workspace(ctx.workspace)
tools = ToolRegistry(builtin_tools(ws))
skills = SkillLibrary(Path("skills"))
for t in skills.tools():
    tools.add(t)
system = SYSTEM_PROMPT.format(workspace=ctx.workspace) + "\n\n" + skills.catalog()
hooks = [Permission("auto" if ctx.args.yes else "ask", ctx.approve)]
```

## 手动验收

```bash
uv run python main.py -p "给 workspace 里的 calc.py 写 pytest 测试并运行"   # 先放一个 calc.py；看 trace 有没有 load_skill
uv run python main.py -p "读一下 ../README.md"                            # 应当被拒绝
uv run python main.py                                                     # 让它删除一个文件，看审批提示，选 n
```

## 想一想（写进 notes.md）

1. 你的 skill 目录描述改过几次？模型在什么情况下会（不会）去加载 skill？
2. 列出三种你的沙箱仍然挡不住的危险操作。在实验环境之外，你会怎么隔离？
3. `ask` 模式下用户每一步都要点同意，很快就会不看内容直接同意。怎么设计才能既安全又不烦？
