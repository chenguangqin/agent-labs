"""Look at the support desk through the same raw API your agent gets, without a model in the loop.

    uv run python -m labkit.explore tools                          # every tool: name, description, parameters
    uv run python -m labkit.explore call next_ticket               # the first ticket in the queue
    uv run python -m labkit.explore call get_order order_id=O-7001
    uv run python -m labkit.explore schema get_customer customer_id=C5001   # field names, types, examples
    uv run python -m labkit.explore dump list_policies --out reports/policies.jsonl

Each command starts a fresh support desk (``--seed N`` picks another one), so calls that change
state (refunds, messages, submit_resolution) only touch that throwaway copy and are not scored.
Arguments are ``key=value``; values are parsed as JSON when possible (``amount=12.5``), otherwise text.
``dump`` follows ``next_page_token`` when a result is paged and retries failed calls, then writes .jsonl or .csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

from labkit.env import Env


def _args(pairs: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise SystemExit(f"argument {pair!r} is not key=value")
        try:
            out[key] = json.loads(value)
        except json.JSONDecodeError:
            out[key] = value
    return out


def cmd_tools(env: Env, _: argparse.Namespace) -> None:
    client = env.mcp_client()
    with client:
        tools = client.list_tools_sync()
    for t in tools:
        spec = t.tool_spec
        schema = spec["inputSchema"]["json"]
        required = set(schema.get("required", []))
        params = ", ".join(f"{name}{'' if name in required else '?'}: {p.get('type', 'any')}"
                           for name, p in schema.get("properties", {}).items())
        print(f"{spec['name']}({params})\n    {spec.get('description', '')}")
    print(f"\n{len(tools)} tools.  ? = optional")


def cmd_call(env: Env, ns: argparse.Namespace) -> None:
    result = env.call(ns.tool, **_args(ns.kv))
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if len(text) > ns.max_chars:
        text = text[: ns.max_chars] + f"\n… ({len(text)} chars in total; use dump to save everything)"
    print(text)


def _shape(value: Any, depth: int = 0, key: str = "") -> list[str]:
    pad = "  " * depth
    name = f"{key}: " if key else ""
    if isinstance(value, dict):
        lines = [f"{pad}{name}object ({len(value)} fields)"]
        for k, v in value.items():
            lines += _shape(v, depth + 1, k)
        return lines
    if isinstance(value, list):
        if not value:
            return [f"{pad}{name}list (empty)"]
        return [f"{pad}{name}list of {len(value)}, first item:"] + _shape(value[0], depth + 1)
    example = json.dumps(value, ensure_ascii=False)
    example = example if len(example) <= 60 else example[:57] + "…"
    return [f"{pad}{name}{type(value).__name__ if value is not None else 'null'} = {example}"]


def cmd_schema(env: Env, ns: argparse.Namespace) -> None:
    print("\n".join(_shape(env.call(ns.tool, **_args(ns.kv)))))


def _call_with_retry(env: Env, tool: str, args: dict[str, Any], tries: int = 4) -> Any:
    for attempt in range(1, tries + 1):
        try:
            return env.call(tool, **args)
        except RuntimeError as exc:
            print(f"  attempt {attempt}: {str(exc)[:120]}", file=sys.stderr)
            if attempt == tries:
                raise
    return None


def cmd_dump(env: Env, ns: argparse.Namespace) -> None:
    args, rows, pages = _args(ns.kv), [], 0
    while True:
        result = _call_with_retry(env, ns.tool, args)
        pages += 1
        if isinstance(result, dict) and isinstance(result.get("data"), list):
            rows += result["data"]
            token = result.get("next_page_token")
            if not token:
                break
            args["page_token"] = token
        else:
            rows += result if isinstance(result, list) else [result]
            break
    out = Path(ns.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".csv":
        fields = list(dict.fromkeys(k for r in rows for k in r))
        with out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                                 for k, v in r.items()})
    else:
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} rows from {pages} page(s) → {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m labkit.explore", description=__doc__.split("\n")[0])
    parser.add_argument("--seed", type=int, default=0)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tools", help="list tools")
    for name, help_text in (("call", "call one tool and print the JSON"), ("schema", "show field names and types"),
                            ("dump", "save every page to .jsonl or .csv")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("tool")
        p.add_argument("kv", nargs="*", metavar="key=value")
        if name == "call":
            p.add_argument("--max-chars", type=int, default=6000)
        if name == "dump":
            p.add_argument("--out", required=True)
    ns = parser.parse_args(argv)
    env = Env.local(ns.seed)
    try:
        {"tools": cmd_tools, "call": cmd_call, "schema": cmd_schema, "dump": cmd_dump}[ns.cmd](env, ns)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        env.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
