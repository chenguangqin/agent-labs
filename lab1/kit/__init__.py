"""Lab1 实验基础设施（提供，不要修改）。

- ``kit.model``：Bedrock Converse 客户端，参数与 boto3 ``converse`` / ``converse_stream`` 相同
- ``kit.fake``：脚本化的假模型，测试里用它代替 Bedrock，不花钱、结果确定
- ``kit.trace``：把模型调用和工具调用写到 ``reports/trace-*.jsonl``
- ``kit.cli``：对话外壳（输入、斜杠命令、流式输出、审批提示）
- ``kit.demo_mcp``：一个演示用的 MCP 服务器（阶段 2）
"""
