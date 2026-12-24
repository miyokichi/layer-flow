"""First-run installer and local launcher. Requires only Python 3.11+ to start."""

import argparse
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
REQUIREMENTS = ROOT / "requirements.txt"


def install():
    python = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        print("LayerFlow 専用の Python 環境を作成しています…", flush=True)
        venv.EnvBuilder(with_pip=True).create(ENV)
    marker = ENV / ".layerflow-installed"
    checksum = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    if not marker.is_file() or marker.read_text("ascii").strip() != checksum:
        print("必要なライブラリを準備しています。初回のみ数分かかる場合があります。", flush=True)
        flags = []
        if (ROOT / "wheels").is_dir():
            flags = ["--no-index", "--find-links", str(ROOT / "wheels")]
        subprocess.run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                *flags,
                "-r",
                str(REQUIREMENTS),
            ],
            check=True,
        )
        subprocess.run([str(python), "-m", "pip", "check"], check=True)
        marker.write_text(checksum, encoding="ascii")
    return python


def main():
    if sys.version_info < (3, 11):  # noqa: UP036 - checks the system interpreter, before loading the app
        print("Python 3.11 以降が必要です。Python を更新してから再度起動してください。")
        return 2
    parser = argparse.ArgumentParser(description="LayerFlow の初期設定と起動")
    parser.add_argument("--demo", action="store_true", help="サンプル用の別フォルダで起動")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--install-only", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    try:
        python = install()
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"初期設定が完了しませんでした。Python、通信環境、書き込み権限を確認してください。\n{exc}")
        return 1
    if args.install_only:
        print("準備ができました。")
        return 0
    command = "demo" if args.demo else "serve"
    home = ROOT / ("demo-data" if args.demo else "data")
    print(
        f"保存場所　{home}\nブラウザ　http://127.0.0.1:{args.port}\n終了するときは Ctrl+C を押してください。",
        flush=True,
    )
    cmd = [str(python), str(ROOT / "start.py"), "--home", str(home), command, "--port", str(args.port)]
    if not args.no_open:
        cmd.append("--open")
    try:
        return subprocess.call(cmd)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
