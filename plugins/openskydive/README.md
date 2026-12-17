# openSkydive 桌面操作（openskydive）

通过本机运行的 [openSkydive](https://github.com/ThinkFlowLab/openSkydive) 应用，在用户自己的屏幕上逐步、可见地读取和操作桌面应用：每一步都显示在 openSkydive 的浮层中，风险步骤先询问用户，用户可随时按 Esc Esc 停止。`openskydive` 工具连接 openSkydive 自带的 MCP 服务（`openskydive --mcp`），`openskydive` 技能指导智能体按「begin → observe → 单步操作 → finish」完成任务。本插件面向单个用户，一次只服务一个任务：任务进行中或结果未知时，其他会话或智能体的 begin、操作、finish 与 stop 会被拒绝。

## English

Operate desktop apps on the user's own screen through the locally running openSkydive app, one visible step at a time. The `openskydive` tool bridges to the app's own MCP server (`openskydive --mcp`); the `openskydive` skill guides the agent through begin → observe → one step at a time → finish. Requires the openSkydive desktop app (installed and running, MCP enabled in Settings → Privacy and safety). One user, one task at a time: while a task is open or a result is unknown, other sessions or agents get a refusal for `begin`, steps, `finish` and `stop`.

By default the model can only send structured steps (click, double click, right click, type text, press key, scroll, list apps). The tool turns each step into one fixed computer-use SDK call such as `computer.app('Notepad').element(3).click()`; every value from the model is written as a Python string or number literal. Arbitrary Python (`act`) is offered only if the user sets `OPENSKYDIVE_ALLOW_RAW_CODE=1`; that code runs on the user's machine with the user's rights, and neither this tool nor openSkydive sandboxes it. This is not a sandbox either way: structured steps are real input (typing a line into a terminal and pressing Return runs it), and `observe` with an app name may open an installed app (computer-use SDK behaviour); app names that look like paths are rejected. openSkydive's own model (Hand off) is not exposed and the tool calls no model; in this step-by-step mode openSkydive spots risky steps with keyword rules, not a model (openSkydive 0.1.0 source). Screenshots are not returned to the model. Risky-step confirmations are openSkydive's best effort, not a guarantee. A task belongs only to the openjiuwen session whose `begin` returned its id. While it is open, `begin`, `observe`, steps, `finish` and `stop` of other sessions (or other agents sharing the tool instance) are not sent, and their `task_status` gets the phase only. `observe`, steps, `finish` and `stop` are sent only for the calling session's confirmed task that is still open, and the task id in every step, `finish` and `stop` reply is checked before anything is returned. After an unknown result, inputs, `begin` and `finish` of every session are refused until `task_status`; a `begin` with an unknown result also drops the server process, since a task whose id is unknown cannot be continued. Calls without a session id count as one session. An earlier revision of the tool module (f94ffa4, before the current single-user and ownership rules) was checked against the real openSkydive 0.1.0 Linux package in a container, imported directly and called through `invoke` (typing and keys by window, sessions, stop, uncertain result); the openjiuwen plugin loader, a successful click on an element (no accessibility tree there; the one click by name returned an error), Windows and macOS were not checked. On that Linux build the overlay does not show.

## 核心能力

- **openskydive（skill）**：说明前提、工作流、元素编号的用法、结果判读（含「结果未知」的处理）、停止的边界和安全须知。
- **openskydive（tool）**：入参 `action` 只能是白名单内的 `begin / observe / list_apps / click / double_click / right_click / type_text / press_key / scroll / finish / task_status / stop`。操作对象用 `app`（应用名）加 `element`（observe 返回的元素编号）或 `name`（元素名称）指定；界面没有元素树时（如 Linux 上的 xterm），`type_text`、`press_key` 改用 `window`（observe 返回的窗口编号）；工具据此生成固定的 SDK 调用，模型给出的文本只作为字符串字面量写入，不拼接成代码。`app` 只接受应用名称：含 `\`、`/`、`:` 或以 `.exe`、`.lnk`、`.bat`、`.cmd`、`.com`、`.ps1`、`.msi`、`.app`、`.sh`、`.desktop` 结尾的值、空字符串或只含空白的值、非字符串（包括 `null`）都会被拒绝（不发送）；只有不传 `app` 时 observe 才读取整个屏幕。这只是对常见形式的检查，不是防止按名称启动程序的保证。
- **任意代码（可选，默认关闭）**：用户设置 `OPENSKYDIVE_ALLOW_RAW_CODE=1` 后，工具额外提供 `help` 和 `act`（`code` 为任意 Python）。openSkydive 在本机直接执行这段代码，可以启动程序、读写文件，没有隔离；工具不检查代码内容。只有在用户了解这一点、且需要结构化操作做不到的事情时才开启。

## 组件协作

```
用户请求 ──► openskydive skill（工作流与安全指导）
                │ 调用
                ▼
          openskydive tool ──stdio──► openskydive --mcp ──本机套接字──► openSkydive 应用（浮层、确认、Esc Esc）
                │ 返回 {success, result, text?, uncertain?, own_task?, previous_call?, process_note?, hint?}
                ▼
          智能体判读结果，决定下一步或 finish
```

## 目录结构

```
openskydive/
├── manifest.json
├── README.md
├── skills/
│   └── openskydive/
│       └── SKILL.md
└── tools/
    └── openskydive_tool.py        # OpenSkydiveTool(Tool)
```

## 依赖与前提

- **openSkydive 桌面应用**（外部依赖，用户自行安装）：需已启动，并在 Settings → Privacy and safety 中开启 MCP。可执行文件按以下顺序查找：环境变量 `OPENSKYDIVE_BIN`（必须是绝对路径；Windows 上必须是 `.exe`）→ `PATH` 中绝对路径目录里的 `openskydive`（Windows 为 `openskydive.exe`；不查当前目录和相对路径目录，不按 `PATHEXT` 匹配 `.bat`/`.cmd`）→ 默认安装位置（Windows `%LOCALAPPDATA%\openSkydive\openskydive.exe`，macOS `/Applications/openSkydive.app/Contents/MacOS/openskydive`）。找不到时返回 `success=false` 和说明，不影响导入。
- **mcp 库**：openjiuwen 的必需依赖，工具在 `invoke` 内才导入；缺失时返回 `success=false`。
- 启动的命令固定为 `<openskydive 可执行文件> --mcp`。子进程只继承 mcp 库的默认安全环境变量，外加 `OPENSKYDIVE_MCP_FILE`、`XDG_DATA_HOME`（用于定位 openSkydive 的连接文件）。

| 环境变量 | 作用 |
| --- | --- |
| `OPENSKYDIVE_BIN` | openSkydive 可执行文件的绝对路径（可选） |
| `OPENSKYDIVE_ALLOW_RAW_CODE` | 设为 `1` 才提供 `act`（任意 Python，无隔离）和 `help` |
| `OPENSKYDIVE_MCP_FILE` | openSkydive 连接文件的位置（仅在应用也使用它时需要） |

## 进程与超时

- MCP 服务进程在第一次调用时启动，同一工具实例内复用，调用一次只进行一个（begin 到 finish 必须在同一进程内）。等待前一个调用最多 30 秒，超时返回「本次调用未发送」。一个工具实例只在一个事件循环中使用：第一次调用所在的事件循环关闭之前，其他事件循环来调用都返回「本次调用未发送」（包括原循环暂时停下、调用尚未结束的情况）；原循环关闭后，新的事件循环可以继续使用该实例（换新进程）。
- 关闭时机：没有进行中的任务时，从最后一次调用结束起空闲 600 秒关闭；有进行中的任务（begin 之后尚未看到它结束）时，从最近一次成功的 begin 起最多保留 3600 秒，期间的调用（包括反复 task_status）不延长；到时后新的调用改用新进程，旧进程在已经开始的调用结束后关闭（该调用最长 630 秒），该任务无法再从本工具继续，那次调用的返回中带 `process_note`，openSkydive 中的任务需用户按 Esc Esc 结束。finish 完成，或某一步、task_status 报告任务已结束（包括用户按了 Esc Esc）时立即改按「无任务」计时。
- 工具实例被回收时会请求关闭进程。注意：当前 openjiuwen 的回调装饰器用 `lru_cache` 缓存函数签名，会一直引用调用过的工具实例，所以实例通常不会被回收，上面的时限才是兜底。智能体进程退出时进程随之结束。
- 等待上限分开设置：进程启动 20 秒，MCP 初始化（含读取工具列表）60 秒，短调用（begin、task_status、stop 及其前置查询）30 秒，长调用（observe、list_apps、各操作步骤、finish）630 秒：openSkydive 自己对一个步骤最多等 600 秒，到时返回 `no_answer`（工具标记 `uncertain`），630 秒是工具在此之上留出余量的自身上限，关闭 2×10 秒。框架层的工具超时设为 800 秒，比一次调用中这些等待之和的最大值（765 秒）多 30 秒以上。
- 超时只表示工具不再等待，**不会停止** openSkydive 中的步骤或任务。工具自身超时或连接中断时关闭服务进程；只有请求已经发出、且是有副作用的操作（begin、各操作步骤、finish、stop）时，结果才标记为 `uncertain` 并拒绝之后的操作。observe、list_apps 的请求发出后没有得到确认的结果（超时、连接中断、无法识别的结果或服务端错误）时也返回 `uncertain=true`，但不触发拒绝；再次 observe 时，未运行的应用可能被再次按名称打开。task_status 和尚未发出的请求（包括查询状态后决定不发送的 begin 与 stop）不标记。服务进程被关闭或替换后（工具超时或连接中断，超过保留时间，换事件循环，begin 结果未知），新进程看不到原来的任务：之后 task_status 显示的阶段（例如 idle）不代表那个任务已经结束，openSkydive 可能仍在执行步骤或等待 Allow/Skip。因工具超时或连接中断而关闭时，那次返回带 `process_close_requested: true`；进程中有进行中的任务、或 begin 结果未知时，关闭或替换进程的那次调用的返回带同样的字段与 `process_note` 说明（只给一次），结果未知的调用的 `previous_call` 中也有；请用户查看浮层，需要时按 Esc Esc。只有 mcp 库的清理在 10 秒内正常结束才写「已关闭」并给出 `process_closed: true`；清理超时或清理本身出错时写「未确认退出」，不给 `process_closed`。

## 安全、数据与费用

- **不是沙箱**：`click` 等操作只能调用固定的 SDK 方法，对象只能是应用名加元素编号或名称，文本长度和按键格式都有检查。但它们是真实的点击和输入，效果取决于屏幕上的应用：在终端里输入一行并按回车，就是执行这条命令。observe 指定 `app` 时，computer-use SDK 可能按名称打开已安装的应用（SDK 说明：first App.read may launch an installed app）；工具拒绝路径形式的 `app`，所以不能借此按路径启动程序。
- **任意代码**：见上文；默认关闭，开启后没有隔离。
- **确认不是保证**：Allow/Skip 由 openSkydive 根据步骤标题和代码尽力判断，只有用户能在浮层中回答；用户可以在设置中关闭确认或改为每步确认。dry 模式只拒绝 openSkydive 能识别的输入操作；dry 模式下步骤返回「未执行」是正常结果。
- **结果未知后的保护**：一次有副作用的调用结果未知（`uncertain=true`，或调用在发出后被取消）后，工具拒绝之后的输入操作、begin 和 finish（整个工具实例只有一份保护，对所有会话都不发送，返回 `previous_call`），直到出现结果未知的那个会话调用一次 `task_status` 并拿到状态（不论显示的是哪个任务、什么阶段）；其他会话的 `task_status` 只有在设下保护的同一服务进程中看到同一任务已确定结束（`done`、`failed`、`stopped`；不包括 `lost`、其他任务编号或新进程的 idle）时才解除；进程被替换后只有结果未知的那个会话能解除，否则保护从结果未知的那次调用发出起 3600 秒后失效（与任务保留上限相同；所有期限按同一个单调时钟计算，与事件循环无关）；只有成功收到并解析的 `task_status` 结果才算拿到状态（请求出错、超时、服务端返回错误或结果无法解析都不解除）；通过 `task_status` 解除时，那次结果附带被解除的记录 `previous_call`，被拒绝的调用附带这条记录的副本；保护到期失效时记录直接清除，不在任何结果中返回；其他会话被拒绝时，错误说明它的 `task_status` 一般不能解除，请用户等待或由发出那次调用的会话处理。出错后在任何等待之前就记下这一点；所有调用由工具实例级的锁串行，替换服务进程时也不例外。
- **一个用户、一次一个任务**：本插件面向单个用户。任务只按 begin 确认返回的任务编号记在开始它的会话名下，工具不会从状态快照中认领任务。begin 返回编号、且阶段为 working、waiting_for_user、paused 或已结束（done、failed、stopped）才算确认；其他阶段（包括 lost、idle、缺失）按结果未知处理。任务进行中时，其他会话（或共用该工具实例的其他智能体）的 begin、observe、list_apps、各操作步骤、finish 和 stop 都不发送；它们的 task_status 只得到阶段（不含标题、步骤、小结），`own_task: false`。observe、list_apps、各操作步骤、finish 和 stop 只对本会话 begin 确认、且尚未看到结束的任务发送；从未 begin、任务已结束或服务进程已换时都不发送。步骤、finish 和 stop 返回的任务编号与本会话的任务不符时，不返回内容，结果标记 `uncertain`。任何会话的 task_status 看到该任务已结束（包括用户按了 Esc Esc）后，没有仍在生效的结果未知保护时任何会话都可以 begin，之后原来的会话不再有任务。openSkydive 的状态快照显示有进行中的任务时（可能是用户自己的；无法识别的阶段按进行中处理），begin 也不发送。begin 结果未知时，工具放弃该服务进程（编号未知的任务无法继续），返回带 `process_note`：请用户在 openSkydive 中查看、需要时按 Esc Esc；新进程看不到那个任务，之后的 begin 由 openSkydive 判断是否忙。openjiuwen 没有提供会话编号时，所有这样的调用视为同一个会话。
- **stop**：openSkydive 0.1.0 的 stop 不带任务编号，停止的是它当前的任务。工具先查询状态，只在当前任务确实是本会话 begin 确认、尚未看到结束的任务，且状态显示它处于 working、waiting_for_user 或 paused 时才发送 stop；否则不发送，并请用户自己按 Esc Esc（该任务已结束时如实返回其阶段，`lost` 返回 `uncertain`；不发送的 stop 不触发拒绝）。只有返回同一任务的 `stopped` 才算成功，它确认的是 openSkydive 报告的阶段；发送后任务仍显示进行中、阶段无法识别或为 `lost` 时返回 `uncertain`；返回的不是本会话的任务时不返回内容，也返回 `uncertain`；`done`、`failed` 如实返回，`success=false`。**已知限制**：查询和 stop 是两个请求，若其间任务自行结束、而用户又在 openSkydive 中开始了新任务，stop 会停止那个新任务；要彻底避免需要 openSkydive 提供按编号停止的接口。
- **连接文件可能过期**：openSkydive 把端口和令牌写在本机的连接文件里；应用退出后文件可能保留。若该端口被其他程序占用，openSkydive 的 MCP 服务会在确认对方身份之前就把令牌发给该程序（openSkydive `bridge/openskydive_bridge/app_link.py`），对方不一定拒绝。工具把连接被拒绝等错误转为带 `hint` 的说明（重启 openSkydive 或在设置中关闭再开启 MCP）。工具本身不读取该文件和令牌。
- **数据**：observe 与各步骤返回的界面文本会进入当前智能体的模型上下文；截图不返回给模型，只返回数量和类型。返回内容有长度上限（按 JSON 表示计算、含键名与分隔符，并按最终大小复核：结构化结果 8000 字符、附加文本 30000 字符、服务端错误与任务失败说明（包括结果中的 `failure` 字段）2000 字符；任务编号、模式、阶段、结果只按协议类型（字符串，`is_error` 为布尔）优先保留，每个最多 200 字符；嵌套最多 6 层、每层最多 50 项），任何截断（包括键名和图片类型）都标记 `truncated`；任务编号、阶段、结果等字段在截断之前判定并保留。不是本会话开始的任务只返回阶段，不返回其标题、步骤和小结。工具不写文件，不记录入参和结果。
- **费用**：工具只使用 openSkydive 的本机 MCP 服务，不调用 openSkydive 的模型（Hand off），也不调用其他模型。这种逐步操作方式下，openSkydive 判断风险步骤用的是对步骤标题和代码的关键词规则，不调用模型（依据 openSkydive 0.1.0 源码 `bridge/openskydive_bridge/gate.py`、`driver.py`、`session.py`）。操作本身仍可能在用户的应用里产生费用（例如点击购买），这类步骤要先得到用户确认。

## 已知限制（Known limits）

- 一个用户、一次一个任务（one user, one task at a time）：任务进行中或结果未知时，其他会话或智能体的 begin、操作、finish 与 stop 都被拒绝；多人或多个智能体同时操作桌面不在本插件的范围内。
- stop 不带任务编号（openSkydive 0.1.0），见上文 **stop**；超时与断开不会停止 openSkydive 中的任务，需用户按 Esc Esc。
- Linux 版 openSkydive 0.1.0 的浮层不显示；Windows、macOS 上的真实应用尚未验证。
- 其他会话的 `task_status` 只返回阶段和说明字段（`note`、`own_task`），不含任务编号、标题、步骤和小结；它不会因结果未知的保护或其他会话的任务而被拒绝（对所有调用都适用的拒绝仍可能出现，例如工具实例已绑定到另一个尚未关闭的事件循环，或排队等待其他调用超过 30 秒）。其他会话的结果（被拒绝的调用中，以及其 task_status 解除保护时）也可能带 `previous_call`（结果未知的那次调用的操作名和处理建议，不含参数和界面内容）：被这一保护拒绝的是它的 begin、输入操作和 finish，带的是记录的副本；它的 `task_status` 只在解除保护时带上被解除的记录；进程被关闭或替换后单独返回的 `process_note` 只给一次，给下一次调用（`previous_call` 中的同一说明可能多次出现），这次调用可能来自没有开始该任务的会话。
- 任务在 openSkydive 中已结束（例如用户按了 Esc Esc），而没有任何会话的 `task_status` 看到它时，工具仍按进行中处理；结果未知后开始任务的会话不再调用 `task_status` 时，保护一直保留。其他会话最多被拒绝 3600 秒：前一种从 begin 起算，后一种从结果未知的那次调用发出起算。
- 工具实例绑定第一次调用所在的事件循环，该循环关闭之前其他循环的调用都不发送。只支持正常关闭的事件循环（例如 `asyncio.run` 结束时取消其中的任务）；循环在仍有任务等待时被直接关闭，之后在新循环中的第一次调用可能抛出一次 RuntimeError，那个进程中进行中任务的 `process_note` 也不会给出（由代码推断，未复现）。
- begin 结果未知时工具放弃那个服务进程，无法再从本工具继续或停止那个任务；如果 openSkydive 实际已开始该任务，它一直保留到用户在 openSkydive 中按 Esc Esc。
- 对真实应用的运行是在中间版本 f94ffa4 上做的；之后的规则（一个用户、一次一个任务，保护的解除与失效）只由单元测试和 FakeApp 测试覆盖，没有在真实应用上验证。

## 开发参考

- 插件包规范见仓库 [docs/plugin-spec.md](../../docs/plugin-spec.md)；本包需通过 `python scripts/validate.py --only openskydive`。
- 已在 Linux 上对真实应用验证（插件 v3 的中间版本 f94ffa4；之后改为一个用户、一次一个任务，任务归属与 stop 的规则又收紧过，用单元测试和 FakeApp 测试覆盖，没有再对真实应用运行）：Ubuntu 24.04 容器（Xvfb + Xfce，无网络、无模型密钥），openSkydive 0.1.0 的 .deb；工具模块在装有 openjiuwen 0.1.22 的环境中直接导入，经 `OpenSkydiveTool.invoke` 调用（未经 openjiuwen 的插件加载器）：begin → list_apps → observe → 在 xterm 与 zenity 对话框中按 `window` 输入文本、按键 → finish、task_status、stop；另一会话的 task_status 只得到阶段，其 click、stop 不发送；带风险标题的步骤没有应答，插件超时后返回 uncertain 并拒绝后续输入。没有应答的原因是推断：openSkydive 按标题关键词要求确认（`gate.py`），而 Linux 版浮层不显示；运行中没有直接观察到等待确认。容器中没有界面树，按元素编号的点击没有运行，唯一一次按名称的点击返回错误（`is_error`），所以成功点击元素未验证；Windows、macOS 尚未验证。
- 行为测试在 `tests/plugins/openskydive/`：替身会话的单元测试、假 `openskydive --mcp` 子进程的生命周期测试，以及可选的集成测试（设置 `OPENSKYDIVE_BRIDGE_DIR` 指向 openSkydive 源码中已安装依赖的 `bridge` 目录，使用其自带的应用替身 FakeApp，不调用模型）。
