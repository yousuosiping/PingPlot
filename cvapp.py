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
# 1.2.16：修排查报告确定性 bug——M1 译文碰撞往返错乱(词典消歧)、M4 保护集合只增
# 不减(重建)、M5 移除组真值/独立轴残留(清理)；#2#3 两处 np.unique 全排序；
# CI lint 全模块 + pyproject 版本同步 + 去重 _group_state。
APP_VERSION = "1.2.16"
# 产品名即标题，不挂副标题：这是通用曲线查看器，不限定行业场景。
APP_TITLE = APP_NAME
