"""asset_route.py —— 把流水线产物落到项目目录，同时保持 Remotion public/ 可访问。

规则：
  真实文件永远在项目目录（如 <ep>/stills、<ep>/clips）
  引擎/框架需要的旧路径（<app>/public/images/<proj>）做成链接指过来。

跨平台：
  Windows -> mklink /J（junction）
  Linux/macOS -> 目录 symlink（不需要管理员权限）
"""
import os
import shutil
import subprocess
from pathlib import Path


def _is_reparse(p: Path) -> bool:
    # 链接（Windows junction / POSIX symlink）都算
    try:
        if p.is_symlink():
            return True
    except OSError:
        pass
    # Windows: FILE_ATTRIBUTE_REPARSE_POINT
    try:
        attrs = os.stat(p, follow_symlinks=False).st_file_attributes
        return bool(attrs & 0x400)
    except (AttributeError, OSError):
        return False


def ensure_link(link: Path, target: Path, migrate: bool = True) -> Path:
    """保证 link 是指向 target 的链接（Windows junction / POSIX symlink）。

    - 已是指向 target 的链接 -> 直接返回
    - link 是真实目录 -> 把内容搬进 target（migrate=True），再换成链接
    - link 不存在 -> 建链接
    """
    link = Path(link)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)

    if _is_reparse(link):
        try:
            if Path(os.path.realpath(link)) == Path(os.path.realpath(target)):
                return link
        except OSError:
            pass
        # 指向别处的链接：只删链接本身（不删目标内容）
        try:
            link.unlink()
        except OSError:
            os.rmdir(link)
    elif link.exists():
        if link.is_dir():
            if not migrate:
                raise RuntimeError(f"{link} 已存在且是真实目录，未允许迁移")
            for item in link.iterdir():
                dst = target / item.name
                if dst.exists():
                    # 目标已有同名文件：保留目标，删掉重复的源文件
                    if item.is_dir() and not item.is_symlink():
                        shutil.rmtree(item)
                    else:
                        item.unlink()
                else:
                    shutil.move(str(item), str(dst))
            link.rmdir()
        else:
            link.unlink()

    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"mklink 失败: {r.stdout} {r.stderr}")
    else:
        link.symlink_to(target, target_is_directory=True)
    return link


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3:
        print(ensure_link(Path(sys.argv[1]), Path(sys.argv[2])))
    else:
        print(__doc__)
