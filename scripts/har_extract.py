#!/usr/bin/env python3
"""
Universal + Kuaituantuan HAR Media & Data Extractor.
Zero external dependencies (Python 3 standard library only).

Modes:
  inspect <har>
  ktt     <har> [output_dir]
  media   <har> [output_dir] [--min-kb 10] [--domain SUBSTR] [--no-json-urls]
  json    <har> [output_dir] [--filter SUBSTR]
"""

import argparse
import base64
import csv
import datetime
import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

MEDIA_URL_RE = re.compile(
    r'https?://[^\s"\'<>\\]+?\.(?:jpg|jpeg|png|webp|gif|mp4|mov)(?:\?[^\s"\'<>\\]*)?',
    re.IGNORECASE,
)

SKIP_URL_PATTERNS = (
    "/t.gif",
    "avatar",
    "favicon",
    "mmbiz_png",
    "beacon",
    "analytics",
)


def sanitize_filename(name: str, max_len: int = 30) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" ._")
    return name[:max_len] if name else "unnamed"


def guess_ext(url: str, mime: str = "") -> str:
    path = urllib.parse.urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4", ".mov"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    mime = (mime or "").lower()
    if "png" in mime:
        return ".png"
    if "webp" in mime:
        return ".webp"
    if "gif" in mime:
        return ".gif"
    if "mp4" in mime or "video" in mime:
        return ".mp4"
    return ".jpg"


def download_file(url: str, dest: Path, retries: int = 3) -> tuple[bool, str]:
    if dest.exists() and dest.stat().st_size > 0:
        return True, "skipped"
    referer = "https://www.xiaohongshu.com/" if "xhscdn.com" in url else "https://servicewechat.com/"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": referer,
        },
    )
    last_err = ""
    for _ in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return True, "ok"
        except Exception as exc:
            last_err = str(exc)
    return False, last_err


def load_entries(har_path: Path) -> list[dict]:
    with har_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("log", {}).get("entries", [])


def cmd_inspect(args: argparse.Namespace) -> None:
    entries = load_entries(Path(args.har))
    print(f"Total HAR entries: {len(entries)}")

    ktt_comments = 0
    ktt_feeds = 0
    xhs_boards = 0
    xhs_feeds = 0
    xhs_comments = 0
    json_endpoints = Counter()
    direct_media = 0
    json_media_urls = set()

    for e in entries:
        url = e.get("request", {}).get("url", "")
        content = e.get("response", {}).get("content", {})
        mime = (content.get("mimeType") or "").lower()
        text = content.get("text") or ""

        if "comments_page_v2" in url:
            ktt_comments += 1
        if "query_single_feed" in url:
            ktt_feeds += 1
        if "/api/sns/web/v1/board/note" in url:
            xhs_boards += 1
        if "/api/sns/web/v1/feed" in url:
            xhs_feeds += 1
        if "/api/sns/web/v2/comment/page" in url:
            xhs_comments += 1

        if "json" in mime and text:
            parsed = urllib.parse.urlparse(url)
            json_endpoints[f"{parsed.netloc}{parsed.path}"] += 1
            for m in MEDIA_URL_RE.findall(text):
                json_media_urls.add(m)
        elif mime.startswith("image/") or mime.startswith("video/"):
            direct_media += 1

    if ktt_comments or ktt_feeds:
        print(
            f"[DETECTED] Kuaituantuan (快团团): "
            f"comments_page_v2={ktt_comments} pages, query_single_feed={ktt_feeds}"
        )
        print("  -> Recommended mode: ktt")
    elif xhs_boards or xhs_feeds or xhs_comments:
        print(
            f"[DETECTED] Xiaohongshu (小红书): "
            f"board_pages={xhs_boards}, note_details={xhs_feeds}, comment_pages={xhs_comments}"
        )
        print("  -> Recommended mode: xhs")
    else:
        print("[INFO] Generic HAR (not Kuaituantuan or Xiaohongshu).")
        print("  -> Recommended mode: media or json")

    print(f"Direct image/video entries: {direct_media}")
    print(f"Media URLs referenced in JSON: {len(json_media_urls)}")
    print("\nTop JSON API endpoints:")
    for ep, cnt in json_endpoints.most_common(15):
        print(f"  {cnt:4d}x  {ep}")


def cmd_ktt(args: argparse.Namespace) -> None:
    har_path = Path(args.har)
    entries = load_entries(har_path)
    out_dir = (
        Path(args.output)
        if args.output
        else har_path.parent / f"{har_path.stem}_快团团素材"
    )

    feed_info = None
    for e in entries:
        url = e.get("request", {}).get("url", "")
        if "query_single_feed" in url:
            text = e.get("response", {}).get("content", {}).get("text", "")
            if text:
                try:
                    af = json.loads(text).get("result", {}).get("activity_feed")
                    if af:
                        feed_info = af
                        break
                except Exception:
                    pass

    comments_map = {}
    comments_order = []
    for e in entries:
        url = e.get("request", {}).get("url", "")
        if "comments_page_v2" not in url:
            continue
        text = e.get("response", {}).get("content", {}).get("text", "")
        if not text:
            continue
        try:
            j = json.loads(text)
        except Exception:
            continue
        for c in j.get("result", {}).get("comments_list", []):
            ci = c.get("comments_info", {})
            cid = ci.get("comments_id")
            if cid and cid not in comments_map:
                comments_map[cid] = c
                comments_order.append(cid)

    out_dir.mkdir(parents=True, exist_ok=True)
    feed_dir = out_dir / "00_团购主图文"
    images_dir = out_dir / "01_晒单图片"
    feed_dir.mkdir(exist_ok=True)
    images_dir.mkdir(exist_ok=True)

    download_tasks = []

    if feed_info:
        title = feed_info.get("activity_title", "")
        (feed_dir / "团购主文案.txt").write_text(title, encoding="utf-8")
        for idx, pic in enumerate(feed_info.get("goods_pic_list") or [], 1):
            purl = pic.get("pic_url") or pic.get("url")
            if purl:
                ext = guess_ext(purl)
                download_tasks.append((purl, feed_dir / f"主图_{idx:02d}{ext}"))

    rows = []
    txt_lines = []
    for idx, cid in enumerate(comments_order, 1):
        c = comments_map[cid]
        ci = c.get("comments_info", {})
        doc = (ci.get("doc") or "").strip()
        user_nick = (c.get("user_info") or {}).get("nick_name") or "匿名"
        ts_ms = c.get("comment_time") or 0
        dt_str = (
            datetime.datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d")
            if ts_ms
            else "unknown"
        )
        goods_names = [
            g.get("goods_name", "")
            for g in (c.get("sub_order_list") or [])
            if g.get("goods_name")
        ]
        goods_str = " | ".join(dict.fromkeys(goods_names))
        labels = [
            lb.get("label_name", "")
            for lb in (c.get("label_info") or [])
            if lb.get("label_name")
        ]
        label_str = "、".join(labels)

        elements = ci.get("elements_info") or []
        file_names = []
        media_urls = []
        safe_nick = sanitize_filename(user_nick, 12)
        for m_idx, el in enumerate(elements, 1):
            murl = el.get("url") or el.get("video_url")
            if not murl:
                continue
            ext = guess_ext(murl)
            tag = "视频" if (el.get("type") == 1 or ext in (".mp4", ".mov")) else "图"
            fname = f"{idx:03d}_{dt_str}_{safe_nick}_{tag}{m_idx}{ext}"
            download_tasks.append((murl, images_dir / fname))
            file_names.append(fname)
            media_urls.append(murl)

        rows.append(
            {
                "序号": idx,
                "日期": dt_str,
                "用户": user_nick,
                "标签": label_str,
                "购买商品": goods_str,
                "晒单文案": doc,
                "图片数量": len(file_names),
                "本地图片文件": "; ".join(file_names),
                "原图链接": "; ".join(media_urls),
            }
        )
        txt_lines.append(
            f"【{idx:03d}】{dt_str} | {user_nick}"
            + (f" | {label_str}" if label_str else "")
            + (f"\n商品：{goods_str}" if goods_str else "")
            + f"\n文案：{doc if doc else '（无文字，纯晒图）'}"
            + (f"\n媒体：{', '.join(file_names)}" if file_names else "")
            + "\n"
            + "-" * 50
        )

    csv_path = out_dir / "晒单汇总.csv"
    fieldnames = [
        "序号",
        "日期",
        "用户",
        "标签",
        "购买商品",
        "晒单文案",
        "图片数量",
        "本地图片文件",
        "原图链接",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    (out_dir / "晒单文案汇总.txt").write_text("\n".join(txt_lines), encoding="utf-8")

    ok_cnt, fail_list = _run_downloads(download_tasks)
    print(f"Comments extracted: {len(rows)}")
    print(f"Total media tasks: {len(download_tasks)}")
    print(f"Downloaded/existing: {ok_cnt}")
    print(f"Failed: {len(fail_list)}")
    for item in fail_list[:5]:
        print("FAIL:", item)
    print(f"Output directory: {out_dir}")


def cmd_media(args: argparse.Namespace) -> None:
    har_path = Path(args.har)
    entries = load_entries(har_path)
    out_dir = (
        Path(args.output)
        if args.output
        else har_path.parent / f"{har_path.stem}_媒体素材"
    )
    media_dir = out_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    min_bytes = args.min_kb * 1024
    domain_filter = (args.domain or "").lower()

    saved_direct = 0
    seen_urls = set()
    download_tasks = []
    index_rows = []

    def is_skipped(u: str) -> bool:
        ul = u.lower()
        if domain_filter and domain_filter not in ul:
            return True
        return any(p in ul for p in SKIP_URL_PATTERNS)

    idx = 0
    for e in entries:
        url = e.get("request", {}).get("url", "")
        content = e.get("response", {}).get("content", {})
        mime = (content.get("mimeType") or "").lower()
        text = content.get("text") or ""
        encoding = (content.get("encoding") or "").lower()

        # 1) Direct embedded image/video responses in HAR
        if (mime.startswith("image/") or mime.startswith("video/")) and not is_skipped(url):
            if url not in seen_urls:
                seen_urls.add(url)
                ext = guess_ext(url, mime)
                if text and encoding == "base64":
                    raw = base64.b64decode(text)
                    if len(raw) >= min_bytes:
                        idx += 1
                        fname = f"{idx:04d}_{hashlib.md5(url.encode()).hexdigest()[:8]}{ext}"
                        (media_dir / fname).write_bytes(raw)
                        saved_direct += 1
                        index_rows.append({"序号": idx, "来源": "HAR内嵌", "文件": fname, "URL": url})
                else:
                    idx += 1
                    fname = f"{idx:04d}_{hashlib.md5(url.encode()).hexdigest()[:8]}{ext}"
                    download_tasks.append((url, media_dir / fname))
                    index_rows.append({"序号": idx, "来源": "HAR链接", "文件": fname, "URL": url})

        # 2) Media URLs found inside JSON responses
        if not args.no_json_urls and "json" in mime and text:
            for murl in MEDIA_URL_RE.findall(text):
                if murl in seen_urls or is_skipped(murl):
                    continue
                seen_urls.add(murl)
                ext = guess_ext(murl)
                idx += 1
                fname = f"{idx:04d}_{hashlib.md5(murl.encode()).hexdigest()[:8]}{ext}"
                download_tasks.append((murl, media_dir / fname))
                index_rows.append({"序号": idx, "来源": "JSON接口", "文件": fname, "URL": murl})

    ok_cnt, fail_list = _run_downloads(download_tasks)

    # Remove downloaded files smaller than min_bytes
    removed_small = 0
    if min_bytes > 0:
        for _, p in download_tasks:
            if p.exists() and p.stat().st_size < min_bytes:
                p.unlink(missing_ok=True)
                removed_small += 1

    with (out_dir / "媒体索引.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["序号", "来源", "文件", "URL"])
        writer.writeheader()
        writer.writerows(index_rows)

    print(f"Direct saved from HAR: {saved_direct}")
    print(f"Downloaded from URLs: {ok_cnt} (failed: {len(fail_list)})")
    print(f"Filtered out (<{args.min_kb}KB): {removed_small}")
    print(f"Output directory: {out_dir}")


def cmd_json(args: argparse.Namespace) -> None:
    har_path = Path(args.har)
    entries = load_entries(har_path)
    out_dir = (
        Path(args.output)
        if args.output
        else har_path.parent / f"{har_path.stem}_JSON导出"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    flt = (args.filter or "").lower()

    cnt = 0
    for e in entries:
        url = e.get("request", {}).get("url", "")
        if flt and flt not in url.lower():
            continue
        content = e.get("response", {}).get("content", {})
        mime = (content.get("mimeType") or "").lower()
        text = content.get("text") or ""
        if "json" not in mime or not text:
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue
        cnt += 1
        parsed = urllib.parse.urlparse(url)
        slug = sanitize_filename(parsed.path.strip("/").replace("/", "_"), 40)
        dest = out_dir / f"{cnt:04d}_{slug}.json"
        dest.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Exported JSON files: {cnt}")
    print(f"Output directory: {out_dir}")


def cmd_xhs(args: argparse.Namespace) -> None:
    har_path = Path(args.har)
    entries = load_entries(har_path)
    out_dir = (
        Path(args.output)
        if args.output
        else har_path.parent / f"{har_path.stem}_小红书素材"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    covers_dir = out_dir / "covers"
    img_root = out_dir / "notes_images"
    vid_dir = out_dir / "notes_videos"

    notes_map: dict[str, dict] = {}
    comments_by_note: dict[str, list[dict]] = {}

    def ensure_note(nid: str) -> dict:
        if nid not in notes_map:
            notes_map[nid] = {
                "note_id": nid,
                "title": "",
                "author": "",
                "type": "normal",
                "likes": "0",
                "collects": "",
                "comments_count": "",
                "publish_info": "",
                "desc": "",
                "tags": [],
                "cover_url": "",
                "images": [],
                "video_url": "",
                "note_url": f"https://www.xiaohongshu.com/explore/{nid}",
            }
        return notes_map[nid]

    for e in entries:
        url = e.get("request", {}).get("url", "")
        text = e.get("response", {}).get("content", {}).get("text") or ""
        if not text:
            continue
        try:
            j = json.loads(text)
        except Exception:
            continue

        # 1) Board / collection list
        if "/api/sns/web/v1/board/note" in url or "/api/sns/web/v1/user_posted" in url:
            for item in (j.get("data") or {}).get("notes") or []:
                nid = item.get("note_id") or item.get("id")
                if not nid:
                    continue
                rec = ensure_note(nid)
                rec["title"] = item.get("display_title") or item.get("title") or rec["title"]
                rec["author"] = (item.get("user") or {}).get("nickname") or rec["author"]
                rec["type"] = "video" if item.get("type") == "video" else rec["type"]
                ii = item.get("interact_info") or {}
                if ii.get("liked_count") is not None:
                    rec["likes"] = str(ii["liked_count"])
                cov = (item.get("cover") or {}).get("url_default") or (item.get("cover") or {}).get("url")
                if cov:
                    rec["cover_url"] = cov.replace("http://", "https://", 1)
                if item.get("xsec_token"):
                    rec["note_url"] = f"https://www.xiaohongshu.com/explore/{nid}?xsec_token={urllib.parse.quote(item['xsec_token'])}"

        # 2) Note detail feed
        if "/api/sns/web/v1/feed" in url:
            for item in (j.get("data") or {}).get("items") or []:
                nc = item.get("note_card") or {}
                nid = item.get("id") or nc.get("note_id")
                if not nid:
                    continue
                rec = ensure_note(nid)
                rec["title"] = nc.get("title") or rec["title"]
                rec["desc"] = nc.get("desc") or rec["desc"]
                rec["author"] = (nc.get("user") or {}).get("nickname") or rec["author"]
                rec["type"] = "video" if nc.get("type") == "video" else "normal"
                ii = nc.get("interact_info") or {}
                if ii.get("liked_count") is not None:
                    rec["likes"] = str(ii["liked_count"])
                if ii.get("collected_count") is not None:
                    rec["collects"] = str(ii["collected_count"])
                if ii.get("comment_count") is not None:
                    rec["comments_count"] = str(ii["comment_count"])
                ts = nc.get("time") or 0
                dt = datetime.datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d") if ts else ""
                rec["publish_info"] = f"{dt} {nc.get('ip_location', '')}".strip()
                rec["tags"] = [f"#{t.get('name')}" for t in (nc.get("tag_list") or []) if t.get("name")]

                imgs = []
                for im in nc.get("image_list") or []:
                    u = im.get("url_default") or im.get("url") or ""
                    if u:
                        u = u.replace("http://", "https://", 1)
                        if u not in imgs:
                            imgs.append(u)
                if imgs:
                    rec["images"] = imgs
                    if not rec["cover_url"]:
                        rec["cover_url"] = imgs[0]

                stream = ((nc.get("video") or {}).get("media") or {}).get("stream") or {}
                for codec in ("h264", "h265", "av1"):
                    cands = stream.get(codec) or []
                    if cands and cands[0].get("master_url"):
                        rec["video_url"] = cands[0]["master_url"].replace("http://", "https://", 1)
                        break

        # 3) Comments
        if "/api/sns/web/v2/comment/page" in url:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            nid = (qs.get("note_id") or [""])[0]
            if nid:
                bucket = comments_by_note.setdefault(nid, [])
                seen_cids = {c.get("id") for c in bucket}
                for c in (j.get("data") or {}).get("comments") or []:
                    cid = c.get("id")
                    if cid and cid in seen_cids:
                        continue
                    seen_cids.add(cid)
                    bucket.append(c)

    notes = list(notes_map.values())
    notes.sort(
        key=lambda x: int(x["likes"]) if str(x["likes"]).isdigit() else 0,
        reverse=True,
    )

    download_tasks: list[tuple[str, Path]] = []
    rows = []
    comment_rows = []

    for idx, n in enumerate(notes, 1):
        nid = n["note_id"]
        likes = n["likes"]
        author = n["author"]
        title = n["title"]
        slug = f"{idx:02d}_赞{likes}_{sanitize_filename(author, 10)}_{sanitize_filename(title, 18)}"

        cover_file = ""
        if n["cover_url"]:
            ext = guess_ext(n["cover_url"])
            cover_file = f"{slug}{ext}"
            download_tasks.append((n["cover_url"], covers_dir / cover_file))

        img_folder = ""
        if n["images"] and n["type"] != "video":
            img_folder = slug
            for i_idx, iurl in enumerate(n["images"], 1):
                download_tasks.append((iurl, img_root / slug / f"{i_idx:02d}{guess_ext(iurl)}"))

        vid_file = ""
        if n["video_url"]:
            vid_file = f"{slug}.mp4"
            download_tasks.append((n["video_url"], vid_dir / vid_file))

        c_list = comments_by_note.get(nid, [])
        for c in c_list:
            ts = c.get("create_time") or 0
            dt = datetime.datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d") if ts else ""
            sub_reps = " | ".join(
                f"{(r.get('user_info') or {}).get('nickname', '')}: {r.get('content', '')}"
                for r in (c.get("sub_comments") or [])
                if r.get("content")
            )
            comment_rows.append(
                {
                    "笔记序号": idx,
                    "笔记标题": title,
                    "笔记作者": author,
                    "评论人": (c.get("user_info") or {}).get("nickname", ""),
                    "时间IP": f"{dt} {c.get('ip_location', '')}".strip(),
                    "赞数": c.get("like_count", 0),
                    "评论内容": c.get("content", ""),
                    "子回复": sub_reps,
                }
            )

        rows.append(
            {
                "序号": idx,
                "类型": "视频" if n["type"] == "video" else "图文",
                "点赞数": likes,
                "收藏数": n["collects"],
                "评论总数": n["comments_count"],
                "发布时间IP": n["publish_info"],
                "标题": title,
                "作者": author,
                "正文": n["desc"],
                "标签": " ".join(n["tags"]),
                "封面图": cover_file,
                "内页图数量": len(n["images"]) if n["type"] != "video" else 0,
                "内页图文件夹": img_folder,
                "视频文件": vid_file,
                "已抓评论数": len(c_list),
                "笔记链接": n["note_url"],
                "note_id": nid,
            }
        )

    if rows:
        with (out_dir / "小红书笔记汇总.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    if comment_rows:
        with (out_dir / "小红书评论明细.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(comment_rows[0].keys()))
            writer.writeheader()
            writer.writerows(comment_rows)

    (out_dir / "notes_detail.json").write_text(
        json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    ok_cnt, fail_list = _run_downloads(download_tasks)
    print(f"XHS notes extracted: {len(rows)}")
    print(f"XHS comments extracted: {len(comment_rows)}")
    print(f"Media downloaded: {ok_cnt}/{len(download_tasks)} (failed: {len(fail_list)})")
    for item in fail_list[:5]:
        print("FAIL:", item)
    print(f"Output directory: {out_dir}")


def _run_downloads(tasks: list[tuple[str, Path]]) -> tuple[int, list]:
    ok_cnt = 0
    fail_list = []
    if not tasks:
        return 0, []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = {pool.submit(download_file, u, p): (u, p) for u, p in tasks}
        for fut in as_completed(futs):
            u, p = futs[fut]
            ok, msg = fut.result()
            if ok:
                ok_cnt += 1
            else:
                fail_list.append((u, str(p), msg))
    return ok_cnt, fail_list


def main() -> None:
    parser = argparse.ArgumentParser(description="HAR Media & Data Extractor")
    sub = parser.add_subparsers(dest="mode", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect HAR endpoints and media counts")
    p_ins.add_argument("har", help="Path to .har file")

    p_ktt = sub.add_parser("ktt", help="Extract Kuaituantuan reviews & media")
    p_ktt.add_argument("har", help="Path to .har file")
    p_ktt.add_argument("output", nargs="?", help="Output directory")

    p_xhs = sub.add_parser("xhs", help="Extract Xiaohongshu boards, notes, images, videos & comments")
    p_xhs.add_argument("har", help="Path to .har file")
    p_xhs.add_argument("output", nargs="?", help="Output directory")

    p_med = sub.add_parser("media", help="Extract all images/videos from any HAR")
    p_med.add_argument("har", help="Path to .har file")
    p_med.add_argument("output", nargs="?", help="Output directory")
    p_med.add_argument("--min-kb", type=int, default=10, help="Skip files smaller than N KB (default: 10)")
    p_med.add_argument("--domain", default="", help="Only keep URLs containing this substring")
    p_med.add_argument("--no-json-urls", action="store_true", help="Do not scan JSON bodies for media URLs")

    p_js = sub.add_parser("json", help="Dump JSON responses from HAR")
    p_js.add_argument("har", help="Path to .har file")
    p_js.add_argument("output", nargs="?", help="Output directory")
    p_js.add_argument("--filter", default="", help="Only dump URLs containing this substring")

    args = parser.parse_args()
    {"inspect": cmd_inspect, "ktt": cmd_ktt, "xhs": cmd_xhs, "media": cmd_media, "json": cmd_json}[args.mode](args)


if __name__ == "__main__":
    main()
