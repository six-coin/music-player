"""标签组、标签与作者。"""

from __future__ import annotations

from typing import Any

from app import i18n
from app.models import Author, Tag, TagGroup, new_uid
from app.ui.manager.snapshot import join_names


class LibraryService:
    def __init__(self, core) -> None:
        self.core = core

    # ---------- 标签 ----------

    def create_tag_group(
        self, name: str, compulsory: bool = False, unique: bool = False
    ) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            text = (name or "").strip()
            if not text:
                return core.fail("tag.name_required")
            if any(group.name == text for group in library.tag_groups.values()):
                return core.fail("tag.group_exists", name=text)
            group = TagGroup(
                uid=new_uid(), name=text, compulsory=bool(compulsory), unique=bool(unique)
            )
            group.normalize()
            group.validate()
            library.upsert_tag_group(group)
            library.save()
            core.selection = {"kind": "tag_group", "uid": group.uid}
            core.section = "tags"
            return core.snapshot()

    def update_tag_group(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            group = library.tag_groups.get(uid)
            if group is None:
                return core.snapshot()
            if isinstance(patch, dict):
                name = patch.get("name")
                if isinstance(name, str) and name.strip():
                    text = name.strip()
                    if text != group.name and any(
                        item.name == text
                        for item in library.tag_groups.values()
                        if item.uid != uid
                    ):
                        return core.fail("tag.group_exists", name=text)
                    group.name = text
                if isinstance(patch.get("compulsory"), bool):
                    group.compulsory = patch["compulsory"]
                if isinstance(patch.get("unique"), bool):
                    group.unique = patch["unique"]
            group.normalize()
            library.save()
            return core.snapshot()

    def delete_tag_group(self, uid: str, force: bool = False) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            group = library.tag_groups.get(uid)
            if group is None:
                return core.snapshot()
            songs = library.tag_group_songs(uid)
            if songs and not force:
                names = join_names([music.title for music in songs[:3]])
                return core.fail("tag.group_referenced", count=len(songs), names=names)
            if songs:
                group_tags = {tag.uid for tag in group.tags}
                for music in songs:
                    music.tags = [tag_uid for tag_uid in music.tags if tag_uid not in group_tags]
                    music.updated_at = core.now()
            library.remove_tag_group(uid)
            library.save()
            if core.selection and core.selection.get("uid") == uid:
                core.selection = None
            return core.snapshot()

    def add_tag(self, group_uid: str, name: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            group = library.tag_groups.get(group_uid)
            text = (name or "").strip()
            if group is None:
                return core.snapshot()
            if not text:
                return core.fail("tag.name_required")
            if any(tag.name == text for tag in group.tags):
                return core.fail("tag.exists", name=text)
            group.tags.append(Tag(uid=new_uid(), name=text))
            group.normalize()
            library.save()
            return core.snapshot()

    def rename_tag(self, group_uid: str, tag_uid: str, value: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            group = library.tag_groups.get(group_uid)
            text = (value or "").strip()
            if group is None:
                return core.snapshot()
            tag = next((item for item in group.tags if item.uid == tag_uid), None)
            if tag is None:
                return core.snapshot()
            if not text:
                return core.fail("tag.name_required")
            if any(item.name == text and item.uid != tag_uid for item in group.tags):
                return core.fail("tag.exists", name=text)
            tag.name = text
            library.save()
            return core.snapshot()

    def remove_tag(self, group_uid: str, tag_uid: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            group = library.tag_groups.get(group_uid)
            if group is None:
                return core.snapshot()
            group.tags = [tag for tag in group.tags if tag.uid != tag_uid]
            for music in library.musics.values():
                if tag_uid in music.tags:
                    music.tags = [uid for uid in music.tags if uid != tag_uid]
                    music.updated_at = core.now()
            library.save()
            return core.snapshot()

    def reorder_tags(self, group_uid: str, uids: list[str]) -> dict[str, Any]:
        """组里的小标签按拖出来的顺序落盘；没提到的留在末尾。"""
        core = self.core
        with core.lock:
            library = core.library
            group = library.tag_groups.get(group_uid)
            if group is None:
                return core.snapshot()
            remaining = {tag.uid: tag for tag in group.tags}
            tags: list[Tag] = []
            for uid in uids or []:
                tag = remaining.pop(str(uid), None)
                if tag is not None:
                    tags.append(tag)
            tags.extend(remaining.values())
            if [tag.uid for tag in tags] != [tag.uid for tag in group.tags]:
                group.tags = tags
                library.save()
            return core.snapshot()

    def reorder_tag_groups(self, uids: list[str]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            core.library.reorder_tag_groups([str(uid) for uid in uids or []])
            core.library.save()
            return core.snapshot()

    # ---------- 作者 ----------

    def create_author(self, name: str) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            text = (name or "").strip()
            if text and not any(author.name == text for author in library.authors.values()):
                library.upsert_author(Author(uid=new_uid(), name=text))
                library.save()
            return core.snapshot()

    def update_author(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            author = library.authors.get(uid)
            if author is None:
                return core.snapshot()
            if isinstance(patch, dict):
                name = patch.get("name")
                if isinstance(name, str) and name.strip():
                    text = name.strip()
                    if text != author.name and any(
                        item.name == text
                        for item in library.authors.values()
                        if item.uid != uid
                    ):
                        return core.fail("author.exists", name=text)
                    author.name = text
                description = patch.get("description")
                if isinstance(description, str):
                    author.description = description
            author.normalize()
            library.save()
            return core.snapshot()

    def delete_author(self, uid: str, force: bool = False) -> dict[str, Any]:
        core = self.core
        with core.lock:
            library = core.library
            author = library.authors.get(uid)
            if author is None:
                return core.snapshot()
            songs = library.author_songs(uid)
            if songs and not force:
                names = join_names([music.title for music in songs[:3]])
                return core.fail("author.referenced", count=len(songs), names=names)
            for music in songs:
                music.authors = [item for item in music.authors if item != uid]
                music.updated_at = core.now()
            library.remove_author(uid)
            library.save()
            if core.selection and core.selection.get("uid") == uid:
                core.selection = None
            return core.snapshot()

    def delete_empty_authors(self) -> dict[str, Any]:
        """一键清掉没有任何作品归属的作者。"""
        core = self.core
        with core.lock:
            library = core.library
            empty = [uid for uid in library.authors if not library.author_songs(uid)]
            for uid in empty:
                library.remove_author(uid)
            if empty:
                library.save()
                if core.selection and core.selection.get("uid") in empty:
                    core.selection = None
            snapshot = core.snapshot()
            snapshot["message"] = i18n.t("author.cleaned", count=len(empty))
            return snapshot
