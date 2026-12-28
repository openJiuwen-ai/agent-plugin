# 技能演进评测与回归检测

适用于规则抽取、知识检索和授权判断等技能的版本评审。只接收已记录的结果，无需模型、网络或额外依赖。
在支持 openJiuwen Tool 的宿主中安装本目录，用下列 JSON 调用对应工具。

## 1. 对比版本 · compare_versions

新版正确数从 1 增至 2，却把受限资料的拒绝改成放行。以下输入应返回
`success=true`、`result.blocked=["a"]` 和 `result.eligible_for_review=false`。

```json
{
  "cases": [
    {"id": "a", "slice": "受限资料", "expected": "deny", "critical": true},
    {"id": "b", "slice": "公开资料", "expected": "allow"},
    {"id": "c", "slice": "公开资料", "expected": "allow"}
  ],
  "before": {"a": "deny", "b": "unknown", "c": "unknown"},
  "after": {"a": "allow", "b": "allow", "c": "allow"}
}
```

每项需有唯一字符串编号、场景分组与已核实的期望值。可指定规则类型 `rule_type`。
两版结果必须覆盖完全相同的编号。比较规范化的 JSON，忽略对象键序，区分布尔和数字、整数和浮点表示。
至少覆盖两个场景，至少一组改善，所有组不退步。任何关键项错误、新版误放行（字面值 `allow`）
或原本正确的条目退步都会阻止送审。其他领域的高风险样例请显式标记 `critical`。通过仅代表可以送审。

## 2. 确定复测范围 · plan_replay

```json
{"dependencies":{"资料":[],"检索":["资料"],"引用":["检索"],"索引":["资料"]},"changed":["检索"]}
```

`recheck` 包含检索和引用，`reusable` 包含资料和索引。宿主提供完整的直接依赖，并将数据、模型或配置变化对应到变更节点。
工具只计算受影响范围，不执行流程、不读取缓存。依赖缺失或循环时返回 `success=false` 和 `error`。

## 3. 失败分流 · attribute

```json
{"failure":{"reviewed":true,"reproduced":true,"mismatch":true}}
```

优先处理资料缺失（`missing_fields`）、异常或无效输入（`exception`、`invalid_input`）。只有三个确认字段均为真才建议调整技能。
事实的核实、重跑和发布均由调用方负责。建议使用匿名编号和脱敏的结构化标签。

## License

The evaluation logic is adapted from em.Agent under the included MIT license.
