# -*- coding: utf-8 -*-
"""启动提示画面：一张图片 + 打字机式的使用指南过场。

每次启动（GUI、非无头、且偏好里 ``show_splash`` 未关闭）先在屏幕中央显示
一张卡片：上方是 ``assets/splash/`` 里随机挑的一张图，下方像游戏 Loading
提示那样逐字打出一条使用技巧；点击任意处或按任意键可立即跳过。主窗口就绪
后至少再展示 ``MIN_SHOW_MS``，让这条提示能读完，然后自动关闭。

几个约定：
- 只负责"显示与跳过"，不碰主窗口逻辑；实例由 ``curveview.main`` 在
  ``QApplication`` 建好后创建，并在 ``win.show()`` 后调用 ``finish(win)``。
- 无头导出/统计（``--export-png`` 等）和 offscreen 平台不弹，避免卡住脚本。
- 图片缺失/损坏时静默退回"不显示"——一张配图绝不值得拦住启动。
- 偏好在 ``settings.json`` 里存 ``show_splash``（缺省为 True）；本模块直接
  读写同一份 JSON，字段合并写回，不覆盖其他偏好。
"""
from __future__ import annotations

import json
import os
import random
import sys

from PySide6.QtCore import (QElapsedTimer, QPointF, QRect, QRectF, Qt,
                            QTimer, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPen,
                           QPixmap, QPolygonF)
from PySide6.QtWidgets import QApplication, QWidget

import cvi18n as i18n
import cvconfig
import cvtheme

# 提示语料条数：key 为 splash.tip.01 … splash.tip.NN（见 cvstrings）
TIP_COUNT = 30

# 提示区固定高度（标签 + 正文最多 3~4 行 + 底部跳过/不再显示）
TEXT_AREA_H = 148
PAD = 26


# ---------------------------------------------------------------- 提示语料
def tip_keys() -> list[str]:
    """全部提示的稳定 key（按编号顺序）。"""
    return [f"splash.tip.{i:02d}" for i in range(1, TIP_COUNT + 1)]


def tips_current() -> list[str]:
    """当前界面语言下的全部提示文本（按编号顺序）。"""
    return [i18n.tr(k) for k in tip_keys()]


# ---------------------------------------------------------------- 偏好读写
def _load_settings() -> dict:
    try:
        with open(cvconfig.settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def splash_enabled() -> bool:
    """启动时是否显示提示画面；偏好里没有这个键时默认开启。"""
    return bool(_load_settings().get("show_splash", True))


def set_splash_enabled(on: bool) -> None:
    """写回启动画面开关（合并写入，保留其余偏好）。"""
    data = _load_settings()
    data["show_splash"] = bool(on)
    try:
        path = cvconfig.settings_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# ---------------------------------------------------------------- 图片资源
def _image_dirs() -> list[str]:
    """图片目录：打包后的资源目录优先，其次源码旁边的 assets/splash。"""
    dirs: list[str] = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        dirs.append(os.path.join(base, "assets", "splash"))
    here = os.path.dirname(os.path.abspath(__file__))
    dirs.append(os.path.join(here, "assets", "splash"))
    return dirs


def splash_images() -> list[str]:
    """assets/splash 下的全部图片（按文件名排序）。"""
    exts = (".jpg", ".jpeg", ".png", ".webp")
    for d in _image_dirs():
        if not os.path.isdir(d):
            continue
        files = sorted(f for f in os.listdir(d) if f.lower().endswith(exts))
        if files:
            return [os.path.join(d, f) for f in files]
    return []


def platform_allows() -> bool:
    """当前平台是否适合弹启动画面（offscreen/最小平台不弹）。"""
    app = QApplication.instance()
    if app is None:
        return False
    try:
        name = str(app.platformName()).lower()
    except Exception:                  # noqa: BLE001
        return True
    return name not in ("offscreen", "minimal", "minimalegl")


def _text_w(fm: QFontMetrics, text: str) -> int:
    """字宽；PySide2 5.15 两套 API 都在，缺 advance 时退回 width。"""
    if hasattr(fm, "horizontalAdvance"):
        return int(fm.horizontalAdvance(text))
    return int(fm.width(text))


# ---------------------------------------------------------------- 启动卡片
class SplashScreen(QWidget):
    """无边框启动卡片：上方图片 + 下方打字机式提示，可点击/按键跳过。"""

    closed = Signal()

    # 动画节奏（毫秒）
    TICK_MS = 33
    MIN_SHOW_MS = 2400          # 主窗口就绪后至少再停留这么久（保证读完一条）
    TYPING_MIN_MS = 350         # 一条提示逐字打完的最短/最长用时
    TYPING_MAX_MS = 850
    TYPING_PER_CHAR_MS = 30
    HOLD_MS = 1700              # 打完停留多久后淡出换下一条
    FADE_MS = 220

    def __init__(self, pixmap: QPixmap, tips: list[str] | None = None,
                 shuffle: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        pool = [str(t).strip() for t in (tips if tips is not None
                                         else tips_current()) if str(t).strip()]
        self._tips: list[str] = pool or [""]
        self._order = list(range(len(self._tips)))
        if shuffle:
            random.shuffle(self._order)
        self._pos = 0

        self._closed = False
        self._started = False
        self._clock = QElapsedTimer()
        self._tip_start = 0
        self._shown = ""
        self._alpha = 1.0
        self._no_more = False
        self._nomore_hit = QRect()
        self._tokens = cvtheme.current_tokens()

        self._timer = QTimer(self)
        self._timer.setInterval(self.TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._close_timer = QTimer(self)
        self._close_timer.setSingleShot(True)
        self._close_timer.timeout.connect(self._auto_close)

        # Qt.Tool：不出现在任务栏；无边框 + 置顶，盖在主窗口上方直到就绪
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint
                            | Qt.WindowStaysOnTopHint)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self._fit_to_screen()

    # -- 尺寸与位置 ----------------------------------------------------
    def _fit_to_screen(self) -> None:
        iw, ih = max(1, self._pixmap.width()), max(1, self._pixmap.height())
        ratio = ih / float(iw)
        screen = QApplication.primaryScreen()
        avail = (screen.availableGeometry() if screen is not None
                 else QRect(0, 0, 1280, 800))
        max_w = max(360, int(avail.width() * 0.84))
        max_h = max(320, int(avail.height() * 0.86))
        w = min(780, max_w)
        h = int(round(w * ratio)) + TEXT_AREA_H
        if h > max_h:
            # 小屏：先保证高度放得下，再倒推宽度
            w = max(520, int((max_h - TEXT_AREA_H) / max(ratio, 0.01)))
            w = min(w, max_w)
            h = int(round(w * ratio)) + TEXT_AREA_H
        self._img_h = int(round(w * ratio))
        self.setFixedSize(w, h)
        x = avail.x() + (avail.width() - w) // 2
        y = avail.y() + (avail.height() - h) // 2
        self.move(max(avail.x(), x), max(avail.y(), y))

    # -- 状态查询（自测用） --------------------------------------------
    def current_text(self) -> str:
        return self._tips[self._order[self._pos % len(self._order)]]

    def shown_text(self) -> str:
        return self._shown

    @property
    def is_closed(self) -> bool:
        return self._closed

    # -- 动画推进 ------------------------------------------------------
    @classmethod
    def _typing_ms(cls, text: str) -> int:
        n = max(1, len(text))
        return max(cls.TYPING_MIN_MS,
                   min(cls.TYPING_MAX_MS, n * cls.TYPING_PER_CHAR_MS))

    def _cycle_ms(self, text: str) -> int:
        return self._typing_ms(text) + self.HOLD_MS + self.FADE_MS

    def advance(self, elapsed_ms: int) -> None:
        """把动画推进到自计时起点算起的 elapsed_ms；不依赖定时器。"""
        t = max(0, int(elapsed_ms))
        # 停留足够久时自动轮换到下一条
        for _ in range(10000):
            text = self.current_text()
            if t - self._tip_start < self._cycle_ms(text):
                break
            self._tip_start += self._cycle_ms(text)
            self._pos = (self._pos + 1) % len(self._order)
        text = self.current_text()
        dt = t - self._tip_start
        typing = self._typing_ms(text)
        if dt <= 0:
            n = 0
        elif dt >= typing:
            n = len(text)
        else:
            n = int(len(text) * dt / float(typing))
        self._shown = text[:max(0, min(len(text), n))]
        if dt > typing + self.HOLD_MS:
            self._alpha = max(0.0, 1.0
                              - (dt - typing - self.HOLD_MS) / float(self.FADE_MS))
        else:
            self._alpha = 1.0

    def _tick(self) -> None:
        if self._closed or not self._started:
            return
        self.advance(self._clock.elapsed())
        self.update()

    def showEvent(self, ev) -> None:        # noqa: N802 (Qt 命名)
        super().showEvent(ev)
        if not self._started:
            self._started = True
            self._clock.start()
            self._tip_start = 0
            self._timer.start()
        self.update()

    # -- 生命周期 ------------------------------------------------------
    def finish(self, win=None) -> None:
        """主窗口已经 show：重新从第一条开始展示，至少停留 MIN_SHOW_MS。

        主窗口构建期间画面是冻结的（主线程被占着），所以把动画起点挪到这里，
        用户真正看到的是"构建完 → 逐字打出 → 停留读一秒 → 关闭"。
        """
        if self._closed:
            return
        self._tip_start = 0
        self._shown = ""
        self._alpha = 1.0
        self._started = True
        self._clock.restart()
        if not self._timer.isActive():
            self._timer.start()
        self._close_timer.start(self.MIN_SHOW_MS)
        self.update()

    def _auto_close(self) -> None:
        self.dismiss()

    def dismiss(self) -> None:
        """关闭画面（自动到点或用户点击/按键跳过）。"""
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        self._close_timer.stop()
        self.closed.emit()
        self.close()

    # -- 交互 ----------------------------------------------------------
    def toggle_no_more(self) -> None:
        """切换"启动时不再显示"并立即写进偏好（下次启动生效）。"""
        self._no_more = not self._no_more
        set_splash_enabled(not self._no_more)
        self.update()

    def mousePressEvent(self, ev) -> None:  # noqa: N802 (Qt 命名)
        if ev.button() == Qt.LeftButton and self._nomore_hit.contains(ev.pos()):
            self.toggle_no_more()
            ev.accept()
            return
        ev.accept()
        self.dismiss()

    def keyPressEvent(self, ev) -> None:    # noqa: N802 (Qt 命名)
        ev.accept()
        self.dismiss()

    # -- 绘制 ----------------------------------------------------------
    def paintEvent(self, _ev) -> None:      # noqa: N802 (Qt 命名)
        t = self._tokens
        w, h = self.width(), self.height()
        pad = PAD
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)

        # 文字区底色
        p.fillRect(0, 0, w, h, QColor(t["PANEL_BG"]))

        # 顶部图片：等比铺满（cover），多出的居中裁掉
        pm = self._pixmap
        img_h = self._img_h
        if not pm.isNull() and img_h > 0:
            iw, ih = pm.width(), pm.height()
            tgt_ratio = w / float(max(1, img_h))
            src_ratio = iw / float(max(1, ih))
            if src_ratio > tgt_ratio:      # 源更宽：裁左右
                sw = max(1, int(round(ih * tgt_ratio)))
                sh = ih
                sx = (iw - sw) // 2
                sy = 0
            else:                           # 源更高：裁上下
                sw = iw
                sh = max(1, int(round(iw / tgt_ratio)))
                sx = 0
                sy = (ih - sh) // 2
            p.drawPixmap(QRect(0, 0, w, img_h), pm, QRect(sx, sy, sw, sh))
        p.setPen(QPen(QColor(t["BORDER"]), 1))
        p.drawLine(0, img_h, w, img_h)

        base_font = QFont(self.font())
        lab_font = QFont(base_font)
        lab_font.setPixelSize(11)
        lab_font.setBold(True)
        body_font = QFont(base_font)
        body_font.setPixelSize(15)
        small_font = QFont(base_font)
        small_font.setPixelSize(11)

        # 小标签：一个强调色圆点 + "小贴士 / TIP"
        lab_y = img_h + 20
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t["ACCENT"]))
        p.drawEllipse(QRectF(pad, lab_y + 4, 7, 7))
        p.setFont(lab_font)
        p.setPen(QColor(t["FG_MUTED"]))
        p.drawText(QRect(pad + 14, lab_y, w - 2 * pad - 14, 18),
                   int(Qt.AlignLeft | Qt.AlignVCenter), i18n.tr("splash.label"))

        # 正文：打字机文本（固定高度，最多约 4 行）
        body_top = lab_y + 24
        by = h - 14 - 18
        body_h = max(24, by - 8 - body_top)
        p.setOpacity(self._alpha)
        p.setFont(body_font)
        p.setPen(QColor(t["FG"]))
        p.drawText(QRect(pad, body_top, w - 2 * pad, body_h),
                   int(Qt.AlignLeft | Qt.AlignTop) | int(Qt.TextWordWrap),
                   self._shown)
        p.setOpacity(1.0)

        # 底部左侧：跳过提示
        p.setFont(small_font)
        p.setPen(QColor(t["FG_MUTED"]))
        p.drawText(QRect(pad, by, max(80, w // 2), 18),
                   int(Qt.AlignLeft | Qt.AlignVCenter), i18n.tr("splash.skip"))

        # 底部右侧："启动时不再显示" 复选框（自绘，跨平台不依赖 QSS）
        fm = QFontMetrics(small_font)
        no_more_txt = i18n.tr("splash.no_more")
        tw = _text_w(fm, no_more_txt)
        total = 13 + 6 + tw
        bx = w - pad - total
        box = QRect(bx, by + 2, 13, 13)
        if self._no_more:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["ACCENT"]))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(QPen(QColor("#ffffff"), 1.8, Qt.SolidLine,
                          Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([
                QPointF(box.x() + 3.0, box.y() + 6.8),
                QPointF(box.x() + 5.6, box.y() + 9.4),
                QPointF(box.x() + 10.2, box.y() + 3.8),
            ]))
        else:
            p.setPen(QPen(QColor(t["FG_MUTED"]), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box, 3, 3)
        p.setFont(small_font)
        p.setPen(QColor(t["FG"] if self._no_more else t["FG_MUTED"]))
        p.drawText(QRect(bx + 19, by, tw + 4, 18),
                   int(Qt.AlignLeft | Qt.AlignVCenter), no_more_txt)
        self._nomore_hit = QRect(bx - 8, by - 5, total + 16, 28)

        # 外框
        p.setPen(QPen(QColor(t["BORDER"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(0, 0, w - 1, h - 1)
        p.end()


# ---------------------------------------------------------------- 入口
def show_splash(app: QApplication | None = None) -> SplashScreen | None:
    """按偏好/平台判断是否显示启动画面，显示并返回实例；不显示返回 None。"""
    app = app or QApplication.instance()
    if app is None or not platform_allows() or not splash_enabled():
        return None
    paths = splash_images()
    if not paths:
        return None
    random.shuffle(paths)
    pixmap = QPixmap()
    for path in paths:
        if pixmap.load(path) and not pixmap.isNull():
            break
    if pixmap.isNull():
        return None
    sp = SplashScreen(pixmap)
    sp.show()
    sp.raise_()
    sp.activateWindow()
    sp.setFocus()
    # 先把首帧真正画出来：接下来主窗口构建会占住主线程，画面不能是空白
    app.processEvents()
    return sp
