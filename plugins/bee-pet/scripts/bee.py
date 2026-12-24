#!/usr/bin/env python3
"""bee.py — 桌面宠物小蜜蜂（独立 GUI 进程）

无边框 + 置顶 + 透明背景 + 不占任务栏；翅膀扇动逐帧动画 +
贝塞尔曲线随机漂移（已调慢）；点击弹气泡；系统托盘控制（含音乐开关）。

用法：
    python bee.py            # 正常启动（进入事件循环）
    python bee.py --selftest # 无头自检：启动后 2 秒自动退出（用于 offscreen 验证不崩）
"""
import os
import random
import sys

# 优先 PySide6（LGPL），回退 PyQt6
try:
    from PySide6.QtWidgets import QApplication, QLabel, QMenu, QSystemTrayIcon, QWidget
    from PySide6.QtGui import QIcon, QPixmap
    from PySide6.QtCore import Qt, QTimer, QPointF
    QT_LIB = "PySide6"
except ImportError:
    try:
        from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QSystemTrayIcon, QWidget
        from PyQt6.QtGui import QIcon, QPixmap
        from PyQt6.QtCore import Qt, QTimer, QPointF
        QT_LIB = "PyQt6"
    except ImportError:
        sys.stderr.write("ERROR: 需要 PySide6 或 PyQt6（pip install PySide6）\n")
        sys.exit(1)

# Qt Multimedia（背景音乐）——需要 PySide6-Addons / 完整 PySide6；缺失则静默跳过
try:
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PySide6.QtCore import QUrl
    HAS_MULTIMEDIA = True
except ImportError:
    try:
        from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
        from PyQt6.QtCore import QUrl
        HAS_MULTIMEDIA = True
    except ImportError:
        HAS_MULTIMEDIA = False
        QMediaPlayer = None
        QAudioOutput = None
        QUrl = None

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRAMES_DIR = os.path.join(BASE_DIR, "assets", "bee_frames")
LOGO_ICO = os.path.join(BASE_DIR, "assets", "logo.ico")
STATIC_PNG = os.path.join(BASE_DIR, "assets", "bee-static.png")
BGM_PATH = os.path.join(BASE_DIR, "assets", "bgm.wav")

FRAME_SIZE = 160
ANIM_INTERVAL_MS = 50      # 逐帧动画 ~20fps
DRIFT_INTERVAL_MS = 120    # 漂移定时器（已调慢，原 50）
DRIFT_STEP = 0.004         # 每步 t 增量（已调慢，原 0.01）
BUBBLE_TEXTS = ["嗡嗡～ 我是小蜜蜂！", "今天也要元气满满！", "嗡嗡，来陪我玩呀～", "别担心，我一直在这里～"]


def _create_music_player():
    """创建背景音乐循环播放器；无 Qt Multimedia 或无音乐文件时返回 None（静默跳过）。"""
    if not HAS_MULTIMEDIA:
        return None
    if not os.path.exists(BGM_PATH):
        return None
    try:
        player = QMediaPlayer()
        audio = QAudioOutput()  # 默认音频设备
        audio.setVolume(0.8)    # 显式音量，排除静音隐患
        player.setAudioOutput(audio)
        player.setSource(QUrl.fromLocalFile(BGM_PATH))
        try:
            player.setLoops(QMediaPlayer.Infinite)
        except Exception:  # noqa: BLE001 - 兼容不同 PySide6 版本
            player.setLoops(-1)
        player.play()
        return player
    except Exception:  # noqa: BLE001 - 音频设备不可用等，静默跳过
        return None


class BeeWindow(QWidget):
    """无边框透明小蜜蜂窗口。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(FRAME_SIZE, FRAME_SIZE)

        self.label = QLabel(self)
        self.label.setGeometry(0, 0, FRAME_SIZE, FRAME_SIZE)
        self.label.setAttribute(Qt.WA_TranslucentBackground)

        self.frames = self._load_frames()
        self.frame_idx = 0
        self._show_frame(0)

        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._next_frame)
        self.anim_timer.start(ANIM_INTERVAL_MS)

        self.screen_rect = None
        self.p0 = None
        self.p1 = None
        self.p2 = None
        self.t = 0.0
        self._setup_bezier()

        self.drift_timer = QTimer(self)
        self.drift_timer.timeout.connect(self._drift)
        self.drift_timer.start(DRIFT_INTERVAL_MS)

    # ---- 帧动画 ----
    def _load_frames(self):
        frames = []
        if os.path.isdir(FRAMES_DIR):
            for name in sorted(f for f in os.listdir(FRAMES_DIR) if f.endswith(".png")):
                pm = QPixmap(os.path.join(FRAMES_DIR, name))
                if not pm.isNull():
                    frames.append(pm)
        if not frames:
            pm = QPixmap(STATIC_PNG)
            if not pm.isNull():
                frames = [
                    pm.scaled(
                        FRAME_SIZE,
                        FRAME_SIZE,
                        Qt.KeepAspectRatio,
                        Qt.SmoothTransformation,
                    )
                ]
        return frames

    def _show_frame(self, idx: int) -> None:
        if not self.frames:
            return
        self.label.setPixmap(self.frames[idx])
        self.frame_idx = idx

    def _next_frame(self) -> None:
        if not self.frames:
            return
        self.frame_idx = (self.frame_idx + 1) % len(self.frames)
        self.label.setPixmap(self.frames[self.frame_idx])

    # ---- 贝塞尔漂移 ----
    def _setup_bezier(self) -> None:
        if QApplication.primaryScreen() is None:
            self.screen_rect = None
            return
        geo = QApplication.primaryScreen().availableGeometry()
        self.screen_rect = geo
        self.p0 = QPointF(self.x(), self.y())
        self._random_controls()
        self.t = 0.0

    def _random_controls(self) -> None:
        if self.screen_rect is None:
            return
        g = self.screen_rect
        self.p1 = QPointF(
            random.randint(g.left(), g.right()),
            random.randint(g.top(), g.bottom()),
        )
        self.p2 = QPointF(
            random.randint(g.left(), g.right()),
            random.randint(g.top(), g.bottom()),
        )

    def _drift(self) -> None:
        if self.p0 is None or self.p1 is None or self.p2 is None:
            return
        self.t += DRIFT_STEP
        if self.t >= 1.0:
            self.t = 0.0
            self.p0 = QPointF(self.x(), self.y())
            self._random_controls()
        t = self.t
        mt = 1.0 - t
        x = mt * mt * self.p0.x() + 2 * mt * t * self.p1.x() + t * t * self.p2.x()
        y = mt * mt * self.p0.y() + 2 * mt * t * self.p1.y() + t * t * self.p2.y()
        self.move(int(x), int(y))

    # ---- 点击气泡 ----
    def mousePressEvent(self, event):  # noqa: N802
        self._show_bubble()
        super().mousePressEvent(event)

    def _show_bubble(self) -> None:
        text = random.choice(BUBBLE_TEXTS)
        bubble = QLabel(text, self)
        bubble.setStyleSheet(
            "background: #ffffff; color: #333; border: 1px solid #e0b84f;"
            "border-radius: 8px; padding: 6px 10px; font-size: 13px;"
        )
        bubble.adjustSize()
        bubble.move(self.width() - 10, -bubble.height() - 6)
        bubble.show()
        QTimer.singleShot(2000, bubble.deleteLater)


def _build_tray(app: QApplication, win: BeeWindow, player) -> QSystemTrayIcon:
    icon = QIcon(LOGO_ICO) if os.path.exists(LOGO_ICO) else app.style().standardIcon(
        app.style().SP_ComputerIcon
    )
    tray = QSystemTrayIcon(icon)
    menu = QMenu()
    act_toggle = menu.addAction("显示/隐藏")

    act_music = None
    if player is not None:
        act_music = menu.addAction("音乐开/关")
        act_music.setCheckable(True)
        act_music.setChecked(True)

    act_quit = menu.addAction("退出")
    tray.setContextMenu(menu)
    tray.setToolTip("桌面宠物小蜜蜂")

    def toggle():
        win.setVisible(not win.isVisible())

    def toggle_music():
        if player is None or act_music is None:
            return
        if player.playbackState() == QMediaPlayer.PlayingState:
            player.pause()
            act_music.setChecked(False)
        else:
            player.play()
            act_music.setChecked(True)

    def quit_app():
        app.quit()

    act_toggle.triggered.connect(toggle)
    if act_music is not None:
        act_music.triggered.connect(toggle_music)
    act_quit.triggered.connect(quit_app)
    if hasattr(tray, "activated"):
        tray.activated.connect(
            lambda reason: toggle() if reason == QSystemTrayIcon.Trigger else None
        )
    return tray


def main() -> int:
    selftest = "--selftest" in sys.argv
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    player = _create_music_player()

    win = BeeWindow()
    screen = QApplication.primaryScreen()
    if screen is not None:
        geo = screen.availableGeometry()
        win.move(geo.right() - FRAME_SIZE - 60, geo.bottom() - FRAME_SIZE - 60)
    win.show()

    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = _build_tray(app, win, player)
        tray.show()

    if selftest:
        # 无头自检：2 秒后退出，验证窗口/动画/漂移/音乐均不崩
        QTimer.singleShot(2000, app.quit)

    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
