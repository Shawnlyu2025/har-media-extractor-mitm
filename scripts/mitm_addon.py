"""
mitmproxy addon: live Kuaituantuan progress monitor, status reporter,
clean stop-file shutdown, and lightweight HAR 1.2 recorder.

Loaded by mitmdump via:
  mitmdump -q -p 8899 -s scripts/mitm_addon.py \
      --set har_out=capture.har \
      --set status_file=status.json \
      --set stop_file=stop.flag
"""

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from mitmproxy import ctx, http


class HarRecorderAddon:
    def __init__(self) -> None:
        self.entries: list[dict] = []
        self.ktt_comment_ids: set[str] = set()
        self.ktt_total: int | None = None
        self.ktt_has_more: bool | None = None
        self.ktt_feed_captured: bool = False
        self.last_activity_ts: float = time.time()
        self._watcher_started: bool = False

    def load(self, loader) -> None:
        loader.add_option(
            name="har_out",
            typespec=str,
            default="captured.har",
            help="Output path for the recorded HAR 1.2 file.",
        )
        loader.add_option(
            name="status_file",
            typespec=str,
            default="",
            help="Optional JSON file path to report live capture progress.",
        )
        loader.add_option(
            name="stop_file",
            typespec=str,
            default="",
            help="Optional sentinel file path; when created, triggers clean shutdown.",
        )

    def running(self) -> None:
        if self._watcher_started:
            return
        self._watcher_started = True
        stop_file = (ctx.options.stop_file or "").strip()
        if stop_file:
            t = threading.Thread(target=self._watch_stop_file, args=(Path(stop_file),), daemon=True)
            t.start()

    def _watch_stop_file(self, stop_path: Path) -> None:
        while True:
            if stop_path.exists():
                ctx.master.shutdown()
                return
            time.sleep(0.25)

    def _write_status(self) -> None:
        sf = (ctx.options.status_file or "").strip()
        if not sf:
            return
        payload = {
            "total_entries": len(self.entries),
            "ktt_captured": len(self.ktt_comment_ids),
            "ktt_total": self.ktt_total,
            "ktt_has_more": self.ktt_has_more,
            "last_activity_ts": self.last_activity_ts,
        }
        try:
            p = Path(sf)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(p)
        except Exception:
            pass

    def response(self, flow: http.HTTPFlow) -> None:
        if not flow.response:
            return

        url = flow.request.pretty_url
        mime = (flow.response.headers.get("content-type") or "").split(";")[0].strip().lower()
        status = flow.response.status_code

        text_body = ""
        if "json" in mime or "text/" in mime or "javascript" in mime:
            try:
                text_body = flow.response.get_text(strict=False) or ""
            except Exception:
                text_body = ""

        if not (text_body or mime.startswith("image/") or mime.startswith("video/")):
            return

        self.entries.append(
            {
                "startedDateTime": datetime.now(timezone.utc).isoformat(),
                "request": {
                    "method": flow.request.method,
                    "url": url,
                },
                "response": {
                    "status": status,
                    "content": {
                        "mimeType": mime,
                        "text": text_body,
                    },
                },
            }
        )
        self.last_activity_ts = time.time()

        # Live progress for Kuaituantuan
        if "query_single_feed" in url and text_body and not self.ktt_feed_captured:
            try:
                j = json.loads(text_body)
                title = (
                    j.get("result", {})
                    .get("activity_feed", {})
                    .get("activity_title", "")
                    .splitlines()[0][:40]
                )
                if title:
                    self.ktt_feed_captured = True
                    print(f"[捕获团购] {title}", flush=True)
            except Exception:
                pass

        if "comments_page_v2" in url and text_body:
            try:
                j = json.loads(text_body)
                res = j.get("result", {})
                if res.get("total") is not None:
                    self.ktt_total = int(res["total"])
                if "has_more" in res:
                    self.ktt_has_more = bool(res["has_more"])
                before = len(self.ktt_comment_ids)
                for c in res.get("comments_list") or []:
                    cid = (c.get("comments_info") or {}).get("comments_id")
                    if cid:
                        self.ktt_comment_ids.add(cid)
                added = len(self.ktt_comment_ids) - before
                total_hint = f" / {self.ktt_total}" if self.ktt_total else ""
                print(
                    f"[实时晒单] 已去重捕获 {len(self.ktt_comment_ids)}{total_hint} 条 (本页 +{added})",
                    flush=True,
                )
            except Exception:
                pass

        self._write_status()

    def done(self) -> None:
        out_path = Path(ctx.options.har_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        har_doc = {
            "log": {
                "version": "1.2",
                "creator": {"name": "har-media-extractor-mitm", "version": "1.1"},
                "entries": self.entries,
            }
        }
        out_path.write_text(json.dumps(har_doc, ensure_ascii=False), encoding="utf-8")
        print(
            f"\n[录制结束] 共保存 {len(self.entries)} 条有效请求 -> {out_path}",
            flush=True,
        )


addons = [HarRecorderAddon()]
