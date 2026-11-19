# -*- coding: utf-8 -*-
"""应用标识：名称与版本号的**唯一**来源。

原先写在 curveview.py 顶部。MainWindow 按域拆成多个 mixin 模块之后，
cvtree 这类模块也要用到窗口标题，从 curveview 反向 import 会成环
（curveview → cvtree → curveview），故把标识单独提出一层：

    cvapp.APP_NAME / APP_VERSION / APP_TITLE

curveview 仍以原样 import 回来（``cv.APP_VERSION`` 等旧写法全部继续可用）；
打包脚本经 tools/read_version.py 取值，该脚本先读 cvapp.py，读不到再退回
curveview.py 的老位置。发版只改这里的 APP_VERSION 一处。
"""
from __future__ import annotations

APP_NAME = "PingPlot"
# 1.2.18：i18n P4 完成——删除旧 ZH2EN/_SRC/子串替换/show 扫树，稳定 key 成为唯一通道；
# 20 个 UI 模块裸中文清零；架构阶段 A-D 完成。
APP_VERSION = "1.2.18"
# 产品名即标题，不挂副标题：这是通用曲线查看器，不限定行业场景。
APP_TITLE = APP_NAME
