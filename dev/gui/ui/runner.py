"""Запуск дочірніх процесів (QProcess) і фонових Python-задач без блокування GUI."""
from __future__ import annotations

import os
import signal
import threading
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import (QCoreApplication, QObject, QProcess, QProcessEnvironment, QThread,
                            QTimer, Signal, Slot)

from core import jobs

from .helpers import LineSplitter, child_environment

KILL_TIMEOUT_MS = 10_000
# POSIX: дочірній процес — лідер нової сесії/групи процесів, щоб скасування зупиняло й
# онуків (retoc, dotnet, wine). Прапорець є з Qt 6.7; без нього — сигнал лише дочірньому.
_NEW_SESSION = (os.name == 'posix' and hasattr(QProcess, 'setUnixProcessParameters')
                and hasattr(QProcess, 'UnixProcessFlag')
                and hasattr(QProcess.UnixProcessFlag, 'CreateNewSession'))


def _signal_group(pgid: int, sig: int) -> bool:
    try:
        os.killpg(pgid, sig)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


class Runner(QObject):
    """Процес зі злитими stdout+stderr. Рядки `@@P3R {json}` -> `event(dict)`,
    решта -> `line(str)`. `finished(int)`: код виходу; -1 — не запустився/аварійно завершився/вбитий."""

    line = Signal(str)
    event = Signal(dict)
    finished = Signal(int)
    runningChanged = Signal(bool)   # старт/завершення процесу (для блокування інших вкладок)

    def __init__(self, parent: Optional[QObject] = None,
                 kill_timeout_ms: int = KILL_TIMEOUT_MS) -> None:
        super().__init__(parent)
        self._proc: Optional[QProcess] = None
        self._splitter = LineSplitter()
        self._group = False
        self._cancel_pgid: Optional[int] = None
        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.setInterval(kill_timeout_ms)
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
        self._group = _NEW_SESSION
        self._cancel_pgid = None
        if self._group:
            proc.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
        proc.readyReadStandardOutput.connect(self._on_ready_read)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        self._proc = proc
        self._splitter = LineSplitter()
        proc.start(str(argv[0]), [str(a) for a in argv[1:]])
        self.runningChanged.emit(True)

    def cancel(self) -> None:
        """terminate(); якщо процес не завершився за 10 с — kill()."""
        if not self.is_running():
            return
        pid = int(self._proc.processId())
        if self._group and pid > 0:
            self._cancel_pgid = pid
            if not _signal_group(pid, signal.SIGTERM):
                self._proc.terminate()
        else:
            self._proc.terminate()
        self._kill_timer.start()

    @Slot()
    def _kill(self) -> None:
        if self._cancel_pgid is not None:
            _signal_group(self._cancel_pgid, signal.SIGKILL)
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
        if self._cancel_pgid is not None:
            # скасовано: залишки групи (онуки, що ігнорують SIGTERM) не лишаємо жити
            _signal_group(self._cancel_pgid, signal.SIGKILL)
            self._cancel_pgid = None
        if proc is not None:
            self._emit_lines(self._splitter.feed(bytes(proc.readAllStandardOutput().data())))
            proc.deleteLater()
        self._emit_lines(self._splitter.flush())
        self.finished.emit(code)
        self.runningChanged.emit(False)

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


def ensure_bridge() -> None:
    """Створює міст у GUI-потоці; викликати з GUI-потоку до першого run_in_background."""
    global _bridge
    if _bridge is None:
        app = QCoreApplication.instance()
        if app is None or QThread.currentThread() != app.thread():
            raise RuntimeError('ensure_bridge() треба викликати з GUI-потоку після створення QApplication.')
        _bridge = _Bridge()


def run_in_background(fn: Callable[[], object],
                      callback: Callable[[object, Optional[BaseException]], None]) -> None:
    """Виконує fn() у фоновому потоці; callback(result, error) — у GUI-потоці.
    Міст створюється в GUI-потоці через ensure_bridge() (MainWindow робить це в __init__)."""
    ensure_bridge()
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
