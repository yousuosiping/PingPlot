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
# 1.2.19：箭头标注（拖动绘制/整支拖动/拖两端调方向长度/Del 删除，实心三角头 +
# 端点方块手柄 + 悬停双向光标）；字体下拉整框可点、松手弹列表、打字子串过滤；
# 频谱必须开 A-B 才允许计算；刻度间距下限 80→48px；标注/峰谷值/箭头随子图等比。
# 1.2.20：3D 曲线改为逐行配置（每行 = 一个数据组 + 该组 X/Y/Z 三列，显示开关、
# 图例名、颜色逐行可控，可加行删行换组）；3D 页右上角画图例框、右键可反复编辑；
# 配置随工程保存并兼容旧版三列名格式，复制子图时整表复制。
# 1.2.21：筛选/标注条件里的「值1/值2」显示改为 2 位小数（原来是 3 位，窄格子里
# 又长又难读）；输入框内部仍留 6 位，老工程里的 12.345 这类阈值不会被点一下
# 「应用」就四舍五入成 12.35。
APP_VERSION = "1.2.21"
# 产品名即标题，不挂副标题：这是通用曲线查看器，不限定行业场景。
APP_TITLE = APP_NAME
