"""表示したコマンドを、利用者と同じように本物のシェルへ貼る（Windows は PowerShell、ほかは sh）。"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

ECHO = "import json,sys; print('ARGV' + json.dumps(sys.argv[1:]))"


def run_pasted(command: str, *program: str | Path, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """command の先頭の ``erkit`` を program に替えて、本物のシェルで動かす（引数の囲み方は変えない）。"""
    assert command.startswith("erkit ")
    rest = command[len("erkit "):]
    if sys.platform == "win32":
        head = "& " + " ".join("'" + str(p).replace("'", "''") + "'" for p in program)
        script = ("$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false\n"
                  f"{head} {rest}\nexit $LASTEXITCODE")
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
    else:
        import shlex

        argv = ["sh", "-c", f"{shlex.join(map(str, program))} {rest}"]
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                          stdin=subprocess.DEVNULL, cwd=cwd)


def pasted_args(command: str, tmp_path: Path) -> list[str]:
    """command を本物のシェルに貼ったとき、erkit に渡る引数。"""
    echo = tmp_path / "echo_args.py"
    echo.write_text(ECHO, encoding="utf-8")
    res = run_pasted(command, sys.executable, echo)
    line = next((x for x in res.stdout.splitlines() if x.startswith("ARGV")), None)
    assert res.returncode == 0 and line, res.stdout + res.stderr
    return json.loads(line[4:])
