"""命令行外壳，人工排查用：python3 model/read_eval/cli.py <工具名> '<JSON 参数>'"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tools import call  # noqa: E402

if __name__ == "__main__":
    print(call(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}))
