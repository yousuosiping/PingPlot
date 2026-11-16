"""一键演示：载入飞行遥测数据。

优先用本机真实的试验数据；找不到就现场生成一份仿真数据（5 Hz、约 40 分钟），
保证换机器也能直接看效果。

    python demo_telemetry.py            # 2×2 子图布局
    python demo_telemetry.py --rows 3 --cols 1

注意：示例只勾量级相近的几列。量纲差得远的（高度 9500 vs 空速 300）共用一根
纵轴必然被压平，混量纲请看分图：--rows 2 --cols 1 之后再各自勾选。
"""

import os
import sys

import numpy as np

from curveview import main

BASE = (
    r"C:\Users\工作\Desktop\工作文件\飞行试验\20260805-2471008-遥测数据"
    r"\U\T20260805054937_8_CUL32@1\T20260805054937_8_CUL32@1_"
)
CSV_STATUS = BASE + "StatusFrameEx.csv"
CSV_ENGINE = BASE + "Eng_EJ150_Frame.csv"
HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "demo_flight.csv")


def make_demo(path: str = DEMO) -> str:
    """生成一份仿真的飞行剖面：待飞→爬升→巡航→俯冲→返场。

    高度用"垂直速度积分"而不是分段函数拼：分段处的高度跳变会让俯仰角
    （高度的导数）出现竖直尖峰，看着像数据出了问题。
    """
    if os.path.exists(path) and os.path.getsize(path) > 100_000:
        return path
    rng = np.random.default_rng(20260805)
    n, fs = 12_122, 5.0
    t = np.arange(n) / fs
    ph = t / t[-1]                                   # 0~1 归一化进度
    dt = 1.0 / fs

    # 垂直速度剖面：爬升段与下降段各用半个正弦包络，首尾速度为 0 → 高度连续
    vz = np.zeros(n)
    c = (ph >= 0.04) & (ph < 0.25)
    vz[c] = 25.0 * np.sin(np.pi * (ph[c] - 0.04) / 0.21)
    d = (ph >= 0.72) & (ph < 0.86)
    # 下降段的幅度按"从巡航高度回到 1900 m"反算，免得积分出来掉到海平面以下
    apex = (1400 + np.cumsum(vz) * dt)[d][0] if d.any() else 9500.0
    shape = np.where(d, np.sin(np.pi * (ph - 0.72) / 0.14), 0.0)
    vz[d] = -shape[d] * (apex - 1900.0) / max(1e-6, shape.sum() * dt)
    alt = 1400 + np.cumsum(vz) * dt

    frac = np.clip((alt - 1400) / max(1.0, alt.max() - 1400), 0, 1)
    aspeed = 120 + 190 * frac + 18 * np.sin(ph * 26)
    mach = aspeed / 340.0
    pitch = np.degrees(np.arctan2(vz, np.maximum(aspeed, 60))) + 0.6 * np.sin(ph * 55)
    roll = 42 * np.sin(ph * 24) * np.exp(-((ph - 0.5) ** 2) / 0.08) + rng.normal(0, 1.2, n)
    yaw = 6 * np.sin(ph * 9) + rng.normal(0, 0.4, n)
    nz = 1 + 0.02 * aspeed / 100 + 2.6 * np.exp(-((ph - 0.78) ** 2) / 0.0016) \
        + rng.normal(0, 0.06, n)
    intmp = 32 + 42 * frac + rng.normal(0, 0.15, n)
    extmp = -8 + 12 * frac + rng.normal(0, 0.2, n)
    fuel = 1280 - 520 * ph
    state = np.where(ph < 0.04, 20, np.where(ph < 0.06, 30,
                     np.where(ph < 0.72, 5, np.where(ph < 0.88, 65, 75))))

    cols = [
        ("SysTime", 100 + t), ("FlightState", state), ("Alt", alt),
        ("AirSpeed", aspeed), ("Mach", mach), ("Pitch", pitch),
        ("Roll", roll), ("Yaw", yaw), ("Nz", nz),
        ("InTmp", intmp), ("ExTmp", extmp), ("Fuel", fuel),
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(",".join(c[0] for c in cols) + "\n")
        for i in range(n):
            fh.write(",".join(f"{c[1][i]:.4f}" if not isinstance(c[1][i], (int, np.integer))
                              else str(int(c[1][i])) for c in cols) + "\n")
    return path


def build_argv() -> list[str]:
    rows, cols = 2, 2
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--rows" and i + 1 < len(args):
            rows = int(args[i + 1])
        elif a == "--cols" and i + 1 < len(args):
            cols = int(args[i + 1])
    if os.path.exists(CSV_STATUS):
        return ["--csv", CSV_STATUS, "--csv", CSV_ENGINE,
                "--select", "Alt,AirSpeed", "--rows", str(rows), "--cols", str(cols)]
    return ["--csv", make_demo(), "--select", "Alt,AirSpeed",
            "--rows", str(rows), "--cols", str(cols)]


if __name__ == "__main__":
    raise SystemExit(main(build_argv()))
