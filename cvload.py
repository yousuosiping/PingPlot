# -*- coding: utf-8 -*-
"""大文件后台载入：QThread 解析 + 模态进度条对话框。

导入大文件（几十 MB 的 CSV/文本/xlsx）时，解析和 numpy 转换原先在界面线程做，
窗口会长时间无响应。这里把 `load_group` 挪到 QThread 里逐文件执行，通过信号
回报整体进度；主线程只跑事件循环刷新进度条、响应取消，数据解析完后回到
主线程统一套改名/派生列/配色并刷新界面（那部分很快）。

线程里只做纯数据解析（读文件、numpy 数组、建 Group），不碰任何 QWidget。
"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout)

import cvi18n as i18n


class LoadCancelled(Exception):
    """进度回调检测到取消时抛出，由 LoadWorker 捕获。"""


class LoadWorker(QThread):
    """后台逐文件载入；结果按任务顺序放进 results。"""

    progress = Signal(int, int, str)   # 千分比 0~1000, 当前文件下标(0起), 文件名
    done = Signal(object)              # [(path, uid, keep, hdr, [Group, ...]|None, err|None), ...]

    def __init__(self, tasks, loader, parent=None) -> None:
        super().__init__(parent)
        self._tasks = list(tasks)          # [(path, uid, keep, hdr), ...]
        self._loader = loader              # 返回 [Group, ...] 的载入函数
        self.results: list = []
        self.cancelled = False
        self._cancel = False
        sizes: list[int] = []
        for task in self._tasks:
            try:
                sizes.append(max(1, os.path.getsize(task[0])))
            except OSError:
                sizes.append(1)
        self._sizes = sizes
        self._total = max(1, sum(sizes))

    def cancel(self) -> None:
        """请求取消：当前块解析完、下次进度回调时停下。"""
        self._cancel = True

    def _emit_progress(self, done_bytes: float, idx: int, name: str) -> None:
        pm = int(1000.0 * done_bytes / self._total)
        self.progress.emit(max(0, min(1000, pm)), idx, name)

    def run(self) -> None:  # noqa: D401
        done_bytes = 0.0
        try:
            for idx, (path, uid, keep, hdr) in enumerate(self._tasks):
                if self._cancel:
                    self.cancelled = True
                    break
                name = os.path.basename(path)
                size = self._sizes[idx]
                base_bytes = done_bytes

                def _cb(frac: float, _idx=idx, _size=size, _name=name,
                        _base=base_bytes) -> None:
                    if self._cancel:
                        raise LoadCancelled()
                    try:
                        frac = float(frac)
                    except (TypeError, ValueError):
                        frac = 0.0
                    frac = max(0.0, min(1.0, frac))
                    self._emit_progress(_base + _size * frac, _idx, _name)

                groups = None
                err = None
                self._emit_progress(base_bytes, idx, name)
                try:
                    got = self._loader(path, uid, keep, progress=_cb)
                    if got is None:
                        groups = []
                    elif isinstance(got, list):
                        groups = got
                    else:
                        groups = [got]      # 兼容只返回单个 Group 的旧 loader
                except LoadCancelled:
                    self.cancelled = True
                    break
                except (ValueError, OSError) as exc:
                    err = str(exc)
                except Exception as exc:  # noqa: BLE001 - 后台异常不能让进度条卡死
                    err = str(exc)
                self.results.append((path, uid, keep, hdr, groups, err))
                done_bytes += size
                self._emit_progress(done_bytes, idx, name)
        finally:
            self.done.emit(self.results)


class LoadProgressDialog(QDialog):
    """模态进度条：不能关窗，Esc / 取消按钮只发取消请求，等当前文件收尾。"""

    canceled = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(i18n.tr("dlg.loading.title"))
        self.setWindowModality(Qt.ApplicationModal)
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowCloseButtonHint)
        self.setMinimumWidth(460)
        self._cancelled = False

        lay = QVBoxLayout(self)
        self.label = QLabel(i18n.tr("dlg.loading.ready"), self)
        self.label.setWordWrap(True)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)
        self.bar.setFormat("%p%")
        self.cancel_btn = QPushButton(i18n.tr("btn.cancel"), self)
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self._on_cancel)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        lay.addWidget(self.label)
        lay.addWidget(self.bar)
        lay.addLayout(row)

    def _on_cancel(self) -> None:
        if self._cancelled:
            return
        self._cancelled = True
        self.cancel_btn.setEnabled(False)
        self.label.setText(i18n.tr("dlg.loading.cancelling"))
        self.canceled.emit()

    def reject(self) -> None:  # noqa: D401 - Esc / 关窗都只触发取消
        self._on_cancel()

    def closeEvent(self, ev) -> None:  # noqa: N802
        ev.ignore()
        self._on_cancel()

    def set_progress(self, permille: int, idx: int, name: str, total: int) -> None:
        pm = max(0, min(1000, int(permille)))
        self.bar.setValue(pm)
        if not self._cancelled:
            self.label.setText(i18n.tr("dlg.loading.label", name=name,
                                       i=idx + 1, n=total, pct=pm // 10))
