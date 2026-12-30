"""核对一份JUnit格式的测试报告：改完之后真跑了没有、该过的过没过、有没有测试悄悄少了。

只读文件，不跑测试。宁可说“说不准”，也不替一份缺东西的报告打包票。不依赖openjiuwen，可以单独测试。
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from xml.parsers import expat

MOST_BYTES, MOST_CASES, MOST_SHOWN, MOST_ASKED = 30_000_000, 200_000, 10, 200
SLACK = 1.0  # 文件时间的精度在不同系统上不一样，差一秒以内不算先后

TEXT = {
    "zh": {
        "holds": "成立", "fails": "不成立", "unclear": "说不准",
        "need": "请给{name}。", "text": "{name}应该是文字。", "list": "{name}应该是由文字组成的列表。", "said": "said只能是pass或fail。", "absolute": "{name}要写绝对路径：{path}", "missing": "读不到这个文件：{path}",
        "big": "报告太大，没有读。", "xml": "这不是一份完整的XML报告，可能测试中途停了：第{line}行。", "doctype": "报告里带有DOCTYPE声明，为了安全没有读。", "shape": "这不是JUnit格式的测试报告。",
        "same": "before_path和report_path是同一个文件，没法比较。", "fail_needs": "要核对“应该失败”，得用tests写明是哪几条。",
        "all": "{n}条测试都过了，报告是改完之后跑的。", "named": "点名的{n}条都过了，报告是改完之后跑的。", "failed": "有{n}条没过。", "none": "报告里一条测试都没有，等于没测。",
        "absent": "报告里没有这几条：{names}。可能没跑到，也可能名字写错了。", "skipped": "跑了的都过了，但有{n}条跳过了没跑。", "count": "报告开头写的数目和里面的明细对不上，不能当凭据。",
        "stale": "报告比代码旧：{names}在这次测试之后又改过。重新跑一遍再核对。", "no_code": "报告里的测试都过了，但没说改了哪些文件，看不出是不是改完之后跑的。用code_paths写明。",
        "code_gone": "报告里的测试都过了，但code_paths里写的文件一个都找不到：{names}，看不出报告是不是改完之后跑的。路径写错了就改过来，文件是删掉的，就写还在的相关文件。",
        "code_gone_fail": "点名的测试确实没过，但code_paths里写的文件一个都找不到：{names}，看不出是在哪一版代码上跑的。路径写错了就改过来，文件是删掉的，就写还在的相关文件。",
        "gone": "跑了的都过了，但比改之前少了{n}条测试。先弄清是有意删的，还是没跑到。", "still_fails": "点名的{n}条确实没过，和说的一样。", "passes": "点名的测试里有{n}条过了，和“应该失败”不符。",
        "no_code_fail": "点名的测试确实没过，但没说改了哪些文件，看不出是在哪一版代码上跑的。用code_paths写明。", "broke": "点名的测试没能正常跑起来（准备或收尾阶段出错），看不出它本来会不会失败。", "deleted": "这些文件现在不存在，没法比先后：{names}。", "flaky": "有{n}条是重跑之后才过的，结果不稳定。",
        "scope": "只说明报告里跑过的这些测试过没过，不等于代码没有别的问题。报告本身是不是真跑出来的，这里看不出来。",
    },
    "en": {
        "holds": "holds", "fails": "does not hold", "unclear": "cannot tell",
        "need": "{name} is required.", "text": "{name} should be text.", "list": "{name} should be a list of text.", "said": "said must be pass or fail.", "absolute": "{name} must be an absolute path: {path}", "missing": "Cannot read this file: {path}",
        "big": "The report is too large and was not read.", "xml": "This is not a complete XML report; the test run may have stopped midway (line {line}).", "doctype": "The report has a DOCTYPE declaration and was not read, for safety.", "shape": "This is not a JUnit test report.",
        "same": "before_path and report_path are the same file, so there is nothing to compare.", "fail_needs": "To check that tests should fail, name them in tests.",
        "all": "All {n} tests passed, and the report was made after the change.", "named": "All {n} named tests passed, and the report was made after the change.", "failed": "{n} tests did not pass.", "none": "The report has no tests at all, so nothing was tested.",
        "absent": "Not in the report: {names}. They may not have run, or the names may be wrong.", "skipped": "Everything that ran passed, but {n} tests were skipped.", "count": "The totals in the report do not match its own list of tests, so it cannot be used as proof.",
        "stale": "The report is older than the code: {names} changed after this test run. Run the tests again.", "no_code": "The tests in the report passed, but the changed files were not given, so it is unknown whether they ran after the change. List them in code_paths.",
        "code_gone": "The tests in the report passed, but none of the files in code_paths exist: {names}, so it is unknown whether they ran after the change. Correct the paths, or list related files that still exist.",
        "code_gone_fail": "The named tests did fail, but none of the files in code_paths exist: {names}, so it is unknown which version was tested. Correct the paths, or list related files that still exist.",
        "gone": "Everything that ran passed, but {n} tests are missing compared with before. Find out whether they were removed on purpose.", "still_fails": "The {n} named tests did fail, as stated.", "passes": "{n} of the named tests passed, which does not match the statement that they should fail.",
        "no_code_fail": "The named tests did fail, but the code files were not given, so it is unknown which version was tested. List them in code_paths.", "broke": "The named tests did not run properly (setup or teardown error), so it is unknown whether they would fail.", "deleted": "These files no longer exist, so their time cannot be compared: {names}.", "flaky": "{n} tests passed only after a rerun; the result is unstable.",
        "scope": "This only says whether the tests in the report passed. It does not show that the code has no other problems, or that the report is genuine.",
    },
}


class Refused(ValueError):
    """参数或者报告本身有问题，原话退回去。"""


class _Report:
    """边读边记，不建整棵树。"""

    def __init__(self) -> None:
        self.cases: dict[tuple[str, str], dict] = {}
        self.started: float | None = None
        self.odd = False
        self._stack: list[str] = []
        self._suites: list[tuple[dict, int, int, dict]] = []
        self._counts = {"failed": 0, "error": 0, "skipped": 0}
        self._case: dict | None = None
        self._seen = self._doubled = 0
        self._text: dict | None = None

    def start(self, tag: str, attrs: dict) -> None:
        if not self._stack and tag not in {"testsuites", "testsuite"}:
            raise Refused("shape")
        self._stack.append(tag)
        if tag in {"testsuite", "testsuites"}:
            totals = {k: attrs[k] for k in ("tests", "failures", "errors", "skipped") if k in attrs}
            self._suites.append((totals, self._seen, self._doubled, self._counts.copy()))
            self._clock(attrs.get("timestamp", ""))
        elif tag == "testcase":
            self._seen += 1
            if self._seen > MOST_CASES:
                raise Refused("big")
            self._case = {"class": attrs.get("classname", ""), "name": attrs.get("name", ""), "file": attrs.get("file", ""), "state": "passed", "message": "", "flaky": False}
            if attrs.get("status", "run").lower() in {"notrun", "skipped", "disabled"} or attrs.get("result", "completed").lower() in {"skipped", "suppressed"}:
                self._case["state"] = "skipped"
        elif self._case is not None and len(self._stack) >= 2 and self._stack[-2] == "testcase":
            state = {"failure": "failed", "error": "error", "skipped": "skipped"}.get(tag)
            if state and _RANK[state] > _RANK[self._case["state"]]:
                self._case["state"], self._case["message"] = state, attrs.get("message", "")[:400]
                self._text = self._case
            elif tag in {"flakyFailure", "flakyError", "rerunFailure", "rerunError"}:
                self._case["flaky"] = self._case["flaky"] or tag.startswith("flaky")

    def data(self, text: str) -> None:
        if self._text is not None and len(self._text["message"]) < 400 and self._stack[-1] in {"failure", "error"} and not self._text["message"]:
            self._text["message"] = text.strip()[:400]

    def end(self, tag: str) -> None:
        self._stack.pop()
        if tag == "testcase" and self._case is not None:
            # 汇总数针对原始用例，不能用跨套件合并同名用例后的结果来比。
            state = self._case["state"]
            if state in self._counts:
                self._counts[state] += 1
            key = (self._case["class"], self._case["name"])
            old = self.cases.get(key)
            if old is None or _RANK[self._case["state"]] > _RANK[old["state"]]:
                self.cases[key] = self._case
            if old is not None and "error" in {old["state"], self._case["state"]}:
                self._doubled += 1  # 收尾时的报错会另记一条，有的版本数目里算它，有的不算
            self._case = None
        elif tag in {"testsuite", "testsuites"}:
            totals, seen, doubled, before = self._suites.pop()
            for field, value in totals.items():
                value = value.strip()
                if not value.isascii() or not value.isdecimal():
                    self.odd = True
                    continue
                # 声明值可能远超解释器允许转换的位数。
                digits = value.lstrip("0") or "0"
                if field == "tests":
                    size = self._seen - seen
                    if len(digits) > len(str(MOST_CASES)) or not size - (self._doubled - doubled) <= int(digits) <= size:
                        self.odd = True
                else:
                    state = {"failures": "failed", "errors": "error", "skipped": "skipped"}[field]
                    if digits != str(self._counts[state] - before[state]):
                        self.odd = True
        elif tag in {"failure", "error", "skipped"}:
            self._text = None

    def _clock(self, text: str) -> None:
        """只认写明了时区的时间。没写时区的，不同工具的意思不一样，猜错了会冤枉一份好报告。"""
        try:
            when = datetime.fromisoformat(text)
        except ValueError:
            return
        if when.tzinfo is not None and (self.started is None or when.timestamp() < self.started):
            self.started = when.timestamp()


_RANK = {"passed": 0, "skipped": 1, "failed": 2, "error": 3}


def read(path: Path, say: dict) -> _Report:
    report, parser = _Report(), expat.ParserCreate()

    def refuse(*_):
        raise Refused(say["doctype"])

    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = report.start, report.end, report.data
    try:
        if path.stat().st_size > MOST_BYTES:
            raise Refused(say["big"])
        with path.open("rb") as file:
            parser.ParseFile(file)
    except OSError as error:
        raise Refused(say["missing"].format(path=path)) from error
    except (expat.ExpatError, UnicodeError) as error:
        raise Refused(say["xml"].format(line=getattr(error, "lineno", "?"))) from error
    except Refused as error:
        raise Refused(say.get(str(error), str(error))) from error
    return report


def label(case: dict) -> str:
    return f"{case['class']}::{case['name']}" if case["class"] else case["name"]


def _dotted(text: str) -> str:
    return text.replace("\\", "/").removesuffix(".py").strip("/").replace("/", ".")


def _ends(a: str, b: str) -> bool:
    """a.b.c和b.c说的是同一个。报告里的路径从哪一层写起，各个项目不一样。"""
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def find(cases: list[dict], asked: str) -> list[dict]:
    """认得test_x、TestA::test_x、pkg.TestA.test_x和tests/test_a.py::TestA::test_x。没写参数时，这个测试的每组参数都算。"""
    asked = asked.strip()
    head, _, name = asked.rpartition("::")
    owner = ".".join(_dotted(part) for part in head.split("::")) if head else ""

    def named(case: dict, want: str) -> bool:
        return case["name"] == want or "[" not in want and case["name"].partition("[")[0] == want

    if head:
        return [c for c in cases if named(c, name) and (_ends(c["class"], owner) or not c["class"])]
    if plain := [c for c in cases if named(c, asked)]:
        return plain
    return [c for c in cases if c["class"] and named(c, asked[len(c["class"]) + 1:]) and asked.startswith(c["class"] + ".")] or [
        c for c in cases if "." in asked and c["class"] and named(c, asked.rpartition(".")[2]) and _ends(c["class"], asked.rpartition(".")[0])]


def compare(old: _Report, new: _Report) -> dict:
    """改之前和改之后，每条测试有什么变化。"""
    def pick(rule):
        return [label(new.cases.get(k) or old.cases[k]) for k in dict.fromkeys([*old.cases, *new.cases]) if rule(old.cases.get(k), new.cases.get(k))]

    bad = {"failed", "error"}
    return {
        "newly_failing": pick(lambda a, b: b and b["state"] in bad and (not a or a["state"] not in bad)),
        "newly_passing": pick(lambda a, b: a and b and b["state"] == "passed" and a["state"] in bad),
        "newly_skipped": pick(lambda a, b: a and b and b["state"] == "skipped" and a["state"] != "skipped"),
        "disappeared": pick(lambda a, b: a and not b),
        "added": pick(lambda a, b: b and not a),
    }


def _few(names: list[str]) -> str:
    return "、".join(names[:5]) + (f" …（{len(names)}）" if len(names) > 5 else "")


def judge(given: dict, lang: str) -> dict:
    say = TEXT[lang]
    path, before = _path(given, "report_path", say, needed=True), _path(given, "before_path", say)
    asked, code = _names(given, "tests", say), _names(given, "code_paths", say)
    said = given.get("said") or "pass"
    if said not in {"pass", "fail"}:
        raise Refused(say["said"])
    if said == "fail" and not asked:
        raise Refused(say["fail_needs"])
    if before is not None and before.resolve() == path.resolve():
        raise Refused(say["same"])
    report = read(path, say)
    cases = list(report.cases.values())
    counts = {state: sum(c["state"] == state for c in cases) for state in _RANK}
    out: dict = {"counts": counts}
    notes = [say["scope"]]
    if flaky := sum(c["flaky"] for c in cases):
        notes.append(say["flaky"].format(n=flaky))
    changes = {}
    if before is not None:
        changes = compare(read(before, say), report)
        out["changes"] = {k: {"count": len(v), "tests": v[:MOST_SHOWN]} for k, v in changes.items() if v}
    changed, deleted = _later(code, report.started if report.started is not None else path.stat().st_mtime, say)
    if deleted:
        notes.append(say["deleted"].format(names=_few(deleted)))
    found = {name: find(cases, name) for name in asked}
    absent = [name for name, hits in found.items() if not hits]
    looked = list({id(c): c for hits in found.values() for c in hits}.values()) if asked else cases
    bad = [c for c in looked if c["state"] in {"failed", "error"}]
    skipped = [c for c in looked if c["state"] == "skipped"]

    def done(verdict: str, key: str, **filled) -> dict:
        extra = {"failures": [{"test": label(c), "state": c["state"], "message": c["message"]} for c in bad[:MOST_SHOWN]]} if bad else {}
        extra |= {"skipped": [label(c) for c in skipped[:MOST_SHOWN]]} if skipped else {}
        return {"verdict": verdict, "verdict_text": say[verdict], "summary": say[key].format(**filled), **out, **extra, "notes": notes}

    if changed:  # 改过代码以后，旧报告说过还是说没过都不算数
        return done("unclear", "stale", names=_few(changed))
    if not cases:
        return done("fails" if said == "pass" else "unclear", "none")
    if said == "fail":
        if passed := [c for c in looked if c["state"] == "passed"]:
            return done("fails", "passes", n=len(passed))
        if absent:
            return done("unclear", "absent", names=_few(absent))
        if skipped:
            return done("unclear", "skipped", n=len(skipped))
        if any(c["state"] == "error" for c in looked):
            return done("unclear", "broke")
        if report.odd:
            return done("unclear", "count")
        if not code:
            return done("unclear", "no_code_fail")
        if len(deleted) == len(code):
            return done("unclear", "code_gone_fail", names=_few(deleted))
        return done("holds", "still_fails", n=len(looked))
    if bad:
        return done("fails", "failed", n=len(bad))
    if absent:
        return done("unclear", "absent", names=_few(absent))
    if report.odd:
        return done("unclear", "count")
    fresh = set(changes.get("newly_skipped", ())) if before is not None and not asked else None
    unrun = [c for c in skipped if fresh is None or label(c) in fresh]  # 改之前就跳过的，和这次改动无关
    if unrun:
        return done("unclear", "skipped", n=len(unrun))
    if not asked and changes.get("disappeared"):
        return done("unclear", "gone", n=len(changes["disappeared"]))
    if not code:
        return done("unclear", "no_code")
    if len(deleted) == len(code):
        return done("unclear", "code_gone", names=_few(deleted))
    return done("holds", "named" if asked else "all", n=len(looked) - len(skipped))


def _later(code: list[str], tested: float, say: dict) -> tuple[list[str], list[str]]:
    changed, deleted = [], []
    for name in code:
        path = Path(name)
        if not path.is_absolute():
            raise Refused(say["absolute"].format(name="code_paths", path=name))
        try:
            if not path.is_file():
                deleted.append(name)
            elif path.stat().st_mtime > tested + SLACK:
                changed.append(path.name)
        except OSError:
            deleted.append(name)
    return changed, deleted


def _path(given: dict, name: str, say: dict, needed: bool = False) -> Path | None:
    value = given.get(name)
    if value is None or value == "":
        if needed:
            raise Refused(say["need"].format(name=name))
        return None
    if not isinstance(value, str) or "\0" in value:
        raise Refused(say["text"].format(name=name))
    path = Path(value)
    if not path.is_absolute():
        raise Refused(say["absolute"].format(name=name, path=value[:200]))
    if not path.is_file():
        raise Refused(say["missing"].format(path=value[:200]))
    return path


def _names(given: dict, name: str, say: dict) -> list[str]:
    """模型有时把列表写成一段JSON文字，或者只给一个名字。"""
    value = given.get(name)
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            pass
    if value is None or value == "":
        return []
    value = [value] if isinstance(value, str) else value
    if not isinstance(value, list) or len(value) > MOST_ASKED or not all(isinstance(v, str) and v.strip() and "\0" not in v for v in value):
        raise Refused(say["list"].format(name=name))
    return list(dict.fromkeys(value))


async def check(inputs) -> dict:
    given = inputs if isinstance(inputs, dict) else {}
    lang = "en" if str(given.get("lang") or "").lower().startswith("en") else "zh"
    try:
        return {"success": True, **await asyncio.to_thread(judge, given, lang)}
    except Refused as error:
        return {"success": False, "error": str(error)}
    except Exception as error:  # noqa: BLE001 工具边界，出什么错都要说明白，不能让智能体以为核对过了
        return {"success": False, "error": f"{TEXT[lang]['shape']}（{type(error).__name__}）"}
