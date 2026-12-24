---
author: yangchunwanwusheng
author_email: 200794576+yangchunwanwusheng@users.noreply.github.com
id: F_20261224_1330_run-and-see-plugin
title: 新增插件“真跑一下”
type: F
modules:
  - plugins/run-and-see
files:
  - plugins/run-and-see/runtime/report.py
  - plugins/run-and-see/runtime/said.py
  - plugins/run-and-see/rails/run_first_rail.py
  - plugins/run-and-see/tools/check_test_report_tool.py
designs: []
design_note: 全新插件，没有单独写设计方案，取舍写在本文。
---

# 新增插件“真跑一下”

## 做了什么

“测试都过了”常常是改代码之前跑的，或者根本没跑。插件给出一个核对测试报告的工具、一个技能和一个提醒。

真会运行代码的部分（核对一句话、找分界输入、先猜再跑）另外提交，这里一行用户代码都不执行。

## 关键取舍

- **宁可说“说不准”**。报告比代码旧、没说改了哪些文件、点名的测试没找到、有跳过的、测试比改之前少了，都不说“成立”。
- **只读，不替人跑**。工具只读报告和文件的修改时间，XML用标准库的expat读，带DOCTYPE的一律不读。
- **提醒只认说得很明白的自称**。不认识的工具一律当作可能跑过，用户贴过结果也不提醒。漏掉几句，好过冤枉一句。
- **提醒出错就放过**，不影响正常回答。

## 验证

`tests/plugins/run-and-see/`覆盖每一种结论、残缺和带实体的XML、真的跑一次pytest得到的报告，以及哪些话该提醒、哪些不该。

## 遗留

- 含糊的自称会漏掉。
- 看不出报告是不是伪造的。
