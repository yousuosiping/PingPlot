"""轻量数据模型：标注与绘图样式（无 Qt 依赖）。"""
from __future__ import annotations

from dataclasses import dataclass

from cvtheme import ACCENT


@dataclass
class Annotation:
    """图内文字/箭头标注：位置用数据坐标，缩放跟着走。"""
    kind: str = "text"          # text | arrow
    text: str = ""
    x: float = 0.0
    y: float = 0.0
    color: str = ACCENT
    angle: float = -45.0
    dx: float = 32.0
    dy: float = -24.0


@dataclass
class PlotStyle:
    """一张子图的绘制属性。改样式不必重建窗口。"""

    font_family: str = ""          # "" = 跟随应用默认字体
    font_size: int = 100           # 相对字号（%）
    font_bold: bool = False        # 刻度/标题加粗
    font_italic: bool = False      # 刻度/标题斜体
    # 网格：none 不显示 / major 只主网格 / both 主+次网格
    grid: str = "major"
    grid_alpha: float = 0.25
    # 刻度线：none 不显示 / major 只主刻度 / both 主+次刻度
    ticks: str = "major"
    box: bool = True               # 画不画 ViewBox 的四边框
    axis_labels: bool = True       # 显示 X/Y 轴标题
    log_y: bool = False
    # 相对线宽（%）：100 = 基准。
    # 旧工程里的百分比（20~300）在载入时按 /3 换算，保证外观不变。
    line_width: float = 100.0
    # 数据点标记：总开关 + 相对大小（%）+ 每隔几个采样点画一个。
    # 形状不在这里——那是曲线自己的属性（Series.mark），一行里几条曲线
    # 各用一种形状，和颜色一样用来区分"这条是谁"；这里只定"画不画、多大、多密"。
    marks: bool = False
    mark_size: float = 100.0
    mark_stride: int = 1
    # 图例里是否带上数据名（"文件名/列名"）。多组数据叠在一格时，同名曲线
    # 分不清出自哪个文件；名字太长或只想看列名时可以关掉。
    legend_tag: bool = False       # 默认只写列名（不带文件名前缀）
    # 纵轴标题。默认空——纵轴一律留空，名字统一交给图例，各格画幅才同宽；
    # 只有频谱这类"纵轴单位非写不可"的图才填（见 PlotArea.make_spectrum）。
    y_label: str = ""

    def with_grid_lines(self) -> tuple[bool, bool]:
        on = self.grid != "none"
        return (on, on)


