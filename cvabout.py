# -*- coding: utf-8 -*-
"""关于窗口：用内嵌 HTML 展示软件功能，随界面语言与主题变化。

HTML 模板放在 cvstrings 里（界面文案一律走词表），这里只负责把当前
主题的配色注入模板并渲染。配色取自 cvtheme，因此浅色/深色等主题下
卡片底色与文字颜色都自动适配，不会出现深色主题里一块白底的情况。
"""
from __future__ import annotations

from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout,
                               QPushButton, QTextBrowser, QVBoxLayout)

import cvi18n as i18n
import cvstrings
import cvtheme
from cvapp import APP_NAME, APP_VERSION


def about_html() -> str:
    """按当前界面语言与主题生成 HTML 文本。"""
    c = cvtheme.current_tokens()
    entry = cvstrings.TEXT["about.html"]
    tpl = entry.zh if i18n.LANG == "zh" else entry.en
    # 卡片样式：底色用面板色、细边用描边色，两者都来自主题
    card = (f"background-color:{c['PANEL_BG']}; "
            f"border:1px solid {c['BORDER']}; padding:13px 15px;")
    return tpl.format(name=APP_NAME, version=APP_VERSION, card=card,
                      accent=c["ACCENT"], fg=c["FG"], muted=c["FG_MUTED"])


def show_about(parent=None) -> None:
    """打开功能介绍窗口。"""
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
    browser.setOpenExternalLinks(True)
    # 窗口高度按内容算：内容少时不留一大片空白，字号调大后会自动长高、
    # 超过上限才出滚动条。
    _doc = browser.document()
    _doc.setTextWidth(780)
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
    dlg.resize(820, max(430, min(_need, 780)))
    dlg.exec()
