"""Read sanitized DingTalk archives without extracting or executing them.

Only the index, transport manifest, meeting metadata, summary and numbered
transcript pages are read. Each snapshot is validated before returning it.
Missing pages and empty meetings are explicit record-level issues. Corrupt
containers, bad checksums and ambiguous identities raise PackError.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from typing import Iterator
from zipfile import BadZipFile, LargeZipFile, ZipFile
from zlib import error as ZlibError

if __package__:
    from .ingest import _PAGE, _asr, _clean, _date, _summary_parts, _uid
else:
    from ingest import _PAGE, _asr, _clean, _date, _summary_parts, _uid


_NAME = re.compile(r"dingtalk-sync-\d{4}.*-sanitized\.zip", re.I)
_INFO = "minutes_get_info.json"
_SUMMARY = "minutes_get_summary.json"
_INDEX = "raw_index.json"
_MANIFEST = "transport_manifest.json"
_MEMBER_LIMIT = 64 * 1024**2
_TOTAL_LIMIT = 1024**3


class PackError(ValueError):
    """Input error. Messages do not echo meeting content or error payloads."""


def _proofs(manifest):
    result = {}
    for row in (manifest if isinstance(manifest, list) else manifest["members"]):
        path = row.get("member") or row["file"]
        if path in result:
            raise PackError("传输清单存在重复路径")
        received = row.get("transportSha256") or row["transport_sha256"]
        source = row.get("sourceSha256") or row["source_sha256"]
        if not all(re.fullmatch("[0-9a-fA-F]{64}", s) for s in (received, source)):
            raise PackError("传输清单的校验值格式不正确")
        result[path] = (received.lower(), source.lower())
    return result


class _Archive:
    def __init__(self, z: ZipFile, name: str):
        self.z, self.name = z, name
        self.groups = {}
        self.proofs = {}
        self.sizes = 0
        names = set()
        for item in z.infolist():
            path = item.filename
            if path in names:
                raise PackError("包内存在重复文件名")
            names.add(path)
            if item.is_dir():
                continue
            member = PurePosixPath(path)
            filename = member.name
            if filename not in (_INFO, _SUMMARY) and not _PAGE.fullmatch(filename):
                continue
            if (member.is_absolute() or ".." in member.parts or "\\" in path
                    or str(member) != path or member.parent == PurePosixPath(".")):
                raise PackError("听记端点路径异常")
            self.groups.setdefault(str(member.parent), set()).add(filename)
        if _MANIFEST in names:
            self.proofs = _proofs(self.read(_MANIFEST)[0])
        self.index = self.read(_INDEX)[0]["records"] if _INDEX in names else {}
        if not self.groups:
            raise PackError("没有找到可识别的听记端点")

    def read(self, member: str):
        item = self.z.getinfo(member)
        self.sizes += item.file_size
        if item.file_size > _MEMBER_LIMIT or self.sizes > _TOTAL_LIMIT:
            raise PackError("听记 JSON 大小超出限制")
        data = self.z.read(item)
        digest = sha256(data).hexdigest()
        if member in self.proofs:
            received, source = self.proofs[member]
            if digest != received:
                raise PackError(f"{PurePosixPath(member).name} 传输校验不通过")
        else:
            source = digest
        return json.loads(data), source

    @staticmethod
    def check(meta, name, source):
        entry = (meta.get("endpoints") or {}).get(name)
        expected = entry.get("sha256") if isinstance(entry, dict) else None
        if expected and source != expected.lower():
            raise PackError(f"{name} 与采集清单校验值不一致")

    def meeting(self, folder: str, files: set[str]):
        if _INFO not in files:
            raise PackError("存在缺少元数据的听记目录，无法核对身份")
        data, source = self.read(f"{folder}/{_INFO}")
        info = data["result"]
        uid = _uid(info)
        meta = self.index.get(uid, {})
        if meta.get("folder") and meta["folder"] not in (folder, PurePosixPath(folder).name):
            raise PackError("听记目录与清单不一致")
        self.check(meta, _INFO, source)
        day = _date(info.get("startTime") or info.get("startTimeISO"))
        title = _clean(info.get("title") or "未命名听记")
        issues, parts = [], []
        if not day:
            issues.append("缺少会议日期")
        root = f"{self.name}!/{folder}/"

        def endpoint(name):
            data, source = self.read(f"{folder}/{name}")
            self.check(meta, name, source)
            result = data.get("result")
            if str(data.get("success", True)).lower() != "true" or not isinstance(result, dict):
                issues.append(f"{name} 未返回有效结果")
                return {}
            if result.get("taskUuid") and _uid(result) != uid:
                raise PackError(f"{name} 与听记 UUID 不符")
            return result

        if _SUMMARY in files:
            text = endpoint(_SUMMARY).get("fullSummary")
            if text:
                parts.extend(_summary_parts(text, root+_SUMMARY+"#/result/fullSummary"))
        elif _SUMMARY in (meta.get("endpoints") or {}):
            issues.append("缺少清单所列摘要")

        pages = {}
        for filename in files:
            if hit := _PAGE.fullmatch(filename):
                n = int(hit[1])
                if n in pages or n < 1:
                    raise PackError("转写页码重复或无效")
                pages[n] = filename
        if not pages:
            issues.append("无转写页")
        if meta.get("transcriptionComplete") in (False, "false"):
            issues.append("清单标记转写未完成")
        declared = int(meta.get("transcriptionPages", len(pages)))
        if declared != len(pages):
            issues.append(f"清单声明 {declared} 页，实际 {len(pages)} 页")
        expected = max([declared, *pages, *(int(h[1]) for name in (meta.get("endpoints") or {})
                                            if (h := _PAGE.fullmatch(name)))])
        if expected > 100_000:
            raise PackError("转写页码异常")
        seen, count = {}, 0
        for n in range(1, expected+1):
            if n not in pages:
                issues.append(f"转写缺第 {n} 页")
                continue
            name = pages[n]
            result = endpoint(name)
            if n == expected and result.get("hasNext") in (True, "true"):
                issues.append(f"转写缺第 {n+1} 页及可能的后续页")
            rows = result.get("paragraphList") or []
            if not rows:
                issues.append(f"转写第 {n} 页为空")
            count += len(rows)
            parts.extend(_asr(rows, root+name+"#/result/paragraphList", seen, issues))
        if count != int(meta.get("transcriptionParagraphs", count)):
            issues.append("原始段落数与采集清单不一致")
        if not parts:
            issues.append("无正文")
        return dict(uid=uid, title=title, day=day, issues=list(dict.fromkeys(issues)), parts=parts)


def _snapshot(path):
    try:
        with ZipFile(path) as z:
            archive = _Archive(z, path.name)
            rows = [archive.meeting(folder, files) for folder, files in archive.groups.items()]
            if len({m["uid"] for m in rows}) != len(rows):
                raise PackError("同一归档内存在多个相同 UUID 的听记目录")
            return sorted(rows, key=lambda m: (m["day"], m["uid"]))
    except PackError as exc:
        raise PackError(f"{path.name} 读取失败，{exc}") from exc
    except (OSError, BadZipFile, LargeZipFile, ZlibError, RuntimeError, KeyError, TypeError,
            ValueError, AttributeError, OverflowError, EOFError) as exc:
        raise PackError(f"{path.name} 结构或数据异常（{type(exc).__name__}）") from exc


def discover_packs(folder: Path) -> Iterator[dict]:
    """Read sanitized snapshots from oldest to newest, for application in order.

    A UID may be present in consecutive snapshots. Consumers should upsert by
    UID and decline to replace a complete transcript with a partial export.
    The global raw_index may list other meetings not included in this snapshot.
    """
    folder = Path(folder)
    if not folder.exists():
        return
    paths = [folder] if folder.is_file() else folder.iterdir()
    selected = [p for p in paths if p.is_file() and _NAME.fullmatch(p.name)]
    for path in sorted(selected, key=lambda p: (re.sub(r"\D", "", p.name), p.name)):
        yield from _snapshot(path)
