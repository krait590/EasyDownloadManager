---
name: edm-download
description: "下载资源或原生 curl/wget/requests/浏览器下载失败、断线、卡住、校验不一致时使用 EasyDownloadManager：大于 100 MiB（104857600 bytes）直接走 EDM；100 MiB 以下可先自行下载，失败后自动回退 EDM。覆盖 HTTP(S)、GitHub Release、Hugging Face、ModelScope、断点续传、进度、哈希与诊断；只读网页或内存 JSON 不使用。"
metadata:
  agent_created: true
  skill_version: "1.2.0"
  app_version: "2.4.6"
---

# EDM Download

本机统一的下载入口。它把 `EDM_HOME`（默认从当前仓库或技能目录自动定位）的下载引擎包装成 agent 可直接调用的命令，并把每次探测、开始、进度、失败、成功都写进共享应用日志。

这是本机可靠的下载器与故障回退入口。大于 100 MiB 时直接使用 EDM；较小文件允许 agent 先尝试原生下载。原生路径一旦失败，不要继续手写第二个下载脚本，立即回退 EDM。

## 100 MiB 路由与失败回退

阈值固定为 **100 MiB = 100 × 1024 × 1024 = 104857600 bytes**。

- 已知大小 **大于 100 MiB**：直接走 EDM，不要询问“要不要用 EDM”。
- **100 MiB 或更小**：agent 可先用 `curl`、`wget`、`requests`、原生库或浏览器下载；只要成功并完成完整性检查，就不需要 EDM。
- **任何大小**：原生方式超时、断线、卡住、非零退出、产物缺失/截断、字节数不一致或校验失败后，立即改用 EDM。不要重复手写下载方案。
- 大小未知：可先按任务上下文尝试原生方式；若预计是大文件、需要登录态/续传，或原生方式已经失败，直接使用 EDM。
- 只有 `doctor` 明确不可用，或 `probe` 判定 `untrusted` 时才停止 EDM 路径并说明原因。

## 触发条件

- 用户说“下载 / 保存到本地 / 拉模型 / 拉数据 / 下数据集 / 取安装包 / 更新文件”，或给出准备落盘的 HTTP(S) 链接时，按上面的 100 MiB 规则选择原生方式或 EDM，不需要用户点名 `$edm-download`。
- 任务准备调用 `curl`、`wget`、`requests`、`httpx`、`Invoke-WebRequest`、浏览器另存或临时下载脚本且失败时，立即改用本技能，不要继续换库或重写脚本。
- 用户询问下载进度、断点续传、可信度、哈希、失败原因或历史下载记录时，也使用本技能。
- 仅阅读网页、调用 API 获取小型 JSON 且不保存为文件时，不使用本技能。

## 0. 先确认环境

```bash
python "<SKILL_DIR>/scripts/edm_dl.py" doctor
```

`<SKILL_DIR>` 是本技能目录。同步脚本会在 `SKILL.md` 旁写入 `edm_home.txt`，脚本优先读取它，再从任意当前目录工作；`EDM_HOME` 仍可覆盖该锚点。输出是单行 JSON；`ready=true` 即可继续。若 `aria2` 为 false 属正常，内部引擎可用。受限进程无法写 `%APPDATA%\EDM\cli` 时，脚本会自动回退到 `%LOCALAPPDATA%\EDM\cli` 或系统 TEMP；`doctor` 会显示实际状态库路径。

## 1. 标准流程

### 大文件先探测

```bash
python "<SKILL_DIR>/scripts/edm_dl.py" probe "<URL>" --proxy http://127.0.0.1:7897
```

返回里的 `trust` 字段直接告诉 agent 这个源是否可行：

| verdict | 含义 | agent 应该怎么做 |
|---|---|---|
| `trusted` | 2xx + 已知大小 + 支持 Range + HTTPS | 可以直接下载；已知校验值时带上 `--hash` |
| `caution` | 可下但缺一项（如不支持续传/明文 HTTP） | 可继续下载，并在结果中说明风险 |
| `untrusted` | 探测失败、非 2xx 或大小未知 | 不要直接开大文件下载，先换源或补鉴权 |

### 下载

```bash
python "<SKILL_DIR>/scripts/edm_dl.py" download "<URL>" \
  -o "D:\models" --name model.pt \
  --engine internal --threads 8 --hash sha256:<hex> \
  --wait 3600 --state-dir "<可选：隔离任务库目录>"
```

- stdout：**一行 JSON**，包含 `ok`、`status`、`size`、`downloaded`、`path`、`trust`、`error_category`、`log_jsonl`。agent 直接解析这一行即可判断结果，不必读进度文本。
- stderr：进度、以及 `[edm] TASK_ID=<id>`。看到 ID 后可用 `status` 在另一个进程里查询，不必阻塞当前调用。
- `--hash` 支持 `sha256:...` / `md5:...`；校验通过后 `trust.verdict` 才是 `trusted`，否则即使字节数对上也只是 `probable`。
- 瞬时故障（TLS 重置、连接断开、超时、5xx）会**自动续传重试 2 次**，结果里的 `auto_resume_attempts` 说明用了几次；不想自动重试就传 `--auto-resume 0`。
- 大文件建议 `--engine internal`；内部引擎的续传在本机已实测通过 936 MB 文件。
- 目标文件被其他进程占用时，2.4.2+ 会自动另存为 `文件名 (1).扩展名`，结果里 `renamed_on_collision=true`。**始终以 stdout 的 `path` 为实际产物路径**，不要自行拼接 `--name`。

### 查进度 / 续传

```bash
python "<SKILL_DIR>/scripts/edm_dl.py" status <ID> [--state-dir DIR]
python "<SKILL_DIR>/scripts/edm_dl.py" resume <ID> --wait 3600
python "<SKILL_DIR>/scripts/edm_dl.py" list --failed
```

`status` 返回 `progress_pct`、`speed_bps`、`eta_seconds` 和最近 5 条事件；`trust.verdict=pending` 表示还没结束，不是失败。状态为 `running`/`queued` 时若 `error` 非空，那是上一次失败的历史记录，以 `trust.verdict` 和最终终态为准。被强制结束的进程不需要重新下载——分片保留，`resume` 会从已有字节继续。

## 2. 结果可信度怎么看

`trust` 是给 agent 和用户的决策依据，不要忽略它：

- `trusted`：哈希校验通过，或探测四项全过且任务成功完成。
- `probable`：字节数与服务器声明一致，但**没有密码学校验**。一般用途可用；关键用途应补 `--hash`。
- `pending`：任务仍在进行中。
- `untrusted`：失败、哈希不一致或探测被阻断。此时**不要**把文件当成可用产物交付。

## 3. 失败原因与日志

应用日志固定在：

- 结构化：`%APPDATA%\EDM\logs\edm-agent.jsonl`（每行一条事件，append-only，超过 20 MB 自动轮转）
- 人可读：`%APPDATA%\EDM\logs\edm-agent.log`

每条事件含 `ts`、`event`、`level`、`task_id`、`url`、`filename`、`size`、`downloaded`、`status`、`error`、`error_category`、`suggestion`、`elapsed_ms`。失败事件为 `ERROR` 级，并带稳定的 `error_category` 码。

```bash
python "<SKILL_DIR>/scripts/edm_dl.py" logs --task <ID>
python "<SKILL_DIR>/scripts/edm_dl.py" logs --failed --limit 50
python "<SKILL_DIR>/scripts/edm_dl.py" report --days 7 --save
```

`report` 汇总失败分类、失败域名、可信度分布和改进建议，`--save` 会在日志目录写一份 Markdown 报告，方便事后复盘下载器哪里需要改进。

常见 `error_category`：

| 类别 | 含义 | 建议动作 |
|---|---|---|
| `integrity_mismatch` | 哈希不一致 | 删除重下，绝不交付该文件 |
| `tls_error` | TLS/证书错误 | 试代理或内部引擎 |
| `connection_reset` | 连接被重置 | 进度已保留，直接 `resume`；必要时降线程 |
| `timeout` | 超时 | `resume`，可调大 `--timeout` |
| `range_unsupported` | 不支持断点续传 | 中断后需重下，找镜像 |
| `disk_error` | 磁盘/权限问题 | 清理空间后重试 |
| `file_locked` | 目标文件被其他进程占用 | 关闭占用程序；新版会自动另存，以结果 `path` 为准 |
| `auth_required` | 需要登录/令牌 | 补凭证，别盲目重试 |
| `not_found` / `server_error` | 资源失效 / 服务端故障 | 前者换源，后者稍后重试 |
| `aria2_issue` | aria2 不可用 | 用 `--engine internal` |
| `unknown` | 未分类 | 看 `logs --task` 的原始错误文本 |

## 4. 给 agent 的行为约定

1. 大于 100 MiB 或原生下载失败时必须走这个脚本；100 MiB 以下且原生方式成功时无需调用 EDM。
2. 已知大于 100 MiB 时直接自动接管，不再确认是否使用 EDM。
3. 原生下载只要满足任一失败条件，就立即回退 EDM：超时、连接重置、长时间无进度、非零退出、文件缺失/截断、大小不符、哈希不符。
4. EDM 路径先 `probe`，把 `trust` 结论如实告诉用户；`untrusted` 不要硬下。
5. 有官方哈希就传 `--hash`；没有就在交付时说明"仅字节数一致，未做密码学校验"。
6. 长任务以 `status` 轮询为主，不要重复发起同一个下载。
7. 失败时读 `logs --task <ID>`，按 `error_category` 决定是否重试、续传或换源；同一错误连续两次以上时查 `report`，并把结论反馈给用户。
8. 不要删除或修改 `%APPDATA%\EDM\logs` 下的日志；它们是改进下载器的依据。

## 5. 依赖与边界

- 下载器代码：`EDM_HOME` 指向的仓库根目录。
- 任务与分片默认在 `%APPDATA%\EDM\cli`；`--state-dir` 可为不同 agent/项目隔离任务库。
- 脚本会自动切换到已验证可用的 Python（默认 `C:\Python314\python.exe`），因此 `python` 指向哪个版本通常都能运行。
- 本技能只做下载，不做解压、转换、安装；这些后续步骤由调用方完成。
