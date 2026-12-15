# Handoff — the Voyage AI embedder of the knowledge base

Operations for the knowledge-base embedder (ADR-068, task KB-7; ADR-066 §6.4
and §7). Names, defaults and ranges below come from the code in
`src/api/services/kb/`, which is the source of truth; if this file and the code
disagree, the code wins — fix this file.

## 1. What it is and where the code lives

The knowledge base turns each shared chunk and each alert query into a vector
of 1024 numbers so that a search can find chunks by meaning. Two embedders
exist, chosen by name with `--embedder`:

| Name | What it does | Use |
|---|---|---|
| `hash-test` | Vectors from SHA-256 of the text; no network, no meaning | Tests and dry runs |
| `voyage` | The Voyage AI embeddings API | Real ingest and search |

| File | Holds |
|---|---|
| `src/api/services/kb/embedder.py` | The `Embedder` interface, `hash-test`, `get_embedder`, the errors `KbConfigError` and `KbEmbedderError` |
| `src/api/services/kb/voyage.py` | `VoyageEmbedder`: requests, answer checks, retries, the log line. The address `https://api.voyageai.com/v1/embeddings` is the constant `VOYAGE_EMBEDDINGS_URL`; no variable changes it |
| `src/api/services/kb/settings.py` | `KbEmbedderSettings`: the five variables of §2 |
| `src/api/services/kb/egress.py` | The four egress rules of §3, checked before every request |

The embedder is called only by the two commands `python -m src.api.services.kb.ingest`
and `python -m src.api.services.kb.search`. Nothing in the API process or the
worker calls it. It is synchronous: a call blocks an event loop while it runs,
so it must not be called from a route or a worker before the async path of
ADR-068 D5 exists.

`VoyageEmbedder` is a context manager (`with` closes its HTTP client;
`close()` may be called twice). The two commands do not close it, because their
process ends right after the call. A long-lived caller must use `with` or call
`close()`. After `close()` every call fails with `voyage: embedder is closed`
and sends nothing.

## 2. The five variables

All five are set on the **Railway API service** (`ai-agronomist-api`), the
environment the ingest and search commands run in. An empty value counts as
unset. A value that is not a number or lies outside its range stops the command
with one line that names the variable and the allowed range (never the key).
For `VOYAGE_API_KEY`: whitespace around the key (a pasted space or newline) is
removed; a key that is blank after that counts as unset; a key with a space, a
control character or a non-ASCII character inside stops the command with a
line that names the variable (never the key, a part of it or its length).

| Variable | Default | Allowed values | Secret |
|---|---|---|---|
| `VOYAGE_API_KEY` | none (unset) | printable ASCII with no space inside; whitespace around it is removed | **yes** |
| `KB_VOYAGE_MODEL` | `voyage-3.5` | 1 to 100 characters of letters, digits, `.`, `_`, `-` | no |
| `KB_VOYAGE_TIMEOUT_SECONDS` | `30.0` | a number above 0 and at most 120 | no |
| `KB_VOYAGE_MAX_RETRIES` | `2` | an integer from 0 to 5 | no |
| `KB_VOYAGE_BATCH_SIZE` | `64` | an integer from 1 to 128 | no |

- `KB_VOYAGE_MAX_RETRIES` counts retries after the first attempt, for a timeout,
  a connection error, HTTP 429 and HTTP 5xx only. The pauses are 1 s, 2 s, 4 s
  and so on. When a retried 429 or 5xx carries a `Retry-After` header in whole
  seconds (1 to 6 digits), the pause is the larger of that number and the
  backoff, capped at 60 s (`MAX_RETRY_AFTER_SECONDS` in `voyage.py`); any other
  form of the header (a date, text) is ignored. No other answer is retried.
- `KB_VOYAGE_BATCH_SIZE` is the number of texts per request at ingest. A search
  sends one text.
- **The key is set by a person in the Railway dashboard**, on the API service's
  variables. It never goes into the repository, a ticket, a chat or a log. The
  code reads it from the environment only when `--embedder voyage` is used, and
  never prints it.
- `docs/runbooks/deploy.md` ("Railway configuration — Infrastructure as Code")
  says `.railway/railway.ts` owns the whole project and that anything added in
  the dashboard must be written into `railway.ts` first or the next apply can
  remove it; its variables render as `preserve()`. Whether a new variable needs
  an entry there is not stated by that runbook: ask devops-lead before the next
  `railway config apply`.

## 3. What is sent to Voyage, and what never is (ADR-068 D1)

**Sent at ingest:** for each shared chunk, its title, a blank line and its body
(the text built in `ingest.py`). Shared chunks are text from `kb/` in the
public repository.

**Sent at search:** one line rendered from the alert's typed query by a fixed
template, for example
`detector stuck_tolerant; sensor type relative_humidity; fault label unknown; crop unknown; stage unknown; period night; season unknown`.
Only codes, quantity names and the words of the template.

**Never sent:** a per-site chunk (greenhouse profile, operator verdict), a
channel key, a vendor header, a sensor value, a tenant or greenhouse id,
operator text, an alert card. A per-site ingest run (`--tenant-id`) embeds
nothing. Alert cards go to Anthropic only (ADR-066 §10).

The embedder checks every text itself before any request (`egress.py`). One
refused text stops the whole call and **nothing of the call is sent**, also
not the texts that would pass. The error names the rule, never the text:
`kb egress violation: <rule>`.

| Rule | Applies to | Refuses |
|---|---|---|
| `empty` | documents and queries | an empty or whitespace-only text |
| `too_long` | documents | a text longer than 2257 characters (title limit 255 + 2 + chunk limit 2000) |
| `email` | documents and queries | a text holding an email-shaped string |
| `query_shape` | queries | anything that is not exactly the template filled with allowed codes, quantity names, `day`/`night`, `winter`/`summer` or `unknown` |

What the check cannot see: a short per-site text handed to the document call
looks like a chunk. That limit is kept by `ingest_directory`, which never
embeds a per-site run (a test runs one on a recording transport and sees zero
requests).

## 4. The first run after a deploy

**How to run a command in the API service's environment.** Neither
`docs/deployment/railway.md` nor `docs/runbooks/deploy.md` documents a way to
run a one-off command in a Railway service's environment. This document does
not invent one: ask devops-lead for the supported way, and add it here (or to
a runbook) once it is documented. The commands below are the application
commands to run there, from the repository root. The `kb/` directory holds the
seed content of ADR-069 (task KB-8); it does not exist before that task lands.

1. Validate the files; no database, no network:

   ```bash
   python -m src.api.services.kb.ingest --check kb
   ```

   Prints `ok: files=<n> chunks=<n>`, or `invalid: path=... rule=... detail=...`
   and exit 1.

2. Dry run with the Voyage embedder. It builds the embedder (so a missing or
   badly formed variable fails here), reads the database, writes nothing and
   **calls no embedder**:

   ```bash
   python -m src.api.services.kb.ingest --source-dir kb --embedder voyage --dry-run
   ```

3. The real run, which sends the shared chunks that need a vector to Voyage and
   commits:

   ```bash
   python -m src.api.services.kb.ingest --source-dir kb --embedder voyage
   ```

**The report line.** Both runs print one line:

```
kb ingest (committed): files=<n> chunks=<n> added=<n> changed=<n> unchanged=<n> retired=<n> embedded=<n> unreviewed=<n> stale_reviews=<n> unchecked_licence=<n> reviews_reset=<n>
```

(`dry run, nothing written` instead of `committed` for step 2.) `embedded` is
the number of chunks sent to Voyage (in a dry run: that would be sent). On the
first run it equals `chunks`; a second run with no file change shows
`embedded=0` and sends no request. `added`, `changed`, `unchanged` and
`retired` count rows; the review and licence counts are as ADR-066 §6.3 and
§15 describe.

**What each failure looks like.** Every failure prints one `error: ...` line
and exits 1; the run is one transaction and stores nothing.

| Printed line | Meaning | What to do |
|---|---|---|
| `error: VOYAGE_API_KEY is not set: the voyage embedder needs it (...)` | The key is missing or empty in this environment | Set it on the API service (§2) |
| `error: VOYAGE_API_KEY must be printable ASCII with no space, control character or non-ASCII character inside (whitespace around it is removed)` | The key holds a space, a control character or a non-ASCII character inside | Set the key again on the API service (§2), pasting only the key |
| `error: KB_VOYAGE_BATCH_SIZE must be an integer from 1 to 128` (and the like) | A variable is out of range | Fix the named variable |
| `error: voyage: HTTP 401` | The key was refused | Check the key; rotate it (§6) |
| `error: voyage: HTTP 400` | The request was refused: an unknown model name, or a request field the API does not accept (ADR-068 §1 is unverified, §9) | Check `KB_VOYAGE_MODEL`; if the model is right, report to the architect: the request shape may be wrong |
| `error: voyage: bad response (vector_length)` | A vector did not have 1024 numbers: the model cannot give 1024 dimensions | Choose a model that can (§7) |
| `error: voyage: bad response (<check>)` | The answer had another shape than expected (`not_json`, `not_object`, `data`, `vector_count`, `item`, `index`, `vector_value`) | Report to the architect with the line; nothing was stored |
| `error: voyage: timeout after 3 attempts` | Every attempt timed out (3 = 1 + `KB_VOYAGE_MAX_RETRIES`) | Retry later; raise `KB_VOYAGE_TIMEOUT_SECONDS` if it persists |
| `error: voyage: connection error after 3 attempts` | The host could not be reached | Check the service's outbound network |
| `error: voyage: HTTP 429 after 3 attempts` / `HTTP 503 after 3 attempts` | Rate limit or provider outage on every attempt | Retry later; lower `KB_VOYAGE_BATCH_SIZE` for a low rate limit |
| `error: voyage: HTTP 403` (or another 4xx) | Refused for another reason; not retried | Check the account |
| `error: voyage: HTTP 3xx` (e.g. `HTTP 302`) | The provider answered with a redirect; it is never followed and not retried | Report it to the architect with the line |
| `error: voyage: request failed (<class>)` | An `httpx` error that is neither a timeout nor a connection error (the class name, e.g. `DecodingError`); not retried | Report it with the class name |
| `error: kb egress violation: <rule>` | A text broke a rule of §3; nothing was sent | A chunk file is wrong, or a caller passed text it must not; report it |

## 5. A search

```bash
python -m src.api.services.kb.search --tenant-id <tenant> --greenhouse-id <greenhouse> \
    --detector stuck_tolerant --sensor-type relative_humidity --period night \
    --embedder voyage
```

It prints the retrieved set as one JSON line. Voyage sees only the rendered
query line of §3, never the tenant or greenhouse id. On an embedder failure the
command prints `error: voyage: ...` to stderr and exits 2. A search with
`--embedder voyage` compares only rows whose `embedding_model` is
`voyage:<KB_VOYAGE_MODEL>`; rows of `hash-test` are never compared with it.

## 6. Key rotation

1. Create a new key in the Voyage account.
2. A person replaces `VOYAGE_API_KEY` on the Railway API service in the
   dashboard. Never paste the key anywhere else.
3. Run step 2 of §4 (dry run builds the embedder) and a search of §5; a refused
   key shows `error: voyage: HTTP 401` on the search.
4. Revoke the old key in the Voyage account.

The stored vectors do not depend on the key; nothing is re-embedded.

## 7. Changing the model

1. Set `KB_VOYAGE_MODEL` on the API service. The model must accept
   `output_dimension: 1024`.
2. Run the ingest of §4. Every shared row whose `embedding_model` is not
   `voyage:<new model>` is re-embedded, so `embedded` equals the number of
   shared chunks. No migration.
3. **Until that ingest has run, a search finds no vector rows**: rows of another
   `embedding_model` are never compared. The by-key part of a search
   (playbooks, profile, verdicts) is not affected.

## 8. The log line

On the logger `kb.embedder`, one INFO line per request batch, after its last
attempt:

```
kb embed provider=voyage model=<model> input_type=<document|query> texts=<n> total_tokens=<n or None> latency_ms=<n> outcome=<ok or short error name>
```

| Field | Meaning |
|---|---|
| `model` | `KB_VOYAGE_MODEL` |
| `input_type` | `document` at ingest, `query` at search |
| `texts` | texts in the batch |
| `total_tokens` | `usage.total_tokens` of the answer, `None` when absent or on failure |
| `latency_ms` | time of the batch, retries and pauses included |
| `outcome` | `ok`, or e.g. `http_401`, `timeout`, `connection_error`, `http_503`, `bad_response_vector_length`, `request_failed_<class>` (e.g. `request_failed_DecodingError`) |

One WARNING line per retry: `kb embed retry provider=voyage model=<model> attempt=<n> of <n> reason=<reason> pause_s=<n>`,
where `pause_s` is the pause in seconds before the next attempt (§2).
No line holds a text, the key, a header or a response body. The provider's own
bill is the authority on cost.

## 9. What is verified about the Voyage API, and what is not

The facts about the Voyage API in ADR-068 §1 (the address, the `Authorization:
Bearer` header, the request fields `input`, `model`, `input_type`,
`output_dimension`, `truncation`, the answer shape with `data[].embedding`,
`data[].index` and `usage.total_tokens`, and that `voyage-3.5` gives 1024
dimensions) are the architect's memory and were **not verified** by the
architect. During KB-7 (2026-12-15) the backend engineer tried to read Voyage's
public API reference (`https://docs.voyageai.com/reference/embeddings-api`,
`https://docs.voyageai.com/docs/embeddings`); the network of that session
refused the host, so **nothing was verified then either**. The tests pin the
code to the believed shape, not to Voyage.

The design fails loudly on a wrong belief: a wrong address, header or field
gives an `HTTP 4xx` line, a wrong answer shape gives `bad response (<check>)`,
and in every case nothing is stored. The first real run of §4 is the check.

## 10. Single replica

The API service runs as a **single replica** (`CLAUDE.md`, ADR-009 §0.3). Never
scale `ai-agronomist-api` beyond one replica, also not to run an ingest or a
search beside it.
