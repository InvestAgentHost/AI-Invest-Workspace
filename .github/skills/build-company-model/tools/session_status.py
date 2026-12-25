#!/usr/bin/env python3
"""Keep the main conversation small and survive session breaks (references/coordinator.md).

  python3 tools/session_status.py status WORKSPACE
      One screen (at most 20 lines): where the build is, the latest lines of raw/STATE.md, the
      document plan, the pipeline status and next command, recorded decisions, compactions and
      handovers. Use it between steps instead of opening state files.
  python3 tools/session_status.py compaction WORKSPACE [--note TEXT]
      Record that the conversation was compacted (run it right after `model_pipeline.py resume`
      when the resume follows a compaction). The delivery message reports the count.
  python3 tools/session_status.py handover WORKSPACE --stage N --next TEXT [--mirror PATH] [--unfinished]
      Hand the build to a new chat (only when this session cannot continue or the analyst asks):
      check that the next chat can continue from files alone, write raw/HANDOVER.md and print the
      line to paste into the new chat. --unfinished: the handover comes during stage N, and the
      new chat continues stage N instead of starting N+1.
      Exit 1 when something that matters exists only in this conversation.
  python3 tools/session_status.py pack WORKSPACE --ticker TICKER (--wave | --stage N) [--out DIR]
      Pack a checkpoint zip for the company folder with session_pack.py. --wave: after every
      finished wave of agents, the rolling TICKER_checkpoint_latest.zip without the cached
      documents (small; overwritten each time). --stage N: at the end of each stage,
      TICKER_checkpoint_<date>_stage<N>.zip WITH the cached documents, so a new chat could build.
      Default --out is /mnt/user-data/outputs, where the device bridge can pick the file up.
      A zip larger than --split-mb (default 20) is split into NAME.part01, NAME.part02 ... and
      NAME.parts.json (SHA-256 of the whole zip and of each part): the device bridge refuses
      files over about 25 MB (ASML run, Dec 2026). Write the parts and the .parts.json.
  python3 tools/session_status.py join DIR NAME [--force]
      Rebuild NAME from DIR/NAME.part* using DIR/NAME.parts.json and check every hash. Use it
      in a new session before session_pack.py unpack. Refuses when a different NAME already
      exists in DIR and was packed later than the parts (the packing time inside each zip decides).
      A pack that does not split removes earlier parts of the same name from its own output folder;
      older parts may remain in the company folder, and join's refusal protects the newer whole zip.
  python3 tools/session_status.py saved WORKSPACE --zip FILE --where PATH --written "NAME BYTES, NAME BYTES"
      Record a save, only with proof. FILE must exist, and every file of the save (all parts and the
      .parts.json when the zip was split) must be named in --written with the size the bridge reported.
      When PATH can be read from here, the files there are checked instead. Exit 1 records nothing.
"""
import argparse
import datetime as dt
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
STAGES = {1: "scope and research", 2: "assemble, fill the grid and build",
          3: "independent audit (step 3B)", 4: "apply the audit findings, final build and delivery"}


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_path(ws):
    return Path(ws) / "raw" / "session_log.jsonl"


def events(ws):
    p = log_path(ws)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def add_event(ws, ev):
    with open(log_path(ws), "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def state_tail(ws, n=4):
    p = Path(ws) / "raw" / "STATE.md"
    if not p.exists():
        return ["STATE.md: MISSING — write raw/STATE.md before anything else"]
    lines = [ln.rstrip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    hi = max([i for i, ln in enumerate(lines) if ln.startswith("#")], default=-1)
    head = lines[hi] if hi >= 0 else ""
    last = lines[hi + 1:]                      # the latest section only
    bullets = last[-n:]
    nxt = next((ln for ln in reversed(last) if re.match(r"(?i)^\W*next\b", ln.lstrip("-* "))), None)
    out = ["STATE: " + head[:150]] + ["  " + b[:160] for b in bullets]
    if nxt and nxt not in bullets:
        out.append("  latest 'Next': " + nxt[:150])
    return out


def decisions(ws):
    p = Path(ws) / "raw" / "decisions.md"
    if not p.exists():
        return None
    return len(re.findall(r"(?m)^#{2,3} ", p.read_text(encoding="utf-8")))


def changed_since(ws, ts):
    """Workspace files (raw/, outputs/, layout.json, model.json) changed after time ts."""
    n = 0
    for base in ("raw", "outputs"):
        for f in (Path(ws) / base).rglob("*"):
            if f.is_file() and "cache" not in f.relative_to(ws).parts and f.name != "session_log.jsonl" \
                    and f.stat().st_mtime > ts:
                n += 1
    for name in ("layout.json", "model.json"):
        f = Path(ws) / name
        if f.is_file() and f.stat().st_mtime > ts:
            n += 1
    return n


def save_line(ws, ev):
    saves = [e for e in ev if e.get("event") == "saved"]
    if not saves:
        return ("saved to the company folder: NEVER — after each finished wave of agents run "
                "session_status.py pack --wave, write the zip to the company folder, then saved")
    last = saves[-1]
    ts = last.get("ts") or dt.datetime.strptime(last["at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=dt.timezone.utc).timestamp()
    mins = int((dt.datetime.now(dt.timezone.utc).timestamp() - ts) // 60)
    return "last saved to the company folder: %d min ago (%s, %d saves) | files changed since: %d" % (
        mins, last.get("zip", "?"), len(saves), changed_since(ws, ts))


def cmd_status(ws):
    ws = Path(ws)
    lines = ["WORKSPACE " + str(ws.resolve())]
    lines += state_tail(ws)
    plan = ws / "raw" / "document_plan.json"
    if plan.exists():
        counts = {}
        for d in json.loads(plan.read_text(encoding="utf-8")).get("documents", []):
            counts[d.get("status", "planned")] = counts.get(d.get("status", "planned"), 0) + 1
        lines.append("document plan: " + ", ".join("%s %d" % kv for kv in sorted(counts.items())))
    try:
        import model_pipeline
        st = model_pipeline.status(ws)
        lines.append("pipeline: %s | next: %s" % (st.get("status"), str(st.get("next"))[:140]))
        if st.get("checks_not_passing"):
            lines.append("checks NOT passing: %s | open %s" % ("; ".join(st["checks_not_passing"])[:300],
                                                               Path(st["run"]) / "RESULT.md"))
        if st.get("open_questions"):
            lines.append("open questions of the assembling agents: %d (raw/open_questions.json)" % st["open_questions"])
    except Exception as exc:  # status must never stop the session
        lines.append("pipeline: unavailable (%s)" % str(exc)[:120])
    n = decisions(ws)
    lines.append("decisions.md: %s" % ("MISSING — log every analyst answer with model_pipeline.py decide" if n is None
                                       else "%d entries" % n))
    ev = events(ws)
    comp = [e for e in ev if e.get("event") == "compaction"]
    hand = [e for e in ev if e.get("event") == "handover"]
    lines.append("compactions: %d | handovers: %d%s" % (
        len(comp), len(hand), (" | last stage handed over: %s" % hand[-1]["stage"]) if hand else ""))
    lines.append(save_line(ws, ev))
    print("\n".join(lines[:20]))
    return 0


def cmd_compaction(ws, note):
    add_event(ws, {"event": "compaction", "at": now(), "note": note or ""})
    n = sum(1 for e in events(ws) if e.get("event") == "compaction")
    print("compaction recorded (%d so far). Next: read the status screen; do not re-read the reference files "
          "in full; reload only the section the current step needs." % n)
    return 0


def cmd_handover(ws, stage, nxt, mirror, unfinished=False):
    ws = Path(ws)
    problems = []
    state = ws / "raw" / "STATE.md"
    if not state.exists():
        problems.append("raw/STATE.md is missing")
    else:
        age = dt.datetime.now().timestamp() - state.stat().st_mtime
        if age > 3600:
            problems.append("raw/STATE.md was last written %d minutes ago: record this stage's results first"
                            % (age // 60))
    if decisions(ws) is None:
        problems.append("raw/decisions.md is missing: log the analyst's answers with model_pipeline.py decide "
                        "(answers written only into STATE.md or this chat are not carried as decisions)")
    tasks = ws / "raw" / "codex_tasks_state.json"
    if tasks.exists():
        running = [k for k, v in json.loads(tasks.read_text(encoding="utf-8")).get("tasks", {}).items()
                   if v.get("status") in ("running", "started")]
        if running:
            problems.append("workers still running: %s" % ", ".join(running[:5]))
    if problems:
        print("HANDOVER BLOCKED:\n- " + "\n- ".join(problems))
        return 1
    nxt_stage = stage if unfinished else stage + 1
    template = ("Continue the %s model build, stage %d (%s)" + (", which is not finished" if unfinished else "") +
                ". Workspace: %s (restore the newest *_stage*.zip there with session_pack.py unpack, or "
                "*_checkpoint_latest.zip if it is newer; a zip saved in parts is rebuilt first with "
                "session_status.py join). First run "
                "`python3 <skill>/scripts/model_pipeline.py resume <workspace>`, then "
                "`python3 <skill>/tools/session_status.py status <workspace>`. Next step: %s")
    resume = template % (ws.resolve().name, nxt_stage, STAGES.get(nxt_stage, "next stage"),
                         mirror or ws.resolve(), nxt)
    (ws / "raw" / "HANDOVER.md").write_text(
        "# Handover %s stage %d (%s), %s\n\nPaste into a new chat:\n\n%s\n" % (
            "during" if unfinished else "after", stage, STAGES.get(stage, ""), now(), resume), encoding="utf-8")
    add_event(ws, {"event": "handover", "at": now(), "stage": stage, "next": nxt, "unfinished": bool(unfinished)})
    print("HANDOVER READY. Save the stage now: session_status.py pack %s --ticker <TICKER> --stage %d, write "
          "the zip to the company folder (and mirror raw/ and outputs/ when the bridge allows), then "
          "session_status.py saved. Then paste this into a new chat:\n%s" % (ws, stage, resume))
    return 0


SPLIT_MB = 20


def split_zip(path, limit_mb):
    """Split PATH into PATH.partNN of at most limit_mb and write PATH.parts.json. Returns the files to copy."""
    path = Path(path)
    for old in list(path.parent.glob(path.name + ".part*")):   # parts of an earlier save of the same name
        old.unlink()
    limit = int(limit_mb * 1024 * 1024)
    if path.stat().st_size <= limit:
        return [path]
    parts, data = [], path.read_bytes()
    for i in range(0, len(data), limit):
        part = path.with_name("%s.part%02d" % (path.name, len(parts) + 1))
        part.write_bytes(data[i:i + limit])
        parts.append({"file": part.name, "bytes": part.stat().st_size,
                      "sha256": hashlib.sha256(part.read_bytes()).hexdigest()})
    manifest = path.with_name(path.name + ".parts.json")
    manifest.write_text(json.dumps({"name": path.name, "bytes": len(data),
                                    "sha256": hashlib.sha256(data).hexdigest(), "parts": parts}, indent=1),
                        encoding="utf-8")
    return [path.with_name(x["file"]) for x in parts] + [manifest]


def packed_at(data):
    """Packing time written inside a checkpoint zip by session_pack.py ("" when there is none)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return str(json.loads(z.read("MANIFEST.json")).get("created_utc") or "")
    except (zipfile.BadZipFile, KeyError, ValueError):
        return ""


def cmd_join(d, name, force=False):
    d = Path(d)
    man = json.loads((d / (name + ".parts.json")).read_text(encoding="utf-8"))
    chunks = []
    for x in man["parts"]:
        b = (d / x["file"]).read_bytes()
        if hashlib.sha256(b).hexdigest() != x["sha256"]:
            print("JOIN FAILED: %s does not match its hash; copy it again" % x["file"])
            return 1
        chunks.append(b)
    data = b"".join(chunks)
    if hashlib.sha256(data).hexdigest() != man["sha256"]:
        print("JOIN FAILED: the joined file does not match the manifest hash")
        return 1
    target = d / man["name"]
    if target.exists() and not force and hashlib.sha256(target.read_bytes()).hexdigest() != man["sha256"] \
            and not packed_at(data) > (packed_at(target.read_bytes()) or "9"):
        print("JOIN REFUSED: %s already exists and differs from the parts (it is %s, the parts' manifest %s). "
              "A whole zip written after the parts is the newer save; use it. Pass --force only if the parts "
              "are the newer save." % (target.name,
                                       dt.datetime.fromtimestamp(target.stat().st_mtime).isoformat(timespec="minutes"),
                                       dt.datetime.fromtimestamp((d / (name + ".parts.json")).stat().st_mtime)
                                       .isoformat(timespec="minutes")))
        return 1
    target.write_bytes(data)
    print("joined %s (%.1f MB, %d parts, hashes checked)" % (d / man["name"], len(data) / 1e6, len(man["parts"])))
    return 0


def cmd_pack(ws, ticker, wave, stage, out, split_mb=SPLIT_MB):
    ws = Path(ws)
    if not re.match(r"^[A-Za-z0-9.\-]+$", ticker or ""):
        print("--ticker must be the ticker (letters, digits, '.' or '-')")
        return 2
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if wave:
        name, docs = "%s_checkpoint_latest.zip" % ticker.upper(), False
    else:
        name, docs = "%s_checkpoint_%s_stage%d.zip" % (ticker.upper(), dt.date.today().isoformat(), stage), True
    cmd = [sys.executable, str(SKILL / "scripts" / "session_pack.py"), "pack", str(ws), str(out / name)]
    if docs:
        cmd.append("--include-docs")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not (out / name).is_file():
        print("PACK FAILED: " + (r.stdout + r.stderr).strip()[-300:])
        return 1
    size = (out / name).stat().st_size
    files = split_zip(out / name, split_mb)
    what = ("it" if len(files) == 1 else "these %d files (the zip is split: the bridge refuses files over about "
            "25 MB; rebuild later with session_status.py join): %s" % (len(files), ", ".join(f.name for f in files)))
    print("packed %s (%.1f MB, %s cached documents). Now write %s to the company folder (device bridge; "
          "overwrite allowed for the _latest file), then run: session_status.py saved %s --zip %s --where "
          "\"<company folder>\" --written \"%s\"%s" % (
              out / name, size / 1e6, "with" if docs else "without", what, ws, out / name,
              ", ".join("%s %d" % (f.name, f.stat().st_size) for f in files),
              "" if len(files) == 1 else " (sizes as the bridge reports them). Do NOT write the whole zip. An older whole "
              "%s in the company folder is out of date now: move it to _to_delete/ and say so" % name))
    return 0


def cmd_saved(ws, zipf, where, written=""):
    z = Path(zipf)
    if not z.is_file():
        print("SAVE NOT RECORDED: %s does not exist. Run session_status.py pack first." % z)
        return 1
    manifest = z.with_name(z.name + ".parts.json")
    need = {z.name: z.stat().st_size}
    if manifest.is_file():
        parts = json.loads(manifest.read_text(encoding="utf-8"))["parts"]
        need = {**{x["file"]: x["bytes"] for x in parts}, manifest.name: manifest.stat().st_size}
    folder = Path(where)
    if folder.is_dir():
        have = {f.name: f.stat().st_size for f in folder.iterdir() if f.is_file()}
    else:
        have = {m.group(1): int(m.group(2)) for m in re.finditer(r"([^\s,;:]+)[\s:]+(\d+)", written or "")}
    wrong = ["%s (%s)" % (n, "not there" if n not in have else "%d bytes, expected %d" % (have[n], b))
             for n, b in need.items() if have.get(n) != b]
    if wrong:
        print("SAVE NOT RECORDED. Files of this save not proven in the company folder: %s. Write them, then pass "
              "--written \"NAME BYTES, ...\" with what the bridge reported." % "; ".join(wrong[:12]))
        return 1
    rec = {"event": "saved", "at": now(), "zip": z.name, "where": where,
           # the zip's own creation time, to the fraction of a second: whatever changed after it was packed
           # is not in it
           "ts": z.stat().st_mtime, "files": sorted(need), "bytes": z.stat().st_size,
           "sha256": hashlib.sha256(z.read_bytes()).hexdigest()}
    add_event(ws, rec)
    n = sum(1 for e in events(ws) if e.get("event") == "saved")
    print("save recorded (%d so far): %s -> %s" % (n, z.name, where))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status"); s.add_argument("workspace")
    c = sub.add_parser("compaction"); c.add_argument("workspace"); c.add_argument("--note")
    h = sub.add_parser("handover"); h.add_argument("workspace"); h.add_argument("--stage", type=int, required=True)
    h.add_argument("--next", required=True); h.add_argument("--mirror")
    h.add_argument("--unfinished", action="store_true", help="the stage is not finished: the new chat continues it")
    k = sub.add_parser("pack"); k.add_argument("workspace"); k.add_argument("--ticker", required=True)
    g = k.add_mutually_exclusive_group(required=True)
    g.add_argument("--wave", action="store_true"); g.add_argument("--stage", type=int)
    k.add_argument("--out", default="/mnt/user-data/outputs")
    k.add_argument("--split-mb", type=float, default=SPLIT_MB)
    j = sub.add_parser("join"); j.add_argument("dir"); j.add_argument("name")
    j.add_argument("--force", action="store_true", help="overwrite an existing different NAME")
    v = sub.add_parser("saved"); v.add_argument("workspace"); v.add_argument("--zip", required=True)
    v.add_argument("--where", required=True)
    v.add_argument("--written", default="", help="files and sizes the bridge reported as written")
    a = ap.parse_args(argv)
    if a.cmd == "pack":
        return cmd_pack(a.workspace, a.ticker, a.wave, a.stage, a.out, a.split_mb)
    if a.cmd == "join":
        return cmd_join(a.dir, a.name, a.force)
    if a.cmd == "saved":
        return cmd_saved(a.workspace, a.zip, a.where, a.written)
    if a.cmd == "status":
        return cmd_status(a.workspace)
    if a.cmd == "compaction":
        return cmd_compaction(a.workspace, a.note)
    return cmd_handover(a.workspace, a.stage, a.next, a.mirror, a.unfinished)


if __name__ == "__main__":
    sys.exit(main())
