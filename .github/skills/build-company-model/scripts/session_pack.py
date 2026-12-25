#!/usr/bin/env python3
"""
session_pack.py - pack, verify and restore a skill workspace as one checkpoint zip.

Use it when the session's computer is not the analyst's computer (cloud sessions): at each
checkpoint pack the workspace and send the zip to the analyst; in a new session restore it
before planning anything. Host-neutral, Python standard library only.

  python3 session_pack.py pack   WORKSPACE OUT.zip [--include PATH ...] [--include-docs] [--exclude PATH ...]
  python3 session_pack.py verify ZIP
  python3 session_pack.py unpack ZIP DEST [--overwrite]

pack     Puts the listed paths (relative to WORKSPACE) into OUT.zip with MANIFEST.json: one entry per
         file with its relative path, size and sha256. Default paths, when they exist:
         raw/ market/ outputs/ model.json layout.json STATE.md state.json decisions.md. Large cached source documents
         (raw/cache, raw/docs, market/docs and any folder named "cache" under an included folder) are
         left out unless --include-docs is given. Symbolic links are never followed or packed.
         Prints a short receipt (file count, bytes, zip sha256).
verify   Reads the zip and checks every file against MANIFEST.json (hash and size), and that the zip holds
         no file the manifest does not list. Exit 0 = intact, 1 = damaged.
unpack   Verifies first, then extracts into DEST. Refuses (exit 1, nothing written) when any hash differs,
         when a path is absolute or would land outside DEST, or when DEST already holds a DIFFERENT file at
         the same path (use --overwrite to replace those). Identical existing files are left as they are.
"""
import argparse
import hashlib
import json
import os
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath

MANIFEST = "MANIFEST.json"
DEFAULT_PATHS = ["raw", "market", "outputs", "model.json", "layout.json", "STATE.md", "state.json", "decisions.md"]
DOC_DIRS = {"raw/cache", "raw/docs", "market/docs"}
FORMAT = "session_pack/1"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_doc(rel):
    parts = PurePosixPath(rel).parts
    for i in range(1, len(parts)):
        if "/".join(parts[:i]) in DOC_DIRS:
            return True
    # any folder literally named "cache" holds cached documents
    return "cache" in parts[:-1]


def collect(workspace, includes, include_docs=False, excludes=()):
    ws = Path(workspace).resolve()
    if not ws.is_dir():
        raise SystemExit(f"workspace not found: {ws}")
    excl = {PurePosixPath(e.strip("/")).as_posix() for e in excludes}
    files, skipped_docs = [], 0
    for inc in includes:
        rel_inc = PurePosixPath(inc.strip("/")).as_posix()
        if rel_inc.startswith("..") or os.path.isabs(inc):
            raise SystemExit(f"include path must be inside the workspace: {inc}")
        p = ws / rel_inc
        if p.is_symlink() or not p.exists():
            continue
        cands = [p] if p.is_file() else sorted(q for q in p.rglob("*"))
        for q in cands:
            if q.is_symlink() or not q.is_file():
                continue
            rel = q.relative_to(ws).as_posix()
            if any(rel == e or rel.startswith(e + "/") for e in excl):
                continue
            if not include_docs and _is_doc(rel):
                skipped_docs += 1
                continue
            files.append((rel, q))
    seen, out = set(), []
    for rel, q in files:
        if rel not in seen:
            seen.add(rel)
            out.append((rel, q))
    return out, skipped_docs


def pack(workspace, out_zip, includes=None, include_docs=False, excludes=()):
    includes = includes or DEFAULT_PATHS
    out_zip = Path(out_zip).resolve()
    files, skipped = collect(workspace, includes, include_docs, excludes)
    entries = []
    tmp = out_zip.with_suffix(out_zip.suffix + ".tmp")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for rel, q in files:
            if q.resolve() == out_zip or q.resolve() == tmp:
                continue
            data = q.read_bytes()
            z.writestr(rel, data)
            entries.append({"path": rel, "size": len(data), "sha256": sha256_bytes(data)})
        manifest = {"format": FORMAT, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "workspace_name": Path(workspace).resolve().name, "includes": list(includes),
                    "include_docs": bool(include_docs), "docs_left_out": skipped, "files": entries}
        z.writestr(MANIFEST, json.dumps(manifest, indent=1))
    os.replace(tmp, out_zip)
    receipt = {"zip": str(out_zip), "files": len(entries), "bytes": sum(e["size"] for e in entries),
               "docs_left_out": skipped, "zip_sha256": sha256_file(out_zip)}
    return receipt


def _safe_rel(name):
    if not name or name.startswith("/") or name.startswith("\\") or ":" in name.split("/")[0]:
        return None
    p = PurePosixPath(name.replace("\\", "/"))
    if any(part in ("..", "") for part in p.parts) or p.is_absolute():
        return None
    return p.as_posix()


def verify(zip_path):
    """Return (ok, problems, manifest)."""
    problems = []
    try:
        z = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, FileNotFoundError) as e:
        return False, [f"cannot open zip: {e}"], None
    with z:
        names = set(z.namelist())
        if MANIFEST not in names:
            return False, ["MANIFEST.json missing"], None
        try:
            manifest = json.loads(z.read(MANIFEST))
        except json.JSONDecodeError as e:
            return False, [f"MANIFEST.json unreadable: {e}"], None
        listed = set()
        for e in manifest.get("files", []):
            rel = e.get("path", "")
            if _safe_rel(rel) is None:
                problems.append(f"unsafe path in manifest: {rel!r}")
                continue
            listed.add(rel)
            if rel not in names:
                problems.append(f"missing from zip: {rel}")
                continue
            info = z.getinfo(rel)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                problems.append(f"symbolic link not allowed: {rel}")
                continue
            data = z.read(rel)
            if len(data) != e.get("size") or sha256_bytes(data) != e.get("sha256"):
                problems.append(f"hash or size mismatch: {rel}")
        for n in names - listed - {MANIFEST}:
            if not n.endswith("/"):
                problems.append(f"file not in manifest: {n}")
    return not problems, problems, manifest


def unpack(zip_path, dest, overwrite=False):
    ok, problems, manifest = verify(zip_path)
    if not ok:
        return {"ok": False, "problems": problems, "written": 0}
    dest = Path(dest).resolve()
    plan, conflicts = [], []
    with zipfile.ZipFile(zip_path) as z:
        for e in manifest["files"]:
            rel = _safe_rel(e["path"])
            raw_target = dest / rel
            # check every existing part of the path BEFORE resolving it: a symbolic link inside DEST
            # (a folder or the file itself) must never redirect a write
            part = dest
            for name in PurePosixPath(rel).parts:
                part = part / name
                if part.is_symlink():
                    return {"ok": False, "problems": [f"destination path is a symbolic link: {rel}"], "written": 0}
            target = raw_target.resolve()
            if dest != target and dest not in target.parents:
                return {"ok": False, "problems": [f"path escapes destination: {rel}"], "written": 0}
            if target.exists():
                if sha256_file(target) == e["sha256"]:
                    continue
                if not overwrite:
                    conflicts.append(rel)
                    continue
            plan.append((rel, target))
        if conflicts:
            return {"ok": False, "problems": [f"destination holds a different file: {c}" for c in conflicts]
                    + ["nothing written; use --overwrite to replace them"], "written": 0}
        for rel, target in plan:
            target.parent.mkdir(parents=True, exist_ok=True)
            data = z.read(rel)
            tmp = target.with_name(target.name + ".unpack_tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
    return {"ok": True, "problems": [], "written": len(plan), "files": len(manifest["files"]),
            "dest": str(dest), "created_utc": manifest.get("created_utc")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("workspace")
    p.add_argument("out_zip")
    p.add_argument("--include", action="append", help="path relative to WORKSPACE (repeatable); default: "
                   + " ".join(DEFAULT_PATHS))
    p.add_argument("--exclude", action="append", default=[])
    p.add_argument("--include-docs", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("zip")
    u = sub.add_parser("unpack")
    u.add_argument("zip")
    u.add_argument("dest")
    u.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "pack":
        r = pack(a.workspace, a.out_zip, a.include, a.include_docs, a.exclude)
        print(json.dumps(r))
        return 0
    if a.cmd == "verify":
        ok, problems, manifest = verify(a.zip)
        print(json.dumps({"ok": ok, "files": len((manifest or {}).get("files", [])), "problems": problems[:20]}))
        return 0 if ok else 1
    r = unpack(a.zip, a.dest, a.overwrite)
    print(json.dumps({k: v for k, v in r.items() if k != "problems"} | {"problems": r["problems"][:20]}))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
