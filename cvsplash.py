# -*- coding: utf-8 -*-
"""启动提示画面：一张图片 + 打字机式的使用指南过场。

每次启动（GUI、非无头、且偏好里 ``show_splash`` 未关闭）先在屏幕中央显示
一张卡片：上方是 ``assets/splash/`` 里随机挑的一张图，下方用界面默认字体
像游戏 Loading 提示那样逐字打出一条使用技巧；点击任意处或按任意键可立即
跳过。每次只展示一条提示，不轮播。关闭启动画面用主窗口菜单“视图 → 启动时
显示提示画面”，卡片上不再放开关。主窗口就绪后停留 ``MIN_SHOW_MS``（5 秒）自动关闭。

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

from PySide6.QtCore import QElapsedTimer, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPen,
                           QPixmap, QTextLayout, QTextOption)
from PySide6.QtWidgets import QApplication, QWidget

import cvi18n as i18n
import cvconfig
import cvtheme

# 提示语料条数：key 为 splash.tip.01 … splash.tip.NN（见 cvstrings）
TIP_COUNT = 17

# 文字区高度：首行（提示标签）+ 正文最多 2 行，尽量少占高度
TEXT_AREA_H = 98
PAD = 28
LINE_GAP = 2.0                 # 正文行间距
LABEL_TOP = 13                 # 标签胶囊距图片下沿
PILL_H = 18                    # 标签胶囊高
BODY_GAP = 7                   # 标签胶囊与正文的间距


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
    TICK_MS = 16                # 约 60fps：逐字显现时一帧最多推进一个字
    MAX_STEP_MS = 40            # 单帧最多计入的动画时间：首帧卡顿后不把停顿换算成一串字
    MIN_SHOW_MS = 5000          # 主窗口就绪后停留 5 秒自动关闭（点击/按键可提前关闭）
    TYPING_MIN_MS = 350         # 一条提示逐字打完的最短/最长用时
    TYPING_MAX_MS = 2200
    TYPING_PER_CHAR_MS = 22     # 每字 22ms（16ms 一帧 → 每帧 0~1 字）：中文约 0.4~0.8s，英文约 1.2~1.9s

    def __init__(self, pixmap: QPixmap, tips: list[str] | None = None,
                 shuffle: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        pool = [str(t).strip() for t in (tips if tips is not None
                                         else tips_current()) if str(t).strip()]
        # 每次启动只展示一条提示、不顺序轮播：随机抽一条（shuffle=False 时取第一条）
        if pool and shuffle:
            random.shuffle(pool)
        self._tips: list[str] = [pool[0]] if pool else [""]
        self._order = [0]
        self._pos = 0

        self._closed = False
        self._started = False
        self._clock = QElapsedTimer()
        self._tip_start = 0
        self._shown = ""
        self._alpha = 1.0
        self._cursor_visible = False
        # 动画按"累计的有效帧间隔"推进（_anim_ms），而不是直接读墙钟：主窗口首绘等
        # 造成的长间隔被 MAX_STEP_MS 截断，不会出现一次蹦出好几个字。
        self._anim_ms = 0
        self._need_anchor = False
        self._bg: QPixmap | None = None
        self._bg_key: tuple | None = None
        self._tokens = cvtheme.current_tokens()

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)   # 普通 CoarseTimer 在 Windows 上会被拉到 ~50ms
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
        """兼容保留：单条提示的逐字打出时长（不再用于轮换）。"""
        return self._typing_ms(text)

    def advance(self, elapsed_ms: int) -> None:
        """把动画推进到自计时起点算起的 elapsed_ms；不依赖定时器。

        只展示一条提示：逐字打出后一直完整停留到自动关闭，不轮换、不淡出。
        """
        t = max(0, int(elapsed_ms))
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
        # 打字光标只在逐字打出阶段跟着文字末尾走，打完停留时收起
        self._cursor_visible = bool(self._shown) and dt < typing
        self._alpha = 1.0

    def _tick(self) -> None:
        if self._closed or not self._started:
            return
        if self._need_anchor:
            # finish() 后的第一次滴答只把计时基准挪到现在：从这一刻起从 0 字开始，
            # 主窗口 show()/首绘占用主线程的时间不计入打字进度。
            self._need_anchor = False
            self._clock.restart()
            return
        gap = int(self._clock.restart())
        if gap < 0:
            gap = 0
        self._anim_ms += min(gap, self.MAX_STEP_MS)
        self.advance(self._anim_ms)
        self.update()
        # 打完、光标收起后画面不再变化：停掉动画定时器，剩余停留时间不再空转重绘
        if (not self._cursor_visible
                and len(self._shown) >= len(self.current_text())):
            self._timer.stop()

    def showEvent(self, ev) -> None:        # noqa: N802 (Qt 命名)
        super().showEvent(ev)
        # 只亮出静态画面；打字动画等主窗口就绪后由 finish() 开始（构建期间停在空白
        # 文字区，不会先蹦出半个字又清空）。独立的 show() 仅用于测试/预览。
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
        self._cursor_visible = False
        self._anim_ms = 0
        self._need_anchor = True        # 下一拍只对时，不计入主窗口首绘的停顿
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
    def mousePressEvent(self, ev) -> None:  # noqa: N802 (Qt 命名)
        ev.accept()
        self.dismiss()

    def keyPressEvent(self, ev) -> None:    # noqa: N802 (Qt 命名)
        ev.accept()
        self.dismiss()

    # -- 正文绘制 ------------------------------------------------------
    def _paint_tip_dynamic(self, p: QPainter, pad: float, body_top: float,
                           h: int, t: dict) -> None:
        """用界面默认字体排版当前已显文本（正常文字，不用手写体）。"""
        w = self.width()
        body_text = self._shown
        body_font = QFont(self.font())
        body_font.setPixelSize(16)
        try:
            body_font.setWeight(QFont.Weight.Medium)
        except Exception:              # noqa: BLE001  (Qt5 枚举命名差异)
            body_font.setWeight(QFont.Medium)
        layout = QTextLayout(body_text, body_font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(opt)
        max_w = float(w - 2 * pad)
        # 单行提示在正文区内垂直居中，避免下方留白过大；两行时从顶部排起
        probe = QTextLayout(self.current_text(), body_font)
        probe.setTextOption(opt)
        probe.beginLayout()
        n_lines, one_h = 0, 0.0
        while True:
            pl = probe.createLine()
            if not pl.isValid():
                break
            pl.setLineWidth(max_w)
            n_lines += 1
            if n_lines == 1:
                one_h = pl.height()
        probe.endLayout()
        body_y = body_top
        if n_lines <= 1:
            avail = max(0.0, float(h - 11 - body_top))
            body_y = body_top + max(0.0, (avail - one_h) / 2.0)
        layout.beginLayout()
        y = 0.0
        last_line = None
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max_w)
            line.setPosition(QPointF(0.0, y))
            last_line = (line.x() + line.naturalTextWidth(), y, line.height())
            y += line.height() + LINE_GAP
        layout.endLayout()
        p.setOpacity(self._alpha)
        p.setPen(QColor(t["FG"]))
        layout.draw(p, QPointF(pad, body_y))
        # 打字光标：逐字显现时用强调色细笔跟着文字末尾
        if self._cursor_visible and last_line is not None:
            cx, ly, lh = last_line
            p.setOpacity(1.0)
            p.setPen(QPen(QColor(t["ACCENT"]), 2.0, Qt.SolidLine, Qt.RoundCap))
            x = pad + cx + 2.0
            p.drawLine(QPointF(x, body_y + ly + lh * 0.22),
                       QPointF(x, body_y + ly + lh * 0.82))
        p.setOpacity(1.0)

    # -- 绘制 ----------------------------------------------------------
    def _static_layer(self) -> QPixmap:
        """静态底层（底色 + 顶部配图 + 分隔线 + 标签胶囊）：按尺寸缓存。

        逐帧只重画正文提示与光标；顶部 1280x731 配图的缩放不用每帧重做。
        """
        t = self._tokens
        w, h = self.width(), self.height()
        try:
            dpr = float(self.devicePixelRatioF())
        except Exception:                  # noqa: BLE001  (Qt5 兼容)
            dpr = 1.0
        if dpr <= 0.0:
            dpr = 1.0
        key = (w, h, round(dpr, 3))
        if self._bg is not None and self._bg_key == key:
            return self._bg
        img = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
        if img.isNull():
            return QPixmap()
        img.setDevicePixelRatio(dpr)
        img.fill(QColor(t["PANEL_BG"]))
        lyr = QPainter(img)
        if not lyr.isActive():
            return QPixmap()
        lyr.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)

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
            lyr.drawPixmap(QRect(0, 0, w, img_h), pm, QRect(sx, sy, sw, sh))
        lyr.setPen(QPen(QColor(t["BORDER"]), 1))
        lyr.drawLine(0, img_h, w, img_h)

        base_font = QFont(self.font())
        lab_font = QFont(base_font)
        lab_font.setPixelSize(10)
        lab_font.setBold(True)
        try:
            lab_font.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)
        except Exception:                  # noqa: BLE001  (Qt5 命名差异)
            pass
        # 首行左侧：强调色胶囊标签（小贴士 / TIP）
        lab_y = img_h + LABEL_TOP
        lab_txt = i18n.tr("splash.label")
        fm_lab = QFontMetrics(lab_font)
        pill_w = _text_w(fm_lab, lab_txt) + 18
        lyr.setPen(Qt.NoPen)
        accent = QColor(t["ACCENT"])
        accent_bg = QColor(accent)
        accent_bg.setAlphaF(0.14)
        lyr.setBrush(accent_bg)
        lyr.drawRoundedRect(QRectF(PAD, lab_y, pill_w, PILL_H), PILL_H / 2.0,
                            PILL_H / 2.0)
        lyr.setFont(lab_font)
        lyr.setPen(accent)
        lyr.drawText(QRectF(PAD, lab_y, pill_w, PILL_H),
                     int(Qt.AlignCenter), lab_txt)
        lyr.end()
        self._bg, self._bg_key = img, key
        return img

    def paintEvent(self, _ev) -> None:      # noqa: N802 (Qt 命名)
        t = self._tokens
        w, h = self.width(), self.height()
        pad = PAD
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing, True)
        bg = self._static_layer()
        if not bg.isNull():
            p.drawPixmap(0, 0, bg)

        # 正文：界面默认字体动态排版逐字文本（普通文字，不用手写体）
        body_top = self._img_h + LABEL_TOP + PILL_H + BODY_GAP
        self._paint_tip_dynamic(p, pad, body_top, h, t)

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
