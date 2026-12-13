"""装配常驻计算进程。主线程收控制消息，独立事件循环执行命令，不创建 Qt 对象。"""

import asyncio
import os
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

from universal_modifier.application.services.write_confirmation import write_confirmation
from universal_modifier.ui.desktop.activity_feed import ActivityFeed
from universal_modifier.ui.desktop.async_runtime import AsyncTaskRunner


_current_turn = ContextVar("backend_turn", default=None)


class _ToolPool(ThreadPoolExecutor):
    """保留工具线程的原始 Future。取消等待协程不会终止已经运行的同步工具。"""

    def submit(self, fn, /, *args, **kwargs):
        future = super().submit(fn, *args, **kwargs)
        turn = _current_turn.get()
        if turn is not None:
            turn.work = [job for job in turn.work if not job.done()]
            turn.work.append(future)
        return future


class _Turn:
    """每个请求独立的取消和确认通道。拒绝或取消会关闭本轮剩余确认。"""

    def __init__(self, emit):
        self.emit = emit
        self.stopped = Event()
        self._lock = Lock()
        self._answers = {}
        self._closed = False
        self.task = None
        self.work = []

    def confirm(self, preview):
        key = uuid4().hex
        answer = Future()
        with self._lock:
            if self._closed:
                return False
            self._answers[key] = answer
        self.emit("confirm", (key, preview))
        return answer.result() and not self.stopped.is_set()

    def answer(self, key, approved):
        with self._lock:
            pending = self._answers.pop(key, None)
            if pending is None:
                return
            pending.set_result(approved is True)
            if approved is not True:
                self._close()

    def _close(self):
        self._closed = True
        for answer in self._answers.values():
            answer.set_result(False)
        self._answers.clear()

    def close(self):
        with self._lock:
            self._close()

    def cancel(self):
        if self.stopped.is_set():
            return
        self.stopped.set()
        self.close()
        task = self.task
        if task is not None:
            task.get_loop().call_soon_threadsafe(task.cancel)


class _Server:
    def __init__(self, root, factory):
        self.root = root
        self.pool = _ToolPool(thread_name_prefix="GameTool")
        self.factory = factory
        self.sessions = {}

    async def execute(self, turn, command, workspace, args):
        if command == "campaign":
            from universal_modifier.infrastructure.game.files.meme_mayhem_campaign import set_campaign_gold
            return await asyncio.to_thread(set_campaign_gold, *args)
        if command == "saves":
            from universal_modifier.infrastructure.game.mods.meme_mayhem_gold import (
                read_save_fingerprints, user_data_directory,
            )
            return await asyncio.to_thread(read_save_fingerprints, user_data_directory())
        if command == "gold_mod":
            from universal_modifier.infrastructure.game.files.meme_mayhem_campaign import require_campaign_closed
            from universal_modifier.infrastructure.game.mods.meme_mayhem_gold import install_gold_mod
            require_campaign_closed(workspace.directory)
            return install_gold_mod(workspace.directory, *args)
        key = workspace.id
        if command == "release":
            self.sessions.pop(key, None)
            return
        if key not in self.sessions:
            self.sessions[key] = self.factory(workspace, self.root)
        session = self.sessions[key]
        service = session.toolkit.service
        if command == "packs":
            packs = session.toolkit.packs
            actions = {
                "lessons": packs.local_lessons, "list": packs.list_packs,
                "toggle": packs.set_enabled, "import": packs.import_pack,
                "directory": packs.pack_directory,
            }
            return await asyncio.to_thread(actions[args[0]], *args[1:])
        if command == "chat":
            history, text, settings, api_key, context = args
            session.restore_visible_history(history)
            turn.task = asyncio.current_task()
            token = _current_turn.set(turn)
            try:
                if turn.stopped.is_set():
                    raise asyncio.CancelledError
                feed = ActivityFeed(lambda event: turn.emit("activity", event))
                with write_confirmation(turn.confirm if context.intent == "persistent" else lambda _: False):
                    result = await session.send(
                        text, settings, api_key, turn_context=context,
                        on_token=lambda token: turn.emit("token", token), activity_callback=feed,
                    )
                if turn.stopped.is_set():
                    raise asyncio.CancelledError
                items = service.list_modifiers()
                checks = {
                    item.id: check for item in items
                    if (check := service.pending_effect_check_id(item.id))
                }
                if checks and session.task_state.effect != "等待玩家确认效果":
                    session.note_effect("等待玩家确认效果")
                return result, session.task_state, items if result.modifier else (), checks
            except (Exception, asyncio.CancelledError):
                turn.close()
                pending = [asyncio.wrap_future(job) for job in turn.work if not job.done()]
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                session.note_interrupted()
                raise
            finally:
                turn.work.clear()
                _current_turn.reset(token)
                turn.task = None
        if command == "apply":
            modifier_id, values, intent, quiet = args
            result = await service.apply_modifier(modifier_id, values, intent=intent, quiet=quiet)
            if result.effect_check_id:
                session.note_effect("等待玩家确认效果")
            return result, session.task_state
        if command == "validate":
            return await service.validate_persistent_modifier(*args)
        if command == "effect":
            result = service.record_modifier_effect(*args)
            session.note_effect("玩家已确认生效" if args[-1] else "玩家已确认无效果")
            return result, session.task_state
        if command == "restore":
            return await asyncio.to_thread(service.restore_file_backup, *args)
        if command == "reset":
            session.reset_dialogue()
            return session.task_state
        if command == "goal":
            session.start_new_goal()
            return session.task_state
        if command == "run":
            session.start_new_run()
            return session.task_state, service.list_modifiers()
        if command == "library":
            action, modifier_id, name = args
            if action == "rename":
                service.rename_modifier(modifier_id, name)
            elif action == "delete":
                service.delete_modifier(modifier_id)
            items = service.list_modifiers()
            try:
                status = service.game_status() if items else None
            except (ValueError, RuntimeError, OSError):
                status = None
            checks = {item.id: service.pending_effect_check_id(item.id) for item in items}
            summary = service.latest_scan_summary() if action == "load" else ""
            return items, status, checks, session.task_state, summary
        raise ValueError("后台无法识别此操作")


def run_backend(pipe, root: Path, factory):
    """仅接收父进程通过继承的私有管道提交的固定命令。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    runner = AsyncTaskRunner()
    server = _Server(root, factory)

    async def setup():
        asyncio.get_running_loop().set_default_executor(server.pool)

    runner.run(setup())
    writing = Lock()
    active = {}
    active_lock = Lock()

    def send(key, kind, value):
        with writing:
            pipe.send((key, kind, value))

    async def dispatch(key, turn, payload):
        try:
            value = await server.execute(turn, *payload)
            turn.emit("done", value)
        except asyncio.CancelledError:
            turn.emit("cancelled", None)
        except Exception as exc:
            turn.emit("error", str(exc)[:500])
        finally:
            turn.close()
            with active_lock:
                active.pop(key, None)

    try:
        while True:
            key, kind, payload = pipe.recv()
            if kind == "stop":
                break
            with active_lock:
                if kind == "request":
                    turn = _Turn(lambda tag, value, k=key: send(k, tag, value))
                    active[key] = (turn, runner.submit(dispatch(key, turn, payload)))
                elif key in active:
                    turn, _ = active[key]
                    if kind == "answer":
                        turn.answer(*payload)
                    elif kind == "cancel":
                        turn.cancel()
    except (EOFError, OSError):
        pass
    finally:
        with active_lock:
            remaining = list(active.values())
        for turn, _ in remaining:
            turn.cancel()
        for _, future in remaining:
            try:
                future.result()
            except Exception:
                pass
        runner.shutdown()
        server.pool.shutdown()
        pipe.close()
