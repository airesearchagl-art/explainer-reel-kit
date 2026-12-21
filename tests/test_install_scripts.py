"""install.ps1・erkit.ps1 の静的な検査。

- ASCII だけ・BOM なし（Windows PowerShell 5.1 は BOM の無いファイルをシステムの文字コードで読む）
- 外部ソフトを入れない（winget は案内の文字列にだけ出る）・管理者の権限を求めない
- PowerShell の構文（pwsh か powershell があるときだけ。Windows の CI で動く）
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = [ROOT / "install.ps1", ROOT / "erkit.ps1"]


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_ascii_only(path):
    data = path.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf"), "BOM がある"
    bad = [(i + 1, ln) for i, ln in enumerate(data.splitlines()) if any(b > 0x7F for b in ln)]
    assert not bad, f"ASCII 以外の文字がある行: {bad[:3]}"


def test_install_does_not_install_external_software():
    text = (ROOT / "install.ps1").read_text(encoding="ascii")
    for no, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0]
        if "winget" in code:
            assert "Write-Note" in code or "Write-Warn" in code, f"{no}: winget を実行している: {line}"
    lowered = text.lower()
    assert "runas" not in lowered            # 管理者の権限で起動し直さない
    for word in ("Invoke-WebRequest", "Start-BitsTransfer", "msiexec"):
        assert word.lower() not in lowered, word


def test_install_steps_in_order():
    text = (ROOT / "install.ps1").read_text(encoding="ascii")
    order = ["1/5 Python", "2/5 Virtual environment", "3/5 Browser", "4/5 Config files", "5/5 erkit doctor"]
    pos = [text.index(s) for s in order]
    assert pos == sorted(pos)
    assert 'pip install -e ".[dev]"' in text
    assert "playwright install chromium" in text
    assert "--channel msedge" in text        # 失敗したら Edge を案内
    assert "Test-Path $dest" in text          # 設定は上書きしない


def test_erkit_ps1_passes_args_and_exit_code():
    text = (ROOT / "erkit.ps1").read_text(encoding="ascii")
    assert "& $python -m explainer_reel_kit @args" in text
    assert "exit $code" in text


def _code_lines(text: str) -> list[str]:
    """コメント（# の後ろ・<# #> の中）と、案内の文字列（Write-…）を除いた行。"""
    body = re.sub(r"<#.*?#>", "", text, flags=re.S)
    lines = []
    for ln in body.splitlines():
        code = ln.split("#", 1)[0]
        if re.search(r"Write-(Host|Note|Warn|Step)", code):
            continue
        lines.append(code)
    return lines


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_scripts_do_not_run_erkit_exe(path):
    """erkit.exe が起動できない PC でも動くよう、仮想環境の Python から -m explainer_reel_kit で呼ぶ。
    install.ps1 が erkit.exe に触れるのは、起動できるかの確かめ（--version）の 1 か所だけ。"""
    lines = _code_lines(path.read_text(encoding="ascii"))
    code = "\n".join(lines)
    uses = [ln.strip() for ln in lines if "erkit.exe" in ln]
    if path.name == "install.ps1":
        assert uses == ['$erkitExe = Join-Path $KitRoot ".venv\\Scripts\\erkit.exe"'], uses
        assert code.count("Test-ErkitExe $erkitExe") == 1
    else:
        assert uses == []
    assert re.search(r"&\s*\$(python|venvPy)\s+-m\s+explainer_reel_kit", code)


def test_erkit_ps1_never_reports_failure_as_success():
    """起動できなかったとき（例外・終了コードが無い）に 0 で終わらない。"""
    text = (ROOT / "erkit.ps1").read_text(encoding="ascii")
    code = "\n".join(_code_lines(text))
    # 前の終了コードを消してから呼ぶ（起動しなかったのに前の 0 を返さない）
    assert code.index("$global:LASTEXITCODE = $null") < code.index("-m explainer_reel_kit @args")
    # 例外は 1
    catch = code[code.index("} catch {") + len("} catch {"):]
    assert "exit 1" in catch.split("}", 1)[0]
    # 終了コードが無ければ 1
    assert re.search(r"if \(\$null -eq \$code\) \{[^}]*exit 1", code, re.S)
    # exit 0 を直接書かない（成功は Python の終了コードそのまま）
    assert not re.search(r"\bexit 0\b", code)


def test_install_doctor_uses_python_and_survives_failure():
    text = (ROOT / "install.ps1").read_text(encoding="ascii")
    step5 = text[text.index('Write-Step "5/5 erkit doctor"'):text.index('Write-Host "Done."')]
    assert "& $venvPy -m explainer_reel_kit doctor" in step5
    assert "$global:LASTEXITCODE = $null" in step5
    assert "} catch {" in step5
    assert "troubleshooting.md" in step5


def _powershell() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


@pytest.mark.skipif(_powershell() is None, reason="PowerShell が無い（Windows の CI で確かめる）")
@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_powershell_syntax(path):
    script = (
        "$errs = $null; $tokens = $null; "
        f"[void][System.Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$tokens, [ref]$errs); "
        "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Output $_.ToString() }; exit 1 } else { exit 0 }"
    )
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(_powershell() is None, reason="PowerShell が無い（Windows の CI で確かめる）")
def test_erkit_ps1_without_venv_says_install(tmp_path):
    """.venv が無い場所では、install.ps1 を案内して終了コード 2。"""
    copy = tmp_path / "erkit.ps1"
    shutil.copy(ROOT / "erkit.ps1", copy)
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", str(copy), "doctor"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 2
    assert "install.ps1" in r.stdout


@pytest.mark.skipif(_powershell() is None, reason="PowerShell が無い（Windows の CI で確かめる）")
def test_erkit_ps1_when_python_cannot_start(tmp_path):
    """.venv の python.exe が起動できない（中身が実行できないファイル）とき、終了コード 1 で、0 にならない。"""
    copy = tmp_path / "erkit.ps1"
    shutil.copy(ROOT / "erkit.ps1", copy)
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"not a program")
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", str(copy), "doctor"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "troubleshooting" in r.stdout


@pytest.mark.skipif(sys.platform != "win32" or _powershell() is None, reason="Windows だけ（ジャンクションを使う）")
def test_erkit_ps1_passes_exit_codes_without_erkit_exe(tmp_path):
    """erkit.exe を使わずに動き、終了コードをそのまま返す（0 と 1）。テストを動かしている Python（キットはその
    Python に入っている）へのジャンクションで .venv を作る。仮想環境の中で流すときは .venv を仮想環境のフォルダごと
    （pyvenv.cfg と Lib もそろう）、仮想環境の外では .venv\\Scripts を Python のフォルダにつなぐ。"""
    copy = tmp_path / "erkit.ps1"
    shutil.copy(ROOT / "erkit.ps1", copy)
    link = tmp_path / ".venv" / "Scripts"
    if sys.prefix != sys.base_prefix:
        # 仮想環境の中: pyvenv.cfg と Lib もそろうように、フォルダごとつなぐ
        junction, target = tmp_path / ".venv", Path(sys.prefix)
    else:
        (tmp_path / ".venv").mkdir()
        junction, target = link, Path(sys.executable).parent
    subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(target)],
                   check=True, capture_output=True)
    if not (link / "python.exe").exists():
        pytest.skip("テストの Python のフォルダに python.exe が無い")

    def run(*args):
        return subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-File", str(copy), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    ok = run("check", str(ROOT / "samples" / "u-value" / "u-value.storyboard.md"))
    assert ok.returncode == 0, ok.stdout + ok.stderr
    ng = run("check", str(tmp_path / "missing.storyboard.md"))
    assert ng.returncode == 1, ng.stdout + ng.stderr


# ---- erkit.exe が起動できない PC を見つけて知らせる（install.ps1 の最後）

def test_install_probes_erkit_exe_after_doctor():
    text = (ROOT / "install.ps1").read_text(encoding="ascii")
    code = "\n".join(_code_lines(text))
    assert "function Test-ErkitExe" in code
    i_doctor = code.index("-m explainer_reel_kit doctor")
    i_probe = code.index("Test-ErkitExe $erkitExe")
    assert i_doctor < i_probe  # doctor の後に試す
    assert "--version" in code[code.index("function Test-ErkitExe"):]
    # 名指しの案内（ASCII）
    assert "This PC cannot start erkit.exe" in text
    assert "replace erkit with .\\erkit.ps1" in text
    # 案内を出しても止めない: 終わりは exit 0 のまま、$erkitOk で exit を変えない
    tail = code[i_probe:]
    assert re.findall(r"\bexit\s+\S+", tail) == ["exit 0"]


def test_install_check_only_skips_steps_1_to_4():
    text = (ROOT / "install.ps1").read_text(encoding="ascii")
    code = "\n".join(_code_lines(text))
    assert "[switch]$CheckOnly" in code
    assert text.index("if ($CheckOnly) {") < text.index("# ---- 1. Python")
    # 1〜4 は else の中、5 はその外
    body = text[text.index("if ($CheckOnly) {"):text.index("# ---- 5. Doctor")]
    for step in ("# ---- 1. Python", "# ---- 2. .venv", "# ---- 3. Browser", "# ---- 4. Config"):
        assert step in body, step


def _run_install_check_only(tmp_path, erkit_exe: bytes | Path | None):
    """一時フォルダに install.ps1 を置き、-CheckOnly -SkipDoctor で erkit.exe の確かめだけを流す。"""
    shutil.copy(ROOT / "install.ps1", tmp_path / "install.ps1")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = \"x\"\n", encoding="utf-8")
    scripts = tmp_path / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"not used with -SkipDoctor")
    if isinstance(erkit_exe, Path):
        shutil.copy(erkit_exe, scripts / "erkit.exe")
    elif erkit_exe is not None:
        (scripts / "erkit.exe").write_bytes(erkit_exe)
    return subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                           "-File", str(tmp_path / "install.ps1"), "-CheckOnly", "-SkipDoctor"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


@pytest.mark.skipif(sys.platform != "win32" or _powershell() is None, reason="Windows だけ")
@pytest.mark.parametrize("case", ["cannot-start", "missing"])
def test_install_names_blocked_erkit_exe(tmp_path, case):
    r = _run_install_check_only(tmp_path, b"not a program" if case == "cannot-start" else None)
    assert r.returncode == 0, r.stdout + r.stderr          # 終了コードは今までと同じ
    assert "This PC cannot start erkit.exe" in r.stdout
    assert ".\\erkit.ps1 doctor" in r.stdout
    assert "Done." in r.stdout                              # 最後まで流れる


@pytest.mark.skipif(sys.platform != "win32" or _powershell() is None, reason="Windows だけ")
def test_install_quiet_when_erkit_exe_starts(tmp_path):
    """起動できる erkit.exe（テストを動かしている Python の起動用の exe の写し）では、案内を出さない。"""
    found = shutil.which("erkit")
    if not found or not found.lower().endswith(".exe"):
        pytest.skip("テストの環境に erkit.exe が無い")
    r = _run_install_check_only(tmp_path, Path(found))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "This PC cannot start erkit.exe" not in r.stdout
    assert "erkit.exe starts on this PC" in r.stdout
