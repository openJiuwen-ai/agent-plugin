# 桌面宠物小蜜蜂（bee-pet）

一个 WorkSwarm agent-plugin：可爱飞舞的小蜜蜂桌面宠物，使用 WorkSwarm 官方蜜蜂素材。

## 用途

- 在桌面显示一只无边框、置顶、透明背景的小蜜蜂，翅膀扇动、沿贝塞尔曲线随机漂移。
- 点击蜜蜂弹出气泡提示语；系统托盘可显示/隐藏、音乐开/关、退出。
- 背景音乐循环播放（若 `assets/bgm.mp3` 存在），托盘可开关。
- 通过 `bee_pet` tool 启动 / 停止独立 GUI 进程。

## 安装

1. 安装依赖：
   ```bash
   pip install PySide6 pillow numpy
   ```
   （GUI 优先用 PySide6（LGPL）；若改用 PyQt6 也可，脚本自动回退。`pillow` 用于拆帧，`numpy` 为可选。背景音乐需要 **Qt Multimedia**，请安装**完整 PySide6（含 PySide6-Addons）**，勿仅装 PySide6-Essentials。）

2. 在 JiuwenSwarm 扩展中心安装并启用本插件，对话输入区勾选插件 chip。

## Tool 用法

### bee_pet

**入参**（JSON）：

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `action` | string | 是 | `start` 启动蜜蜂 / `stop` 停止蜜蜂 / `status` 查询运行状态 |

**返回**：

```json
{ "success": true, "running": true, "pid": 12345, "message": "蜜蜂已启动" }
```

失败时返回 `{"success": false, "error": "原因"}`（fail-open，不抛裸异常）。

## 动画处理

官方 `bee-flying.webp`（108 帧 RGBA 透明动画，960×960）已拆帧缩小为 160×160 的逐帧 PNG，存放于 `assets/bee_frames/`（108 帧，共约 1.8MB）。GUI 进程用 `QTimer` 循环播放逐帧实现翅膀扇动动画。

## 依赖

- **PySide6**（或 PyQt6）：GUI 框架；背景音乐需 **Qt Multimedia**（PySide6 需 PySide6-Addons 或完整 PySide6，`pip install PySide6` 而非仅 PySide6-Essentials）
- **pillow**：拆帧 / 图像处理
- **numpy**：可选（图像数组处理）

## 注意事项

- `bee.py` 是独立 GUI 进程，通过 PID 文件（系统临时目录 `bee_pet.pid`）管理，避免多实例。
- 无显示器环境可用 `QT_QPA_PLATFORM=offscreen python scripts/bee.py --selftest` 验证不崩。
