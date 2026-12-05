"""Запуск дочірніх процесів (QProcess) і фонових Python-задач без блокування GUI."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal, Slot

from core import jobs

from .helpers import LineSplitter, child_environment

KILL_TIMEOUT_MS = 10_000


class Runner(QObject):
    """Процес зі злитими stdout+stderr. Рядки `@@P3R {json}` -> `event(dict)`,
    решта -> `line(str)`. `finished(int)`: код виходу; -1 — не запустився/аварійно завершився/вбитий."""

    line = Signal(str)
    event = Signal(dict)
    finished = Signal(int)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._proc: Optional[QProcess] = None
        self._splitter = LineSplitter()
        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.setInterval(KILL_TIMEOUT_MS)
        self._kill_timer.timeout.connect(self._kill)

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning

    def start(self, argv: List[str], cwd: Path, env: Optional[Dict[str, str]] = None) -> None:
        """env — додаткові змінні поверх системного оточення (None — лише системне)."""
        if self._proc is not None:
            raise RuntimeError('Процес уже виконується.')
        if not argv:
            raise ValueError('Порожня команда.')
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(cwd))
        qenv = QProcessEnvironment()
        for k, v in child_environment(os.environ, env).items():
            qenv.insert(k, v)
        proc.setProcessEnvironment(qenv)
        proc.readyReadStandardOutput.connect(self._on_ready_read)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        self._proc = proc
        self._splitter = LineSplitter()
        proc.start(str(argv[0]), [str(a) for a in argv[1:]])

    def cancel(self) -> None:
        """terminate(); якщо процес не завершився за 10 с — kill()."""
        if self.is_running():
            self._proc.terminate()
            self._kill_timer.start()

    @Slot()
    def _kill(self) -> None:
        if self.is_running():
            self._proc.kill()

    def _emit_lines(self, lines: List[str]) -> None:
        for text in lines:
            ev = jobs.parse_line(text)
            if ev is None:
                self.line.emit(text)
            else:
                self.event.emit(ev)

    @Slot()
    def _on_ready_read(self) -> None:
        if self._proc is not None:
            self._emit_lines(self._splitter.feed(bytes(self._proc.readAllStandardOutput().data())))

    def _finish(self, code: int) -> None:
        proc, self._proc = self._proc, None
        self._kill_timer.stop()
        if proc is not None:
            self._emit_lines(self._splitter.feed(bytes(proc.readAllStandardOutput().data())))
            proc.deleteLater()
        self._emit_lines(self._splitter.flush())
        self.finished.emit(code)

    @Slot(int, QProcess.ExitStatus)
    def _on_finished(self, exit_code: int, status: QProcess.ExitStatus) -> None:
        if self._proc is None:
            return
        self._finish(exit_code if status == QProcess.ExitStatus.NormalExit else -1)

    @Slot(QProcess.ProcessError)
    def _on_error(self, error: QProcess.ProcessError) -> None:
        # Після FailedToStart сигнал finished не надходить; інші помилки супроводжує finished.
        if error == QProcess.ProcessError.FailedToStart and self._proc is not None:
            self.line.emit(f'Не вдалося запустити процес: {self._proc.errorString()}')
            self._finish(-1)


class _Bridge(QObject):
    """Доставляє результат фонового потоку в GUI-потік (черговане з'єднання)."""

    deliver = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.deliver.connect(self._on_deliver)

    @Slot(object)
    def _on_deliver(self, item) -> None:
        callback, value, error = item
        callback(value, error)


_bridge: Optional[_Bridge] = None


def run_in_background(fn: Callable[[], object],
                      callback: Callable[[object, Optional[BaseException]], None]) -> None:
    """Виконує fn() у фоновому потоці; callback(result, error) — у GUI-потоці.
    Перший виклик має бути з GUI-потоку (там створюється міст)."""
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
    bridge = _bridge

    def work() -> None:
        try:
            result, error = fn(), None
        except BaseException as e:  # noqa: BLE001 — помилку показує GUI
            result, error = None, e
        try:
            bridge.deliver.emit((callback, result, error))
        except RuntimeError:
            pass  # застосунок уже завершується

    threading.Thread(target=work, daemon=True).start()
