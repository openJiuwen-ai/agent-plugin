"""几个测试文件共用的东西：按运行时的方式把插件当成一个包载入，不需要openjiuwen。"""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "run-and-see"

if "run_and_see_under_test" not in sys.modules:
    _package = types.ModuleType("run_and_see_under_test")
    _package.__path__ = [str(PLUGIN)]
    sys.modules[_package.__name__] = _package


def load(name: str):
    return importlib.import_module(f"run_and_see_under_test.{name}")
