# HAR Media & Data Extractor — Zero-Reqable 版 (`mitmproxy`)

> **不装 Reqable / Fiddler / Charles**，纯 Python + `mitmproxy` 一条命令完成 **本地实时抓包 → 自动还原系统代理 → 自动解析去重 → 多线程批量下载原图/视频 → 生成 Excel 表格**。
>
> 既是独立的开源命令行工具，也是一个标准的 **Agent Skill**（兼容 WorkBuddy、Antigravity、Claude Code、Cursor）。

---

## 一、和 Reqable 版本的区别

| 维度 | Reqable 版 (`har-media-extractor`) | 本版本 (`har-media-extractor-mitm`) |
| :--- | :--- | :--- |
| **是否需要装图形化抓包软件** | 需要安装 Reqable | **不需要**，纯 Python CLI 一站式完成 |
| **适合人群** | 运营同学、小白、非技术团队 | 开发者、技术向用户、自动化脚本场景 |
| **实时进度** | 在 Reqable 界面看请求数 | 终端实时打印 `[实时晒单] 已去重捕获 XX / 960 条` |
| **代理接管** | Reqable 图形按钮开关 | Windows 支持 `--auto-proxy` 启动自动接管、退出自动还原 |
| **隐私清理** | 需手动删桌面 `.har` | 提取完成后**自动销毁**临时 `.har`（可加 `--keep-har` 保留） |

---

## 二、核心功能

1. **快团团专精模式 (`--mode ktt`)**
   * 实时捕获 `query_single_feed`（团购主文案 + 主图）与 `comments_page_v2`（全量晒单分页）。
   * 刷完按 `Ctrl + C` 自动 16 线程并发下载全部高清晒单图、视频，输出：
     * `00_团购主图文/`（主文案 + 商品主图）
     * `01_晒单图片/`（按 `序号_日期_用户昵称_图N/视频N` 规范命名）
     * `晒单汇总.csv`（UTF-8-SIG，Excel 直接打开不乱码）
     * `晒单文案汇总.txt`（纯文本发圈素材合集）
2. **小红书专精模式 (`--mode xhs`)**
   * 自动解析小红书收藏夹列表、笔记正文与标签、点赞/收藏/评论数、全部内页高清大图、高清 `.mp4` 视频原文件及评论区明细，输出 `小红书笔记汇总.csv`、`小红书评论明细.csv`、`covers/`、`notes_images/`、`notes_videos/`。
3. **通用媒体模式 (`--mode media`)**
   * 适用于群接龙、微店、有赞、小红书小程序、拼多多/淘宝 H5、公众号画册等任意小程序或网页。
   * 自动过滤 `< 10KB` 图标与埋点图，去重下载所有高清图片和视频。
3. **通用 JSON 导出模式 (`--mode json`)**
   * 自动落盘页面所有 JSON 接口响应，方便二次清洗转 Excel/CSV 或交给 AI 分析。
4. **同时兼容已有 `.har` 文件**
   * 内置 `scripts/har_extract.py`，也支持直接离线解析任意抓包工具导出的 `.har`。

---

## 三、安装条件（仅需 Python 3）

1. **Python 3.9+**：[官方下载地址](https://www.python.org/downloads/)
2. **安装唯一依赖 `mitmproxy`**：
   ```bash
   pip install -r requirements.txt
   ```
3. **首次信任 HTTPS 根证书（仅需执行一次）**：
   ```bash
   python scripts/mitm_capture.py --install-cert
   ```
   * **Windows**：会自动调用 `certutil` 将证书安装到「当前用户 → 受信任的根证书颁发机构」，弹窗点 **“是”** 即可（不需要管理员权限）。
   * **macOS**：脚本会打印一条 `sudo security add-trusted-cert ...` 命令，复制执行即可。

---

## 四、快速开始

### 1. 一键抓取快团团晒单（Windows 自动接管代理 + 全自动滚轮）

**全自动挂机模式（推荐，无需手滑）：**
```bash
python scripts/mitm_capture.py --mode ktt --out ./output --auto-proxy --auto-scroll
```
1. 运行后有 **6 秒倒计时**，把电脑版微信里的快团团晒单页打开，鼠标停在晒单区域内即可。
2. 脚本会以拟人随机节奏自动往下滚动，终端实时显示 `[实时晒单] 已去重捕获 XX / 960 条`。
3. 检测到 **`has_more=false`（全部刷完）** 或连续 18 秒无新数据时，自动停止滚动 → 还原系统代理 → 16 线程下载全部原图与视频 → 生成 CSV/TXT → 删除临时 `.har`。
4. **随时急停**：把鼠标移到**屏幕左上角**或按 **`Ctrl + C`** 可立即中止并开始下载已抓到的数据。

**手动滑动模式（去掉 `--auto-scroll`）：**
```bash
python scripts/mitm_capture.py --mode ktt --out ./output --auto-proxy
```
*(macOS / Linux 用户去掉 `--auto-proxy --auto-scroll`，手动将系统代理指向 `127.0.0.1:8899`，刷完按 `Ctrl + C` 并关闭代理即可。)*

### 2. 抓取其他小程序 / 网页的所有高清图和视频
```bash
python scripts/mitm_capture.py --mode media --out ./output --min-kb 10 --auto-proxy
```

### 3. 导出任意页面的 JSON 接口数据
```bash
python scripts/mitm_capture.py --mode json --out ./output --auto-proxy
```

### 4. 直接解析已有 `.har` 文件（离线模式）
```bash
python scripts/har_extract.py inspect "path/to/file.har"
python scripts/har_extract.py ktt "path/to/file.har" "./output"
python scripts/har_extract.py xhs "path/to/file.har" "./output"
python scripts/har_extract.py media "path/to/file.har" "./output" --min-kb 10
python scripts/har_extract.py json "path/to/file.har" "./output" --filter "keyword"
```

---

## 五、作为 Agent Skill 导入

本仓库根目录直接包含标准 `SKILL.md`，可直接导入主流 AI 客户端：
* **WorkBuddy**：将本仓库打包为 `.zip` → 技能管理 → 上传导入（或复制到 `~/.workbuddy/skills/`）。
* **Antigravity**：复制到 `~/.gemini/config/skills/har-media-extractor-mitm/`。
* **Claude Code / Cursor**：放入对应项目的 `.agents/skills/` 或用户级 skills 目录。

---

## 六、常见问题与避坑

* **抓不到包 / 微信打不开页面**：
  1. 确认已执行 `--install-cert` 并信任根证书。
  2. 如果电脑开着 Clash / V2Ray / VPN（尤其是 TUN 模式），抓包时请先暂时关闭，避免代理冲突。
  3. 默认端口 `8899` 被占用时，可通过 `--port 9988` 更换端口。
* **异常中断导致 Windows 代理未还原**：
  正常按 `Ctrl + C` 会自动还原代理；如果直接强杀终端窗口，去「Windows 设置 → 网络和 Internet → 代理」手动关闭即可。

---

## 七、免责与隐私声明（个人使用）
* **仅限个人学习与备份**：本项目仅用于个人技术研究、网络调试学习、自有业务及已获授权数据的本地备份与整理，**严禁用于任何商业侵权、恶意批量爬取、数据倒卖或违反目标平台服务条款的用途**。
* **责任自负**：使用者应严格遵守所在国家/地区的法律法规（包括但不限于数据安全、知识产权与个人信息保护相关规定）及目标平台规则。因不当使用本工具产生的一切后果与法律责任均由使用者自行承担，作者不承担任何直接或间接责任。
* **隐私保护**：本工具默认在提取完成后自动删除临时 `.har` 文件，不收集、不上传任何用户数据；请勿将包含个人登录态的 `.har` 文件上传至公开仓库或分享给他人。
