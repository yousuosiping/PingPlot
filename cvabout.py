# -*- coding: utf-8 -*-
"""关于窗口：用内嵌 HTML 展示软件功能，随界面语言切换。

HTML 直接写在模块里而不是外置文件：PyInstaller 打包零资源依赖，
换主题/换语言时不会因为找不到文件而退化成空白页。
"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout

import cvi18n as i18n
import cvstrings
from cvapp import APP_NAME, APP_VERSION

_CARD = ("background:#80808018; border:1px solid #80808055; "
         "border-radius:6px; padding:8px 10px; margin:7px 0;")
_H = "color:#3a8ee6; margin:0 0 5px 0; font-size:14px;"
_P = "margin:3px 0; font-size:12px; line-height:1.5;"

def about_html() -> str:
    """按当前界面语言生成 HTML 文本。"""
    entry = cvstrings.TEXT["about.html"]
    tpl = entry.zh if i18n.LANG == "zh" else entry.en
    return tpl.format(name=APP_NAME, version=APP_VERSION,
                      card=_CARD, h=_H, p=_P)


def show_about(parent=None) -> None:
    """打开功能介绍窗口。"""
    dlg = QDialog(parent)
    i18n.set_text(dlg, "menu.about", slot="window_title")
    lay = QVBoxLayout(dlg)
    browser = QTextBrowser()
    browser.setHtml(about_html())
    browser.setOpenExternalLinks(True)
    lay.addWidget(browser, 1)
    bar = QHBoxLayout()
    bar.addStretch(1)
    btn = QPushButton(i18n.tr("btn.close"))
    btn.clicked.connect(dlg.accept)
    bar.addWidget(btn)
    lay.addLayout(bar)
    dlg.resize(760, 620)
    dlg.exec()
