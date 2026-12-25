# Saving a FocusAlpha result to a file in Codex

Read this before the first call to FocusAlpha. It is the same page in build-company-model,
company-market-data and audit-company-model (Codex versions).

**The rule:** a data result goes from the tool to a file. It is not printed into the conversation and no number is
retyped. Scripts read the file.

## 1. Which route

| What this Codex session has | Route |
|---|---|
| A tool that runs JavaScript with a global `tools` object (`exec`; every model that Codex CLI 0.180.0 lists except gpt-5.5) | Section 2. Any size. |
| Data tools that are called directly and answer as text (gpt-5.5 and older models) | Section 4. Small results only. |
| No FocusAlpha tools | Say so once, record it, and use the files and shell routes of the skill. |

Find the exact tool names first; they depend on the server's name in the Codex configuration:

```js
text(ALL_TOOLS.filter(t => /focusalpha/i.test(t.name)).map(t => t.name));
```

## 2. Save the result with a program

Change the four constants at the top and leave the rest as it is. `DEST` and `SK` are full paths; `SK` is the folder of this
skill. Where another page of the skill says `_save_result_to_file: true` or "the harness saves it", use this program
instead and leave that parameter out.

```js
// @exec: {"yield_time_ms": 120000}
const TOOL = "mcp__focusalpha__<tool>";
const ARGS = { code: String.raw`async () => { /* the recipe from the skill, unchanged */ }` };
const DEST = "/full/path/WORKSPACE/.../name.txt";
const SK = "/full/path/of/the/skill";

const quote = x => "'" + x.replaceAll("'", "'\\''") + "'";
const shell = async cmd => {
  const r = await tools.exec_command({ cmd, login: false, yield_time_ms: 30000 });
  if (r.exit_code !== 0) throw new Error("shell " + r.exit_code + ": " + String(r.output).slice(0, 400));
  return r.output;
};
const res = await tools[TOOL](ARGS);
let s = (res.content || []).filter(c => c.type === "text").map(c => c.text).join("");
if (!s && res.structuredContent) s = JSON.stringify(res.structuredContent);
if (res.isError || !s) { text({ error: true, answer: s.slice(0, 600) }); exit(); }
let h = 0x811c9dc5;
for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 0x01000193) >>> 0;
const part = quote(DEST + ".part");
await shell(`mkdir -p ${quote(DEST.slice(0, DEST.lastIndexOf("/")))} && : > ${part}`);
for (let i = 0; i < s.length;) {
  let j = Math.min(i + 30000, s.length);
  const c = s.charCodeAt(j - 1);
  if (j < s.length && c >= 0xd800 && c <= 0xdbff) j--;
  await shell(`printf %s ${quote(s.slice(i, j))} >> ${part}`);
  i = j;
}
const args = JSON.stringify(ARGS);
text(await shell(`python3 -I ${quote(SK + "/scripts/mcp_file.py")} finish ${part} ${quote(DEST)} --chars ${s.length} ` +
  `--hash ${h.toString(16).padStart(8, "0")} --tool ${TOOL} --args ${quote(args.length < 1500 ? args : "in the payload")}`));
```

The only output is one line: `saved <path> (<n> characters, hash <h>)`. `NOT SAVED` or an error: make the call again. Never
repair a file by hand, and never print the result with `text()` to look at it. Read parts of it with a script.

- FocusAlpha: ask for large pages (`limit` 200 to 1000) and save each page of `next_cursor` under its own name.
- A refusal ("credits used up", "not on your plan") is a short text and is saved like any other result. The skill's scripts
  stop on it. Tell the analyst at once.
- Files must be inside the folder Codex may write to (the folder it was started in).

## 3. Approval

- In a normal session Codex asks the analyst before it calls a data tool, unless the server is set to be approved. Ask him
  to allow it for the session, and then make all the pulls in one go.
- **Workers (`codex exec`) cannot ask, so Codex cancels their data calls** ("requires approval" or "interactive approval is
  unavailable"). So the coordinating session makes the pulls and saves the files first, and a worker's brief names the files.
  Workers can call the tools themselves only when the analyst has set `default_tools_approval_mode = "approve"`
  under that server in `~/.codex/config.toml`. That is his decision; do not change it for him.

## 4. Without the program: small results as text

The result is then text in the conversation, so keep it small (one dataset, few periods) and check it:

1. For a small FocusAlpha result returned as text, preserve the exact response, including its markers, in a file:

   Then run `python3 -I SK/scripts/mcp_file.py text FILE OUT` when the response has the
   `@@JSON_BEGIN@@` / `@@JSON_END@@` markers.
2. Write the answer to a file exactly as returned, markers included, with a quoted heredoc (`cat > FILE <<'EOF'`).
3. Check it: `python3 -I SK/scripts/mcp_file.py text FILE OUT` refuses the file when one character differs, and writes the
   payload to OUT. In company-market-data `mdpull.py save ... --capture mcp-text` makes the same check. Refused: pull again.

FocusAlpha answers cannot carry such a check. By this route use them only for a few rows, and say so where the source is
listed. A document or transcript that arrives as text in the conversation is a lead, never a saved source.

## What was tested

23 December 2026, Codex CLI 0.180.0 on Linux with a scripted stand-in for the model and for the data service: a 480,000-character
result arrived byte for byte, also in a folder whose path has spaces, an apostrophe and Chinese characters; a file
changed on the way was refused; an unapproved call in `codex exec` was cancelled. Not tested: a real model, the live FocusAlpha server in Codex, and macOS.
