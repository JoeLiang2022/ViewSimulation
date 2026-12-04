# ruff: noqa
# flake8: noqa
# pylint: skip-file
"""desktop-vs6mb6k 的 Home123 CI：依 .supervisor/ci.toml 依序執行驗收步驟。

home_ci 模板版本 10。由總管 AI 建立，與總管 CI 讀同一份定義：
[tools]、[env]、[[steps]]（name、run，可選 dir、env）。
任何一步失敗就停並回傳失敗；總管會改由總管 CI 重新判定。
這個檔會被 repo 自己的 lint 掃到，所以每行都短於 80 字元。
"""
import json
import os
import shutil
import subprocess
import sys
import tomllib

DEFINITION = os.path.join(".supervisor", "ci.toml")


def bash(windows=None):
    """ci.toml 的步驟是 bash 腳本。

    Windows 要用 Git Bash；System32 的 bash.exe 是 WSL，
    沒裝發行版就直接失敗。
    """
    if not (os.name == "nt" if windows is None else windows):
        return "bash"
    candidates = []
    git = shutil.which("git")
    if git:  # Git/cmd/git.exe -> Git/bin/bash.exe
        root = os.path.dirname(os.path.dirname(git))
        candidates.append(os.path.join(root, "bin", "bash.exe"))
        candidates.append(os.path.join(root, "usr", "bin", "bash.exe"))
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(key, "")
        if base:
            candidates.append(os.path.join(base, "Git", "bin", "bash.exe"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    raise SystemExit("找不到 Git Bash；不使用 System32 的 WSL bash")


def load():
    with open(DEFINITION, "rb") as stream:
        data = tomllib.load(stream)
    if not data.get("steps"):
        raise SystemExit(f"{DEFINITION} 沒有任何 [[steps]]")
    return data


def python_env(version, env):
    """一律用 uv 建 ci.toml 要的版本的 venv（含 pip）。

    不寫登錄檔（setup-python 在 runner 帳號下會失敗）；
    uv 自己的 Python 不准 pip 安裝（externally managed），
    步驟裡的 python3 -m pip 要裝在 venv 裡（模板版本 9）。
    """
    info = sys.version_info
    current = f"{info.major}.{info.minor}"
    version = str(version or current)
    temp = os.environ.get("RUNNER_TEMP") or os.getcwd()
    venv = os.path.join(temp, f"home-ci-py{version}")
    if version == current:  # 同版本：標準庫 venv，離線也能建（含 pip）
        subprocess.check_call([sys.executable, "-m", "venv", venv])
    else:
        uv = shutil.which("uv")
        if uv:
            command = [uv]
        else:
            py = sys.executable
            subprocess.check_call(
                [py, "-m", "pip", "install", "-q", "uv"])
            command = [py, "-m", "uv"]
        try:
            subprocess.check_call(
                command + ["venv", "--seed", "--python", version, venv])
        except (OSError, subprocess.CalledProcessError) as error:
            # 這行給總管看：環境問題（網路、憑證），不是 repo 的錯
            print(f"home_ci 環境準備失敗：Python {version}：{error}",
                  flush=True)
            raise SystemExit(3)
    windows = os.name == "nt"
    scripts = os.path.join(venv, "Scripts" if windows else "bin")
    if windows:  # Windows 的 venv 只有 python.exe，步驟寫 python3
        for name, text in (("python3", 'exec python "$@"\n'),
                           ("python3.cmd", "@python %*\n")):
            target = os.path.join(scripts, name)
            if not os.path.exists(target):
                with open(target, "w", newline="\n") as out:
                    out.write(text)
    path = scripts + os.pathsep + env.get("PATH", "")
    return {**env, "VIRTUAL_ENV": venv, "PATH": path}


def pnpm_spec():
    """package.json 的 packageManager 寫了 pnpm 版本就用它。"""
    try:
        with open("package.json", encoding="utf-8") as stream:
            wanted = json.load(stream).get("packageManager") or ""
    except (OSError, ValueError, AttributeError):
        wanted = ""
    if wanted.startswith("pnpm@"):
        return wanted.split("+", 1)[0]
    return "pnpm@10"


def pnpm_shim(env, shell):
    """沒有 pnpm：放一個轉給 npx 的替身到 PATH 最前面。

    不做 npm install -g：runner 帳號的 npm 全域目錄
    不在 PATH 上，裝了也找不到（模板版本 9）。
    """
    probe = subprocess.call(
        [shell, "-c", "command -v pnpm"], env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if probe == 0 or not shutil.which("npx", path=env.get("PATH")):
        return env
    spec = pnpm_spec()
    temp = os.environ.get("RUNNER_TEMP") or os.getcwd()
    folder = os.path.join(temp, "pnpm-shim")
    os.makedirs(folder, exist_ok=True)
    script = os.path.join(folder, "pnpm")
    with open(script, "w", encoding="utf-8", newline="\n") as out:
        out.write(f'#!/usr/bin/env bash\nexec npx --yes {spec} "$@"\n')
    os.chmod(script, 0o755)
    with open(script + ".cmd", "w", encoding="utf-8") as out:
        out.write(f"@npx --yes {spec} %*\n")
    print(f"沒有 pnpm：改用 npx {spec}", flush=True)
    path = folder + os.pathsep + env.get("PATH", "")
    return {**env, "PATH": path}


def strings(table):
    return {k: str(v) for k, v in (table or {}).items()}


def write_tools(tools):
    lines = [f"python={tools.get('python') or '3.12'}",
             f"node={tools.get('node') or ''}"]
    text = "\n".join(lines) + "\n"
    if "--output" in sys.argv:
        # 直接附加到 GITHUB_OUTPUT（PowerShell 轉向會加 BOM）
        target = sys.argv[sys.argv.index("--output") + 1]
        with open(target, "a", encoding="utf-8") as stream:
            stream.write(text)
    else:
        sys.stdout.write(text)
    return 0


def main():
    data = load()
    tools = data.get("tools") or {}
    if "--tools" in sys.argv:
        return write_tools(tools)
    shell = bash()
    base = {**os.environ, **strings(data.get("env"))}
    base = python_env(tools.get("python"), base)
    base = pnpm_shim(base, shell)
    for index, step in enumerate(data["steps"], 1):
        name = step.get("name") or f"step {index}"
        env = {**base, **strings(step.get("env"))}
        cwd = os.getcwd()
        if step.get("dir"):
            cwd = os.path.join(cwd, step["dir"])
        print(f"::group::{name}", flush=True)
        command = [shell, "-eo", "pipefail", "-c", step.get("run") or ""]
        code = subprocess.call(command, cwd=cwd, env=env)
        print("::endgroup::", flush=True)
        if code:
            print(f"::error::驗收步驟「{name}」失敗（exit {code}）",
                  flush=True)
            return code
    print("全部驗收步驟通過", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
