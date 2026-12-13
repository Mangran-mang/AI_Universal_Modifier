"""桌面进程持有的后台连接。所有阻塞式请求均由工作线程发起。"""

import asyncio
import multiprocessing
from dataclasses import replace
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Lock, Thread
from uuid import uuid4

from universal_modifier.application.services.write_confirmation import require_confirmation
from universal_modifier.bootstrap.agent_container import build_game_agent_session
from universal_modifier.domain.models.session_archive import MAX_CONTEXT_MESSAGE_CHARS
from universal_modifier.infrastructure.config.model_settings import CONTEXT_MESSAGE_HARD_LIMIT
from universal_modifier.domain.models.task_state import TaskState
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.bootstrap.backend_server import run_backend


_DISCONNECTED = "计算进程已断开，本次操作结果未确认。请核对后再试，下次操作会自动重启后台。"


class _Channel:
    """一个连接只服务一代子进程。断开后唤醒全部等待者，绝不重放请求。"""

    def __init__(self, root, factory):
        context = multiprocessing.get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(
            target=run_backend, args=(child, root, factory), name="ModifierBackend",
        )
        self._writing = Lock()
        self._lock = Lock()
        self._pending = {}
        self.closed = False
        try:
            self.process.start()
        except Exception:
            self.pipe.close()
            raise
        finally:
            child.close()
        self.reader = Thread(target=self._read, name="BackendEvents", daemon=True)
        self.reader.start()

    def _read(self):
        try:
            while True:
                key, kind, value = self.pipe.recv()
                with self._lock:
                    inbox = self._pending.get(key)
                if inbox is not None:
                    inbox.put((kind, value))
        except (EOFError, OSError):
            pass
        finally:
            with self._lock:
                self.closed = True
                for inbox in self._pending.values():
                    inbox.put(("error", _DISCONNECTED))
            self.pipe.close()

    def send(self, key, kind, payload=None):
        with self._writing:
            try:
                self.pipe.send((key, kind, payload))
            except (OSError, EOFError) as exc:
                raise RuntimeError(_DISCONNECTED) from exc

    def call(self, payload, *, activity=None, on_token=None, stop=None):
        if stop is not None and stop.is_set():
            raise asyncio.CancelledError
        key = uuid4().hex
        inbox = SimpleQueue()
        with self._lock:
            if self.closed:
                raise RuntimeError(_DISCONNECTED)
            self._pending[key] = inbox
        try:
            self.send(key, "request", payload)
            cancelling = False
            while True:
                if stop is not None and stop.is_set() and not cancelling:
                    self.send(key, "cancel")
                    cancelling = True
                try:
                    kind, value = inbox.get(timeout=0.05 if stop is not None else None)
                except Empty:
                    continue
                if kind == "done":
                    return value
                if kind == "error":
                    raise RuntimeError(value)
                if kind == "cancelled":
                    raise asyncio.CancelledError
                if kind == "confirm":
                    prompt, preview = value
                    approved = False
                    if not cancelling:
                        try:
                            require_confirmation(preview)
                            approved = True
                        except ValueError:
                            pass
                    self.send(key, "answer", (prompt, approved))
                elif kind == "activity" and activity is not None:
                    activity.publish(value)
                elif kind == "token" and on_token is not None:
                    on_token(value)
        finally:
            with self._lock:
                self._pending.pop(key, None)


class ProcessBackend:
    """整个应用共用一个常驻计算进程。退出时等待已经确认的写入完成。"""

    def __init__(self, root: Path, factory=build_game_agent_session):
        self._root = root
        self._factory = factory
        self._lock = Lock()
        self._closed = False
        self._channel = _Channel(root, factory)

    @property
    def pid(self):
        return self._channel.process.pid

    def call(self, command, workspace, *args, **events):
        with self._lock:
            if self._closed:
                raise RuntimeError("后台已关闭")
            if self._channel.closed or not self._channel.process.is_alive():
                self._channel.process.join(timeout=1)
                self._channel = _Channel(self._root, self._factory)
            channel = self._channel
        return channel.call((command, workspace, args), **events)

    def session(self, workspace: GameWorkspace):
        return BackendSession(self, workspace)

    def packs(self, workspace: GameWorkspace):
        return BackendPacks(self, workspace)

    def shutdown(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            channel = self._channel
        try:
            channel.send("", "stop")
        except RuntimeError:
            pass
        channel.process.join()
        channel.reader.join(timeout=2)


class BackendPacks:
    def __init__(self, backend, workspace):
        self.backend = backend
        self.workspace = workspace

    def local_lessons(self):
        return self.backend.call("packs", self.workspace, "lessons")

    def list_packs(self):
        return self.backend.call("packs", self.workspace, "list")

    def set_enabled(self, key, enabled):
        return self.backend.call("packs", self.workspace, "toggle", key, enabled)

    def import_pack(self, path):
        return self.backend.call("packs", self.workspace, "import", path)

    def pack_directory(self):
        return self.backend.call("packs", self.workspace, "directory")


class BackendSession:
    """仅保留用于显示的快照。每轮传递有上限的对话，后台重启后也能继续。"""

    def __init__(self, backend, workspace):
        self.backend = backend
        self.workspace = workspace
        self.task_state = TaskState(workspace_id=workspace.id)
        self._history = []
        self._items = []
        self._checks = {}
        self._summary = ""

    def restore_visible_history(self, messages):
        self._history = list(messages[-CONTEXT_MESSAGE_HARD_LIMIT:])

    def list_modifiers(self):
        return self._items

    def pending_effect_check_id(self, key):
        return self._checks.get(key)

    def latest_scan_summary(self):
        return self._summary

    def library(self, action, key, name):
        items, status, checks, state, summary = self.backend.call(
            "library", self.workspace, action, key, name,
        )
        self._items, self._checks, self.task_state = items, checks, state
        if action == "load":
            self._summary = summary
        return items, status

    async def send(self, text, settings, api_key, *, on_token, turn_context, activity_callback, stop):
        self.task_state = self.task_state.with_input(text, turn_context)
        try:
            result, self.task_state, items, self._checks = await asyncio.to_thread(
                self.backend.call, "chat", self.workspace, self._history, text, settings, api_key, turn_context,
                activity=activity_callback, on_token=on_token, stop=stop,
            )
        except (Exception, asyncio.CancelledError):
            self.task_state = replace(self.task_state, interrupted=True)
            raise
        if items:
            self._items = items
        self._history.extend(((text[:MAX_CONTEXT_MESSAGE_CHARS], True),
                              (result.reply[:MAX_CONTEXT_MESSAGE_CHARS], False)))
        limit = max(2, min(settings.context_messages, CONTEXT_MESSAGE_HARD_LIMIT))
        self._history = self._history[-limit:]
        return result

    async def apply_modifier(self, modifier_id, values, intent, quiet):
        result, self.task_state = await asyncio.to_thread(
            self.backend.call, "apply", self.workspace, modifier_id, values, intent, quiet,
        )
        return result

    async def validate_persistent_modifier(self, modifier_id, values):
        return await asyncio.to_thread(self.backend.call, "validate", self.workspace, modifier_id, values)

    def record_modifier_effect(self, modifier_id, check_id, effective):
        result, self.task_state = self.backend.call("effect", self.workspace, modifier_id, check_id, effective)
        return result

    def restore_file_backup(self, entry):
        return self.backend.call("restore", self.workspace, entry)

    def reset(self, command):
        result = self.backend.call(command, self.workspace)
        if command == "run":
            self.task_state, self._items = result
            self._checks.clear()
        else:
            self.task_state = result
        self._history.clear()
        self._summary = ""
