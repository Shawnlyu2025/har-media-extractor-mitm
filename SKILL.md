---
name: har-media-extractor-mitm
description: >-
  Zero-Reqable (pure Python + mitmproxy) traffic capture and media/data extractor.
  Automatically launches a local HTTPS proxy, captures WeChat Mini Program / app / web
  traffic in real time (with live Kuaituantuan review progress), and downloads images,
  videos, comments, and structured CSV/JSON on exit without needing Reqable, Charles, or
  Fiddler. Supports Kuaituantuan (快团团), Xiaohongshu (小红书 收藏夹/笔记/图片/视频/评论),
  and general media/JSON extraction.
---

# HAR Media & Data Extractor (Zero-Reqable / mitmproxy Edition)

All-in-one Python capture + extraction workflow powered by `mitmproxy`. No Reqable, Fiddler, or Charles GUI required.

## Prerequisites
1. Python 3.9+ and `pip install -r "<skill_dir>/requirements.txt"` (`mitmproxy>=10.0.0`).
2. One-time HTTPS root certificate trust:
   ```bash
   python "<skill_dir>/scripts/mitm_capture.py" --install-cert
   ```

## Workflow

### Option A: Live Capture & Auto-Extract (No GUI Proxy Needed)
1. Start the capture proxy (on Windows, add `--auto-proxy` to auto-configure/restore system proxy, and `--auto-scroll` to scroll hands-free until all reviews finish loading):
   ```bash
   # Kuaituantuan reviews & main feed (hands-free auto-scroll on Windows)
   python "<skill_dir>/scripts/mitm_capture.py" --mode ktt --out "./output" --auto-proxy --auto-scroll

   # Xiaohongshu boards, notes, images, videos & comments
   python "<skill_dir>/scripts/mitm_capture.py" --mode xhs --out "./output" --auto-proxy

   # Any other Mini Program / App / Website media
   python "<skill_dir>/scripts/mitm_capture.py" --mode media --out "./output" --min-kb 10 --auto-proxy --auto-scroll

   # Dump raw JSON APIs for custom Excel/CSV conversion
   python "<skill_dir>/scripts/mitm_capture.py" --mode json --out "./output" --auto-proxy
   ```
2. Ask the user to open the target Mini Program / page in desktop WeChat (or browser). With `--auto-scroll`, the user places the cursor inside the page during the 6-second countdown and can abort anytime by moving the cursor to the top-left corner or pressing `Ctrl + C`.
3. When all data finishes loading (`has_more=false` or idle timeout) or the user presses `Ctrl + C`:
   * Windows system proxy is automatically restored.
   * `har_extract.py` automatically runs to download all media and generate `晒单汇总.csv` + `晒单文案汇总.txt`.
   * The temporary `.har` file is deleted automatically for privacy (pass `--keep-har` to keep it).

### Option B: Parse an Existing `.har` File Directly
```bash
python "<skill_dir>/scripts/har_extract.py" inspect "<file.har>"
python "<skill_dir>/scripts/har_extract.py" ktt "<file.har>" "<output_dir>"
python "<skill_dir>/scripts/har_extract.py" xhs "<file.har>" "<output_dir>"
python "<skill_dir>/scripts/har_extract.py" media "<file.har>" "<output_dir>" --min-kb 10
python "<skill_dir>/scripts/har_extract.py" json "<file.har>" "<output_dir>"
```

## Notes
* If the user is running Clash / V2Ray / VPN in TUN or system-proxy mode, remind them to pause it during capture to avoid port/proxy conflicts.
* Always respect copyright, platform terms, and buyer privacy.
