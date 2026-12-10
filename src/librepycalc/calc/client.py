"""Run ``=PY()`` in a child Python process.

One warm child is reused across calls. It speaks one JSON line per
evaluation. The child is restarted when it dies, when the interpreter path
changes, or when a call exceeds the timeout (the process is killed and the
next call starts a new one). If the warm child cannot be started, the
one-shot path runs that call and exits.

The child is a normal interpreter. ``URE_BOOTSTRAP`` is not passed through,
and the module it runs does not import ``uno``. NumPy and pandas stay in the
child; this module never imports them.
"""

from __future__ import annotations

import atexit
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from librepycalc.calc.settings import (
    SettingsError,
    load_settings,
    select_interpreter,
    settings_file,
)
from librepycalc.core.evaluate import py_error

DEFAULT_TIMEOUT_SECONDS = 10
_MAX_OUTPUT_BYTES = 2 * 1024 * 1024

_WORKER = None  # type: Optional[WarmWorker]


class WarmStartError(Exception):
    """The warm worker process could not be started."""


class _RequestError(Exception):
    """The formula arguments cannot be sent as JSON."""


class _TimedOut(Exception):
    """The child did not answer before the timeout."""


class _OutputTooLarge(Exception):
    """The child wrote more than the output cap without a newline."""


class _WorkerDied(Exception):
    """The child exited. ``during_write`` means it died before running this call."""

    def __init__(self, message: str, during_write: bool = False) -> None:
        super().__init__(message)
        self.during_write = during_write


def package_root() -> str:
    """Directory that contains the ``librepycalc`` package."""
    return str(Path(__file__).resolve().parents[2])


def find_python() -> str:
    """Interpreter used when ``python_path`` is unset or not executable.

    Inside LibreOffice, ``sys.executable`` is often ``soffice.bin``. That
    binary is not a Python interpreter, so the child uses ``python3`` on
    ``PATH`` unless the current executable is already Python.
    """
    exe = sys.executable or ""
    name = os.path.basename(exe).lower()
    if exe and os.path.isfile(exe) and os.access(exe, os.X_OK) and name.startswith("python"):
        return exe
    for candidate in ("python3", "python"):
        found = shutil.which(candidate)
        if found:
            return found
    raise RuntimeError("no Python interpreter found for the worker")


def resolve_interpreter(
    python: Optional[str] = None,
    user_installation: Optional[str] = None,
    settings_path: Optional[str] = None,
) -> str:
    """Pick the child interpreter.

    An explicit ``python`` wins, which is how tests pin an interpreter. Otherwise
    ``python_path`` in the settings file is used when it points at an executable
    file. A missing file, invalid JSON, or a path that is not an executable
    file falls back to :func:`find_python`.
    """
    if python:
        return python
    path = _settings_location(user_installation, settings_path)
    fallback = find_python()
    if path is None or not path.is_file():
        return fallback
    try:
        loaded = load_settings(path)
    except SettingsError:
        return fallback
    return select_interpreter(loaded, fallback)


def evaluate(
    code: str,
    arguments: Optional[Sequence[Any]] = None,
    python: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    user_installation: Optional[str] = None,
    settings_path: Optional[str] = None,
    session: Any = None,
) -> Dict[str, Any]:
    """Evaluate ``code`` in the warm child. ``arguments`` are the formula's data."""
    interpreter = resolve_interpreter(python, user_installation, settings_path)
    worker = session if session is not None else _worker()
    try:
        return worker.evaluate(code, list(arguments or []), interpreter, timeout)
    except WarmStartError:
        return run_once(code, arguments, interpreter, timeout)


def run_once(
    code: str,
    arguments: Optional[Sequence[Any]] = None,
    python: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """One process, one evaluation, then exit. Used when the warm worker cannot start."""
    interpreter = python or find_python()
    try:
        payload = _request_bytes(code, arguments)
    except _RequestError as exc:
        return _error("TypeError: {0}".format(exc))
    workdir = tempfile.mkdtemp(prefix="librepycalc-eval-")
    try:
        try:
            completed = subprocess.run(
                [interpreter, "-m", "librepycalc.calc.worker"],
                input=payload,
                capture_output=True,
                timeout=timeout,
                env=_child_env(package_root()),
                cwd=workdir,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return _error(
                "TimeoutError: evaluation exceeded {0} seconds".format(timeout)
            )
        return _interpret(completed.returncode, completed.stdout, completed.stderr)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def reset_worker() -> None:
    """Stop the shared warm worker. The next call starts a new process."""
    if _WORKER is not None:
        _WORKER.stop()


class WarmWorker:
    """One long-lived ``python -m librepycalc.calc.worker`` process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc = None  # type: Optional[subprocess.Popen]
        self._python = None  # type: Optional[str]
        self._workdir = None  # type: Optional[str]
        self._pending = b""
        self._stderr = b""

    def evaluate(
        self,
        code: str,
        arguments: Sequence[Any],
        python: str,
        timeout: float,
    ) -> Dict[str, Any]:
        try:
            payload = _request_bytes(code, arguments)
        except _RequestError as exc:
            return _error("TypeError: {0}".format(exc))
        with self._lock:
            try:
                return self._evaluate_locked(payload, python, timeout)
            except WarmStartError:
                self._stop_unlocked()
                raise

    def stop(self) -> None:
        with self._lock:
            self._stop_unlocked()

    def _evaluate_locked(self, payload: bytes, python: str, timeout: float) -> Dict[str, Any]:
        for attempt in (0, 1):
            fresh = not self._healthy(python)
            self._ensure(python)
            try:
                return self._transact(payload, timeout)
            except _TimedOut:
                self._stop_unlocked()
                return _error(
                    "TimeoutError: evaluation exceeded {0} seconds".format(timeout)
                )
            except _OutputTooLarge:
                self._stop_unlocked()
                return _error("the result is too large")
            except _WorkerDied as exc:
                during_write = exc.during_write
                self._stop_unlocked()
                # The previous process was already dead, so this call did not
                # run. Start once more instead of failing the formula.
                if during_write and attempt == 0:
                    continue
                if fresh or during_write:
                    raise WarmStartError(str(exc) or "worker failed to start")
                return _error(str(exc) or "worker exited")
        return _error("worker exited")

    def _healthy(self, python: str) -> bool:
        proc = self._proc
        return proc is not None and self._python == python and proc.poll() is None

    def _ensure(self, python: str) -> None:
        if self._healthy(python):
            return
        self._stop_unlocked()
        self._start(python)

    def _start(self, python: str) -> None:
        workdir = tempfile.mkdtemp(prefix="librepycalc-worker-")
        try:
            proc = subprocess.Popen(
                [python, "-m", "librepycalc.calc.worker"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_child_env(package_root()),
                cwd=workdir,
                bufsize=0,
                start_new_session=True,
            )
        except OSError as exc:
            shutil.rmtree(workdir, ignore_errors=True)
            raise WarmStartError(str(exc)) from exc
        self._proc = proc
        self._python = python
        self._workdir = workdir
        self._pending = b""
        self._stderr = b""
        if proc.poll() is not None:
            detail = self._stderr_text()
            self._stop_unlocked()
            raise WarmStartError(detail or "worker exited during start")

    def _transact(self, payload: bytes, timeout: float) -> Dict[str, Any]:
        self._write_all(payload)
        line = self._read_line(timeout)
        return self._parse_line(line)

    def _write_all(self, payload: bytes) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise _WorkerDied("worker exited", during_write=True)
        view = payload
        fd = proc.stdin.fileno()
        while view:
            try:
                count = os.write(fd, view)
            except OSError as exc:
                raise _WorkerDied(str(exc), during_write=True) from exc
            if count <= 0:
                raise _WorkerDied("worker exited", during_write=True)
            view = view[count:]

    def _read_line(self, timeout: float) -> bytes:
        proc = self._proc
        if proc is None or proc.stdout is None:
            raise _WorkerDied(self._stderr_text() or "worker exited")
        stdout_fd = proc.stdout.fileno()
        stderr_fd = proc.stderr.fileno() if proc.stderr is not None else None
        deadline = time.monotonic() + timeout
        buf = self._pending
        while b"\n" not in buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._pending = b""
                raise _TimedOut()
            watch = [stdout_fd]
            if stderr_fd is not None:
                watch.append(stderr_fd)
            try:
                ready, _, _ = select.select(watch, [], [], remaining)
            except (OSError, ValueError) as exc:
                raise _WorkerDied(str(exc)) from exc
            if not ready:
                self._pending = b""
                raise _TimedOut()
            if stderr_fd is not None and stderr_fd in ready:
                if not self._read_stderr_chunk(stderr_fd):
                    stderr_fd = None
            if stdout_fd in ready:
                try:
                    chunk = os.read(stdout_fd, 65536)
                except OSError as exc:
                    raise _WorkerDied(self._stderr_text() or str(exc)) from exc
                if not chunk:
                    raise _WorkerDied(self._stderr_text() or "worker exited")
                buf += chunk
                if len(buf) > _MAX_OUTPUT_BYTES and b"\n" not in buf:
                    self._pending = b""
                    raise _OutputTooLarge()
            elif proc.poll() is not None and b"\n" not in buf:
                raise _WorkerDied(self._stderr_text() or "worker exited")
        line, _, rest = buf.partition(b"\n")
        self._pending = rest
        return line

    def _read_stderr_chunk(self, fd: int) -> bool:
        """Read stderr. Return False when the pipe is closed or unusable."""
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            return False
        if not chunk:
            return False
        self._stderr = (self._stderr + chunk)[-4096:]
        return True

    def _parse_line(self, line: bytes) -> Dict[str, Any]:
        text = line.decode("utf-8", "replace").strip()
        if not text:
            self._stop_unlocked()
            return _error("worker returned no result")
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            self._stop_unlocked()
            return _error("worker returned an invalid result")
        if not isinstance(result, dict) or "ok" not in result:
            self._stop_unlocked()
            return _error("worker returned an invalid result")
        return _normalize_result(result)

    def _stderr_text(self) -> str:
        proc = self._proc
        if proc is not None and proc.stderr is not None:
            try:
                ready, _, _ = select.select([proc.stderr], [], [], 0)
            except (OSError, ValueError):
                ready = []
            if ready:
                self._read_stderr_chunk(proc.stderr.fileno())
        text = self._stderr.decode("utf-8", "replace").strip()
        if not text:
            return ""
        lines = [item.strip() for item in text.splitlines() if item.strip()]
        return lines[-1] if lines else ""

    def _stop_unlocked(self) -> None:
        proc = self._proc
        workdir = self._workdir
        self._proc = None
        self._python = None
        self._workdir = None
        self._pending = b""
        self._stderr = b""
        if proc is not None:
            _kill_proc(proc)
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)


def _worker() -> WarmWorker:
    global _WORKER
    if _WORKER is None:
        _WORKER = WarmWorker()
    return _WORKER


def _stop_shared() -> None:
    if _WORKER is not None:
        _WORKER.stop()


atexit.register(_stop_shared)


def _kill_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is None:
            continue
        try:
            stream.close()
        except OSError:
            pass


def _settings_location(
    user_installation: Optional[str],
    settings_path: Optional[str],
) -> Optional[Path]:
    if settings_path:
        return Path(settings_path)
    installation = user_installation or os.environ.get("LIBREPYCALC_USER_INSTALLATION")
    if not installation:
        return None
    try:
        return settings_file(installation)
    except SettingsError:
        return None


def _request_bytes(code: str, arguments: Optional[Sequence[Any]]) -> bytes:
    try:
        text = json.dumps(
            {"code": code, "arguments": list(arguments or [])},
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise _RequestError(str(exc)) from exc
    return text.encode("utf-8") + b"\n"


def _child_env(root: str) -> Dict[str, str]:
    """Environment for the child.

    LibreOffice's process carries ``PYTHONPATH`` and UNO bootstrap variables.
    The child keeps a normal process environment and replaces those entries so
    it does not import ``uno`` or attach to the office. ``PYTHONHOME`` is
    dropped so a virtualenv interpreter keeps its own prefix. ``PYTHONNOUSERSITE``
    hides the user site directory; a virtualenv's own site-packages still load.
    """
    env = {}
    for key, value in os.environ.items():
        if key in ("URE_BOOTSTRAP", "UNO_PATH", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME"):
            continue
        if key.startswith("UNO_"):
            continue
        env[key] = value
    env["PYTHONPATH"] = root
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def _interpret(returncode: int, stdout: bytes, stderr: bytes) -> Dict[str, Any]:
    if len(stdout) > _MAX_OUTPUT_BYTES:
        return _error("the result is too large")
    text = stdout.decode("utf-8", "replace").strip()
    if text:
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            result = None
        if isinstance(result, dict) and "ok" in result:
            return _normalize_result(result)
    detail = stderr.decode("utf-8", "replace").strip() or "worker exited {0}".format(returncode)
    return _error(detail)


def _normalize_result(result: Dict[str, Any]) -> Dict[str, Any]:
    if not result.get("ok"):
        message = result.get("message") or "Python failed"
        return _error(str(message))
    kind = result.get("kind")
    if kind not in ("scalar", "array"):
        return _error("worker returned an invalid result")
    return result


def _error(text: str) -> Dict[str, Any]:
    return {"ok": False, "kind": "error", "message": py_error(text)}
