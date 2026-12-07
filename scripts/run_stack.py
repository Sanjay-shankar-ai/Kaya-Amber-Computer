"""Single-command cross-platform launcher for Amber Computer (Unified FastMCP Server 8100 + Next.js 3000)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _python_exe() -> str:
    venv_win = ROOT / ".venv" / "Scripts" / "python.exe"
    if venv_win.exists():
        return str(venv_win)
    venv_nix = ROOT / ".venv" / "bin" / "python"
    if venv_nix.exists():
        return str(venv_nix)
    return sys.executable


def build_commands(
    *,
    mcp_port: int = 8100,
    ui_port: int = 3000,
) -> list[tuple[str, list[str], Path]]:
    """Build deterministic launch commands for the 2-process Amber Computer stack."""
    py = _python_exe()
    npm = shutil.which("npm") or "npm"
    return [
        ("mcp-gateway", [py, "-u", "-m", "src.mcp_gateway", "--transport", "http", "--host", "127.0.0.1", "--port", str(mcp_port)], ROOT),
        ("nextjs-frontend", [npm, "--prefix", "frontend", "run", "start", "--", "-p", str(ui_port)], ROOT),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Amber Computer unified 2-port stack (FastMCP 8100 + Next.js 3000).")
    parser.add_argument("--mcp-port", type=int, default=8100)
    parser.add_argument("--ui-port", type=int, default=3000)
    parser.add_argument("--dry-run", action="store_true", help="Print resolved commands and exit without spawning.")
    args = parser.parse_args(argv)

    cmds = build_commands(mcp_port=args.mcp_port, ui_port=args.ui_port)
    if args.dry_run:
        for name, cmd, cwd in cmds:
            print(f"{name} ({cwd}): {' '.join(cmd)}")
        return 0

    procs: list[subprocess.Popen] = []
    print(f"Starting Amber Computer stack (ports {args.mcp_port}, {args.ui_port})...")
    try:
        for name, cmd, cwd in cmds:
            print(f"  -> {name}: {' '.join(cmd)}")
            procs.append(subprocess.Popen(cmd, cwd=str(cwd)))
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
        for name, p in zip([c[0] for c in cmds], procs):
            if p.poll() is not None:
                print(f"Process '{name}' exited with code {p.returncode}")
                return p.returncode or 1
    except KeyboardInterrupt:
        print("\nStopping Amber Computer stack...")
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
