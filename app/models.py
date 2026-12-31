"""领域模型。

只负责数据结构、归一化与字段校验，不读写文件、不碰界面。
``to_dict()`` 只输出约定的键，JSON 结构是对外硬约定。
校验顺序固定：先 ``normalize()``，再 ``validate()``。
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.errors import DataError

AUDIO_EXTS = ("mp3", "m4a")
PLAYLIST_KINDS = ("manual", "filter", "weighted", "default")
FILTER_MODES = ("include", "exclude")
FILTER_TARGETS = ("all", "music", "playlist", "tag", "author")

WINDOW_MIN = 10
WINDOW_MAX = 1000
#: 跳过基数在界面上是 1–99 的整数百分比，存储仍是 0.01–0.99 的比例：
#: 概率公式直接乘比例，少一次换算；0 没有意义——关掉自适应就够了。
BASE_MIN = 0.01
BASE_MAX = 0.99
#: 跳过判定阈值：手动切歌时播放达到歌曲时长的这个百分比才算「播完」，
#: 否则记为一次跳过。自然播完永远算播完。
SKIP_PERCENT_MIN = 1
SKIP_PERCENT_MAX = 100

_HEX = set("0123456789abcdef")


def new_uid() -> str:
    """32 位十六进制标识，与 MD5 同形，便于统一校验。"""
    return uuid.uuid4().hex


def is_md5(value: object) -> bool:
    return isinstance(value, str) and len(value) == 32 and set(value) <= _HEX


def _text(value: object, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DataError(f"{label} 必须是字符串")
    return value.strip()


def _integer(value: object, label: str, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise DataError(f"{label} 必须是整数")
    return value


def _number(value: object, label: str, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DataError(f"{label} 必须是数字")
    return float(value)


def _optional_int(value: object, label: str) -> int | None:
    """读配置字段用：类型不对就当作没写，不让一条坏字段把整份配置拦下。"""
    if value is None:
        return None
    try:
        return _integer(value, label)
    except DataError:
        return None


def _optional_float(value: object, label: str) -> float | None:
    if value is None:
        return None
    try:
        number = _number(value, label)
    except DataError:
        return None
    if not math.isfinite(number):
        return None
    return number


def _unique(items: list[str]) -> list[str]:
    """去重并保留首次出现的顺序。"""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _string_list(value: object, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise DataError(f"{label} 必须是列表")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise DataError(f"{label} 的每一项都必须是字符串")
        result.append(item.strip())
    return _unique(result)


@dataclass(slots=True)
class Author:
    uid: str
    name: str
    description: str = ""

    def normalize(self) -> None:
        self.name = self.name.strip()
        self.description = self.description.strip()

    def validate(self) -> None:
        if not is_md5(self.uid):
            raise DataError(f"作者标识不合法：{self.uid}")
        if not self.name.strip():
            raise DataError("作者名称不能为空")

    def to_dict(self) -> dict[str, Any]:
        return {"uid": self.uid, "name": self.name, "description": self.description}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Author:
        return cls(
            uid=_text(raw.get("uid"), "作者标识"),
            name=_text(raw.get("name"), "作者名称"),
            description=_text(raw.get("description"), "作者简介"),
        )


@dataclass(slots=True)
class Tag:
    uid: str
    name: str

    def normalize(self) -> None:
        self.name = self.name.strip()

    def validate(self) -> None:
        if not is_md5(self.uid):
            raise DataError(f"标签标识不合法：{self.uid}")
        if not self.name.strip():
            raise DataError("标签名称不能为空")

    def to_dict(self) -> dict[str, Any]:
        return {"uid": self.uid, "name": self.name}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Tag:
        return cls(uid=_text(raw.get("uid"), "标签标识"), name=_text(raw.get("name"), "标签名称"))


@dataclass(slots=True)
class TagGroup:
    uid: str
    name: str
    compulsory: bool = False
    unique: bool = False
    tags: list[Tag] = field(default_factory=list)

    def normalize(self) -> None:
        self.name = self.name.strip()
        self.tags = [tag for tag in self.tags if tag.name.strip()]
        for tag in self.tags:
            tag.normalize()

    def validate(self) -> None:
        if not is_md5(self.uid):
            raise DataError(f"标签组标识不合法：{self.uid}")
        if not self.name.strip():
            raise DataError("标签组名称不能为空")
        seen: set[str] = set()
        for tag in self.tags:
            tag.validate()
            if tag.uid in seen:
                raise DataError(f"标签组「{self.name}」里有重复的标签标识")
            seen.add(tag.uid)

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "compulsory": self.compulsory,
            "unique": self.unique,
            "tags": [tag.to_dict() for tag in self.tags],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> TagGroup:
        raw_tags = raw.get("tags") or []
        if not isinstance(raw_tags, list):
            raise DataError("标签组的 tags 必须是列表")
        return cls(
            uid=_text(raw.get("uid"), "标签组标识"),
            name=_text(raw.get("name"), "标签组名称"),
            compulsory=bool(raw.get("compulsory", False)),
            unique=bool(raw.get("unique", False)),
            tags=[Tag.from_dict(item) for item in raw_tags],
        )


@dataclass(slots=True)
class Music:
    md5: str
    names: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    ext: str = "mp3"
    duration_ms: int = 0
    size: int = 0
    created_at: int = 0
    updated_at: int = 0

    @property
    def title(self) -> str:
        return self.names[0] if self.names else self.md5[:8]

    def normalize(self) -> None:
        self.names = _unique([name.strip() for name in self.names])
        self.authors = _unique([uid.strip() for uid in self.authors])
        self.tags = _unique([uid.strip() for uid in self.tags])
        self.ext = self.ext.strip().lower()
        self.duration_ms = max(0, self.duration_ms)
        self.size = max(0, self.size)

    def validate(self) -> None:
        if not is_md5(self.md5):
            raise DataError(f"歌曲标识不合法：{self.md5}")
        if not any(name.strip() for name in self.names):
            raise DataError("歌曲名称不能为空")
        if self.ext not in AUDIO_EXTS:
            raise DataError(f"不支持的音频格式：{self.ext}")
        for uid in self.authors + self.tags:
            if not is_md5(uid):
                raise DataError(f"歌曲「{self.title}」引用了不合法的标识：{uid}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "md5": self.md5,
            "names": list(self.names),
            "authors": list(self.authors),
            "tags": list(self.tags),
            "ext": self.ext,
            "duration_ms": self.duration_ms,
            "size": self.size,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Music:
        return cls(
            md5=_text(raw.get("md5"), "歌曲标识"),
            names=_string_list(raw.get("names"), "歌曲名称"),
            authors=_string_list(raw.get("authors"), "歌曲作者"),
            tags=_string_list(raw.get("tags"), "歌曲标签"),
            ext=_text(raw.get("ext"), "音频格式"),
            duration_ms=_integer(raw.get("duration_ms"), "时长"),
            size=_integer(raw.get("size"), "文件大小"),
            created_at=_integer(raw.get("created_at"), "导入时间"),
            updated_at=_integer(raw.get("updated_at"), "修改时间"),
        )


@dataclass(slots=True)
class Filter:
    """条件歌单的一条条件；权重歌单复用同一结构，用 ``weight`` 代替 ``mode``。"""

    mode: str = "include"
    target: str = "all"
    values: list[str] = field(default_factory=list)
    weight: float = 1.0

    def normalize(self, weighted: bool = False) -> None:
        self.target = self.target.strip().lower()
        self.values = _unique([value.strip() for value in self.values])
        if self.target == "all":
            self.values = []
        if weighted:
            self.mode = ""
            if isinstance(self.weight, bool) or not isinstance(self.weight, (int, float)):
                raise DataError("条件权重必须是数字")
            number = float(self.weight)
            if not math.isfinite(number):
                raise DataError("条件权重必须是有限数字")
            self.weight = round(number, 6)
        else:
            self.mode = self.mode.strip().lower()
            self.weight = 1.0

    def validate(self, weighted: bool = False) -> None:
        if self.target not in FILTER_TARGETS:
            raise DataError(f"条件的筛选对象不合法：{self.target}")
        if weighted:
            if isinstance(self.weight, bool) or not isinstance(self.weight, (int, float)):
                raise DataError("条件权重必须是数字")
            if not math.isfinite(self.weight):
                raise DataError("条件权重必须是有限数字")
        elif self.mode not in FILTER_MODES:
            raise DataError(f"条件的包含方式不合法：{self.mode}")
        # 值可以为空：界面允许先把对象类型选好再去挑值，删歌也可能把某个条件的值
        # 清空。空条件命中零首歌，这是能表达的语义；如果在这里报错，整条歌单会
        # 在下次加载时被当作坏记录丢掉。
        for value in self.values:
            if not is_md5(value):
                raise DataError(f"条件引用了不合法的标识：{value}")

    def to_dict(self, weighted: bool = False) -> dict[str, Any]:
        if weighted:
            payload: dict[str, Any] = {"target": self.target, "weight": self.weight}
        else:
            payload = {"mode": self.mode, "target": self.target}
        if self.target != "all":
            payload["values"] = list(self.values)
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Filter:
        weight = raw.get("weight")
        return cls(
            mode=_text(raw.get("mode"), "条件方式"),
            target=_text(raw.get("target"), "条件对象"),
            values=_string_list(raw.get("values"), "条件对象列表"),
            weight=1.0 if weight is None else _number(weight, "条件权重", default=1.0),
        )


@dataclass(slots=True)
class Adaptation:
    enabled: bool = False
    window: int | None = None
    min_plays: int | None = None
    base: float | None = None
    skip_percent: int | None = None

    def normalize(self) -> None:
        if self.window is not None:
            self.window = min(WINDOW_MAX, max(WINDOW_MIN, int(self.window)))
        upper = self.window if self.window is not None else WINDOW_MAX
        if self.min_plays is not None:
            self.min_plays = min(upper, max(0, int(self.min_plays)))
        if self.base is not None:
            self.base = min(BASE_MAX, max(BASE_MIN, float(self.base)))
        if self.skip_percent is not None:
            self.skip_percent = min(SKIP_PERCENT_MAX, max(SKIP_PERCENT_MIN, int(self.skip_percent)))

    def validate(self) -> None:
        if self.window is not None and not WINDOW_MIN <= self.window <= WINDOW_MAX:
            raise DataError("记录窗口超出允许范围")
        if self.base is not None and not BASE_MIN <= self.base <= BASE_MAX:
            raise DataError("跳过基数超出允许范围")
        if self.skip_percent is not None and not (
            SKIP_PERCENT_MIN <= self.skip_percent <= SKIP_PERCENT_MAX
        ):
            raise DataError("跳过判定百分比超出允许范围")

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "window": self.window,
            "min_plays": self.min_plays,
            "base": self.base,
            "skip_percent": self.skip_percent,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> Adaptation:
        if not isinstance(raw, dict):
            return cls()
        return cls(
            enabled=bool(raw.get("enabled", False)),
            window=_optional_int(raw.get("window"), "记录窗口"),
            min_plays=_optional_int(raw.get("min_plays"), "最少记录数"),
            base=_optional_float(raw.get("base"), "跳过基数"),
            skip_percent=_optional_int(raw.get("skip_percent"), "跳过判定百分比"),
        )


@dataclass(slots=True)
class Playlist:
    uid: str
    name: str | None = None
    builtin: bool = False
    kind: str = "manual"
    source_uid: str | None = None
    entries: list[str] = field(default_factory=list)
    filters: list[Filter] = field(default_factory=list)
    adaptation: Adaptation = field(default_factory=Adaptation)
    hidden_in_player: bool = False
    created_at: int = 0
    updated_at: int = 0

    def normalize(self) -> None:
        self.kind = self.kind.strip().lower()
        if self.builtin:
            self.name = None
            # 默认歌单不参与「是否在播放器中显示」的设置。
            self.hidden_in_player = False
        elif self.name is not None:
            self.name = self.name.strip()
        if isinstance(self.source_uid, str):
            self.source_uid = self.source_uid.strip() or None
        else:
            self.source_uid = None
        if not self.builtin:
            self.source_uid = None
        self.entries = _unique([entry.strip() for entry in self.entries])
        if self.kind == "manual":
            self.filters = []
        elif self.kind == "filter":
            self.entries = []
            # 条件歌单至少要有一条条件：删掉最后一条时补回「包含 · 全部歌曲」。
            # 否则保存出去的文件通不过 validate，下次加载会把整条歌单当成坏记录丢掉。
            if not self.filters:
                self.filters = [Filter()]
            for item in self.filters:
                item.normalize()
        elif self.kind == "weighted":
            self.entries = []
            if not self.filters:
                self.filters = [Filter(weight=1.0)]
            for item in self.filters:
                item.normalize(weighted=True)
        elif self.kind == "default":
            self.entries = []
            self.filters = []
        self.adaptation.normalize()

    def validate(self) -> None:
        if not is_md5(self.uid):
            raise DataError(f"歌单标识不合法：{self.uid}")
        if self.kind not in PLAYLIST_KINDS:
            raise DataError(f"歌单类型不合法：{self.kind}")
        if self.builtin:
            if self.kind != "default":
                raise DataError(f"默认歌单的类型必须是 default：{self.kind}")
            if self.source_uid is not None:
                if not is_md5(self.source_uid):
                    raise DataError(f"默认歌单的来源标识不合法：{self.source_uid}")
                if self.source_uid == self.uid:
                    raise DataError("默认歌单不能选择自身作为来源")
        else:
            if self.kind == "default":
                raise DataError("只有内置默认歌单可以使用 default 类型")
            if not (self.name or "").strip():
                raise DataError("歌单名称不能为空")
            if self.kind == "manual":
                for entry in self.entries:
                    if not is_md5(entry):
                        raise DataError(f"歌单「{self.title}」引用了不合法的歌曲标识")
            else:
                if not self.filters:
                    raise DataError(f"歌单「{self.title}」至少需要一个条件")
                weighted = self.kind == "weighted"
                for item in self.filters:
                    item.validate(weighted=weighted)
        self.adaptation.validate()

    @property
    def title(self) -> str:
        return self.name or ""

    def to_dict(self) -> dict[str, Any]:
        weighted = self.kind == "weighted"
        return {
            "uid": self.uid,
            "name": self.name,
            "builtin": self.builtin,
            "kind": self.kind,
            "source_uid": self.source_uid,
            "entries": list(self.entries),
            "filters": [item.to_dict(weighted=weighted) for item in self.filters],
            "adaptation": self.adaptation.to_dict(),
            "hidden_in_player": self.hidden_in_player,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Playlist:
        raw_filters = raw.get("filters") or []
        if not isinstance(raw_filters, list):
            raise DataError("歌单的 filters 必须是列表")
        name = raw.get("name")
        source = raw.get("source_uid")
        return cls(
            uid=_text(raw.get("uid"), "歌单标识"),
            name=None if name is None else _text(name, "歌单名称"),
            builtin=bool(raw.get("builtin", False)),
            kind=_text(raw.get("kind"), "歌单类型"),
            source_uid=None if source is None else _text(source, "默认歌单来源"),
            entries=_string_list(raw.get("entries"), "歌单曲目"),
            filters=[Filter.from_dict(item) for item in raw_filters],
            adaptation=Adaptation.from_dict(raw.get("adaptation")),
            hidden_in_player=bool(raw.get("hidden_in_player", False)),
            created_at=_integer(raw.get("created_at"), "创建时间"),
            updated_at=_integer(raw.get("updated_at"), "修改时间"),
        )
