#!/usr/bin/env python3
"""
Zero-Reqable Capture & Extract Launcher (powered by mitmproxy).

Features:
  1. --install-cert : Generates & installs the mitmproxy HTTPS root certificate.
  2. Live capture   : Starts local mitmdump proxy (with optional Windows --auto-proxy),
                      shows real-time Kuaituantuan review counts, and automatically
                      runs har_extract.py to download all assets on stop.
  3. --auto-scroll  : Optional Windows hands-free mouse-wheel scroller with human-like
                      randomized intervals, top-left corner failsafe, and automatic
                      stop when all reviews are loaded or traffic goes idle.
"""

import argparse
import ctypes
import datetime
import json
import platform
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ADDON_PATH = SCRIPT_DIR / "mitm_addon.py"
EXTRACTOR_PATH = SCRIPT_DIR / "har_extract.py"


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def get_cursor_pos() -> tuple[int, int]:
    pt = _POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def scroll_down_windows(notches: int = 3) -> None:
    """Send gentle downward mouse wheel scroll events at current cursor position."""
    MOUSEEVENTF_WHEEL = 0x0800
    WHEEL_DELTA = 120
    for _ in range(notches):
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, -WHEEL_DELTA, 0)
        time.sleep(random.uniform(0.05, 0.12))


def find_mitmdump() -> str:
    exe = shutil.which("mitmdump")
    if exe:
        return exe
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
            wininet.InternetSetOptionW(0, 39, 0, 0)
            wininet.InternetSetOptionW(0, 37, 0, 0)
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


def read_status(status_path: Path) -> dict:
    if not status_path.exists():
        return {}
    try:
        return json.loads(status_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def run_auto_scroll_loop(
    proc: subprocess.Popen,
    status_path: Path,
    mode: str,
    interval: float,
    idle_timeout: float,
) -> None:
    if platform.system() != "Windows":
        print("[WARN] --auto-scroll 目前仅支持 Windows，已切换为手动滑动模式（按 Ctrl+C 结束）。")
        proc.wait()
        return

    print("\n[自动滚动已启用]")
    print("  1. 请在 6 秒内打开目标小程序/晒单页，并将鼠标指针停留在内容区域内。")
    print("  2. 滚动期间请勿移动鼠标；随时把鼠标移至【屏幕左上角】或按【Ctrl+C】可立即中止。")
    for sec in range(6, 0, -1):
        print(f"  倒计时 {sec} 秒...", flush=True)
        time.sleep(1)

    print("[自动滚动] 开始拟人节奏向下滚动...", flush=True)
    started_at = time.time()

    while proc.poll() is None:
        # Failsafe: moving cursor to top-left corner stops scrolling immediately
        x, y = get_cursor_pos()
        if x < 20 and y < 20:
            print("\n[手动中止] 检测到鼠标移至屏幕左上角，停止自动滚动。", flush=True)
            break

        # Perform human-like scroll burst
        scroll_down_windows(notches=random.randint(3, 5))

        # Wait with randomized jitter
        wait_sec = max(0.4, interval * random.uniform(0.75, 1.35))
        end_sleep = time.time() + wait_sec
        while time.time() < end_sleep:
            x, y = get_cursor_pos()
            if x < 20 and y < 20:
                print("\n[手动中止] 检测到鼠标移至屏幕左上角，停止自动滚动。", flush=True)
                return
            time.sleep(0.15)

        # Check capture status for auto-stop
        st = read_status(status_path)
        if not st:
            continue

        if mode == "ktt":
            has_more = st.get("ktt_has_more")
            captured = st.get("ktt_captured") or 0
            total = st.get("ktt_total")
            if has_more is False and captured > 0:
                print(f"\n[自动停止] 检测到 has_more=false，已加载全部 {captured} 条晒单！", flush=True)
                break
            if total and captured >= total:
                print(f"\n[自动停止] 已捕获 {captured}/{total} 条晒单，全部完成！", flush=True)
                break

        last_ts = st.get("last_activity_ts") or started_at
        if (st.get("total_entries") or 0) > 0 and (time.time() - last_ts) >= idle_timeout:
            print(
                f"\n[自动停止] 连续 {int(idle_timeout)} 秒无新请求到达，判定已滚动到底部！",
                flush=True,
            )
            break


def stop_mitmdump(proc: subprocess.Popen, stop_path: Path) -> None:
    if proc.poll() is not None:
        return
    try:
        stop_path.write_text("stop", encoding="utf-8")
    except Exception:
        pass
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def run_capture(args: argparse.Namespace) -> None:
    mitmdump = find_mitmdump()
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    har_path = out_dir / f"captured_{ts}.har"
    status_path = out_dir / f".status_{ts}.json"
    stop_path = out_dir / f".stop_{ts}.flag"

    cmd = [
        mitmdump,
        "-q",
        "-p",
        str(args.port),
        "-s",
        str(ADDON_PATH),
        "--set",
        f"har_out={har_path}",
        "--set",
        f"status_file={status_path}",
        "--set",
        f"stop_file={stop_path}",
    ]

    print("=" * 60)
    print(f"启动本地抓包代理: 127.0.0.1:{args.port}")
    if not args.auto_proxy:
        print(f"请将系统/微信代理设置为 127.0.0.1:{args.port}（或加 --auto-proxy 自动接管）")
    if not args.auto_scroll:
        print("现在请在电脑版微信/浏览器里打开目标页面并滑完所有内容。")
        print("刷完后，回到本窗口按 【Ctrl + C】 自动停止抓包并开始批量下载！")
    print("=" * 60)

    with WindowsSystemProxy(args.port, enabled=args.auto_proxy):
        proc = subprocess.Popen(cmd)
        try:
            if args.auto_scroll:
                run_auto_scroll_loop(
                    proc=proc,
                    status_path=status_path,
                    mode=args.mode,
                    interval=args.scroll_interval,
                    idle_timeout=args.idle_timeout,
                )
            else:
                proc.wait()
        except KeyboardInterrupt:
            print("\n收到 Ctrl+C，正在停止抓包并写入 HAR...")
        finally:
            stop_mitmdump(proc, stop_path)
            status_path.unlink(missing_ok=True)
            stop_path.unlink(missing_ok=True)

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
        choices=["ktt", "xhs", "media", "json", "inspect", "har-only"],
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
    parser.add_argument(
        "--auto-scroll",
        action="store_true",
        help="Windows only: automatically scroll down until all reviews load or traffic goes idle",
    )
    parser.add_argument(
        "--scroll-interval",
        type=float,
        default=1.2,
        help="Base seconds between auto-scroll bursts (default: 1.2)",
    )
    parser.add_argument(
        "--idle-timeout",
        type=float,
        default=18.0,
        help="Seconds with no new data before auto-scroll stops (default: 18)",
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
