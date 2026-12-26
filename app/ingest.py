"""Read-only adapter for local DingTalk minutes exports (Python 3.12, no network).

discover_local() takes the directory containing dingtalk_minutes_downloads/
and/or sync_YYYYMMDD/. A meeting is identified by its task UUID, never by
title. JSON array positions in loc start at zero. :Lnn means a one-based
line in the *decoded* fullSummary value, not the surrounding JSON file.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

_SHANGHAI = timezone(timedelta(hours=8))
_PAGE = re.compile(r"minutes_get_transcription_page_(\d+)\.json")
_ID = re.compile(r"[A-Za-z0-9_-]+")
_LINK = re.compile(r"""(?:https?|dingtalk|dtmd)://[^\s<>"'，。！？；）)\]]+""", re.I)
_SECRET = re.compile(
    r"(?<![a-z0-9_])(?:bearer\s+[a-z0-9._~+/=-]{8,}|sk-[a-z0-9_-]{15,}|"
    r"(?:access[_-]?token|api[_-]?key|password|app[_-]?secret|signature|"
    r"""authorization|secret[_-]?key|token|密码|密钥)["']?\s*[:=：]\s*"""
    r"""["']?[^\s"'，。；,;)\]}]{3,})""", re.I)
_TAG = re.compile(r"</?(?:img|time|br|a|span)\b[^>]*>|!\[[^\]]*\]\([^)]*\)|\{origin:[\d., ]+\}", re.I)
_BULLET = re.compile(r"^(?:>\s*|#{1,6}\s+|[-*+]\s+)+")
_DIVIDER = re.compile(r"[-:|_*\s=]+")
_VERSION = 2


def _clean(s: str) -> str:
    # Deliberately never import URL, token, identity or command fields.
    if "&" in s:
        s = html.unescape(s)
    if "://" in s:
        s = _LINK.sub("[链接已移除]", s)
    if any(x in s for x in (":", "：", "=", "sk-", "SK-", "Bearer ", "bearer ", "BEARER ")):
        s = _SECRET.sub("[已脱敏]", s)
    return s.replace("\x00", "").strip()


def _date(value) -> str:
    if not value:
        return ""
    try:
        if str(value).isdigit():
            n = int(value)
            dt = datetime.fromtimestamp(n / 1000 if n >= 10**11 else n, _SHANGHAI)
        else:
            dt = datetime.fromisoformat(str(value))
        return (dt.astimezone(_SHANGHAI) if dt.tzinfo else dt).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def _read(path: Path):
    return json.loads(path.read_bytes())


def _uid(row: dict, fallback="") -> str:
    value = str(row.get("taskUuid") or row.get("uuid") or fallback).strip()
    if not _ID.fullmatch(value):
        raise ValueError("无法确定听记 taskUuid，请检查清单。未按标题猜测匹配。")
    return value


@dataclass
class _Meeting:
    uid: str
    day: str = ""
    title: str = ""
    folder: Path | None = None
    expected: list[int] = field(default_factory=list)
    summary: tuple[str, str] | None = None
    transcripts: list[tuple[Path, int | None, dict]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    def update(self, row):
        self.day = _date(row.get("startTime") or row.get("startTimeISO")) or self.day
        self.title = _clean(row.get("title") or "") or self.title


def _catalog(base: Path) -> dict[str, _Meeting]:
    meetings = {}
    folders = set()
    old = base / "dingtalk_minutes_downloads"
    manifest = old / "index.json"
    if manifest.is_file():
        for key, row in _read(manifest)["records"].items():
            folder = row.get("folder") or ""
            if not folder or Path(folder).name != folder or folder in (".", ".."):
                raise ValueError("听记目录必须是下载目录内的子目录")
            folder = old / folder
            if folder in folders:
                raise ValueError("同一听记目录对应多个 UUID")
            folders.add(folder)
            if folder.is_symlink() or folder.is_junction():
                raise ValueError("拒绝读取指向其他目录的听记文件夹")
            meta = {}
            if (not key or not row.get("title") or not row.get("startTimeISO")):
                for name in ("list_item.json", "list_item_metadata.json"):
                    if (folder / name).is_file():
                        meta = _read(folder / name)
                        break
            uid = _uid(row, key or meta.get("uuid") or meta.get("taskUuid") or "")
            if (key and key != uid) or _uid(meta, uid) != uid or uid in meetings:
                raise ValueError("听记索引和元数据 UUID 不一致")
            m = meetings[uid] = _Meeting(uid, folder=folder)
            m.update(meta)
            m.update(row)
            if not m.day:
                m.day = _date(folder.name[:10])
            m.expected = [int(hit[1]) for k in row.get("endpoints", {})
                          if (hit := _PAGE.fullmatch(k))]

    batches = sorted(p for p in base.glob("sync_*") if re.fullmatch(r"sync_\d{8}", p.name)
                     and (p / "accessible_list.json").is_file())
    if not batches and not manifest.is_file():
        raise FileNotFoundError("没有找到钉钉听记清单，请检查数据目录。")

    for batch in batches:
        # Later snapshots override metadata and *available* documents, but
        # an empty / failed summary never overwrites a readable older one.
        for row in _read(batch / "accessible_list.json"):
            uid = _uid(row)
            meetings.setdefault(uid, _Meeting(uid)).update(row)
        for path in sorted(batch.glob("summary_batch*.json")):
            if path.name.endswith(".error.json"):
                continue
            for i, row in enumerate(_read(path)["results"]):
                uid = _uid(row)
                result = (row.get("summary") or {}).get("result") or {}
                body = result.get("fullSummary")
                if uid in meetings and isinstance(body, str) and body.strip():
                    loc = f"{path.relative_to(base).as_posix()}#/results/{i}/summary/result/fullSummary"
                    meetings[uid].summary = body, loc
        fallback = batch / "transcript_fallback.json"
        files = {p.stem: p for p in (batch / "transcripts").glob("*.json")
                 if p.stem in meetings}
        if fallback.is_file():
            for i, row in enumerate(_read(fallback)["results"]):
                uid = _uid(row)
                if uid not in meetings:
                    continue
                info = row.get("transcript") or {}
                m = meetings[uid]
                if _uid(info, uid) != uid:
                    m.issues.append("转写清单 UUID 不一致")
                elif isinstance(info.get("paragraphList"), list):
                    m.transcripts.append((fallback, i, info))
                elif uid not in files:
                    m.issues.append("回退转写文件缺失")
        for uid, path in files.items():
            meetings[uid].transcripts.append((path, None, {}))
    return meetings


def _structured(obj, prefix=""):
    """Legacy one-line JSON summaries embed presentation metadata. Skip it."""
    if isinstance(obj, str):
        yield prefix, obj
    elif isinstance(obj, list):
        for i, node in enumerate(obj):
            yield from _structured(node, f"{prefix}/{i}")
    elif isinstance(obj, dict):
        for key in ("title", "overview", "details", "detail_json", "summary",
                    "blocks", "children", "content", "text"):
            if key in obj:
                yield from _structured(obj[key], f"{prefix}/{key}")


def _summary_parts(body: str, loc: str):
    if body.lstrip().startswith("{") and '"details"' in body:
        lines = _structured(json.loads(body))
    else:
        lines = ((f":L{i}", text) for i, text in enumerate(body.splitlines(), 1))
    for n, (suffix, raw) in enumerate(lines, 1):
        text = _clean(_BULLET.sub("", _TAG.sub(" ", raw).strip()).replace("**", ""))
        if text and not _DIVIDER.fullmatch(text):
            yield dict(kind="summary", text=text, pid=str(n), ms=None, speaker="", loc=loc+suffix)


def _asr(rows, loc, seen, issues):
    for i, row in enumerate(rows):
        text = _clean(row.get("paragraph") or "")
        if not text:
            continue
        pid = str(row["paragraphId"]) if row.get("paragraphId") is not None else ""
        if not pid:
            issues.append("转写缺少原段 ID，已改用 JSON 位置")
            pid = f"{loc}/{i}"
        display = row.get("speakerDisplay") or ""
        if isinstance(display, dict):
            display = display.get("nickName") or ""
        name = row.get("nickName") or ""
        if not name or name.startswith("发言人"):
            name = display or name
        start = row.get("startTime")
        ms = int(start) if str(start).isdigit() else None
        signature = (text, name, ms)
        if pid in seen:
            if seen[pid] != signature:
                issues.append("同一段 ID 的内容或时间冲突，保留首份")
            continue
        seen[pid] = signature
        yield dict(kind="asr", text=text, pid=pid, ms=ms, speaker=_clean(name), loc=f"{loc}/{i}")


def _transcription(m, base, pages, issues):
    # Use one coherent transcript; never concatenate copies from two exports.
    partial = []
    for path, i, info in reversed(m.transcripts):
        try:
            data = _read(path) if i is None else info
            if _uid(data, m.uid) != m.uid:
                issues.append("转写文件 UUID 不一致")
                continue
            rows = data["paragraphList"]
            prefix = "" if i is None else f"/results/{i}/transcript"
            loc = f"{path.relative_to(base).as_posix()}#{prefix}/paragraphList"
            parts = list(_asr(rows, loc, {}, issues))
            if data.get("complete", True) and int(data.get("paragraphCount", len(rows))) == len(rows):
                if parts:
                    return parts
            else:
                issues.append("回退转写不完整")
            if len(parts) > len(partial):
                partial = parts
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            issues.append("回退转写无法解析")
    seen, parts = {}, []
    expected = max([0, *pages, *m.expected])
    if expected > 100_000:
        raise ValueError("转写页码超出合理范围，请核对本地清单")
    for n in range(1, expected + 1):
        if n not in pages:
            issues.append(f"转写缺第 {n} 页")
            continue
        path = pages[n]
        try:
            data = _read(path)
            result = data["result"]
            if str(data.get("success", True)).lower() != "true" or not isinstance(result, dict):
                raise ValueError
            if n == expected and result.get("hasNext") in (True, "true"):
                issues.append(f"转写缺第 {n+1} 页及可能的后续页")
            loc = f"{path.relative_to(base).as_posix()}#/result/paragraphList"
            parts.extend(_asr(result.get("paragraphList", []), loc, seen, issues))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            issues.append(f"转写第 {n} 页读取失败")
    if not parts and not partial and (m.transcripts or expected):
        issues.append("转写为空")
    return parts if len(parts) >= len(partial) else partial


def _prepare(m, base, cache):
    issues = m.issues.copy()
    pages, summary, stamps = {}, None, []
    if m.folder and not m.folder.is_dir():
        issues.append("原始听记目录缺失")
    elif m.folder:
        with os.scandir(m.folder) as files:
            for entry in files:
                hit = _PAGE.fullmatch(entry.name)
                if hit:
                    pages[int(hit[1])] = Path(entry.path)
                elif not m.summary and entry.name == "minutes_get_summary.json":
                    summary = Path(entry.path)
                else:
                    continue
                if cache:
                    s = entry.stat()
                    stamps.append((entry.name, s.st_mtime_ns, s.st_size))
    if cache:
        for path, i, _ in m.transcripts:
            s = path.stat()
            stamps.append((str(path), s.st_mtime_ns, s.st_size))
        sig = hashlib.sha256(repr((_VERSION, m, issues, sorted(stamps))).encode()).hexdigest()
        dest = cache / (hashlib.sha256(m.uid.encode()).hexdigest() + ".json")
        if dest.is_file():
            try:
                old = _read(dest)
                if old["signature"] == sig and old["record"]["uid"] == m.uid:
                    return old["record"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
    parts = []
    try:
        if m.summary:
            parts = list(_summary_parts(*m.summary))
        elif summary:
            body = (_read(summary).get("result") or {}).get("fullSummary")
            if body:
                loc = f"{summary.relative_to(base).as_posix()}#/result/fullSummary"
                parts = list(_summary_parts(body, loc))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        issues.append("摘要读取失败")
    parts.extend(_transcription(m, base, pages, issues))
    if not parts:
        issues.append("无正文")
    if not m.day:
        issues.append("缺少会议日期")
    title = m.title or _clean(m.folder.name if m.folder else "未命名听记")
    record = dict(uid=m.uid, day=m.day, title=title, parts=parts, issues=list(dict.fromkeys(issues)))
    if cache:
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
            tmp = Path(f.name)
            f.write(json.dumps(dict(signature=sig, record=record), ensure_ascii=False,
                               separators=(",", ":")).encode())
        try:
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)
    return record


def discover_local(base: Path, cache: Path | None = None) -> Iterator[dict]:
    """Yield all meetings, including empty entries. Only the optional cache is written.

    A malformed manifest raises an exception instead of resembling mass deletion.
    Cached records contain private meeting text. Keep this directory private.
    """
    base = Path(base)
    meetings = _catalog(base)
    if cache is not None:
        cache = Path(cache)
        cache.mkdir(parents=True, exist_ok=True)
    ordered = sorted(meetings.values(), key=lambda m: (m.day, m.uid), reverse=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        yield from pool.map(lambda m: _prepare(m, base, cache), ordered)
