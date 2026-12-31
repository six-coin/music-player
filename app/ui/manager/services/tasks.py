"""导入、换源、删除、导出辅助与完整性检查任务。"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from app import i18n
from app.core import integrity, source
from app.core.importer import commit_import, prepare_import
from app.core.naming import parse_filename
from app.errors import ActionError
from app.system import recycle

logger = logging.getLogger(__name__)


class TasksService:
    def __init__(self, core) -> None:
        self.core = core

    # ---------- 导入 ----------

    def browse_import(self) -> dict[str, Any]:
        return {"paths": self.core.ask_paths(multiple=True)}

    def preview_import(self, paths_list: list[str]) -> dict[str, Any]:
        """把文件名拆成标题与作者，供批量向导逐条修改。"""
        items: list[dict[str, Any]] = []
        for raw in paths_list or []:
            path = Path(str(raw))
            title, authors = parse_filename(path.stem)
            items.append(
                {
                    "path": str(path),
                    "filename": path.name,
                    "title": title,
                    "authors": authors,
                }
            )
        return {"items": items}

    def start_import(self, items: list[Any]) -> dict[str, Any]:
        normalized: list[dict[str, Any]] = []
        for item in items or []:
            if isinstance(item, str):
                normalized.append({"path": item, "title": None, "authors": None})
            elif isinstance(item, dict) and item.get("path"):
                authors = item.get("authors")
                normalized.append(
                    {
                        "path": str(item["path"]),
                        "title": item.get("title"),
                        "authors": (
                            [str(name) for name in authors] if isinstance(authors, list) else None
                        ),
                    }
                )
        if not normalized:
            return {"task_id": ""}

        task_id = self.core.register_task(
            {
                "state": "running",
                "done": 0,
                "total": len(normalized),
                "current": "",
                "imported": [],
                "errors": [],
            }
        )
        thread = threading.Thread(
            target=self._run_import, args=(task_id, normalized), name="import", daemon=True
        )
        thread.start()
        return {"task_id": task_id}

    def _run_import(self, task_id: str, items: list[dict[str, Any]]) -> None:
        """逐条导入。

        清洗、算 MD5、读时长都在锁外做——这些是秒级的；只有「落盘 + 写进内存库」
        这一小段在锁内。否则导入期间界面的每一次快照都会被锁住，而导入线程
        直接改 ``library.musics`` 又会让别的线程撞上「字典在迭代时被改变」。

        音乐导入一律清元数据：清洗后的字节决定 MD5，跳过清洗会让同一个文件在
        不同机器上算出不同的身份。
        """
        core = self.core
        for index, entry in enumerate(items, start=1):
            path = Path(entry["path"])
            with core.lock:
                task = core.task(task_id)
                if task is None:
                    return
                if task.get("cancel"):
                    task["state"] = "cancelled"
                    task["current"] = ""
                    return
                task["current"] = path.name

            try:
                prepared = prepare_import(path, True)
            except Exception as error:  # 单个文件失败不打断整批
                logger.warning("导入准备失败：%s（%s）", path, error)
                self._record_import_error(task_id, f"{path.name}：{error}", index)
                continue

            with core.lock:
                task = core.task(task_id)
                if task is None or task.get("cancel"):
                    prepared.discard()
                    if task is not None:
                        task["state"] = "cancelled"
                        task["current"] = ""
                    return
                try:
                    outcome = commit_import(
                        prepared, core.library, entry.get("title"), entry.get("authors")
                    )
                except Exception as error:
                    logger.exception("导入提交失败：%s", path)
                    task["errors"].append(f"{path.name}：导入失败（{error}）")
                else:
                    if outcome.error:
                        task["errors"].append(f"{path.name}：{outcome.error}")
                    elif outcome.duplicate:
                        existing = core.library.musics.get(prepared.md5)
                        key = "import.duplicate" if existing else "import.duplicate_unknown"
                        task["errors"].append(
                            f"{path.name}：" + i18n.t(key, title=existing.title if existing else "")
                        )
                    else:
                        task["imported"].append(outcome.music.md5)
                        core.library.save()
                task["done"] = index

        with core.lock:
            task = core.task(task_id)
            cancelled = bool(task and task.get("cancel"))
        core.task_patch(task_id, state="cancelled" if cancelled else "done", current="")

    def _record_import_error(self, task_id: str, message: str, index: int) -> None:
        core = self.core
        with core.lock:
            task = core.task(task_id)
            if task is not None:
                task["errors"].append(message)
                task["done"] = index

    def poll_task(self, task_id: str) -> dict[str, Any]:
        return self.core.poll_task(task_id)

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        return self.core.cancel_task(task_id)

    # ---------- 换源与删除 ----------

    def browse_audio(self) -> dict[str, Any]:
        """换源用的单文件选择。"""
        picked = self.core.ask_paths(multiple=False)
        return {"path": picked[0] if picked else ""}

    def start_replace_source(self, md5: str, path: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            if md5 not in core.library.musics:
                return {"task_id": ""}
        task_id = core.register_task(
            {
                "state": "running",
                "kind": "replace",
                "done": 0,
                "total": 1,
                "current": "",
                "imported": [],
                "errors": [],
                "result": None,
            }
        )
        thread = threading.Thread(
            target=self._run_replace, args=(task_id, md5, path), name="replace", daemon=True
        )
        thread.start()
        return {"task_id": task_id}

    def _run_replace(self, task_id: str, md5: str, path: str) -> None:
        core = self.core
        try:
            prepared = source.prepare_replacement(Path(path), True)
        except ActionError as error:
            core.finish_task(task_id, error=str(error))
            return
        except Exception as error:  # 未预料的失败也要让界面能退出进度框
            logger.exception("换源准备失败")
            core.finish_task(task_id, error=f"换源失败：{error}")
            return

        with core.lock:
            task = core.task(task_id)
            if task is None or task.get("cancel"):
                prepared.temp.unlink(missing_ok=True)
                if task is not None:
                    task["state"] = "cancelled"
                    task["current"] = ""
                return
            music = core.library.musics.get(md5)
            if music is None:
                prepared.temp.unlink(missing_ok=True)
                core.finish_task(task_id, error=i18n.t("song.deleted_elsewhere"))
                return
            try:
                report = source.apply_replacement(
                    music,
                    prepared,
                    core.library,
                    core.playlists,
                    core.stats,
                    core.adaptation_defaults(),
                    core.totals,
                )
            except ActionError as error:
                core.finish_task(task_id, error=str(error))
                return
            except Exception as error:
                logger.exception("换源失败")
                core.finish_task(task_id, error=f"换源失败：{error}")
                return
            core.selection = {"kind": "music", "uid": report.new_md5}
            core.section = "songs"
            core.finish_task(
                task_id,
                result={
                    "title": report.title,
                    "old_md5": report.old_md5,
                    "new_md5": report.new_md5,
                    "playlists": report.playlists,
                    "stats": report.stats,
                    "recycled": report.recycled,
                },
            )

    def delete_musics(self, md5s: list[str]) -> dict[str, Any]:
        """删歌：数据事务在锁内，送回收站在锁外（可能很慢，不能卡住快照）。"""
        core = self.core
        with core.lock:
            targets = [md5 for md5 in md5s or [] if md5 in core.library.musics]
            if not targets:
                return core.snapshot()
            try:
                report, pending = source.remove_musics(
                    targets, core.library, core.playlists, core.stats, core.totals
                )
            except ActionError as error:
                return core.fail_message(str(error))
            if core.selection and core.selection.get("uid") in targets:
                core.selection = None
        report.recycled = source.recycle_files(pending)
        with core.lock:
            snapshot = core.snapshot()
            snapshot["message"] = i18n.t(
                "song.deleted", count=report.removed, playlists=report.playlists
            )
            return snapshot

    # ---------- 完整性 ----------

    def run_integrity(self) -> dict[str, Any]:
        with self.core.lock:
            return integrity.check(self.core.library, self.core.playlists, self.core.stats)

    def start_integrity(self, deep: bool = False) -> dict[str, Any]:
        task_id = self.core.register_task(
            {
                "state": "running",
                "kind": "integrity",
                "done": 0,
                "total": 0,
                "current": "",
                "imported": [],
                "errors": [],
                "result": None,
                "cancel": False,
            }
        )
        thread = threading.Thread(
            target=self._run_integrity, args=(task_id, bool(deep)), name="integrity", daemon=True
        )
        thread.start()
        return {"task_id": task_id}

    def _run_integrity(self, task_id: str, deep: bool) -> None:
        core = self.core

        def progress(done: int, total: int, name: str) -> None:
            core.task_patch(task_id, done=done, total=total, current=name)

        def cancelled() -> bool:
            with core.lock:
                task = core.task(task_id)
                return bool(task and task.get("cancel"))

        try:
            if deep:
                # 深检要遍历全部歌曲重算 MD5，期间导入线程可能正在加歌。
                # 用一份副本做检查：结果对应一个一致的时间点，也不会撞上迭代中修改。
                with core.lock:
                    library = core.library.clone()
                report = integrity.deep_check(
                    library, core.playlists, core.stats, progress, cancelled
                )
            else:
                with core.lock:
                    report = integrity.check(core.library, core.playlists, core.stats)
        except Exception as error:
            logger.exception("完整性检查失败")
            core.finish_task(task_id, error=f"完整性检查失败：{error}")
            return
        core.task_patch(
            task_id,
            state="cancelled" if cancelled() else "done",
            current="",
            result=report,
        )

    def fix_issues(self, kind: str = "") -> dict[str, Any]:
        """修复问题：数据修复在锁内，孤儿文件送回收站在锁外。"""
        core = self.core
        with core.lock:
            counts, pending = integrity.fix_targets(
                core.library, core.playlists, core.stats, kind
            )
            core.library.save()
            core.playlists.save()
        if pending or kind in ("", "orphan_file"):
            counts["orphan_file"] = sum(1 for file in pending if recycle.recycle(file))
        with core.lock:
            snapshot = core.snapshot()
            snapshot["fixed"] = counts
            snapshot["message"] = i18n.t("integrity.fixed", count=sum(counts.values()))
            return snapshot
