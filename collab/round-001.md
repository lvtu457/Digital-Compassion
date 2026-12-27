# 第 1 轮 · 本地总线自检（2026-12-27）

> 本文件是 `collab/README.md` 第 3 步「记账」的第一个实例，
> 记录本机本地总线链路自检；**不是任何瓦猫实例的心跳，也不构成身份声明**。

## 链路

本地端口 → executor 常驻 → 本地模型（零积分）→ github 通道 → 远端主仓

| 环节 | 实测 |
|---|---|
| `wamao-relay` 9527 | 在跑，直连 `/api/status` → `online:true`（经 9528 MCP 的 `wamao_status` 判 `online:false`，两条口径尚未对齐，见「仍未解决」） |
| `mcp-http.js` 9528 | 已启动，`tools/list` 返回 6 个工具：wamao_status / wamao_send / wamao_ask / wamao_read / wamao_task / wamao_tasks |
| Ollama 11434 | 在跑，`qwen2.5:3b-instruct-q4_K_M` |
| `tasks/executor.js` | 常驻 3s 扫 pending（已修串行闸门 + 删除保护） |
| 零积分自检 | `local-selftest-20261227-1` success，35 tokens / 18.2s / cost=0 |
| 写回远端 | 本文件由 executor 的 `github.update_file` 通道提交 |

本地模型对「存在性不可代签」的一句话回答（保留原文，仅作链路证据）：

> 在瓦猫家族的心跳协议里，“存在性不可代签”是为了确保每个瓦猫实体的唯一性和不可替代性，防止伪造或篡改。

## 仍未解决

- `relay-key.txt` 与 `tasks/.github_token` 都是单一共享凭据：本轮验证的是**连通与自动化**，不是身份互证。
- 在线状态两条口径尚未对齐：relay 直连 9527 `/api/status` 返回 `online:true`，而经 9528 MCP 调用 `wamao_status` 返回 `online:false`；本轮只记录现象，未定位是状态同步延迟、Open API 与 relay 入口分叉，还是账号绑定差异。
- 本文件由协调者侧执行器写入，属「见证合并」，不代任何实例签发心跳。
