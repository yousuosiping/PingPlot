# -*- coding: utf-8 -*-
"""关于窗口：用内嵌 HTML 展示功能介绍 + 详细使用教程，随界面语言与主题变化。

HTML 模板放在 cvstrings 里（界面文案一律走词表），这里只负责把当前
主题的配色注入模板并渲染。教程里的示意图由 cvguide 用 QPainter 现画，
不走外部图片：setHtml 之后把每张 QImage 作为资源注入文档，富文本里
用 ``<img src="cvguide_<名字>">`` 引用即可（注意 setHtml 会清空已有资源，
必须后注入）。配色取自 cvtheme，浅色/深色等主题下卡片与图自动适配。
"""
from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout,
                               QPushButton, QTextBrowser, QVBoxLayout)

import cvi18n as i18n
import cvguide
import cvstrings
import cvtheme
from cvapp import APP_NAME, APP_VERSION


def about_html() -> str:
    """按当前界面语言与主题生成 HTML 文本（功能卡片 + 使用教程）。"""
    c = cvtheme.current_tokens()
    zh = i18n.LANG == "zh"
    # 卡片样式：底色用面板色、细边用描边色，两者都来自主题
    card = (f"background-color:{c['PANEL_BG']}; "
            f"border:1px solid {c['BORDER']}; padding:13px 15px;")
    common = dict(accent=c["ACCENT"], fg=c["FG"], muted=c["FG_MUTED"])
    intro = cvstrings.TEXT["about.html"]
    head = (intro.zh if zh else intro.en).format(
        name=APP_NAME, version=APP_VERSION, card=card, **common)
    guide = cvstrings.TEXT["guide.html"]
    body = (guide.zh if zh else guide.en).format(**common)
    return head + body


def _inject_figures(browser: QTextBrowser, tokens: dict) -> None:
    """把当前主题的示意图注入文档资源，供 <img src="cvguide_*"> 引用。"""
    doc = browser.document()
    for name in cvguide.figure_names():
        img = cvguide.figure_image(name, tokens, 2.0, i18n.LANG)
        if not img.isNull():
            doc.addResource(QTextDocument.ImageResource,
                            QUrl("cvguide_" + name), img)


def show_about(parent=None) -> None:
    """打开功能介绍 / 使用教程窗口。"""
    c = cvtheme.current_tokens()
    dlg = QDialog(parent)
    i18n.set_text(dlg, "menu.about", slot="window_title")
    dlg.setStyleSheet(f"QDialog {{ background:{c['UI_BG']}; }}")

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(20, 16, 20, 12)
    lay.setSpacing(10)

    browser = QTextBrowser()
    browser.setObjectName("aboutPage")
    browser.setFrameShape(QFrame.NoFrame)
    # 页面底色跟窗口一致，卡片才浮得起来；文字色由 HTML 显式指定
    browser.setStyleSheet(
        f"QTextBrowser#aboutPage {{ background:{c['UI_BG']}; border:none; }}")
    browser.setHtml(about_html())
    # 必须在 setHtml 之后注入：setHtml 会重建文档、清空先前加的资源。
    _inject_figures(browser, c)
    browser.setOpenExternalLinks(True)

    # 窗口高度按内容算，但教程很长，超过上限就走滚动条；宽度留足让 660px
    # 的图居中不裁切。setHtml 后再设 textWidth、算文档高度，图片占位才准。
    _doc = browser.document()
    _doc.setTextWidth(760)
    _need = int(_doc.size().height()) + 96
    lay.addWidget(browser, 1)

    bar = QHBoxLayout()
    bar.addStretch(1)
    btn = QPushButton(i18n.tr("btn.close"))
    btn.setMinimumWidth(88)
    btn.clicked.connect(dlg.accept)
    bar.addWidget(btn)
    lay.addLayout(bar)

    icon = QApplication.windowIcon()
    if not icon.isNull():
        dlg.setWindowIcon(icon)
    dlg.resize(860, max(560, min(_need, 820)))
    dlg.exec()
