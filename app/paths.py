"""路径推导。

本模块是全部绝对路径的唯一来源，不判断文件是否存在，也不创建目录（除了启动
时那一次数据目录搬迁）。

四类位置：

| 位置 | 内容 | 默认 |
|---|---|---|
| 程序目录 | 代码、随程序分发的示例音频 | 仓库根目录 |
| 数据目录 | 音乐库、歌单、统计、设置、播放器状态 | ``%PROGRAMDATA%\\six-coin\\music-player`` |
| 本地目录 | 日志、锁、数据目录指针 | ``%LOCALAPPDATA%\\six-coin\\music-player`` |
| 临时目录 | 清洗音频、换源的中间文件 | ``%TEMP%\\six-coin\\music-player`` |

数据目录可在设置里改，落点恒以项目代号结尾；改完在下次启动时把旧目录的内容
搬过去，指针跟着改。配置里的相对路径以数据目录为基准，与当前工作目录无关；
工作目录本身在导入本模块时就被钉在程序目录，见 :func:`use_program_dir_as_cwd`。
"""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any

VENDOR = "six-coin"
PROJECT = "music-player"

PACKAGE_DIR = Path(__file__).resolve().parent
PROGRAM_DIR = PACKAGE_DIR.parent


def use_program_dir_as_cwd() -> None:
    """把进程的工作目录钉在程序根目录。

    双击 ``.bat`` 时 cwd 一般已经是程序目录，但从任务栏、计划任务、另一个进程
    拉起时不一定。工作目录会悄悄影响相对路径、文件对话框与第三方库的临时文件，
    所以这里统一收口一次，之后全进程不再变。路径计算本身不依赖它——内部路径
    一律由本模块给出绝对路径。
    """
    try:
        os.chdir(PROGRAM_DIR)
    except OSError:
        # 目录被删掉或没有权限时保持原样：cwd 只是便利，不该拦住启动。
        pass


use_program_dir_as_cwd()

_ENV_DATA = "SIXCOIN_DATA_DIR"
_ENV_LOCAL = "SIXCOIN_LOCAL_DIR"
_ENV_TEMP = "SIXCOIN_TEMP_DIR"


def _system_dir(variable: str, fallback: str) -> Path:
    raw = os.environ.get(variable, "").strip()
    return Path(raw) if raw else Path(fallback)


LOCAL_DIR = Path(
    os.environ.get(_ENV_LOCAL, "").strip()
    or _system_dir("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")) / VENDOR / PROJECT
)
TEMP_DIR = Path(
    os.environ.get(_ENV_TEMP, "").strip() or Path(tempfile.gettempdir()) / VENDOR / PROJECT
)
DATA_DIR_DEFAULT = _system_dir("PROGRAMDATA", "C:/ProgramData") / VENDOR / PROJECT

LOG_DIR = LOCAL_DIR / "logs"
LOCK_DIR = LOCAL_DIR / "locks"
DATA_POINTER = LOCAL_DIR / "data-dir.txt"
#: 「更改数据目录」留下的待搬迁标记。指针只在搬完之后才改，中途断电也不会让
#: 程序在一个空目录里找数据。
DATA_PENDING = LOCAL_DIR / "data-dir.pending"


def normalize_data_dir(raw: str, base: Path | None = None) -> Path:
    """把用户给的路径收敛成绝对路径，并保证最后一层是项目代号。

    选 ``D:\\Data`` 时实际落点是 ``D:\\Data\\music-player``；已经以项目代号
    结尾就原样用。相对路径以 ``base``（默认是默认数据目录）为基准。
    """
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1].strip()
    if not text:
        return DATA_DIR_DEFAULT
    path = Path(os.path.expandvars(text)).expanduser()
    if not path.is_absolute():
        path = (base or DATA_DIR_DEFAULT) / path
    path = Path(os.path.normpath(str(path)))
    if path.name.lower() != PROJECT:
        path = path / PROJECT
    return path


def read_data_dir() -> Path:
    """读数据目录指针；没设过、读不出来、不是绝对路径都回退默认值。"""
    override = os.environ.get(_ENV_DATA, "").strip()
    if override:
        return Path(override)
    try:
        text = DATA_POINTER.read_text(encoding="utf-8").strip()
    except OSError:
        return DATA_DIR_DEFAULT
    if not text:
        return DATA_DIR_DEFAULT
    path = Path(text)
    return path if path.is_absolute() else DATA_DIR_DEFAULT


def write_data_dir(path: Path) -> None:
    """把数据目录写进指针文件。"""
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    temp = DATA_POINTER.with_suffix(".tmp")
    temp.write_text(str(path), encoding="utf-8", newline="\n")
    os.replace(temp, DATA_POINTER)


def pending_data_dir() -> Path | None:
    """上次「更改数据目录」记下的落点；没有就是 ``None``。"""
    try:
        text = DATA_PENDING.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    path = Path(text)
    return path if path.is_absolute() else None


def request_data_dir(raw: str, base: Path | None = None) -> Path:
    """记下新的数据目录，等下次启动搬过去。

    只写标记不搬文件：搬发生在下次启动、在所有业务模块打开文件之前，运行中的
    进程不会遇到「文件被搬走了」。改回当前目录时只清掉标记。

    校验发生在用户点按钮的这一刻：目标当场建出来、写一次探针文件。留到下次启动
    才失败，界面只会一直说「重启后生效」，重启之后什么也没发生。
    """
    target = normalize_data_dir(raw, base)
    current = read_data_dir()
    # 少了项目代号的历史指针会让 normalize 算出一个「当前目录的子目录」；那不是
    # 用户想换地方，只是同一处地方的另一种写法，按「没有变化」处理。
    if _same_dir(target, current) or _same_dir(target, normalize_data_dir(str(current))):
        clear_pending_data_dir()
        return current
    if _is_nested(target, current):
        raise OSError(f"不能把数据目录放进当前数据目录里面：{current}")
    _ensure_writable(target)
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    temp = DATA_PENDING.with_suffix(".tmp")
    temp.write_text(str(target), encoding="utf-8", newline="\n")
    os.replace(temp, DATA_PENDING)
    return target


def _ensure_writable(target: Path) -> None:
    """目标目录建得出来、写得进去，否则当场抛 ``OSError``。"""
    target.mkdir(parents=True, exist_ok=True)
    probe = target / ".sixcoin-write-probe"
    probe.write_text("", encoding="utf-8")
    probe.unlink()


def clear_pending_data_dir() -> None:
    """丢掉待搬迁标记。"""
    try:
        DATA_PENDING.unlink()
    except OSError:
        pass


def _same_dir(left: Path, right: Path) -> bool:
    """Windows 路径不分大小写，比较前统一成规范形式。"""
    return os.path.normcase(os.path.normpath(str(left))) == os.path.normcase(
        os.path.normpath(str(right))
    )


def _is_nested(inner: Path, outer: Path) -> bool:
    """``inner`` 是否在 ``outer`` 里（含相等）。比较不分大小写。"""
    left = os.path.normcase(os.path.normpath(str(inner)))
    right = os.path.normcase(os.path.normpath(str(outer)))
    if left == right:
        return True
    return left.startswith(right.rstrip("\\/") + os.sep)


def _move_item(item: Path, destination: Path) -> None:
    """搬一项到目标位置；只读属性挡路时先去掉再搬一次。

    用户的数据目录里常有只读文件（从光盘、别人机器上拷来的音频与封面）。
    跨盘搬迁时 ``shutil.move`` 是先复制再删源，删一个只读文件会得到「拒绝访问」，
    整次搬迁就卡在第一个文件上：数据还留在旧目录，指针却已经指向新目录。
    """
    try:
        shutil.move(str(item), str(destination))
    except PermissionError:
        _clear_read_only(item)
        # 上一次可能已经复制了一半：先清掉残骸。留着它，``shutil.move`` 会把源
        # 目录整个塞进这个同名目录，数据落到 <目标>/<名字>/<名字>。
        _remove_partial(destination)
        shutil.move(str(item), str(destination))


def _remove_partial(path: Path) -> None:
    """清掉上一次搬到一半留下的残骸（目标里本来没有这一项，出现了就是残骸）。"""
    if not path.exists():
        return
    _clear_read_only(path)
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
        return
    try:
        path.unlink()
    except OSError:
        pass


def _clear_read_only(path: Path) -> None:
    """把只读位清掉，目录往下递归。"""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    if path.is_dir():
        for child in path.iterdir():
            _clear_read_only(child)


def _move_contents(source: Path, target: Path) -> tuple[list[str], int]:
    """把 ``source`` 里的东西搬到 ``target``。目标已有的同名项不覆盖。"""
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return [f"无法创建 {target}：{error}"], 0
    if not source.is_dir():
        return [], 0

    warnings: list[str] = []
    moved = 0
    for item in list(source.iterdir()):
        if item.suffix == ".lock":
            # 锁恒在本地目录，数据目录里的锁文件没有搬运价值。
            try:
                item.unlink()
            except OSError:
                pass
            continue
        destination = target / item.name
        if destination.exists():
            # 不覆盖目标已有文件，但也不能静默跳过：旧目录里这一项会留下来，
            # 结果写进 warnings，由启动日志与设置页提示用户。
            warnings.append(f"目标已存在同名项，未迁移：{item.name}")
            continue
        try:
            _move_item(item, destination)
        except OSError as error:
            warnings.append(f"迁移 {item.name} 失败：{error}")
            continue
        moved += 1
    try:
        source.rmdir()
    except OSError:
        # 还有搬不走的文件（被占用、权限不足），目录留着即可。
        pass
    return warnings, moved


def _reconcile_data_dir() -> None:
    """启动时执行上次「更改数据目录」留下的搬迁。

    只在有 ``data-dir.pending`` 时动手：把旧目录的内容搬到新目录，再改指针。
    测试用 ``SIXCOIN_DATA_DIR`` 指定了目录，一律不碰。
    """
    global MIGRATION
    if os.environ.get(_ENV_DATA, "").strip():
        return
    target = pending_data_dir()
    if target is None:
        return
    source = read_data_dir()
    if _same_dir(target, source) or _same_dir(target, normalize_data_dir(str(source))):
        clear_pending_data_dir()
        _record_migration("same", source, target)
        return
    if _is_nested(target, source) or _is_nested(source, target):
        _record_migration(
            "nested", source, target, warnings=[f"数据目录不能互相嵌套：{source} → {target}"]
        )
        return
    try:
        warnings, moved = _move_contents(source, target)
        write_data_dir(target)
    except OSError as error:  # 指针写不下去就留在原处，下次启动再试
        _record_migration("failed", source, target, warnings=[f"数据目录切换失败：{error}"])
        return
    clear_pending_data_dir()
    _record_migration("done", source, target, moved=moved, warnings=warnings)


def _record_migration(
    status: str, source: Path, target: Path, moved: int = 0, warnings: list[str] | None = None
) -> None:
    """记下本次搬迁的结果。``status`` 只会是 none / same / nested / done / failed。"""
    global MIGRATION
    MIGRATION = {
        "status": status,
        "moved": moved,
        "warnings": list(warnings or []),
        "source": str(source),
        "target": str(target),
    }


#: 本次启动搬迁的结构化结果，由 ``bootstrap.prepare()`` 写日志、由快照交给设置页。
MIGRATION: dict[str, Any] = {
    "status": "none",
    "moved": 0,
    "warnings": [],
    "source": "",
    "target": "",
}

_reconcile_data_dir()

DATA_DIR = read_data_dir()

#: 旧名字保留：配置与业务数据现在都在数据目录里。
CONFIG_DIR = DATA_DIR
ASSETS_DIR = PROGRAM_DIR / "assets"
MUSIC_DIR = DATA_DIR / "music"

#: 番茄钟的全部数据都在数据目录里：一份注册表 + 一份播放记录 + 三个资源文件夹。
#: 资源文件名用 uid，显示名只存在 ``pomodoro.json`` 里，改名不动文件。
POMODORO_PATH = DATA_DIR / "pomodoro.json"
#: 每完整走完一轮追加一条，只追加不改写，与配置分开存。
POMODORO_SESSIONS_PATH = DATA_DIR / "pomodoro-sessions.json"
POMODORO_DIR = DATA_DIR / "pomodoro"
BACKGROUND_DIR = POMODORO_DIR / "background"
ENVIRONMENT_DIR = POMODORO_DIR / "environment"
RING_DIR = POMODORO_DIR / "ring"

SETTINGS_PATH = DATA_DIR / "settings.json"
LIBRARY_PATH = DATA_DIR / "library.json"
PLAYLISTS_PATH = DATA_DIR / "playlists.json"
PLAYER_STATE_PATH = DATA_DIR / "player.json"
STATS_DIR = DATA_DIR / "stats"
#: 歌曲级总播放次数。不放进 ``stats/``：那里一个文件对应一个歌单，混进一份
#: 全库共用的数据会让完整性检查把它当成「多余的统计文件」。
TOTALS_PATH = DATA_DIR / "totals.json"

LOCALES_DIR = PACKAGE_DIR / "locales"
UI_DIR = PACKAGE_DIR / "ui"
UI_MANAGER_DIR = UI_DIR / "manager"
UI_PLAYER_DIR = UI_DIR / "player"

ENTRIES_DIR = PACKAGE_DIR / "entries"

MANAGER_ENTRY = ENTRIES_DIR / "manager.pyw"
PLAYER_ENTRY = ENTRIES_DIR / "player.pyw"
SIMPLE_ENTRY = ENTRIES_DIR / "simple.py"
PYTHONW = PROGRAM_DIR / ".venv" / "Scripts" / "pythonw.exe"
PYTHON = PROGRAM_DIR / ".venv" / "Scripts" / "python.exe"


def music_path(md5: str, ext: str) -> Path:
    """入库音频的位置：文件名就是 MD5，后缀来自记录。"""
    return MUSIC_DIR / f"{md5}.{ext}"


def stats_path(playlist_uid: str) -> Path:
    """一个歌单一份统计文件。"""
    return STATS_DIR / f"{playlist_uid}.json"


def data_path(relative: str) -> Path:
    """把 ``pomodoro.json`` 里登记的相对路径解析成绝对路径。

    记录里只写 ``pomodoro/background/<uid>.png`` 这种以数据目录为基准的相对
    路径：数据目录整体搬走时，登记表不用改。
    """
    return DATA_DIR / relative


def lock_for(path: Path) -> Path:
    """某个数据文件对应的锁文件。锁放在本地目录，不跟数据混在一起。"""
    return LOCK_DIR / f"{path.parent.name}-{path.stem}.lock"


def resolve_user_path(raw: str) -> Path:
    """把配置里写下的路径解析成绝对路径，基准是数据目录而不是 cwd。"""
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1]
    if os.name == "nt":  # 只有 Windows 认反斜杠；别的平台保持原样，免得把 / 也换掉
        text = text.replace("/", "\\")
    text = text.strip()
    if not text:
        return PROGRAM_DIR
    path = Path(text)
    return path if path.is_absolute() else (DATA_DIR / path).resolve()
