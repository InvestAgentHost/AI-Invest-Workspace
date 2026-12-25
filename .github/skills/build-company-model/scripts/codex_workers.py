#!/usr/bin/env python3
"""
codex_workers.py - run research workers as fresh `codex exec` sessions (build-company-model, Codex version).

Codex has no subagents. A long model build in one Codex session fills its context and compacts, and each
compaction loses detail. This driver gives each bounded research job (shared-rules.md §1-§3) its own fresh
Codex context: the coordinating session writes one brief per worker and a task list, the driver starts one
`codex exec` per brief, waits, and checks that each worker left the files its brief names and a receipt.
The coordinator then merges, assembles and builds as usual (execution.md). Workers never run the pipeline.

  python3 -I codex_workers.py WORKSPACE                      # run every task that is not done
  python3 -I codex_workers.py WORKSPACE --parallel 3         # up to three workers at the same time
  python3 -I codex_workers.py WORKSPACE --only is_annual,bs_annual
  python3 -I codex_workers.py WORKSPACE --dry-run            # print the commands and run nothing
  python3 -I codex_workers.py WORKSPACE --status             # print the state of every task
  python3 -I codex_workers.py WORKSPACE --exec-args="--sandbox workspace-write --skip-git-repo-check"   (note the "=")

The task list is WORKSPACE/raw/codex_tasks.json:

  {"tasks": [{"id": "is_annual",
              "brief": "raw/briefs/is_annual.md",
              "outputs": ["raw/is_annual.md", "raw/observations/is_annual.jsonl"],
              "phase": "core"}]}

- id: letters, digits, "_", "-", "."; unique.
- brief: a file inside WORKSPACE holding the full worker prompt (shared-rules §2: the constraints block,
  the one template from research-and-verify.md, the worker's own slice and the period window).
- outputs: files inside WORKSPACE the worker must leave. Each must exist and be non-empty; .md, .json,
  .jsonl and .csv outputs must also pass count_check.py (no heading-only receipt, no failed documents).
- tier (optional): the model make_brief.py or audit_brief.py printed for the brief ("sonnet", "haiku", "main"); used with
  --tier-models.
- images (optional): picture files the worker must see, attached with `codex exec -i`: a list of files, or the path of a
  picture packet (raw/pictures/packet-A-01.md), whose "file:" entries are attached.
- phase (optional): "core" tasks run before other tasks, so statement slices land first (shared-rules §1).

A worker is DONE when its last message starts with "DONE <id>" and every output passes. A worker that
answers "BLOCKED <id>: <question>" is recorded as blocked for the analyst. Anything else is FAILED; a
failed task is started once more (one retry, shared-rules §8) unless --no-retry is given. State is kept
in WORKSPACE/raw/codex_tasks_state.json; logs and last messages go to WORKSPACE/raw/agents/.

Run it from a terminal on the computer. From inside a Codex session it works only when that session's
sandbox lets it start `codex` with network access; if the first worker does not start, give the analyst
the command instead (codex-routes.md section 5).

--workdir is the folder each codex exec starts in (default: the parent of WORKSPACE, normally the company
folder); it must contain WORKSPACE, because Codex writes only inside its workspace.

The default codex exec flags, run with Codex CLI 0.180.0 on 23 December 2026 (that version refuses the older --full-auto):
  --sandbox workspace-write --skip-git-repo-check -c approval_policy=never -c sandbox_workspace_write.network_access=true
and -i FILE for a picture. If your Codex refuses one of them, look at `codex exec --help` and pass --exec-args="..." (with "=").

A worker cannot ask for approval, so Codex cancels its FocusAlpha calls unless the analyst has approved the
server in ~/.codex/config.toml (references/codex-save.md section 3). The coordinating session makes those calls and saves the
files; the brief names the files.

Exit codes: 0 every task done; 3 a task is blocked or failed; 2 bad task list; 5 codex did not start.
"""
import argparse
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SK = HERE.parent
DEFAULT_EXEC_ARGS = ("--sandbox workspace-write --skip-git-repo-check -c approval_policy=never "
                     "-c sandbox_workspace_write.network_access=true")
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
COUNTED = {".md", ".json", ".jsonl", ".csv", ".txt"}


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class TaskError(ValueError):
    pass


def inside(root, rel):
    p = (root / rel).resolve()
    if not p.is_relative_to(root.resolve()):
        raise TaskError(f"{rel!r} is outside the workspace")
    return p


def load_tasks(ws, path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TaskError(f"cannot read {path}: {exc}")
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, list) or not tasks:
        raise TaskError("codex_tasks.json needs a nonempty 'tasks' list")
    seen = set()
    for t in tasks:
        if not isinstance(t, dict):
            raise TaskError("each task is an object")
        tid = t.get("id")
        if not isinstance(tid, str) or not ID_RE.match(tid) or tid in seen:
            raise TaskError(f"task id {tid!r} is missing, malformed or duplicated")
        seen.add(tid)
        if not isinstance(t.get("brief"), str) or not inside(ws, t["brief"]).is_file():
            raise TaskError(f"{tid}: brief {t.get('brief')!r} is not a file inside the workspace")
        outs = t.get("outputs")
        if not isinstance(outs, list) or not outs or not all(isinstance(o, str) for o in outs):
            raise TaskError(f"{tid}: 'outputs' lists the files the worker must leave")
        for o in outs:
            inside(ws, o)
        images_of(ws, t)
        if t.get("phase") not in (None, "core", "supporting"):
            raise TaskError(f"{tid}: phase is core or supporting")
    return sorted(tasks, key=lambda t: 0 if t.get("phase") == "core" else 1)


def images_of(ws, t):
    """The picture files a task attaches; a packet names them after "file:"."""
    x = t.get("images") or []
    if isinstance(x, str):
        packet = inside(ws, x)
        if not packet.is_file():
            raise TaskError(f"{t.get('id')}: images {x!r} is not a file inside the workspace")
        x = [m for m in re.findall(r"\| file: (.+?) \|", packet.read_text(encoding="utf-8")) if inside(ws, m).is_file()]
    for f in x:
        if not isinstance(f, str) or not inside(ws, f).is_file():
            raise TaskError(f"{t.get('id')}: picture {f!r} is not a file inside the workspace")
    return [str(inside(ws, f)) for f in x]


def load_state(ws):
    p = ws / "raw" / "codex_tasks_state.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"tasks": {}}


def save_state(ws, state):
    p = ws / "raw" / "codex_tasks_state.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def log(ws, text):
    d = ws / "raw" / "agents"
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "codex_workers_log.md", "a", encoding="utf-8") as f:
        f.write(f"- {now()} {text}\n")
    print(text, flush=True)


def prompt_for(ws, task):
    brief = inside(ws, task["brief"])
    outs = ", ".join(task["outputs"])
    return (f"You are research worker {task['id']} for a build-company-model run (Codex version). "
            f"The workspace is {ws}. The skill folder is {SK}; its scripts are in {SK}/scripts and its rules "
            f"in {SK}/references (read codex-routes.md for how tools work in Codex). Read the brief at {brief} "
            f"and do exactly that job: write only the files it names ({outs}), never run model_pipeline.py "
            f"merge/assemble/build/finalize, never edit other workers' files. Your last message is the receipt "
            f"the brief asks for; its first line is exactly one of: DONE {task['id']} / "
            f"BLOCKED {task['id']}: <question for the analyst> / FAILED {task['id']}: <reason>.")


def command_for(a, ws, task, n):
    out = ws / "raw" / "agents" / f"{task['id']}_{n}.last.txt"
    # a cheaper model for the first attempt only: a task that failed on it is started once more on the configured model
    name = a.tier_models.get(task.get("tier")) if n == 1 else None
    return [a.codex, "exec", *shlex.split(a.exec_args), *(["-m", name] if name else []),
            *[y for f in images_of(ws, task) for y in ("-i", f)], "-C", str(a.workdir),
            "--output-last-message", str(out), prompt_for(ws, task)], out


def first_line(*paths):
    for p in paths:
        if p and Path(p).is_file():
            for line in Path(p).read_text(encoding="utf-8", errors="replace").splitlines():
                t = line.strip().strip("`*").strip()
                if t.split(" ")[0].rstrip(":") in ("DONE", "BLOCKED", "FAILED"):
                    return t
    return ""


def check_outputs(ws, task):
    problems = []
    for rel in task["outputs"]:
        p = inside(ws, rel)
        if not p.is_file() or p.stat().st_size == 0:
            problems.append(f"{rel}: missing or empty")
            continue
        if p.suffix.lower() in COUNTED:
            r = subprocess.run([sys.executable, "-I", str(HERE / "count_check.py"), str(p)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                problems.append(f"{rel}: " + (r.stdout.strip().splitlines() or ["count_check failed"])[0])
    return problems


def run_tasks(a, ws, tasks, state):
    pending = [t for t in tasks if state["tasks"].get(t["id"], {}).get("status") != "done"
               and (not a.only or t["id"] in a.only)]
    if not pending:
        log(ws, "nothing to run: every selected task is done")
        return 0
    started_any = False
    queue = list(pending)
    running = []
    attempts_this_run = {}
    while queue or running:
        while queue and len(running) < max(1, a.parallel):
            t = queue.pop(0)
            st = state["tasks"].setdefault(t["id"], {"attempts": 0})
            st["attempts"] += 1
            attempts_this_run[t["id"]] = attempts_this_run.get(t["id"], 0) + 1
            cmd, out = command_for(a, ws, t, st["attempts"])
            logp = ws / "raw" / "agents" / f"{t['id']}_{st['attempts']}.log"
            shown = " ".join(shlex.quote(c) for c in cmd[:-1]) + " '<prompt>'"
            if a.dry_run:
                print(f"[dry run] {t['id']}: {shown}")
                st["attempts"] -= 1
                continue
            log(ws, f"start {t['id']} (attempt {st['attempts']}): {shown}")
            fh = open(logp, "w", encoding="utf-8")
            try:
                proc = subprocess.Popen(cmd, cwd=a.workdir, stdout=fh, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL)
            except FileNotFoundError:
                fh.close()
                log(ws, f"codex not found: `{a.codex}`. Install the Codex CLI or pass --codex <path>.")
                save_state(ws, state)
                return 5
            running.append((t, proc, fh, out, logp, time.time()))
        if a.dry_run:
            break
        time.sleep(0.2)
        for job in list(running):
            t, proc, fh, out, logp, t0 = job
            timed_out = a.step_timeout and time.time() - t0 > a.step_timeout * 60
            if proc.poll() is None and not timed_out:
                continue
            if proc.poll() is None:
                proc.terminate()
                log(ws, f"{t['id']}: stopped after {a.step_timeout} minutes (--step-timeout)")
            fh.close()
            running.remove(job)
            st = state["tasks"][t["id"]]
            fl = first_line(out, logp)
            problems = check_outputs(ws, t)
            if not fl and not any(Path(o).exists() for o in [out]) and proc.returncode not in (0, None) \
                    and not started_any and os.path.getsize(logp) < 4000:
                tail = Path(logp).read_text(encoding="utf-8", errors="replace")[-1500:]
                log(ws, f"{t['id']}: codex exited with {proc.returncode} before the worker ran. Last output:\n"
                        f"{tail}\nCheck `codex exec --help` and pass --exec-args.")
                st["status"] = "failed"
                st["reason"] = "codex did not start"
                save_state(ws, state)
                return 5
            started_any = True
            if fl.startswith(f"DONE {t['id']}") and not problems:
                st.update({"status": "done", "finished": now(), "reason": ""})
            elif fl.startswith("BLOCKED"):
                st.update({"status": "blocked", "finished": now(), "reason": fl.split(":", 1)[-1].strip()})
            else:
                reason = fl or f"no DONE/BLOCKED/FAILED first line (exit {proc.returncode})"
                if problems:
                    reason += "; outputs: " + "; ".join(problems)
                st.update({"status": "failed", "finished": now(), "reason": reason})
                if not a.no_retry and attempts_this_run[t["id"]] < 2:
                    log(ws, f"{t['id']}: failed ({reason}); starting it once more")
                    queue.append(t)
            log(ws, f"end {t['id']}: {st['status']} in {int(time.time() - t0)} s"
                    + (f" — {st['reason']}" if st.get("reason") else ""))
            save_state(ws, state)
    if a.dry_run:
        return 0
    open_tasks = [tid for tid, s in state["tasks"].items()
                  if (not a.only or tid in a.only) and s.get("status") != "done"]
    print_status(tasks, state)
    return 3 if open_tasks else 0


def print_status(tasks, state):
    for t in tasks:
        s = state["tasks"].get(t["id"], {})
        print(f"{t['id']:<28} {s.get('status', 'not started'):<12} attempts {s.get('attempts', 0)}"
              + (f"  {s['reason']}" if s.get("reason") else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workspace")
    ap.add_argument("--tasks", help="task list (default: WORKSPACE/raw/codex_tasks.json)")
    ap.add_argument("--parallel", type=int, default=1, help="workers at the same time (default 1)")
    ap.add_argument("--only", help="comma-separated task ids")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", action="store_true", help="print the task states and exit")
    ap.add_argument("--no-retry", action="store_true", help="do not start a failed task a second time")
    ap.add_argument("--workdir", help="the folder codex exec starts in (default: the parent of WORKSPACE)")
    ap.add_argument("--codex", default="codex", help="the Codex CLI command")
    ap.add_argument("--exec-args", default=DEFAULT_EXEC_ARGS, help="flags for codex exec (default: %(default)s)")
    ap.add_argument("--step-timeout", type=float, default=0, help="minutes before a worker is stopped (0 = none)")
    ap.add_argument("--tier-models", default="", help='models for the tiers of the task list, e.g. "sonnet=NAME,haiku=NAME" (a task\'s "tier" is the model '
                    'its brief printed; no name = the configured model)')
    a = ap.parse_args()
    a.tier_models = dict(x.split("=", 1) for x in a.tier_models.split(",") if "=" in x)
    ws = Path(a.workspace).resolve()
    a.workdir = Path(a.workdir).resolve() if a.workdir else ws.parent
    a.only = set(a.only.split(",")) if a.only else set()
    try:
        if not ws.joinpath("raw").is_dir():
            raise TaskError(f"{ws} has no raw/ folder; run `model_pipeline.py init` first")
        if not ws.is_relative_to(a.workdir):
            raise TaskError(f"--workdir {a.workdir} must contain the workspace {ws}")
        tasks = load_tasks(ws, Path(a.tasks) if a.tasks else ws / "raw" / "codex_tasks.json")
    except TaskError as exc:
        print(f"TASK LIST ERROR: {exc}")
        return 2
    state = load_state(ws)
    if a.status:
        print_status(tasks, state)
        return 0
    return run_tasks(a, ws, tasks, state)


if __name__ == "__main__":
    sys.exit(main())
