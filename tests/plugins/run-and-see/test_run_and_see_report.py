"""核对测试报告。"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time

import pytest
from run_and_see_kit import load

GOOD = '<testcase classname="tests.test_shop.TestPay" name="test_full"/><testcase classname="tests.test_shop.TestPay" name="test_vip[1]"/>'
FAIL = '<testcase classname="tests.test_shop" name="test_bad"><failure message="assert 80 == 100">long trace</failure></testcase>'
SKIP = '<testcase classname="tests.test_shop" name="test_later"><skipped message="later"/></testcase>'


@pytest.fixture
def desk(tmp_path):
    class Desk:
        code = tmp_path / "shop.py"

        def report(self, body: str, name: str = "report.xml", tests: int | None = None, extra: str = ""):
            path = tmp_path / name
            count = body.count("<testcase") if tests is None else tests
            path.write_text(f'<?xml version="1.0"?><testsuites><testsuite name="t" tests="{count}"{extra}>{body}</testsuite></testsuites>', encoding="utf-8")
            return str(path)

        def check(self, body=GOOD, code=True, **given):
            inputs = dict(given) if body is None else {"report_path": self.report(body), **given}
            if code:
                inputs["code_paths"] = [str(self.code)]
            return asyncio.run(load("runtime.report").check(inputs))

    Desk.code.write_text("x = 1", encoding="utf-8")
    os.utime(Desk.code, (time.time() - 100,) * 2)
    return Desk()


def test_all_passed(desk):
    got = desk.check()
    assert got["success"] and got["verdict"] == "holds" and got["counts"]["passed"] == 2


def test_failure_is_shown(desk):
    got = desk.check(GOOD + FAIL)
    assert got["verdict"] == "fails" and got["failures"][0]["message"] == "assert 80 == 100"


def test_error_counts_as_not_passed(desk):
    assert desk.check('<testcase classname="a" name="b"><error message="boom"/></testcase>')["verdict"] == "fails"


def test_no_tests(desk):
    assert desk.check("")["verdict"] == "fails"


def test_skipped_is_not_passed(desk):
    got = desk.check(GOOD + SKIP)
    assert got["verdict"] == "unclear" and got["skipped"] == ["tests.test_shop::test_later"]


def test_report_older_than_code(desk):
    os.utime(desk.code, (time.time() + 60,) * 2)
    for body in (GOOD, GOOD + FAIL):
        got = desk.check(body)
        assert got["verdict"] == "unclear" and "shop.py" in got["summary"]


def test_copied_report_is_judged_by_when_the_tests_ran(desk):
    """报告文件是刚拷过来的，里面写着测试其实是更早跑的。"""
    path = desk.report(GOOD, extra=' timestamp="2020-01-01T00:00:00+08:00"')
    assert desk.check(None, report_path=path)["verdict"] == "unclear"


def test_time_without_a_zone_is_not_guessed(desk):
    path = desk.report(GOOD, extra=' timestamp="2020-01-01T00:00:00"')
    assert desk.check(None, report_path=path)["verdict"] == "holds"


def test_without_code_paths_it_cannot_say_yes(desk):
    got = desk.check(code=False)
    assert got["verdict"] == "unclear" and "code_paths" in got["summary"]


def test_deleted_code_files_are_no_proof(desk):
    desk.code.unlink()
    for got in (desk.check(), desk.check(FAIL, tests=["test_bad"], said="fail")):
        # 路径给了，只是找不到。说成“没说改了哪些文件”，会让它把同样的路径再填一遍
        assert got["verdict"] == "unclear" and "shop.py" in got["summary"] and "没说" not in got["summary"]


@pytest.mark.parametrize("name", ["test_full", "TestPay::test_full", "tests/test_shop.py::TestPay::test_full", "backend/tests/test_shop.py::TestPay::test_full", "tests.test_shop.TestPay.test_full", "test_vip", "test_vip[1]"])
def test_named_tests(desk, name):
    assert desk.check(tests=[name])["verdict"] == "holds"


@pytest.mark.parametrize("name", ["test_fu", "TestOther::test_full", "tests/test_other.py::TestPay::test_full", "test_vip[2]"])
def test_missing_named_tests(desk, name):
    got = desk.check(tests=[name])
    assert got["verdict"] == "unclear" and name in got["summary"]


def test_named_test_passed_while_others_failed(desk):
    assert desk.check(GOOD + FAIL, tests=["test_full"])["verdict"] == "holds"
    assert desk.check(GOOD + FAIL, tests=["test_full", "test_bad"])["verdict"] == "fails"


def test_reproducing_a_bug(desk):
    assert desk.check(FAIL, tests=["test_bad"], said="fail")["verdict"] == "holds"
    assert desk.check(GOOD, tests=["test_full"], said="fail")["verdict"] == "fails"
    assert desk.check('<testcase classname="a" name="b"><error message="no fixture"/></testcase>', tests=["b"], said="fail")["verdict"] == "unclear"
    assert desk.check(FAIL, tests=["test_bad"], said="fail", code=False)["verdict"] == "unclear"
    assert desk.check(FAIL, said="fail")["success"] is False


def test_totals_must_match(desk):
    path = desk.report(GOOD, tests=9)
    assert desk.check(None, report_path=path)["verdict"] == "unclear"


@pytest.mark.parametrize("field", ["failures", "errors", "skipped"])
def test_summary_cannot_hide_a_missing_result(desk, field):
    path = desk.report(GOOD, extra=f' {field}="1"')
    assert desk.check(None, report_path=path)["verdict"] == "unclear"


def test_failure_claim_needs_consistent_totals(desk):
    path = desk.report(FAIL, extra=' failures="0"')
    assert desk.check(None, report_path=path, tests=["test_bad"], said="fail")["verdict"] == "unclear"


def test_nested_totals_use_each_suite_and_not_merged_names(desk):
    first = f'<testsuite tests="1" failures="1">{FAIL}</testsuite>'
    second = f'<testsuite tests="2" failures="0">{GOOD}</testsuite>'
    xml = f'<testsuites tests="3" failures="1">{first}{second}</testsuites>'
    path = desk.code.with_suffix(".xml")
    path.write_text(xml, encoding="utf-8")
    assert desk.check(None, report_path=str(path), tests=["test_full"])["verdict"] == "holds"
    path.write_text(xml.replace('failures="1"', 'failures="0"', 1), encoding="utf-8")
    assert desk.check(None, report_path=str(path), tests=["test_full"])["verdict"] == "unclear"


@pytest.mark.parametrize("value", ["not-a-number", "-1", "9" * 5000])
def test_unusable_summary_counts_do_not_confirm_success(desk, value):
    path = desk.report(GOOD, extra=f' failures="{value}"')
    assert desk.check(None, report_path=path)["verdict"] == "unclear"


def test_consistent_totals_allow_named_success(desk):
    path = desk.report(GOOD + FAIL + SKIP, extra=' failures="01" errors="0" skipped="1"')
    assert desk.check(None, report_path=path, tests=["test_full"])["verdict"] == "holds"


def test_tests_that_vanished(desk):
    before = desk.report(GOOD + FAIL, "before.xml")
    got = desk.check(GOOD, before_path=before)
    assert got["verdict"] == "unclear" and got["changes"]["disappeared"] == {"count": 1, "tests": ["tests.test_shop::test_bad"]}


def test_old_skips_are_fine_but_new_skips_are_not(desk):
    old = desk.report(GOOD + SKIP, "before.xml")
    assert desk.check(GOOD + SKIP, before_path=old)["verdict"] == "holds"
    ran = desk.report(GOOD + SKIP.replace('<skipped message="later"/>', ""), "before2.xml")
    assert desk.check(GOOD + SKIP, before_path=ran)["verdict"] == "unclear"


def test_fixed_test_is_listed(desk):
    before = desk.report(GOOD + FAIL, "before.xml")
    fixed = FAIL.replace('<failure message="assert 80 == 100">long trace</failure>', "")
    got = desk.check(GOOD + fixed, before_path=before)
    assert got["verdict"] == "holds" and got["changes"]["newly_passing"]["tests"] == ["tests.test_shop::test_bad"]


def test_rejects_unusable_files(desk, tmp_path):
    cases = {
        "half.xml": "<testsuites><testsuite><testcase", "page.xml": "<html></html>", "empty.xml": "",
        "bomb.xml": '<!DOCTYPE a [<!ENTITY x "xxxxxxxxxx"><!ENTITY y "&x;&x;&x;">]><testsuites><testsuite tests="1"><testcase name="&y;"/></testsuite></testsuites>',
        "outside.xml": '<!DOCTYPE a [<!ENTITY x SYSTEM "file:///C:/Windows/win.ini">]><testsuites>&x;</testsuites>',
    }
    for name, text in cases.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
        got = desk.check(None, report_path=str(tmp_path / name))
        assert got["success"] is False and got["error"], name


@pytest.mark.parametrize("given", [{}, {"report_path": "report.xml"}, {"report_path": 3}, {"report_path": "C:/no/such.xml"}, None, "x", {"report_path": "a\0b"}])
def test_bad_arguments(given):
    assert asyncio.run(load("runtime.report").check(given))["success"] is False


def test_same_file_twice(desk):
    path = desk.report(GOOD)
    assert desk.check(None, report_path=path, before_path=path)["success"] is False


def test_real_pytest_report(tmp_path):
    """真的跑一次pytest，不用手写的样本。带上用例失败、收尾又报错的那种，它在报告里会记成两条。"""
    suite = tmp_path / "test_real.py"
    suite.write_text(
        "import pytest\n\n@pytest.fixture\ndef messy():\n    yield\n    raise RuntimeError('收尾')\n\n"
        "def test_ok():\n    pass\n\n@pytest.mark.parametrize('n', [1, 2])\ndef test_many(n):\n    pass\n\n"
        "def test_both(messy):\n    assert 0\n", encoding="utf-8")
    report = tmp_path / "out.xml"
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", str(suite)], cwd=tmp_path, capture_output=True, timeout=120)
    check = load("runtime.report").check
    given = {"report_path": str(report), "code_paths": [str(suite)]}
    assert asyncio.run(check({**given, "tests": ["test_ok", "test_many"]}))["verdict"] == "holds"
    assert asyncio.run(check(given))["verdict"] == "fails"
