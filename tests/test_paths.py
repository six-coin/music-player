"""路径解析。"""

from __future__ import annotations

from app import paths


def test_empty_text_falls_back_to_program_dir():
    assert paths.resolve_user_path("") == paths.PROGRAM_DIR
    assert paths.resolve_user_path("   ") == paths.PROGRAM_DIR


def test_relative_path_is_based_on_the_data_dir():
    resolved = paths.resolve_user_path("music")
    assert resolved == (paths.DATA_DIR / "music").resolve()


def test_absolute_path_is_kept(tmp_path):
    assert paths.resolve_user_path(str(tmp_path)) == tmp_path


def test_quotes_are_stripped(tmp_path):
    assert paths.resolve_user_path(f'"{tmp_path}"') == tmp_path


def test_forward_slashes_are_accepted(tmp_path):
    raw = str(tmp_path).replace("\\", "/")
    assert paths.resolve_user_path(raw) == tmp_path


def test_music_path_uses_md5_and_ext():
    path = paths.music_path("a" * 32, "m4a")
    assert path.name == f"{'a' * 32}.m4a"
    assert path.parent == paths.MUSIC_DIR


def test_stats_path_is_per_playlist():
    path = paths.stats_path("b" * 32)
    assert path.name == f"{'b' * 32}.json"
    assert path.parent == paths.STATS_DIR


def test_data_dir_pointer_round_trips(tmp_path, monkeypatch):
    """指针写在本地目录，读回来就是新数据目录。"""
    monkeypatch.delenv("SIXCOIN_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(paths, "DATA_POINTER", tmp_path / "data-dir.txt")
    target = tmp_path / "custom-data"

    paths.write_data_dir(target)

    assert paths.read_data_dir() == target


def test_normalize_appends_the_project_code(tmp_path):
    """选一个普通目录，落点自动补上项目代号。"""
    assert paths.normalize_data_dir(str(tmp_path)) == tmp_path / paths.PROJECT


def test_normalize_keeps_a_path_that_already_ends_with_the_code(tmp_path):
    target = tmp_path / paths.PROJECT
    assert paths.normalize_data_dir(str(target)) == target


def test_normalize_is_case_insensitive(tmp_path):
    """Windows 路径不分大小写，已经补过就别再补一层。"""
    target = tmp_path / paths.PROJECT.upper()
    assert paths.normalize_data_dir(str(target)) == target


def test_normalize_strips_quotes_and_trailing_separator(tmp_path):
    assert paths.normalize_data_dir(f'"{tmp_path}\\"') == tmp_path / paths.PROJECT


def test_normalize_empty_text_falls_back_to_default(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR_DEFAULT", tmp_path / "default" / paths.PROJECT)
    assert paths.normalize_data_dir("  ") == paths.DATA_DIR_DEFAULT


def test_request_data_dir_records_the_pending_target(tmp_path, monkeypatch):
    """更改只写待搬迁标记，指针等真正搬完才改。"""
    monkeypatch.delenv("SIXCOIN_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(paths, "DATA_POINTER", tmp_path / "data-dir.txt")
    monkeypatch.setattr(paths, "DATA_PENDING", tmp_path / "data-dir.pending")
    monkeypatch.setattr(paths, "DATA_DIR_DEFAULT", tmp_path / "default" / paths.PROJECT)

    target = paths.request_data_dir(str(tmp_path / "new"))

    assert target == tmp_path / "new" / paths.PROJECT
    assert paths.pending_data_dir() == target
    assert paths.read_data_dir() == paths.DATA_DIR_DEFAULT


def test_requesting_the_current_dir_clears_the_pending_marker(tmp_path, monkeypatch):
    """改回来就当没改过，不留一条「下次重启」的假提示。"""
    monkeypatch.delenv("SIXCOIN_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(paths, "DATA_POINTER", tmp_path / "data-dir.txt")
    monkeypatch.setattr(paths, "DATA_PENDING", tmp_path / "data-dir.pending")
    current = tmp_path / "current" / paths.PROJECT
    paths.write_data_dir(current)

    paths.request_data_dir(str(tmp_path / "new"))
    paths.request_data_dir(str(current))

    assert paths.pending_data_dir() is None


def test_reconcile_moves_files_and_drops_locks(tmp_path, monkeypatch):
    """启动时把旧目录的内容搬进新目录，指针跟着改，旧锁文件丢掉。"""
    monkeypatch.delenv("SIXCOIN_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(paths, "DATA_POINTER", tmp_path / "local" / "data-dir.txt")
    monkeypatch.setattr(paths, "DATA_PENDING", tmp_path / "local" / "data-dir.pending")
    monkeypatch.setattr(paths, "DATA_DIR_DEFAULT", tmp_path / "default" / paths.PROJECT)
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.json").write_text("{}", encoding="utf-8")
    (source / "stale.lock").write_text("", encoding="utf-8")
    paths.write_data_dir(source)

    target = tmp_path / "target" / paths.PROJECT
    paths.request_data_dir(str(target))
    paths._reconcile_data_dir()

    assert (target / "app.json").is_file()
    assert not (target / "stale.lock").exists()
    assert not source.exists()
    assert paths.read_data_dir() == target
    assert paths.pending_data_dir() is None


def test_reconcile_never_overwrites_existing_files(tmp_path, monkeypatch):
    """目标里已有同名文件时保留目标的那份，不静默覆盖。"""
    monkeypatch.delenv("SIXCOIN_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(paths, "DATA_POINTER", tmp_path / "local" / "data-dir.txt")
    monkeypatch.setattr(paths, "DATA_PENDING", tmp_path / "local" / "data-dir.pending")
    monkeypatch.setattr(paths, "DATA_DIR_DEFAULT", tmp_path / "default" / paths.PROJECT)
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.json").write_text("old", encoding="utf-8")
    paths.write_data_dir(source)
    target = tmp_path / "target" / paths.PROJECT
    target.mkdir(parents=True)
    (target / "app.json").write_text("new", encoding="utf-8")

    paths.request_data_dir(str(target))
    paths._reconcile_data_dir()

    assert (target / "app.json").read_text(encoding="utf-8") == "new"
    # 跳过的项必须留下警告，不能静默当作全部迁移完成。
    assert any("app.json" in warning for warning in paths.MIGRATION["warnings"])


# ---------- 只读文件 ----------


def test_move_item_clears_read_only_and_retries(tmp_path, monkeypatch):
    """只读文件不能把搬迁卡住：用户的数据目录里这类文件很常见。

    ``shutil.move`` 跨盘时是「复制 + 删源」，删只读文件会得到「拒绝访问」；
    这里模拟那一次失败，确认去掉只读位后会再搬一次。
    """
    import shutil
    import stat

    source = tmp_path / "a.bin"
    source.write_text("x", encoding="utf-8")
    source.chmod(stat.S_IREAD)
    target = tmp_path / "out" / "a.bin"
    target.parent.mkdir()

    calls = {"count": 0}
    real_move = shutil.move

    def flaky_move(src, dst):
        calls["count"] += 1
        if calls["count"] == 1:
            raise PermissionError(13, "拒绝访问")
        return real_move(src, dst)

    monkeypatch.setattr(paths.shutil, "move", flaky_move)
    paths._move_item(source, target)

    assert calls["count"] == 2
    assert target.is_file()


def test_clear_read_only_reaches_nested_files(tmp_path):
    """目录里嵌着的只读文件也要清掉，否则删旧目录会停在那一层。"""
    import stat

    nested = tmp_path / "data" / "2026"
    nested.mkdir(parents=True)
    locked = nested / "a.bin"
    locked.write_text("x", encoding="utf-8")
    locked.chmod(stat.S_IREAD)

    paths._clear_read_only(tmp_path / "data")

    assert locked.stat().st_mode & stat.S_IWRITE


def test_move_item_clears_a_half_copied_destination(tmp_path, monkeypatch):
    """上一次复制到一半留下的残骸要先清掉，否则源目录会被塞进同名目录里。"""
    import shutil
    import stat

    source = tmp_path / "data"
    source.mkdir()
    (source / "a.bin").write_text("x", encoding="utf-8")
    (source / "a.bin").chmod(stat.S_IREAD)
    destination = tmp_path / "out" / "data"
    destination.mkdir(parents=True)
    (destination / "a.bin").write_text("partial", encoding="utf-8")

    calls = {"count": 0}
    real_move = shutil.move

    def flaky_move(src, dst):
        calls["count"] += 1
        if calls["count"] == 1:
            raise PermissionError(13, "拒绝访问")
        return real_move(src, dst)

    monkeypatch.setattr(paths.shutil, "move", flaky_move)
    paths._move_item(source, destination)

    assert calls["count"] == 2
    # 内容落在 out/data/ 里，而不是 out/data/data/
    assert (destination / "a.bin").read_text(encoding="utf-8") == "x"
    assert not (destination / "data").exists()
