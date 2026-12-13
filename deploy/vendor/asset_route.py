"""asset_route.py —— 把流水线产物落到项目目录，同时保持 Remotion public/ 可访问。

规则：
  真实文件永远在  E:\\AI\\projects\\<...项目...>\\
  引擎/框架需要的旧路径（E:\\AI\\engines\\autovideo\\public\\images\\<proj>）做成 junction 指过来。

用法：
    import sys; sys.path.insert(0, r"E:\\AI\\tools")
    from asset_route import ensure_link
    ensure_link(Path(r"E:\\AI\\engines\\autovideo\\public\\images\\x"), project_dir / "stills")
"""
import os
import shutil
import subprocess
from pathlib import Path


def _is_junction(p: Path) -> bool:
    try:
        return bool(os.readlink(p)) if hasattr(os, "readlink") else False
    except (OSError, ValueError):
        return False


def _is_reparse(p: Path) -> bool:
    # Windows: FILE_ATTRIBUTE_REPARSE_POINT
    try:
        attrs = os.stat(p, follow_symlinks=False).st_file_attributes
        return bool(attrs & 0x400)
    except (AttributeError, OSError):
        return False


def ensure_link(link: Path, target: Path, migrate: bool = True) -> Path:
    """保证 link 是指向 target 的 junction。

    - 已是指向 target 的 junction -> 直接返回
    - link 是真实目录 -> 把内容搬进 target（migrate=True），再换成 junction
    - link 不存在 -> 建 junction
    """
    link = Path(link)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)

    if link.exists() or _is_reparse(link):
        if _is_reparse(link):
            try:
                if Path(os.path.realpath(link)) == Path(os.path.realpath(target)):
                    return link
            except OSError:
                pass
            # 指向别处的链接：删链接本身（不删目标内容）
            os.rmdir(link)
        elif link.is_dir():
            if not migrate:
                raise RuntimeError(f"{link} 已存在且是真实目录，未允许迁移")
            for item in link.iterdir():
                dst = target / item.name
                if dst.exists():
                    if item.is_dir():
                        shutil.rmtree(item)
                    else:
                        item.unlink()
                else:
                    shutil.move(str(item), str(dst))
            link.rmdir()
        else:
            link.unlink()

    link.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"mklink 失败: {r.stdout} {r.stderr}")
    return link


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3:
        print(ensure_link(Path(sys.argv[1]), Path(sys.argv[2])))
    else:
        print(__doc__)
