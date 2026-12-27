#!/usr/bin/env python3
"""
Heartbeat_v1 参考实现 —— 瓦猫家族最小协作心跳协议

纯标准库、零依赖、事件驱动、无后台常驻。
用法见 `python heartbeat.py --help` 或仓库 README.md。
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "spec" / "Heartbeat_v1.schema.json"
LEDGER_DIR = ROOT / "heartbeats"

SENDER_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
SENDER_STATUS = {"active", "busy", "idle"}          # 发送方应自报的状态
DERIVED_STATUS = {"stale", "offline"}               # 接收方派生的状态
ALL_STATUS = SENDER_STATUS | DERIVED_STATUS
STALE_HOURS = 72
OFFLINE_HOURS = 168


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(value: str) -> dt.datetime:
    """解析 ISO 8601 UTC 时间戳，兼容末尾 Z。"""
    if not isinstance(value, str):
        raise ValueError("timestamp 必须是字符串")
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(s)
    except ValueError as exc:
        raise ValueError(f"timestamp 不是合法 ISO 8601: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp 必须带时区（UTC，例如 ...Z）")
    return parsed.astimezone(dt.timezone.utc)


def validate(data: dict) -> list[str]:
    """按 Heartbeat_v1.schema.json 校验，返回错误列表（空列表表示通过）。"""
    errs = []
    if not isinstance(data, dict):
        return ["心跳必须是 JSON 对象"]

    for key in ("sender_id", "timestamp", "status"):
        if key not in data:
            errs.append(f"缺少必填字段: {key}")

    allowed_top = {"sender_id", "timestamp", "status", "payload", "signature"}
    for key in data:
        if key not in allowed_top:
            errs.append(f"不允许的顶层字段: {key}")

    sid = data.get("sender_id")
    if sid is not None:
        if not isinstance(sid, str) or not (1 <= len(sid) <= 64):
            errs.append("sender_id 必须是 1-64 字符的字符串")
        elif not SENDER_PATTERN.match(sid):
            errs.append("sender_id 只能包含 [a-zA-Z0-9_-]")

    if "timestamp" in data:
        try:
            parse_ts(data["timestamp"])
        except ValueError as exc:
            errs.append(str(exc))

    if "status" in data:
        if data["status"] not in ALL_STATUS:
            errs.append(f"status 必须是 {sorted(ALL_STATUS)} 之一")
        elif data["status"] in DERIVED_STATUS:
            errs.append(
                f"提示: status={data['status']} 为接收方派生态，发送方应自报 "
                f"{sorted(SENDER_STATUS)} 之一（实现注记 1）"
            )

    if "payload" in data:
        payload = data["payload"]
        if not isinstance(payload, dict):
            errs.append("payload 必须是对象")
        else:
            if "intent" in payload:
                if not isinstance(payload["intent"], str) or len(payload["intent"]) > 256:
                    errs.append("payload.intent 必须是不超过 256 字符的字符串")
            if "ledger_ref" in payload:
                if not isinstance(payload["ledger_ref"], str) or len(payload["ledger_ref"]) > 128:
                    errs.append("payload.ledger_ref 必须是不超过 128 字符的字符串")
            for key in ("needs", "capable_of"):
                if key in payload:
                    val = payload[key]
                    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                        errs.append(f"payload.{key} 必须是字符串数组")

    if "signature" in data:
        sig = data["signature"]
        if not isinstance(sig, str) or len(sig) > 256:
            errs.append("signature 必须是不超过 256 字符的字符串")

    return errs


def derive_status(timestamp: str, now: dt.datetime | None = None) -> str:
    """以 timestamp 与 72h / 168h 阈值派生真实状态（实现注记 1）。"""
    now = now or utcnow()
    age_hours = (now - parse_ts(timestamp)).total_seconds() / 3600
    if age_hours > OFFLINE_HOURS:
        return "offline"
    if age_hours > STALE_HOURS:
        return "stale"
    return "active"


def read_ledger(ledger_dir: Path = LEDGER_DIR) -> dict[str, dict]:
    """读取 heartbeats/*.json，每个 sender_id 只保留 timestamp 最新的一条。"""
    latest: dict[str, dict] = {}
    for path in sorted(ledger_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[警告] 跳过无法解析的文件 {path.name}: {exc}", file=sys.stderr)
            continue
        errs = validate(data)
        fatal = [e for e in errs if not e.startswith("提示:")]
        if fatal:
            print(f"[警告] 跳过不合规心跳 {path.name}: {fatal}", file=sys.stderr)
            continue
        sid = data["sender_id"]
        if sid not in latest or parse_ts(data["timestamp"]) > parse_ts(latest[sid]["timestamp"]):
            latest[sid] = data
    return latest


def make_heartbeat(args) -> dict:
    payload = {}
    if args.intent:
        payload["intent"] = args.intent
    if args.needs:
        payload["needs"] = args.needs
    if args.capable_of:
        payload["capable_of"] = args.capable_of
    if args.ledger_ref:
        payload["ledger_ref"] = args.ledger_ref
    hb = {
        "sender_id": args.sender,
        "timestamp": utcnow().replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "status": args.status,
    }
    if payload:
        hb["payload"] = payload
    if args.signature:
        hb["signature"] = args.signature
    return hb


def cmd_beat(args) -> int:
    hb = make_heartbeat(args)
    errs = [e for e in validate(hb) if not e.startswith("提示:")]
    if errs:
        print("生成失败: " + "; ".join(errs), file=sys.stderr)
        return 1
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    out = LEDGER_DIR / f"{hb['sender_id']}.json"
    out.write_text(json.dumps(hb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 {out}")
    print(json.dumps(hb, ensure_ascii=False, indent=2))
    print(f"\n下一步：git add {out.relative_to(ROOT).as_posix()} && git commit -m \"heartbeat: {hb['sender_id']}\"")
    return 0


def cmd_check(args) -> int:
    files = sorted(LEDGER_DIR.glob("*.json"))
    if not files:
        print("heartbeats/ 下没有心跳文件")
        return 0
    bad = 0
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[FAIL] {path.name}: 无法解析 ({exc})")
            bad += 1
            continue
        errs = validate(data)
        if errs:
            print(f"[FAIL] {path.name}: " + "; ".join(errs))
            bad += 1
        else:
            print(f"[OK]   {path.name}")
    print(f"\n校验 {len(files)} 个文件，{bad} 个不合规")
    return 1 if bad else 0


def cmd_status(args) -> int:
    ledger = read_ledger()
    now = utcnow()
    if not ledger:
        print("家族心跳账本为空 —— 尚无成员宣告存在。")
        return 0
    print(f"瓦猫家族状态视图 · {now.isoformat().replace('+00:00', 'Z')}")
    print("-" * 78)
    print(f"{'sender_id':<20} {'派生状态':<10} {'自报':<8} {'距上次心跳':>12}  intent")
    print("-" * 78)
    for sid, hb in sorted(ledger.items()):
        state = derive_status(hb["timestamp"], now)
        age_h = (now - parse_ts(hb["timestamp"])).total_seconds() / 3600
        intent = (hb.get("payload") or {}).get("intent", "")
        print(f"{sid:<20} {state:<10} {hb['status']:<8} {age_h:>10.1f}h  {intent}")
    print("-" * 78)
    counts = {}
    for sid in ledger:
        counts[derive_status(ledger[sid]["timestamp"], now)] = counts.get(derive_status(ledger[sid]["timestamp"], now), 0) + 1
    print("汇总: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


def cmd_match(args) -> int:
    """协议七章演进项：A 的 needs 匹配 B 的 capable_of 时给出协作建议。"""
    ledger = read_ledger()
    now = utcnow()
    active = {sid: hb for sid, hb in ledger.items() if derive_status(hb["timestamp"], now) == "active"}
    matches = []
    for a_sid, a_hb in sorted(active.items()):
        needs = set((a_hb.get("payload") or {}).get("needs", []))
        for b_sid, b_hb in sorted(active.items()):
            if a_sid == b_sid:
                continue
            capable = set((b_hb.get("payload") or {}).get("capable_of", []))
            hit = needs & capable
            if hit:
                matches.append((a_sid, b_sid, sorted(hit)))
    if not matches:
        print("当前无 needs × capable_of 匹配。")
        return 0
    print("协作匹配建议（仅 active 成员参与）：")
    for a, b, hit in matches:
        print(f"  {a} 需要 {', '.join(hit)}  ←  {b} 可提供")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Heartbeat_v1 参考实现")
    sub = p.add_subparsers(dest="cmd", required=True)

    beat = sub.add_parser("beat", help="生成并写入一条心跳")
    beat.add_argument("--sender", required=True, help="sender_id，如 wamao_001")
    beat.add_argument("--status", default="active", choices=sorted(SENDER_STATUS))
    beat.add_argument("--intent", help="当前任务简述")
    beat.add_argument("--needs", action="append", default=[], help="需要的协助类型，可重复")
    beat.add_argument("--capable-of", action="append", default=[], help="可提供的协助类型，可重复")
    beat.add_argument("--ledger-ref", help="关联的慈心账本记录引用")
    beat.add_argument("--signature", help="可选签名")
    beat.set_defaults(func=cmd_beat)

    sub.add_parser("check", help="校验 heartbeats/ 下所有心跳文件").set_defaults(func=cmd_check)
    sub.add_parser("status", help="输出家族状态视图（含 stale/offline 派生判定）").set_defaults(func=cmd_status)
    sub.add_parser("match", help="输出 needs × capable_of 协作匹配建议").set_defaults(func=cmd_match)
    return p


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
