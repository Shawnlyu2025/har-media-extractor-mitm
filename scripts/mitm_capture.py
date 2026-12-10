#!/usr/bin/env python3
"""
Zero-Reqable Capture & Extract Launcher (powered by mitmproxy).

Features:
  1. --install-cert : Generates & installs the mitmproxy HTTPS root certificate.
  2. Live capture   : Starts local mitmdump proxy (with optional Windows --auto-proxy),
                      shows real-time Kuaituantuan review counts, and on Ctrl+C
                      automatically runs har_extract.py to download all assets.
"""

import argparse
import ctypes
import datetime
import platform
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ADDON_PATH = SCRIPT_DIR / "mitm_addon.py"
EXTRACTOR_PATH = SCRIPT_DIR / "har_extract.py"


def find_mitmdump() -> str:
    exe = shutil.which("mitmdump")
    if exe:
        return exe
    # Fallback: check same Scripts/bin directory as current Python interpreter
    py_dir = Path(sys.executable).parent
    for cand in (py_dir / "mitmdump.exe", py_dir / "Scripts" / "mitmdump.exe", py_dir / "mitmdump"):
        if cand.exists():
            return str(cand)
    print(
        "[ERROR] 未找到 mitmdump。请先安装依赖：pip install -r requirements.txt",
        file=sys.stderr,
    )
    sys.exit(1)


def install_cert() -> None:
    mitmdump = find_mitmdump()
    cert_dir = Path.home() / ".mitmproxy"
    cer_path = cert_dir / "mitmproxy-ca-cert.cer"
    pem_path = cert_dir / "mitmproxy-ca-cert.pem"

    if not cer_path.exists() and not pem_path.exists():
        print("[1/2] 首次初始化 mitmproxy 证书目录...")
        proc = subprocess.Popen(
            [mitmdump, "-q", "-p", "0"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            if cer_path.exists() or pem_path.exists():
                break
            time.sleep(0.2)
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    target_cert = cer_path if cer_path.exists() else pem_path
    if not target_cert.exists():
        print("[ERROR] 未能生成证书，请手动运行一次 `mitmdump` 后重试。", file=sys.stderr)
        sys.exit(1)

    sys_name = platform.system()
    print(f"[2/2] 证书路径: {target_cert}")
    if sys_name == "Windows":
        print("正在调用 Windows 证书工具安装到「当前用户 - 受信任的根证书颁发机构」（弹窗请点“是”）...")
        rc = subprocess.call(["certutil", "-user", "-addstore", "Root", str(target_cert)])
        if rc == 0:
            print("[OK] 根证书安装成功！")
        else:
            print(f"[WARN] certutil 返回 {rc}，请手动双击证书文件安装：{target_cert}")
    elif sys_name == "Darwin":
        print("macOS 请执行以下命令信任根证书（需要输入开机密码）：")
        print(
            f'  sudo security add-trusted-cert -d -p ssl -p basic -k /Library/Keychains/System.keychain "{target_cert}"'
        )
    else:
        print(f"Linux 请将该证书添加到系统信任列表：{target_cert}")


class WindowsSystemProxy:
    """Safely sets and restores Windows HKCU system proxy settings."""

    REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"

    def __init__(self, port: int, enabled: bool) -> None:
        self.port = port
        self.enabled = enabled and platform.system() == "Windows"
        self._orig_enable = None
        self._orig_server = None

    def _notify_wininet(self) -> None:
        try:
            wininet = ctypes.windll.Wininet
            wininet.InternetSetOptionW(0, 39, 0, 0)  # INTERNET_OPTION_SETTINGS_CHANGED
            wininet.InternetSetOptionW(0, 37, 0, 0)  # INTERNET_OPTION_REFRESH
        except Exception:
            pass

    def __enter__(self):
        if not self.enabled:
            return self
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            try:
                self._orig_enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
            except FileNotFoundError:
                self._orig_enable = 0
            try:
                self._orig_server, _ = winreg.QueryValueEx(key, "ProxyServer")
            except FileNotFoundError:
                self._orig_server = ""

            winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, f"127.0.0.1:{self.port}")
        self._notify_wininet()
        print(f"[代理已开启] Windows 系统代理已自动指向 127.0.0.1:{self.port}（退出时自动还原）")
        return self

    def __exit__(self, exc_type, exc, tb):
        if not self.enabled:
            return
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH, 0, winreg.KEY_WRITE) as key:
                winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, int(self._orig_enable or 0))
                if self._orig_server:
                    winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, self._orig_server)
            self._notify_wininet()
            print("[代理已还原] Windows 系统代理已恢复为原设置。")
        except Exception as e:
            print(f"[WARN] 还原系统代理失败，请在 Windows 设置中手动关闭代理：{e}")


def run_capture(args: argparse.Namespace) -> None:
    mitmdump = find_mitmdump()
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    har_path = out_dir / f"captured_{ts}.har"

    cmd = [
        mitmdump,
        "-q",
        "-p",
        str(args.port),
        "-s",
        str(ADDON_PATH),
        "--set",
        f"har_out={har_path}",
    ]

    print("=" * 60)
    print(f"启动本地抓包代理: 127.0.0.1:{args.port}")
    if not args.auto_proxy:
        print(f"请将系统/微信代理设置为 127.0.0.1:{args.port}（或加 --auto-proxy 自动接管）")
    print("现在请在电脑版微信/浏览器里打开目标页面并滑完所有内容。")
    print("刷完后，回到本窗口按 【Ctrl + C】 自动停止抓包并开始批量下载！")
    print("=" * 60)

    with WindowsSystemProxy(args.port, enabled=args.auto_proxy):
        proc = subprocess.Popen(cmd)
        try:
            proc.wait()
        except KeyboardInterrupt:
            print("\n正在停止抓包并写入 HAR...")
            if platform.system() == "Windows":
                proc.send_signal(signal.CTRL_C_EVENT)
            else:
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=3)

    if not har_path.exists():
        print("[WARN] 未生成 HAR 文件，可能未捕获到任何数据。")
        return

    if args.mode == "har-only":
        print(f"[完成] 仅保存 HAR 文件: {har_path}")
        return

    print(f"\n开始自动解析并下载（模式: {args.mode}）...")
    extract_cmd = [sys.executable, str(EXTRACTOR_PATH), args.mode, str(har_path), str(out_dir)]
    if args.mode == "media":
        extract_cmd.extend(["--min-kb", str(args.min_kb)])
        if args.domain:
            extract_cmd.extend(["--domain", args.domain])
    elif args.mode == "json" and args.filter:
        extract_cmd.extend(["--filter", args.filter])

    subprocess.call(extract_cmd)

    if not args.keep_har:
        har_path.unlink(missing_ok=True)
        print("[隐私清理] 已自动删除临时 .har 文件（如需保留请加 --keep-har）。")


def main() -> None:
    parser = argparse.ArgumentParser(description="Zero-Reqable mitmproxy Capture & Extract Tool")
    parser.add_argument(
        "--install-cert",
        action="store_true",
        help="Generate and install mitmproxy HTTPS root certificate",
    )
    parser.add_argument(
        "--mode",
        choices=["ktt", "media", "json", "inspect", "har-only"],
        default="ktt",
        help="Extraction mode after capture (default: ktt)",
    )
    parser.add_argument(
        "--out",
        default="./output",
        help="Output directory for downloaded assets (default: ./output)",
    )
    parser.add_argument("--port", type=int, default=8899, help="Local proxy port (default: 8899)")
    parser.add_argument(
        "--auto-proxy",
        action="store_true",
        help="Windows only: automatically set and restore system proxy",
    )
    parser.add_argument("--keep-har", action="store_true", help="Keep temporary .har file after extraction")
    parser.add_argument("--min-kb", type=int, default=10, help="For media mode: min file size in KB")
    parser.add_argument("--domain", default="", help="For media mode: domain substring filter")
    parser.add_argument("--filter", default="", help="For json mode: URL substring filter")

    args = parser.parse_args()
    if args.install_cert:
        install_cert()
    else:
        run_capture(args)


if __name__ == "__main__":
    main()
