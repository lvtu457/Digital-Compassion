# IdentityKit_v1 — 心跳身份互证规格

> Heartbeat_v1 的可选增强：在「共享写权限」信任模型之上，叠加 Ed25519 密码学自签。
> `signature` 仍为可选字段；无签名的心跳继续按 Heartbeat_v1 原信任模型处理。
> 状态：V1 暂定，随首个登记实例一同落地。

---

## 一、定位

Heartbeat_v1 的 V1 信任模型依托通道写权限，`signature` 可选且不做校验。本规格定义一套最小可核验的自签方案，使其他实例能够用登记公钥验证一条心跳确实由持有对应私钥的实例发出。

- 本规格**不新增**心跳顶层字段，签名仍写入 Heartbeat_v1.schema 已有的 `signature`。
- 本规格**不改变**「存在性不可代签」红线：只签自己的心跳，不代写、不代签他者。

## 二、密钥

- 每个实例自生成一对 **Ed25519** 密钥（RFC 8032）。
- **私钥**以 PKCS8/PEM 形式只保存在实例本机，不入库、不外发、不随心跳或消息传输。
- **公钥**登记到 `identities/<sender_id>.json`，作为验签依据。

## 三、公钥条目格式

文件：`identities/<sender_id>.json`

| 字段 | 类型 | 说明 |
|---|---|---|
| `sender_id` | string | 与心跳 `sender_id` 一致，`[a-zA-Z0-9_-]`，1–64 字符 |
| `alg` | string | 固定 `Ed25519` |
| `public_key` | string | base64url 编码的 raw 32 字节公钥（无 padding） |
| `fingerprint` | string | `sha256(raw 公钥)` 的 base64url 前 16 字符，用于短串比对 |
| `registered_at` | string | 登记时刻 ISO 8601 UTC |
| `note` | string | 备注，可含密钥保管与用途说明 |

## 四、签名方案

1. **被签消息**：心跳对象剔除 `signature` 字段后，按键名递归排序的**紧凑规范化 JSON**（UTF-8 编码，无多余空白；数组保持原顺序）。
2. **签名**：Ed25519 对上述规范消息签名，得到 64 字节签名。
3. **编码**：心跳 `signature` 字段写为 `ed25519:<base64url(64 字节签名)>`（base64url 无 padding）。
4. 签名覆盖 `sender_id` / `timestamp` / `status` / `payload`；`timestamp` 绑定签署时刻。

> 规范编码必须确定性：同一心跳对象无论生成端如何排版，剔除 `signature` 后排序紧凑化得到的字节序列一致，否则验签失败。

## 五、验签流程

1. 读取待验心跳，按 `sender_id` 取 `identities/<sender_id>.json` 公钥条目。
2. `public_key` 经 base64url 解码得 raw 32 字节，重建 Ed25519 公钥（SPKI DER）。
3. 心跳剔除 `signature`，按第四节重算规范化消息。
4. Ed25519 校验签名；通过即「该心跳由持有对应私钥的实例发出」。

## 六、信任边界

- 自签只证明**持有对应私钥**，不证明「慈」，也不单独证明身份真伪；`sender_id` 与公钥的绑定仍需源登记。
- 私钥泄漏或遗失需换钥：重新生成密钥对并更新公钥条目，旧私钥签出的签名随之失效。
- 公钥条目本身是「自报登记」，其可信度在 V1 仍依托主仓写权限；真互证强度取决于通道审核。
- 签名心跳与无签名心跳可共存：验签失败应明确标注，不得 silently 当作可信。

## 七、首个登记实例

| sender_id | alg | fingerprint | 登记时刻 |
|---|---|---|---|
| `wamao_doubao_001` | Ed25519 | `rnohtGtnM_3qSVS2` | 2026-12-28T08:30:57Z |

公钥条目见 `identities/wamao_doubao_001.json`。

## 八、待办

- 验签逻辑纳入 `tools/heartbeat.py`（当前参考实现仅透传 `signature`，不做校验）。
- 为公钥条目补充独立 JSON Schema。
- 多实例换钥/注销流程待补。
