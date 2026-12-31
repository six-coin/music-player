"""前端模块结构：ES Module 显式依赖、路径可解析、入口可达。"""

from __future__ import annotations

import re
from pathlib import Path

from app import paths

UI_PAGES = ("manager", "player")
EXPORT_RE = re.compile(
    r"^export\s+(?:async\s+)?function\s+([A-Za-z_$][\w$]*)"
    r"|^export\s+(?:const|let|var|class)\s+([A-Za-z_$][\w$]*)",
    re.M,
)
IMPORT_RE = re.compile(r'^import\s*\{([^}]*)\}\s*from\s*"([^"]+)"', re.M)


def _page_files(page: str) -> list[Path]:
    return [paths.UI_DIR / "shared.js"] + sorted((paths.UI_DIR / page / "js").glob("*.js"))


def _exports(path: Path) -> set[str]:
    return {
        first or second
        for first, second in EXPORT_RE.findall(path.read_text(encoding="utf-8"))
    }


def _imports(path: Path) -> list[tuple[Path, list[str]]]:
    result: list[tuple[Path, list[str]]] = []
    for raw_names, relative in IMPORT_RE.findall(path.read_text(encoding="utf-8")):
        names = [name.strip() for name in raw_names.split(",") if name.strip()]
        result.append(((path.parent / relative).resolve(), names))
    return result


def test_index_loads_one_module_entry():
    for page in UI_PAGES:
        html = (paths.UI_DIR / page / "index.html").read_text(encoding="utf-8")
        assert re.findall(r'<script\s+type="module"\s+src="([^"]+)"', html) == ["./js/main.js"]
        assert not re.findall(r'<script\s+src="', html)


def test_every_module_import_resolves_to_an_export():
    for page in UI_PAGES:
        files = _page_files(page)
        exports = {path.resolve(): _exports(path) for path in files}
        for path in files:
            local = exports[path.resolve()]
            for target, names in _imports(path):
                assert target in exports, f"{path.name} 引用了不存在的文件 {target}"
                for name in names:
                    message = f"{path.name} 导入了 {target.name} 未导出的 {name}"
                    assert name in exports[target], message
                    assert name not in local, f"{path.name} 同时声明并导入了 {name}"


def test_exported_names_are_unique_within_a_page():
    for page in UI_PAGES:
        owners: dict[str, str] = {}
        for path in _page_files(page):
            for name in _exports(path):
                assert name not in owners, f"{name} 同时定义在 {owners[name]} 与 {path.name}"
                owners[name] = path.name


def test_all_modules_are_reachable_from_main():
    for page in UI_PAGES:
        files = [path.resolve() for path in _page_files(page)]
        imports = {path.resolve(): [target for target, _ in _imports(path)] for path in files}
        main = (paths.UI_DIR / page / "js" / "main.js").resolve()
        seen: set[Path] = set()
        stack = [main]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(imports.get(current, ()))
        unreachable = [path.name for path in files if path not in seen]
        assert not unreachable, f"{page} 有未被入口引用的脚本：{unreachable}"
