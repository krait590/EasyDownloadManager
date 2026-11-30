# 下载失败排查与日志字段参考

这份文档给 agent 在遇到非预期结果时查阅。SKILL.md 负责日常流程，这里负责"为什么失败、怎么改进"。

## 1. 判断顺序

1. `probe` 的 `trust.verdict`：
   - `untrusted` → 不要下载。先解决鉴权、URL 失效、长度未知或网络问题。
   - `caution` → 可下，但要告诉用户风险（不支持续传 / 明文 HTTP）。
2. `download` 返回的一行 JSON：
   - `ok=true` 且 `trust.verdict=trusted` → 可交付。
   - `ok=true` 但 `trust.verdict=probable` → 可交付，但说明未校验哈希。
   - `ok=false` → 读 `error_category`，按第 3 节处理。
3. 进程被强杀 / 工具超时：没有最终 JSON 时，用 `list` 找任务 ID，再看 `status`；分片仍在，直接 `resume`。

## 2. 日志事件一览

`%APPDATA%\EDM\logs\edm-agent.jsonl`，每行一个 JSON 对象：

| event | 触发时机 | 关键字段 |
|---|---|---|
| `probe` | 每次探测 | `status`, `size`, `range_supported`, `trust`, `elapsed_ms` |
| `download.started` | 建任务后 | `task_id`, `filename`, `threads`, `engine`, `hash`, `state_dir` |
| `download.status` | 状态变化 | `status`, `downloaded`, `size` |
| `download.failure` | 出现错误 | `error`, `error_category`, `error_title`, `suggestion` |
| `download.timeout` | 等待超时 | `downloaded`, `size`, `error` |
| `download.finished` | 终态 | `status`, `result_path`, `elapsed_ms` |
| `resume.*` | 续传同上 | 同上 |
| `skill.error` | 技能自身异常 | `command`, `error` |

统一的字段含义：

- `error_category`：稳定分类码，适合长期统计。
- `error`：下载器原始错误文本，排查细节时看它。
- `suggestion`：给用户看的下一步建议。
- `trust`：探测/结果的可信度 verdict（`trusted`/`caution`/`probable`/`pending`/`untrusted`）。
- `elapsed_ms`：该阶段耗时，用于发现变慢的源。

## 3. 分类处理建议

| 分类 | 典型原始错误 | 处理 |
|---|---|---|
| `integrity_mismatch` | `哈希校验失败: 期望 ... 实际 ...` | 删除目标文件重下；核对来源哈希是否写错。不要交付。 |
| `tls_error` | `SSL: CERTIFICATE_VERIFY_FAILED`、`EOF occurred in violation of protocol` | 用 `probe --proxy http://127.0.0.1:7897` 复测；能通则下载时也带代理。 |
| `connection_reset` | `Connection reset by peer`、`连接被重置` | 分片保留，直接 `resume`。连续出现就把 `--threads` 从 8 降到 4。 |
| `timeout` | `timed out`、`超时` | 增大 `--timeout`（默认 30s），或换代理/镜像。 |
| `range_unsupported` | `服务器忽略 Range`、`416` | 引擎已自动回退单流；中断只能重下。记录该源，以后不用分段。 |
| `disk_error` | `磁盘空间不足`、`Permission denied` | 检查剩余空间和目标目录权限。 |
| `auth_required` | `服务器返回 403`、`拒绝访问` | 补 Cookie/Referer/令牌；重复重试没有意义。 |
| `not_found` | `服务器返回 404` | 核对 URL，链接可能过期。 |
| `server_error` | `服务器返回 503` | 服务端故障，稍后重试；限制重试次数。 |
| `aria2_issue` | aria2 相关错误 | 改用 `--engine internal`。 |
| `unknown` | 其他 | 用 `logs --task <ID>` 看全文，必要时更新本表。 |

## 4. 已验证的 CDN 案例

- **ModelScope `iic/SenseVoiceSmall/model.pt`（936,291,369 字节）**
  - HEAD 返回 200 但**没有** `Content-Length` / `Accept-Ranges`；旧的 HEAD-only 探测把它当成 0 字节、不可续传。
  - 已修复：`probe_download()` 在 HEAD 信息不足时发 `GET Range: bytes=0-0`，从 `Content-Range` 得到真实大小并标记支持 Range。
  - 下载到此文件还会周期性 TLS 连接重置；引擎按分段自动重试，已被实测完整下载并续传成功。
  - 实测 SHA256：`833ca2dcfdf8ec91bd4f31cfac36d6124e0c459074d5e909aec9cabe6204a3ea`（下载时可直接传 `--hash sha256:<此值>`）。
  - 结论：该源 `trust=trusted`，用内部引擎 8 线程即可。

## 5. 给改进者的提示

`report --days N --save` 会输出按 `error_category` 聚合的 Markdown 报告。如果某类错误长期靠前，优先改下载器而不是让 agent 各自绕过：

- TLS 重置多 → 调整分段重试退避或默认代理策略。
- `range_unsupported` 多 → 完善探测与镜像选择。
- `probable` 结果多 → 在能拿到官方哈希的源上自动补 `--hash`。
- `elapsed_ms` 异常增长 → 记录对应域名，检查 CDN 是否降级。
