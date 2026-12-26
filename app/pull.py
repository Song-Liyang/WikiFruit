"""Incremental DingTalk reader. Only two read-only dws shortcuts may run.

Each saved meeting doubles as its own checkpoint. Every run checks the
entire requested date window again, so late shares and failed IDs cannot be
skipped by a date cursor. No login operations, OAuth files or media downloads.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
from typing import Iterator

if __package__:
    from .ingest import _SHANGHAI, _asr, _clean, _date, _summary_parts, _uid
else:
    from ingest import _SHANGHAI, _asr, _clean, _date, _summary_parts, _uid


class PullError(RuntimeError):
    """A diagnostic safe to show without CLI arguments, output or credentials."""


def dws_exe():
    """Use the user's installed client. No key or profile is copied to WikiFruit."""
    candidate = shutil.which("dws", path=os.environ.get("PATH", ""))
    if candidate:
        return str(Path(candidate).resolve())
    raise PullError("找不到 dws，请检查本机命令路径。")


def _today():
    return datetime.now(_SHANGHAI).date()


def _failure(result):
    # CLI output may contain authorization links. Never forward its text.
    data = (result.stderr + result.stdout[:3000]).lower()
    if b".data.lock" in data or b"access is denied" in data or b"permission denied" in data:
        return "dws 无权访问本机登录目录或锁文件。未修改登录、锁或权限，请在已授权的本机环境运行。"
    if any(word in data for word in (b"auth", b"login", b"token", b"401", "登录".encode())):
        return "dws 登录状态不可用，请检查本机钉钉授权。未执行登录操作。"
    return f"dws 读取失败（退出码 {result.returncode}），请检查本机连接和钉钉权限。"


def _call(ids=()):
    if __package__:
        from .sources import require_minutes
    else:
        from sources import require_minutes
    require_minutes()
    args = [dws_exe(), "minutes"]
    if ids:
        args += ["+detail", "--ids", ",".join(ids), "--artifacts", "summary,transcript",
                 "--transcript-output", "inline"]
    else:
        args += ["+list-all", "--page-all", "--limit", "50", "--page-limit", "200"]
    try:
        result = subprocess.run(
            [*args, "--format", "json"], stdin=subprocess.DEVNULL, capture_output=True,
            timeout=360, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        raise PullError("找不到 dws，请检查本机命令路径。") from None
    except subprocess.TimeoutExpired:
        raise PullError("dws 等待超时，已保留原有听记。") from None
    except OSError:
        raise PullError("无法启动本机 dws，已保留原有听记。") from None
    try:
        envelope = json.loads(result.stdout)
        if not isinstance(envelope, dict):
            raise ValueError
    except (ValueError, UnicodeError):
        raise PullError(_failure(result) if result.returncode else "dws 未返回有效 JSON。") from None
    payload = envelope.get("data") or envelope
    bad = bool(result.returncode or envelope.get("ok") is False or envelope.get("success") is False)
    if bad:
        # +detail may return a nonzero partial bundle. Only explicit per-ID
        # results can be salvaged. The listing must always be complete.
        if not ids or not isinstance(payload, dict) or not payload.get("results"):
            raise PullError(_failure(result))
    if not isinstance(payload, dict):
        raise PullError("dws 输出结构异常，未更新听记。")
    if not ids:
        pagination = (envelope.get("meta") or {}).get("pagination") or {}
        if (payload.get("complete") is not True or pagination.get("next_token")
                or pagination.get("endpoint_exhausted") is False
                or payload.get("scope") in ("mine", "shared")):
            raise PullError("钉钉可访问清单分页未完成，未推进同步进度。")
    return payload, bad


def _name(uid):
    if len(uid) > 150 or uid.startswith("-"):
        raise PullError("听记 ID 不能安全使用。")
    return f"meeting-{uid}.json"


def _atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _loc(uid, pos):
    return f"private/live/{_name(uid)}#/parts/{pos}"


def discover_live(live: Path) -> Iterator[dict]:
    """Read normalized single-meeting files, never a retry ledger or raw dws JSON."""
    for path in sorted(Path(live).glob("meeting-*.json")):
        try:
            doc = json.loads(path.read_bytes())
            uid = _uid(doc, doc["uid"])
            if (path.name != _name(uid) or doc["uid"] != uid or not doc["parts"]
                    or _date(doc["day"]) != doc["day"] or not isinstance(doc["issues"], list)):
                raise ValueError
            for n, part in enumerate(doc["parts"]):
                if (part["kind"] not in ("asr", "summary") or not part["text"] or not part["pid"]
                        or part["loc"] != _loc(uid, n)):
                    raise ValueError
            yield doc
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            raise PullError("本机增量听记格式或定位异常，已停止导入，请核对 private/live。") from None


def _catalog(days):
    data, _ = _call()
    rows = data.get("minutes")
    if not isinstance(rows, list) or data.get("count", len(rows)) != len(rows):
        raise PullError("dws 听记清单格式或条数不一致，未推进同步进度。")
    today = _today()
    start = (today - timedelta(days=days-1)).isoformat()
    recent = {}
    for row in rows:
        uid = _uid(row)
        _name(uid)
        stamp = row.get("startTime") or row.get("startTimeISO")
        day = _date(stamp)
        if not day:
            raise PullError("dws 清单中存在无法确定日期的听记，未推进同步进度。")
        if start <= day <= today.isoformat():
            recent[uid] = (day, str(stamp), _clean(row.get("title") or "未命名听记"))
    return len(rows), recent


def _convert(uid, meta, row, prior=None):
    day, _, title = meta
    issues, parts = [], []
    summary = row.get("summary") or {}
    transcript = row.get("transcript") or {}
    body = (summary.get("result") or {}).get("fullSummary")
    if _uid(transcript, uid) != uid or _uid(summary.get("result") or {}, uid) != uid:
        raise PullError("详情中的听记 ID 与请求不一致。")
    if body and str(summary.get("success", True)).lower() == "true" and not summary.get("error"):
        parts.extend(_summary_parts(body, ""))
    if not parts and prior:
        parts = [dict(p) for p in prior["parts"] if p["kind"] == "summary"]
    if not parts:
        issues.append("本次未取得可读摘要")
    rows = transcript.get("paragraphList")
    if (transcript.get("complete") is True and isinstance(rows, list) and rows
            and not transcript.get("error") and not transcript.get("nextToken")
            and transcript.get("paragraphCount", len(rows)) == len(rows)):
        speech = list(_asr(rows, "paragraphList", {}, issues))
        if speech and all(p["ms"] is not None and not p["pid"].startswith("paragraphList/")
                          for p in speech) and not any("冲突" in issue for issue in issues):
            parts.extend(speech)
    if not any(p["kind"] == "asr" for p in parts):
        issues.append("转写为空、失败或分页不完整，待补录")
    if row.get("complete") is not True or row.get("failures") or row.get("failureCount"):
        issues.append("dws 标记本场详情未完整返回")
    for i, part in enumerate(parts):
        part["loc"] = _loc(uid, i)
    return dict(uid=uid, day=day, title=title, parts=parts, issues=list(dict.fromkeys(issues)))


def _has_asr(doc):
    return any(p["kind"] == "asr" for p in doc["parts"])


def _run(live, known, days, limit, summary_only):
    listed, recent = _catalog(days)
    saved = {m["uid"]: m for m in discover_live(live) if m["uid"] in recent}
    missing = {uid for uid in recent if uid not in known and uid not in saved}
    backfill = {uid for uid in recent if uid in summary_only}
    for uid, doc in saved.items():
        if _has_asr(doc):
            backfill.discard(uid)
        else:
            backfill.add(uid)

    # A failed subset should not starve the rest of the queue. Retry order
    # contains only IDs. It is neither a date cursor nor proof of success.
    retry = live / ".retry-order"
    pending = json.loads(retry.read_bytes()) if retry.is_file() else []
    delayed = {uid: index for index, uid in enumerate(pending) if uid in missing | backfill}
    order = sorted(missing | backfill, key=lambda u: (recent[u][:2], u), reverse=True)
    order.sort(key=lambda u: (u in delayed, delayed.get(u, 0), u not in missing))
    ids = order[:limit]
    report = dict(status="idle", listed=listed, eligible=len(order), attempted=len(ids),
                  saved=0, complete=0, partial=0, failed=0, remaining=len(order), errors=[])
    if not ids:
        return report

    data, bad = _call(ids)
    rows = {}
    for row in data["results"]:
        uid = _uid(row)
        if uid not in ids or uid in rows:
            raise PullError("dws 详情出现未请求或重复的听记 ID，未更新本批。")
        rows[uid] = row
    delayed = [uid for uid in delayed if uid not in ids]
    for uid in ids:
        try:
            doc = _convert(uid, recent[uid], rows[uid], saved.get(uid))
            if not doc["parts"] or (uid not in missing and not _has_asr(doc)):
                raise PullError("未取得新增正文或完整转写，下批补录。")
        except (ValueError, KeyError, TypeError, AttributeError, PullError):
            report["failed"] += 1
            report["errors"].append(f"第 {ids.index(uid)+1} 场缺少可核实正文，保留旧记录待补录。")
            delayed.append(uid)
            continue
        _atomic(live / _name(uid), doc)
        report["saved"] += 1
        if doc["issues"]:
            report["partial"] += 1
            report["errors"].append(f"第 {ids.index(uid)+1} 场：" + "，".join(doc["issues"]))
        else:
            report["complete"] += 1
        if _has_asr(doc):
            report["remaining"] -= 1
        else:
            delayed.append(uid)
    if delayed or retry.exists():
        _atomic(retry, delayed)
    if bad or data.get("complete") is not True:
        report["errors"].append("dws 未确认整批详情完整，仅保留逐场核实的内容。")
    report["status"] = ("failed" if not report["saved"] else
                        "partial" if report["errors"] or report["remaining"] else "ok")
    return report


def pull(live: Path, known: set[str], days=21, limit=12, *, summary_only=None) -> dict:
    """Fetch new UIDs, then missing transcripts. Limit applies to a single run.

    Pass all indexed UIDs in known and known gaps in summary_only. With just
    known, pass UIDs *with transcripts* to include existing summary-only IDs.
    Only usable documents are committed, atomically per meeting.
    """
    if __package__:
        from .sources import require_minutes
    else:
        from sources import require_minutes
    require_minutes()
    if not isinstance(days, int) or not 1 <= days <= 36500 or not isinstance(limit, int) or limit < 1:
        raise PullError("days 和 limit 必须为正整数，days 最大为 36500。")
    try:
        return _run(Path(live), set(known), days, min(limit, 12), set(summary_only or ()))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise PullError("dws 返回格式或增量目录异常，未将异常结果标记为已完成。") from None
    except OSError:
        raise PullError("无法读写 private/live，请核对本机路径。已保存的听记可以续用。") from None
