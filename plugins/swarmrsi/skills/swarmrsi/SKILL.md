---
name: swarmrsi
description: 检查或运行 SwarmRSI 科研智能体群实验，并比较本地实验记录。在用户提供运行配置、要求启动假设与程序的协同搜索，或需要核对新程序是否超过参考分数时使用。
---

## 预检与运行

使用已安装 SwarmRSI 的实验环境。取得用户的运行配置路径和实验标识（单个目录名），分别代入下面的 `CONFIG` 和 `RUN_ID`。预检、运行和状态查询使用相同的配置和标识。若省略 `--run-id`，三条命令都省略，由上游从配置推导标识。

```bash
python -m swarmrsi check-config "$CONFIG"
python -m swarmrsi preflight --config "$CONFIG" --run-id "$RUN_ID"
```

`check-config` 校验 JSON/TOML 的结构。查看预检的 `ready` 字段及诊断，报告缺少的数据、解释器或凭据来源。预检可能在配置指定的输出位置写入输入记录。若用户给的是 NatureBench 的 `profile.json` 和任务包，应走上游单任务入口 `python -m swarmrsi run-naturebench --help`，用 `--preflight` 检查。该 profile 和统一 CLI 的运行配置使用不同格式。[上游运行示例](https://github.com/EvoScientist/SwarmRSI/tree/3deb793eee1c2b7c1b844e4e32d395aaebc41fb8#-getting-started)

预检就绪且用户要求运行时，按配置中的模型、种子和资源预算启动。仅查询进度时直接使用第二条命令。运行期间凭据由上游从配置指定的来源取得。

```bash
python -m swarmrsi run --config "$CONFIG" --run-id "$RUN_ID"
python -m swarmrsi status --config "$CONFIG" --run-id "$RUN_ID"
```

记录任务、种子、标识、状态和输出目录（统一 CLI 为 `output_root/run_id`）。解释搜索过程时，以本轮记录为据。H-mutation 修改假设，P-mutation 修复程序，rebase 将假设移到另一份程序验证，crossover 组合互补程序的部件。区分评测失败、尚待验证和已观察到的改进。

## 读取实验报告

将统一 CLI 的本地运行目录作为 `run_dirs` 交给 `swarmrsi_report`。

```json
{"run_dirs": ["/research/runs/seed-0", "/research/runs/seed-1"]}
```

每个目录对应一次运行，应在九问运行环境中可读。若运行目录或 SwarmRSI 仅存在于实验主机，可在该主机用同一上游报告入口读取。

```bash
python -m swarmrsi report --run "$RUN_A" --run "$RUN_B"
```

逐行给出 `task_id`、`status`、`evidence` 和已有分数。仅当 `new_program_beats_reference` 为真时，将该行列为有证据支持的超越。沿用 `denominator` 和 `new_program_wins`，保留未完成的行，缺失分数显示为“未记录”。遇到 `evidence=absent` 或 `unreadable_delivery` 时核对目录及输出格式。对于 `run-naturebench` 的独立任务目录，按该入口的实际输出解释结果。
