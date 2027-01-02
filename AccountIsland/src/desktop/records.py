"""Local storage and renewal calculations for the Windows app."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

MAX_BYTES = 16_000_000


def decode_records(raw: str, *, local=False) -> dict:
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ValueError("单份备份不能超过 16 MB")
    data = json.loads(raw)
    # Deleted accounts stay in the local encrypted file only. Public backups
    # and transfer files keep the original strict schema.
    if local and isinstance(data, dict) and "recent" in data:
        recent = data.pop("recent")
        if not isinstance(recent, list):
            raise ValueError("最近删除格式不正确")
        for item in recent:
            if (not isinstance(item, dict) or set(item) != {"when", "position", "account"}
                    or any(type(item[k]) is not int or item[k] < 0 for k in ("when", "position"))):
                raise ValueError("最近删除格式不正确")
    else:
        recent = []
    if set(data) != {"version", "accounts", "categories", "bindings"} or data["version"] != 3:
        raise ValueError("数据格式不正确")
    for collection, names in (
        ("accounts", "id name c user links date remind avatar url star created"),
        ("bindings", "id label value style avatar cover"),
        ("categories", "name avatar"),
    ):
        allowed = set(names.split())
        if not isinstance(data[collection], list):
            raise ValueError("缺少列表")
        entries = data[collection]
        if collection == "accounts":
            entries = entries + [entry["account"] for entry in recent]
        for item in entries:
            if not isinstance(item,dict):
                raise ValueError("记录字段不正确")
            expected = allowed.copy()
            if collection == "accounts" and "accountId" in item:
                expected.add("accountId")
                value = item["accountId"]
                if not isinstance(value,str) or len(value)>120 or value!=value.strip() or any(ord(ch)<32 for ch in value):
                    raise ValueError("账号 ID 格式不正确")
            if collection == "accounts" and "parentId" in item:
                expected.update(("parentId", "relation"))
                parent = item["parentId"]
                if (not isinstance(parent, str) or not 1 <= len(parent) <= 50
                        or not parent.isascii() or not all(ch.isalnum() or ch in "_-" for ch in parent)
                        or item.get("relation") not in ("shared", "login")):
                    raise ValueError("账号关系格式不正确")
            if collection == "accounts" and "note" in item:
                expected.add("note")
                note = item["note"]
                if not isinstance(note,str) or len(note)>300 or note!=note.strip() or any(ord(ch)<32 and ch not in "\n\t" for ch in note):
                    raise ValueError("备注格式不正确")
            if set(item) != expected:
                raise ValueError("记录字段不正确")
    accounts = data["accounts"]
    parents = {a["id"]: a.get("parentId") for a in accounts}
    if len(parents) != len(accounts):
        raise ValueError("账号标识重复")
    checked = set()
    for key in parents:
        path = set()
        while key is not None and key not in checked:
            if key in path or key not in parents:
                raise ValueError("主账号不存在或存在循环关联")
            path.add(key)
            key = parents[key]
        checked.update(path)
    return data


def atomic_write(target: Path, content: bytes):
    temp = NamedTemporaryFile(dir=target.parent, prefix=".bindly-", delete=False)
    try:
        with temp:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, target)
    finally:
        Path(temp.name).unlink(missing_ok=True)


class Vault:
    """Use the signed-in Windows user's DPAPI scope. Never write a plaintext staging file."""
    def __init__(self, folder: Path):
        from System.Security.Cryptography import DataProtectionScope, ProtectedData
        self.protector = ProtectedData
        self.scope = DataProtectionScope.CurrentUser
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "records.dat"
        self.records = {"accounts": []}

    def read(self) -> str:
        try:
            blob = self.path.read_bytes()
        except FileNotFoundError:
            return ""
        raw = bytes(self.protector.Unprotect(blob, None, self.scope)).decode()
        self.records = decode_records(raw, local=True)
        return raw

    def save(self, raw: str):
        records = decode_records(raw, local=True)
        sealed = self.protector.Protect(raw.encode(), None, self.scope)
        atomic_write(self.path, bytes(sealed))
        self.records = records


def due_count(records, today: date) -> int:
    due = 0
    for item in records["accounts"]:
        if item["date"] and item["remind"] >= 0:
            left = (date.fromisoformat(item["date"]) - today).days
            if 0 <= left <= item["remind"]:
                due += 1
    return due

