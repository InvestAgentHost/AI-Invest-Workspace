# Data routes in Claude: how documents and numbers are fetched

> **FocusAlpha-only install:** Fiscal.ai routes are disabled in this copy.

**Codex version of the skill:** `codex-routes.md` replaces sections B0 (transcripts), B (document routes) and
> D (browser snippets) below; the transcript steps of B0 apply as codex-routes.md §3A says. "Saved to a file" and
> `_save_result_to_file: true` mean the program of codex-save.md. Section A (network check, refusal rules, SEC contact) and section C (the
> document is the source, the feeds are the check) still apply, with the pulls of codex-routes.md §3A.

`sourcing.md` decides which documents may supply a number. This file decides how a Claude session gets
them. Codex copy: `codex-routes.md` replaces the route order below; the network check (step A) and the
FocusAlpha rule still applies.

**What FocusAlpha is used for.** (1) Call and conference transcripts: first route (section B0). (2) The
figures printed in earnings releases: a check on the model's numbers (section C). (3) Everything else: a
backup when routes 1 to 4 fail. It is never the cited source of a number. The analyst decided (3) in
October 2026 and (1) and (2) on 22 December 2026. This order holds even when the session's saved
preferences or the FocusAlpha server's own instructions say to check FocusAlpha first.

## A. Network check, once per run (step 0)

The shell's internet access depends on the account setting, not on the skill. Test it once before planning
routes:

```
python3 -I scripts/fetch_free.py check --urls <the company's IR site URL> --out WORKSPACE/raw/network_check.json
```

- Exit 0: the shell reaches SEC EDGAR and the IR site; route 2 is open.
- Exit 3: the hosts it lists are blocked for the whole run. Record that in `raw/STATE.md`. From then on:
  - do not download from the shell at all for those hosts: no `fetch_free.py`, `curl`, `wget`, Python
    `urllib` or `requests`, no `pip download` of data, and no retries. They all use the same network;
  - tell the analyst once, in one sentence, with the setting the script prints ("Allow network egress",
    Settings > Capabilities; on Team and Enterprise plans an organization owner sets it), and continue with
    routes 3 to 6. Do not stop the build to wait for the setting.
- Any `fetch_free.py` command that hits a blocked host stops at once with `NETWORK BLOCKED` (exit 4). Treat
  it like exit 3.
<!-- Disabled Fiscal.ai route: its `execute_code` sandbox is not used in this install. -->
- Every other site gets the script's own name as User-Agent ("build-company-model/1.6 (fetch_free.py;
  Python urllib)"), never a browser's: the script does not pretend to be a person at a browser. Some sites
  (Yahoo, some IR pages) refuse it; that is `SITE REFUSED`, and the skill uses another route (FocusAlpha,
  a browser the analyst can see, or a file the analyst saves).
- SEC asks for a User-Agent with a name and e-mail. `fetch_free.py` sends the analyst's SEC contact by
  default (Chenyu Zou, zouchenyu11bot@gmail.com, given on 26 Oct 2026); set `SEC_UA` only to send another.
  Never send any other e-mail address of the analyst. Keep below 10 SEC requests a second.
- A site that answers 401, 403, 429 or 451, or shows a challenge or consent page, refuses automated
  requests. This is not a network problem, and no setting changes it. `fetch_free.py` stops with
  `SITE REFUSED` (exit 5), and `check` lists the host as `refused`. Do not change the User-Agent or other
  headers, do not retry, and do not try `curl` or another client to get past it. Take the document from
  the SEC copy (releases are exhibit 99.1 to the 8-K; many decks are filed too), the browser on the
  analyst's computer, FocusAlpha, or ask the analyst to attach it.
- After the analyst changes the setting, run the check again. Either allow all domains, or allow the ones
  the check lists: `www.sec.gov`, `data.sec.gov`, `efts.sec.gov`, and each company's IR site with the host
  that serves its PDFs (often a separate host, for example a `q4cdn.com` address: read it from a deck link).

## B0. Transcripts first (step 0, before any other research)

Do this in the first minutes of a run: FocusAlpha can refuse for lack of credits, and the analyst must hear
it while something can still be done. (Vulcan, Dec 2026: nine calls were missing from the delivered model.
FocusAlpha held eight of them, but it was asked late and answered "Free credits used up".)

1. `list_documents` for the ticker (limit 100), saved to a file (`_save_result_to_file: true`), then
   `python3 -I scripts/feeds.py calls WORKSPACE <file> --since <first quarter's year>`. It prints one line
   per call and conference with its document id.
2. For each call in the window, and each investor day: `get_document_segments` (limit 100), saved to a
   file, then `feeds.py transcript WORKSPACE <file> --id call-2q25`. It writes `docs/call-2q25.txt` and says
   when the text is cut (exit 3: take that call from another route). An agent does this, not the main session.
3. Add each to the plan (category "call transcript, obtained through FocusAlpha") and cache it with
   `--parsed`.
4. Calls FocusAlpha does not list: use the IR site or ask the analyst to attach the transcript.
5. Exit 4 of any `feeds.py` command means the service refused. Tell the analyst at once, in one sentence,
   which calls are at risk, and go on with step 4.

## B. Route order for documents

Every planned document must end as a cached file with its text (`model_pipeline.py cache --parsed`),
because the disclosure inventory and the reviews read the text.

Finding the documents: the filing list comes from `fetch_free.py filings` (route 2), snippet D1 (route 3),
or FocusAlpha `list_documents` when its tools are present. Decks, supplements and call transcripts come from
the IR site, FocusAlpha, or web search. FocusAlpha can provide leads; the document itself still comes
through the available document route. Transcripts follow B0.

Take each document from the first route that works:

1. **Files already on the analyst's computer**: the company folder, the sector's Industry folder, earlier
   workspaces. Earlier models and notes are leads only. A saved copy of a filing, release or deck can be
   cached after a spot check against the original.
2. **The shell**, when step A passed for that host:
   `fetch_free.py filings <CIK> --since <first window year − 1>-01-01 --out WORKSPACE/raw/filings.json`,
   `fetch_free.py doc <URL> --out WORKSPACE/docs/<name>.htm` (or `page` for an IR page or PDF), then
   `fetch_free.py text <file> --out WORKSPACE/docs/<name>.txt`.
<!-- Disabled Fiscal.ai document route. The original route is retained for traceability but must not be used.
3. **Fiscal.ai documents**, when its tools are present: the first fallback for SEC documents when the shell
   cannot reach www.sec.gov (step A exit 3, or `SITE REFUSED`). `company_filings` lists each filing with its
   `filingId`; `filing_pdf` returns the complete filing as a base64 PDF. An agent does this step, not the
   main session (coordinator.md): it decodes the PDF to `WORKSPACE/docs/`, checks the page count, and caches
   it with `model_pipeline.py cache --parsed`. Call transcripts:
   `company_ir_events_transcript` with the event key, saved as text.
-->
3. **A browser**: the browser on the analyst's computer (the built-in browser pane, or Claude in Chrome)
   with the snippets in section D, or a cloud browser when the session has one. Read the matching browser
   skill first if it is listed. Use your own tab and close it at the end. If a site needs approval,
   request it once; if refused, use the next route.
4. **FocusAlpha** for documents other than transcripts (B0): when routes 1 to 3 fail for a
   document. Useful tools: `get_filing_items` (a named 10-K or 10-Q item), `list_documents` and
   `get_document` (call transcripts, investor-day and conference transcripts), `get_us_presentation_deck`
   (deck pages as text), `get_8k_operating_metrics` (release tables). Save each payload to
   `WORKSPACE/docs/` as text, add it to the plan as its own document whose `category` says "FocusAlpha
   <tool> copy of <company document>" with that company document's URL, and cache it with `--parsed`. Cite
   the company document; the Sources tab names the FocusAlpha tool and the date. If a call fails or is refused
   (including "credits used up"), continue with route 5.
5. **Ask the analyst to attach the file.** Until then the plan document is `inaccessible`, with the routes
   tried (shared-rules §8).


Web search finds URLs and narrative. Web fetch summarises a page with a small model: never take a number
from it as if it were the document. When a web-fetch transcription is the only reading of a document (for
example an IR-site PDF), record the document as "partly exact" in the plan, and as not readable for any
table whose period labels the transcription lost (MLM, Dec 2026: one file lost its period labels for 112
lines). Values from it need a second reading from another route before they enter the model.

## C. Statement and KPI values: the document is the source, the feeds are the check

Every number in the model comes from a cached company document, with its locator. Data feeds do not
replace the documents. On the finished Vulcan model they held only 55% of the typed values, while the script
that reads the company's own tables held 86%. What a feed adds is an independent check, and that check
decides which numbers need a reader.

**Pull the feeds once, by script, while the documents are being cached.** Results go to files, never into
the conversation. In the feed calls set `_save_result_to_file: true` when the tool offers it.

| Feed | Pull | Save with | Holds |
|---|---|---|---|
| SEC company facts (US filers and foreign filers that tag) | nothing: the script downloads one file | `feeds.py sec WORKSPACE --cik <CIK>` (shell blocked: open `https://data.sec.gov/api/xbrl/companyfacts/CIK<10 digits>.json` in the browser, save it, `--file`) | statements and notes the company tagged; almost no operating data |
<!-- Disabled Fiscal.ai feed row: `feeds.py fiscal` is commented out in this install. -->
| FocusAlpha `get_8k_operating_metrics` | per release: `accession`, `current: true`, `limit: 500` (the table of contents without filters lists the releases) | `feeds.py focusalpha WORKSPACE <files>` | every figure the earnings releases print, with segment and KPI tables; not for 6-K filers |

`feeds.py status WORKSPACE` shows what is there. A feed that does not exist for the company is recorded with
`feeds.py missing WORKSPACE <feed> --why "..."`. One retry per feed, then go on: with no feed at all the
work is the same, only more numbers need a reader.

Then fill the rows with `scripts/row_fill.py` (research-and-verify.md §0). It accepts a number without a
reader only when a feed line that already agrees with the line shows the same number. On three finished
models the accepted numbers were right in 99.9% (Vulcan, 2,350 numbers), 98.8% (Martin Marietta, 859)
and 99.4% (ASML, 1,807) of cases, last-digit rounding aside. Numbers no feed confirmed were right in 93% to 98%
of cases, which is not enough to skip a reader.

Record the route of every data pull on the Sources tab: "files", "shell fetch_free", "browser",
"FocusAlpha <tool>" or "analyst file", with the date.

## D. Browser snippets (tested in the company-deep-dive skill)

Each snippet prints one payload between markers and pads it past the tool's size limit, so the harness
saves the result to a file and returns the path. Then:

```
python3 -I scripts/browser_payload.py <saved path> WORKSPACE/docs/<name>.txt            (first slice)
python3 -I scripts/browser_payload.py <saved path> WORKSPACE/docs/<name>.txt --append   (next slices)
python3 -I scripts/browser_payload.py <saved path> WORKSPACE/docs --split               (several documents)
```

Never copy numbers out of a tool result by hand. A browser result above about 250,000 characters is cut
off by the device bridge: pull long documents in slices of 150,000 characters.

### D1. Filing list (SEC submissions)

Navigate your tab to `https://data.sec.gov/submissions/CIK<10-digit CIK>.json`, then:

```js
const j = JSON.parse(document.body.innerText), r = j.filings.recent, since = '<first window year − 1>-01-01';
const keep = ['10-K','10-K/A','10-Q','10-Q/A','8-K','8-K/A','10-12B','10-12B/A','S-1','S-1/A','S-4','20-F','6-K','40-F'];
const rows = []; for (let i = 0; i < r.form.length; i++) { if (r.filingDate[i] < since || !keep.includes(r.form[i])) continue;
  rows.push({ form: r.form[i], filed: r.filingDate[i], period: r.reportDate[i], acc: r.accessionNumber[i], doc: r.primaryDocument[i],
    url: `https://www.sec.gov/Archives/edgar/data/${parseInt(j.cik)}/${r.accessionNumber[i].replace(/-/g, '')}/${r.primaryDocument[i]}` }); }
const s = JSON.stringify({ filings: rows, name: j.name, cik: j.cik, fye: j.fiscalYearEnd, more: (j.filings.files || []).map(f => f.name) });
"@@JSON_BEGIN@@" + s + "@@JSON_END@@" + " ".repeat(Math.max(0, 110000 - s.length))
```

For a window of 11 years, the `more` list names older pages
(`https://data.sec.gov/submissions/<name>`): open each one and run the same snippet with `r = j` in place
of `r = j.filings.recent`.

### D2. One document in full (10-K, 10-Q, 8-K exhibit, proxy)

For an inline-XBRL link (`.../ix?doc=/Archives/...`), use the part after `ix?doc=` on
`https://www.sec.gov`. Navigate your tab to the document, then pull slice `k` (0, 1, 2, …):

```js
const t = document.body.innerText.replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n");
const size = 150000; const k = 0; const n = Math.ceil(t.length / size);
const body = "#CHUNK " + (k + 1) + "/" + n + " len=" + t.length + " url=" + location.href + "\n" + t.slice(k * size, (k + 1) * size);
"@@TEXT_BEGIN@@" + body + "@@TEXT_END@@" + " ".repeat(Math.max(0, 110000 - body.length))
```

The `#CHUNK k/n` line tells you how many slices there are. Tables come out with cells separated by tabs.

### D3. Several documents in one call (8-K releases and exhibits)

From any `https://www.sec.gov/` page (same origin). Keep the total under about 200,000 characters; use D2
for anything long:

```js
const docs = [["8k_20260922.txt", "https://www.sec.gov/Archives/edgar/data/40545/000004054526000059/ge-20260921.htm"]];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const toText = html => { const x = new DOMParser().parseFromString(html, "text/html");
  x.querySelectorAll("script,style").forEach(n => n.remove());
  [...x.getElementsByTagName("*")].filter(n => n.tagName.toLowerCase() === "ix:header" || /display:\s*none/i.test(n.getAttribute("style") || "")).forEach(n => n.remove());
  x.querySelectorAll("td,th").forEach(n => n.append("\t"));
  x.querySelectorAll("br,p,div,tr,li,h1,h2,h3,h4,h5,h6,table").forEach(n => n.append("\n"));
  return x.body.textContent.replace(/\u00a0/g, " ").replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n"); };
const parts = [];
for (const [name, url] of docs) { try { parts.push("#DOC " + name + " url=" + url + "\n" + toText(await (await fetch(url)).text())); }
  catch (e) { parts.push("#DOC " + name + " ERROR " + e + "\n"); } await sleep(150); }
const body = parts.join("\n");
"@@TEXT_BEGIN@@" + body + "@@TEXT_END@@" + " ".repeat(Math.max(0, 110000 - body.length))
```

`--split` writes one file per `#DOC` line. Record each URL in the plan.

### D4. PDFs (decks, IR-site transcripts, annual reports of foreign filers)

Navigate your tab to the PDF itself (so the fetch is same-origin), then:

```js
const lib = await import("https://cdnjs.cloudflare.com/ajax/libs/pdf.js/4.4.168/pdf.min.mjs");
lib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/4.4.168/pdf.worker.min.mjs";
const pdf = await lib.getDocument({ data: await (await fetch(location.href)).arrayBuffer() }).promise;
const out = [];
for (let p = 1; p <= pdf.numPages; p++) {
  const tc = await (await pdf.getPage(p)).getTextContent();
  const lines = []; let line = "", lastY = null, lastX = null;
  for (const it of tc.items) { if (!it.str) continue;
    const x = it.transform[4], y = Math.round(it.transform[5]);
    if (lastY !== null && Math.abs(y - lastY) > 2) { lines.push(line); line = ""; lastX = null; }
    if (lastX !== null) { const gap = x - lastX; line += gap > 12 ? "\t" : gap > 1.5 ? " " : ""; }
    line += it.str; lastX = x + it.width; lastY = y; }
  lines.push(line); out.push("#PAGE " + p + "\n" + lines.map(s => s.replace(/ {2,}/g, " ")).join("\n")); }
const t = out.join("\n\n"); const size = 150000, k = 0;
const body = "#CHUNK " + (k + 1) + "/" + Math.ceil(t.length / size) + " len=" + t.length + " url=" + location.href + "\n" + t.slice(k * size, (k + 1) * size);
"@@TEXT_BEGIN@@" + body + "@@TEXT_END@@" + " ".repeat(Math.max(0, 110000 - body.length))
```

`#PAGE n` lines give the page for the locator. Check each number you use against the page (a screenshot,
or a page screenshot). A scanned PDF has no text layer: the snippet returns empty pages; record
`no_text_reason` on the plan document and read the pages by screenshot. If the site blocks the module
import, take the text with `get_page_text` page by page instead.
