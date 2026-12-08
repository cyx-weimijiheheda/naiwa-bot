"""私聊权限：完整宿主权限、独立沙箱工作、仅聊天；不以提示词代替隔离。"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import signal
import stat
from pathlib import Path
from urllib.parse import unquote, urlparse


def private_permission(cfg: dict, user_id: str) -> str | None:
    ident = str(user_id)
    if not ident.isascii() or not ident.isdecimal() or "full_access_qq" not in cfg:
        return None  # 群、管理面板与内部调用由原权限入口管理。
    if ident in {str(x) for x in cfg.get("private_receive_only_qq", [])}:
        return "deny"
    owners = cfg.get("private_full_access_qq", cfg.get("full_access_qq", []))
    if ident in {str(x) for x in owners}:
        return "full"
    if ident in {str(x) for x in cfg.get("private_chat_only_qq", [])}:
        return "chat"
    if ident in {str(x) for x in cfg.get("private_sandbox_qq", [])}:
        return "sandbox"
    if ident not in {str(x) for x in cfg.get("private_default_qq", [])}:
        return "deny"
    mode = str(cfg.get("private_default_permission", "deny"))
    return mode if mode in {"sandbox", "chat", "deny"} else "deny"


PRIVATE_LISTS = {"full": "private_full_access_qq", "sandbox": "private_sandbox_qq",
                 "chat": "private_chat_only_qq", "deny": "private_receive_only_qq", "inherit": "private_default_qq"}


def private_known_user(cfg: dict, user_id: str) -> bool:
    return any(str(user_id) in {str(x) for x in cfg.get(key, [])} for key in PRIVATE_LISTS.values()) or (
        "private_full_access_qq" not in cfg and str(user_id) in {str(x) for x in cfg.get("full_access_qq", [])}
    )


def validate_private_lists(cfg: dict) -> None:
    seen = set()
    for key in PRIVATE_LISTS.values():
        values = cfg.get(key, [])
        if not isinstance(values, list) or len(values) > 10000 or any(
            isinstance(qq, bool) or not isinstance(qq, (str, int)) or not re.fullmatch(r"[0-9]{1,20}", str(qq))
            for qq in values
        ):
            raise ValueError(f"{key} 必须是 QQ 号数组")
        ids = {str(qq) for qq in values}
        if seen & ids:
            raise ValueError("同一个 QQ 只能出现在一个私聊权限列表中，请先移除重复项")
        seen.update(ids)


def workspace_base(cfg: dict) -> Path:
    return Path(cfg.get("private_workspaces_dir") or Path(cfg.get("data_dir", "data")) / "private_workspaces").absolute()


def private_limited(cfg: dict, user_id: str) -> bool:
    return private_permission(cfg, user_id) in {"sandbox", "chat", "deny"}


class PrivateWorkspace:
    def __init__(self, cfg: dict, user_id: str):
        if not re.fullmatch(r"[0-9]{1,20}", str(user_id)):
            raise ValueError("沙箱必须绑定真实 QQ 号")
        self.cfg = cfg
        self.user_id = str(user_id)
        self._check_maintenance()
        base = workspace_base(cfg)
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        if base.is_symlink():
            raise PermissionError("沙箱根目录不能是符号链接")
        self.root = base.resolve() / str(user_id)
        if self.root.is_symlink():
            raise PermissionError("账户工作区不能是符号链接")
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.root.chmod(0o700)

    def _check_maintenance(self) -> None:
        if self.user_id in self.cfg.get("_workspace_maintenance", set()):
            raise PermissionError("该用户工作区正在管理维护，请稍后重试")

    def _relative(self, value: str) -> Path:
        if value.startswith("file:"):
            parsed = urlparse(value)
            if parsed.netloc not in ("", "localhost"):
                raise PermissionError("禁止访问其他主机的文件")
            value = unquote(parsed.path)
        if "://" in value:
            raise PermissionError("仅允许工作区本地文件")
        path = Path(value)
        if path.is_absolute():
            if path == Path("/workspace") or Path("/workspace") in path.parents:
                path = path.relative_to("/workspace")
            else:
                try:
                    path = path.relative_to(self.root)
                except ValueError as exc:
                    raise PermissionError("只能访问该 QQ 专用工作区") from exc
        if not path.parts or any(part in {"..", ""} for part in path.parts):
            raise PermissionError("非法工作区路径")
        return path

    def read_export(self, value: str) -> bytes:
        """逐级 O_NOFOLLOW 打开，避免符号链接、路径穿越与检查后替换的竞态。"""
        self._check_maintenance()
        path = self._relative(value)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in path.parts[:-1]:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            source = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(source, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    raise PermissionError("只能发送工作区普通文件")
                data = handle.read(32 * 1024 * 1024 + 1)
                if len(data) > 32 * 1024 * 1024:
                    raise ValueError("沙箱单个发送文件最多 32 MiB")
                return data
        finally:
            os.close(fd)

    def import_file(self, source: str) -> str:
        """仅供可信收件流程调用；写根目录的随机文件，模型路径不能触发此入口。"""
        import uuid

        self._check_maintenance()

        name = uuid.uuid4().hex + "_" + Path(source).name
        fd = os.open(self.root / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as out, open(source, "rb") as incoming:
            shutil.copyfileobj(incoming, out)
        return str(self.root / name)

    async def run(self, args: list[str]) -> str:
        self._check_maintenance()
        bwrap, prlimit = shutil.which("bwrap"), shutil.which("prlimit")
        if not bwrap or not prlimit or os.name != "posix":
            raise RuntimeError("独立沙箱不可用，未执行；需要 Linux Bubblewrap 与 prlimit")
        if not args or not all(isinstance(arg, str) and "\0" not in arg for arg in args):
            raise ValueError("args 必须是非空命令参数列表")
        timeout = max(1, min(600, int(self.cfg.get("private_sandbox_timeout_sec", 60))))
        memory = max(128, int(self.cfg.get("private_sandbox_memory_mb", 512))) * 1024 * 1024
        limit = max(1000, min(1000000, int(self.cfg.get("private_sandbox_output_chars", 20000))))
        command = [
            bwrap,
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/bin",
            "/bin",
            "--symlink",
            "usr/sbin",
            "/sbin",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--dir",
            "/etc",
            "--ro-bind-try",
            "/etc/ld.so.cache",
            "/etc/ld.so.cache",
            "--bind",
            str(self.root),
            "/workspace",
            "--chdir",
            "/workspace",
            "--setenv",
            "HOME",
            "/workspace",
            "--setenv",
            "PATH",
            "/usr/bin:/bin",
            "--setenv",
            "LANG",
            "C.UTF-8",
            prlimit,
            f"--as={memory}",
            f"--cpu={timeout}",
            "--nproc=64",
            "--nofile=128",
            "--fsize=33554432",
            "--",
            *args,
        ]
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )

        async def read(stream):
            output, size, truncated = [], 0, False
            while data := await stream.read(8192):
                if size < limit:
                    output.append(data[: limit - size])
                    size += len(output[-1])
                else:
                    truncated = True
            return b"".join(output).decode("utf-8", errors="replace") + (
                "\n[输出已截断]" if truncated else ""
            )

        async def collect():
            stdout, stderr, code = await asyncio.gather(
                read(proc.stdout), read(proc.stderr), proc.wait()
            )
            return (
                stdout
                + ("\n[stderr]\n" + stderr if stderr else "")
                + (f"\n[exit {code}]" if code else "")
            )

        try:
            return await asyncio.wait_for(collect(), timeout=timeout)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
            raise

    def tools(self, *, shell: bool = True, files: bool = True):
        from agno.tools import Function

        tools = []
        if shell:

            async def run_shell_command(args: list[str], tail: int = 100) -> str:
                result = await self.run(args)
                count = max(0, min(tail, 1000))
                return "\n".join(result.splitlines()[-count:]) if count else ""

            tools.append(Function.from_callable(run_shell_command))
        if files:

            async def read_file(file_name: str) -> str:
                path = str(self._relative(file_name))
                return await self.run(
                    [
                        "python3",
                        "-c",
                        "from pathlib import Path; import sys; print(Path(sys.argv[1]).read_text())",
                        path,
                    ]
                )

            async def save_file(contents: str, file_name: str) -> str:
                path = str(self._relative(file_name))
                return await self.run(
                    [
                        "python3",
                        "-c",
                        "from pathlib import Path; import sys; p=Path(sys.argv[1]); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(sys.argv[2]); print('/workspace/'+sys.argv[1])",
                        path,
                        contents,
                    ]
                )

            async def list_files(directory: str = ".") -> str:
                path = "." if directory in (".", "/workspace") else str(self._relative(directory))
                return await self.run(
                    [
                        "python3",
                        "-c",
                        "from pathlib import Path; import sys; print('\\n'.join(str(p) for p in list(Path(sys.argv[1]).iterdir())[:200]))",
                        path,
                    ]
                )

            tools.extend(Function.from_callable(fn) for fn in (read_file, save_file, list_files))
        return tools


def execution_instructions(cfg: dict, user_id: str, full_access: bool, group: bool) -> str:
    mode = private_permission(cfg, user_id) if not group else None
    if mode == "full" and full_access:
        return (
            "该真实 QQ 账户具有完整宿主机工具权限。按其明确请求执行命令、安装、文件操作与系统操作，"
            "应用不额外审查命令、不要求二次确认；不要自行添加命令黑名单。工作目录只是起始目录，并非文件访问边界。"
            "工具返回后再汇报实际结果，发送文件使用 [FILE:绝对路径|文件名]。"
        )
    if mode == "sandbox" and full_access:
        return (
            "该账户仅有自己的独立工作区 /workspace。命令与文件工具在无网络的隔离沙箱内运行，"
            "宿主机文件、其他账户工作区、环境凭据与后台管理功能不可访问。收到附件会复制进自己的工作区。"
            "仅从 /workspace 发送产物：[FILE:/workspace/文件名|文件名]；不要使用外部本地路径。"
        )
    if mode in {"chat", "deny"}:
        return "该账户仅允许聊天与只读资料检索，不执行命令、不写文件、不创建工作任务；可提供文字说明与代码示例。"
    return ""
