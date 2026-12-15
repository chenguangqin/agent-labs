"""Arena 入口（Command Adapter v0.2）。不需要修改。

    uv run python agent_eval_entry.py --mode baseline < request.json
"""

import argparse
import sys
from pathlib import Path

from labkit.eval_entry import main

parser = argparse.ArgumentParser()
parser.add_argument("--mode", default="baseline")
args = parser.parse_args()

from agent import build_agent, on_session_end  # noqa: E402

SKILLS_DIR = Path("skills")

sys.exit(main(build_agent, on_session_end, args.mode, SKILLS_DIR))
