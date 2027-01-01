# Meko Findings (P0.3 Spike)

**Spike date:** 2026-12-30  
**Datapack:** `fixonce-spike` (`37864707-140d-4333-8c89-df9b7137797c`)  
**MCP endpoint:** `https://mcp.mekodata.ai/mcp` (connected via `mcp==2.4.1` `streamable_http_client`)  
**REST endpoint:** `https://api.mekodata.ai/api/v1`  
**Raw call log:** [meko_spike_output.json](meko_spike_output.json) (53 records; API key redacted/verified absent)  
**Tool schemas:** [meko_tools.json](meko_tools.json) (49 tools discovered)

> **Key SDK & Transport Notes (for P2.2 / P2.3):**
> 1. In `mcp==2.4.1`, the transport helper is `streamable_http_client(url, http_client=create_mcp_http_client(headers=...))` (underscore, not `streamablehttp_client`) and yields a 2-tuple `(read_stream, write_stream)`. `Tool.input_schema`, `CallToolResult.structured_content`, and `CallToolResult.is_error` are snake_case.
> 2. Every Meko MCP tool returned `structuredContent: null` with the JSON payload serialized in `content_texts[0]`.
> 3. Logical errors (e.g., `conversation_id_required`, `memory_is_promoted`) return `isError: false` with `{"error": "...", "detail": "..."}` in `content_texts[0]`. `MekoClient` (P2.3) must inspect parsed JSON for an `"error"` key in addition to `isError`.
> 4. `metadata` on `conversation_create` and `memory_add` must be a **JSON string**, not an object.
> 5. `conversation_id` is enforced at runtime even on tools whose schema marks it optional (`datapack_create`, `datapack_describe`).

---

## T1 — Tool Discovery (U1)

- **Request:** `session.list_tools()`
- **Trimmed raw response:** 49 tools returned (`latency_ms: 3081.3`), saved to `docs/meko_tools.json`. Includes `context_search`, `memory_*` (8), `conversation_*` (6), `datapack_*` (8), `knowledgebase_*` (4), `track_token_usage`, `artifact_put`, `artifact_get`, `project_*` (15), `selflearning_*` (4).
- **Conclusion:** **VERIFIED.** All FixOnce-required MCP tools exist.

## T2 — Datapack Create & Describe (U2)

- **Request 1 (MCP `datapack_create` without `conversation_id`):**
  `{"name": "fixonce-spike", "description": "FixOnce P0.3 spike datapack"}`
- **Response 1 (`isError: false`, `1233.7 ms`):**
  `{"error": "conversation_id_required", "detail": "Pass conversation_id from the stored chat (conversation_create / add_message)."}`
- **Request 2 (REST fallback `POST https://api.mekodata.ai/api/v1/datapacks`):**
  `{"name": "fixonce-spike", "description": "FixOnce P0.3 spike datapack"}`
- **Response 2 (`HTTP 201`, `1829.8 ms`):**
  `{"data": {"datapack_id": "37864707-140d-4333-8c89-df9b7137797c", "agent_id": "meko_agent", "name": "fixonce-spike", ...}}`
- **Request 3 (MCP `datapack_describe` without `conversation_id`):**
  `{"datapack_id": "37864707-140d-4333-8c89-df9b7137797c", "include_status": true}`
- **Response 3 (`1041.6 ms`):** `{"error": "conversation_id_required", ...}`
- **Request 4 (Follow-up MCP `datapack_describe` WITH `conversation_id` — recorded as `T4.describe_with_conv`):**
  `{"datapack_id": "37864707-140d-4333-8c89-df9b7137797c", "include_status": true, "conversation_id": "0a7896ec1be285c8204ae1fa3367c41a"}`
- **Response 4 (`3961.4 ms`, owner email omitted here):**
  ```json
  {
    "datapack_id": "37864707-140d-4333-8c89-df9b7137797c",
    "datapack_name": "fixonce-spike",
    "grant": "owner",
    "memory_count": 1,
    "knowledge_count": 3,
    "learnings_count": 1,
    "collective_memory_count": 2,
    "knowledge_chunk_count": 3,
    "knowledge_base_file_count": 1,
    "shared_knowledge_count": 3,
    "status": {
      "agent_count": 1,
      "knowledge_base_count": 1,
      "knowledge_base_document_count": 1,
      "status": "active"
    }
  }
  ```
- **Conclusion:** **VERIFIED.** REST `POST /datapacks` returns HTTP 201 with ID at `$.data.datapack_id`. MCP `datapack_describe` works when `conversation_id` is passed. Datapack limit on the plan is not documented by this endpoint (to be checked in portal during T9).

## T3 — Cross-Agent Memory Visibility (U3, U4, U12)

- **`conversation_create`** (`agent_id="curator"`, `session_id="spike-t3"`, `datapack_id=DP`, `title="spike t3"`):
  - Response (`1242.4 ms`): `{"id": "0a7896ec1be285c8204ae1fa3367c41a", "agent_id": "curator", "title": "spike t3", ...}`
  - Conversation ID path: `$.id`
- **`memory_add`** (`text=SPIKE_T3_TEXT`, `datapack_id=DP`, `agent_id="curator"`, `conversation_id=conv`, `run_id="spike-t3"`, `metadata='{"type": "resolution", "source": "seeded_test"}'`):
  - Response (`1512.1 ms`):
    ```json
    {
      "results": [
        {
          "id": "bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6",
          "memory": "[RESOLUTION] area=auth | symptoms=SSO login redirect loop after IdP certificate rotation | cause=stale IdP certificate fingerprint | confirm_with=saml_cert_check | fix=refresh_saml_metadata(tenant_id=account.tenant_id) | src=SPIKE-T3",
          "event": "ADD",
          "actor_id": null,
          "role": "user"
        }
      ]
    }
    ```
  - **U12a:** Memory ID returned at `$.results[0].id`.
  - **U12f:** Text stored **byte-identically** (extraction did not rewrite `SPIKE-T3`).
- **Visibility poll (`context_search`, `agent_id="memory_scout"`, `query="users stuck in SSO redirect loop after certificate rotation"`, `limit=5`):**
  - **Visible on poll #0 (`T3.poll.0`)** in **2.34 s** (`latency_ms: 2344.4`)!
  - `visible_to_other_agent = True` (writer was `curator`, reader was `memory_scout`, hit returned with `"agent_id": "curator"`).
  - `visible_after_s = 2.34` → `MEMORY_VISIBILITY_DELAY_S = ceil(1.5 * 2.34) = 4`.
  - Trimmed raw response (`T3.poll.0`):
    ```json
    {
      "results": {
        "knowledge_base": [],
        "memory": [
          {
            "id": "bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6",
            "memory": "[RESOLUTION] area=auth | ... | src=SPIKE-T3",
            "hash": "5dfd2842d3c06dacae4f5c6ac8dcff78",
            "metadata": {
              "type": "resolution",
              "source": "seeded_test",
              "meko_datapack_id": "37864707-140d-4333-8c89-df9b7137797c"
            },
            "score": 0.6917815235383316,
            "raw_similarity_score": 0.6917815235383316,
            "agent_id": "curator",
            "run_id": "0a7896ec1be285c8204ae1fa3367c41a"
          }
        ],
        "conversation": {"hits": [], "thread": []}
      },
      "match_quality": "mid"
    }
    ```
- **Additional T3 searches (all returned the exact same memory ID `bffe5d97-...`):**
  - `context_search` without `agent_id` (`2352.8 ms`): **visible**, score `0.69178146...`
  - `memory_search` with `agent_id="memory_scout"` (`1741.1 ms`): **visible**, score `0.69174931...`
  - `memory_search` without `agent_id` (`1727.6 ms`): **visible**, score `0.69176436...`
- **U12 field verification:**
  - (a) `memory_add` ID path: `$.results[0].id` — **VERIFIED**
  - (b) `context_search` bucket keys: `$.results.memory` (list), `$.results.knowledge_base` (list), `$.results.conversation.hits` (list inside dict `{hits, thread}`) — **VERIFIED**
  - (c) Hit ID matches step 2 ID: `bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6` == `bffe5d97-...` — **VERIFIED**
  - (d) Full text field `$.results.memory[i].memory` is **byte-identical** to `SPIKE_T3_TEXT`; `src=SPIKE-T3` intact — **VERIFIED**
  - (e) `metadata` preserved with `type="resolution"`, `source="seeded_test"`, plus `meko_datapack_id` — **VERIFIED**
  - (f) No extraction rewrite on `memory_add` — **VERIFIED**
  - (g) `score` at `$.results.memory[i].score` (plus `raw_similarity_score`) — **VERIFIED**
- **Conclusion:** **VERIFIED.** Unpromoted memories are immediately visible across agents via `context_search` (and `memory_search`). `SHARING_MODE = implicit`.

## T4 — Memory Promotion (U5)

- **Request:** `memory_promote(conversation_id=conv, memory_ids=["bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6"], agent_id="curator", datapack_id=DP)`
- **Response (`1144.1 ms`):**
  `{"inserted_ids": ["bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6"], "updated_ids": [], "not_found_ids": []}`
- **Post-promote searches (after 3 s):**
  - `context_search` (`memory_scout` and no `agent_id`): `memory: []`, `knowledge_base: []`, `match_quality: "low"`
  - `memory_search` (`memory_scout` and no `agent_id`): `results: []`
- **Why:** Promotion **evicts** the memory from private mem0 storage into the shared knowledge base. Just seconds later in `T5.search`, `knowledgebase_search` returned the promoted T3 memory as result #2 (`metadata_filters: {"source": "memory", "agent_id": "curator", "memory_id": "bffe5d97-67a2-4f4b-b5d2-1e4ba45ad3b6"}`, `distance: 1.0005`). In follow-up `T4.context_after_settle`, `context_search`'s `knowledge_base` bucket was still `[]` (likely filtered by `CONTEXT_SEARCH_KB_MAX_DISTANCE` on that distance).
- **`datapack_describe` (with `conversation_id`, after T4 + T5 + T6 + T10):**
  `memory_count: 1`, `collective_memory_count: 2`, `learnings_count: 1`, `knowledge_base_file_count: 1`, `knowledge_chunk_count: 3`, `shared_knowledge_count: 3`.
- **Conclusion:** **VERIFIED.** Promotion works and increments `collective_memory_count` and `shared_knowledge_count`. Note the post-promotion eviction behavior when designing P2.2/P3.5 Scout retrieval (in `implicit` mode, unpromoted memories stay in `results.memory`).

## T5 — Knowledge-Base Upload (U6)

- **Temp file:** `C:\Users\Shrinath\AppData\Local\Temp\spike_doc.md` (209 bytes; NOT created inside `data/`)
- **Step 1 (`knowledgebase_upload_document`, `1166.6 ms`):**
  - Args: `filename`, `size=209`, `content_hash=<sha256>`, `conversation_id`, `content_head_base64`, `datapack_id`, `agent_id="supervisor"`
  - Response: presigned S3 POST `url`, ordered `fields` (`X-Amz-Algorithm`, `X-Amz-Credential`, `X-Amz-Date`, `X-Amz-Signature`, `key`, `policy`, `x-amz-checksum-sha256`), `key`, `already_uploaded: false`.
- **Step 2 (S3 multipart POST, no Meko Auth header, `file` field last, `944.7 ms`):** **HTTP 204**.
- **Step 3 (`knowledgebase_document_status`, `document_key=<key>`):**
  - Poll 1 (`1228.9 ms`): `document_status: "QUEUED"`, `state: "indexing"`
  - Poll 2 after 10 s (`1152.8 ms`): `document_status: "COMPLETED"`, `state: "completed"`, `chunks_processed: 1`
- **Step 4 (`knowledgebase_search`, `1424.1 ms`):**
  - Returned 2 hits: `spike_doc.md` chunk (`chunk_text` containing `FIXONCE-SPIKE-KB-TOKEN`, `document_id: "f952a85f-..."`, `distance: 0.2779`, `rerank_score: 0.9998`, `match_type: "semantic"`) and promoted T3 memory (`metadata_filters.source == "memory"`).
- **Conclusion:** **VERIFIED.** Full MCP presigned S3 upload → poll → search flow works cleanly (~10 s indexing for small markdown).

## T6 — Conversation, Message, Token Tracking & Trace (U7)

- **`conversation_create`** (`agent_id="supervisor"`, `session_id="spike-t6"`, `metadata='{"spike": "T6"}'`, `1268.0 ms`):
  `{"id": "73a7ff6158280947b5a14c9edcf39992", ...}`
- **`conversation_add_message`** (`input`, `output`, `reasoning`, `plan=[...]`, `1662.1 ms`):
  `{"status": "accepted", "message_id": "cba05aa2f46e777e6de5f82f444f332e", "conversation_id": "73a7ff6158280947b5a14c9edcf39992"}`
- **`track_token_usage`** (`name="investigator"`, `input_tokens=120`, `output_tokens=45`, `total_tokens=165`, `model="claude-sonnet-5-6"`, `message_id="cba05aa2..."`, `1142.0 ms`):
  `{"recorded": true}`
- **`conversation_get`** (`include_messages=true`):
  - After 2 s (`T6.get`, `1629.9 ms`): `message_count: 0`, `messages: []` (queued write not yet flushed).
  - Follow-up settled read (`T6.get_after_settle`, `1426.8 ms`): `message_count: 1`, message present with exact `input`, `output`, `reasoning`, and `plan`.
  - Side observation: Meko also auto-extracted a memory (`1325537c-...`) from the T6 turn and surfaced the turn in `T4.context_after_settle` under `results.conversation.hits`.
- **Conclusion:** **VERIFIED (API + portal screenshots).** Verified in [Screenshot 2027-01-01 165850.png](screenshots/Screenshot%202027-01-01%20165850.png) and [Screenshot 2027-01-01 165942.png](screenshots/Screenshot%202027-01-01%20165942.png):
  - **Conversations / Decision Trace (`165850.png`):** Shows `spike t6 trace` (`supervisor`, 1 msg, 3 llm calls), `DECISION TRACE · 2 steps · 2 planned` (`PREPROCESS`, `PLAN · Decomposed into 2 sub-decisions`, `EXECUTE 165ms · Generated response · extracted 1 memory`), `103.00s total · 7,921 tok · 0 db · 3 llm`, `trace_id 73a7ff615828...`, and input/output messages matching T6.
  - **Message Trace (`165942.png`):** Shows 20 spans for `cba05aa2f46e777e6de5f82f444f332e`, including `Reasoning`, `Create a new memory in Mem0`, YugabyteDB/vector ops, `Conversation Get(Meko MCP)`, and **`investigator | claude-sonnet... | 120→45 (Σ165)`** confirming `track_token_usage`.
  - **Plan badge visible in header:** `FREE`.
  - **Portal deep-link URL pattern:** **VERIFIED** — `{MEKO_PORTAL_URL}/datapacks/{datapack_id}/conversations/{conversation_id}`, where `MEKO_PORTAL_URL=https://cloud.mekodata.ai`. Example: `https://cloud.mekodata.ai/datapacks/37864707-140d-4333-8c89-df9b7137797c/conversations/73a7ff6158280947b5a14c9edcf39992`.

## T7 — Artifacts (U8)

- **`artifact_put`** (`filename="spike-t7.json"`, `content_base64`, `content_type="application/json"`, `conversation_id`, `datapack_id`, `agent_id="investigator"`, `1199.2 ms`):
  `{"artifact_id": "ba84f507-1859-414b-bcce-578b1fb498be", "content_hash": "ea412259...", "size_bytes": 27, "stored_in": "db"}`
- **`artifact_get`** (`content_hash="ea412259..."`, `conversation_id`, `datapack_id`, `agent_id="investigator"`, `1285.4 ms`):
  Returned identical `content_base64` (`eyJzcGlrZSI6ICJUNyIsICJvayI6IHRydWV9`).
- **Conclusion:** **VERIFIED.**

## T8 — Self-Learning (U9)

- **`selflearning_status`** (`1603.7 ms`):
  Returned `quality` (`pct: 0, potential_pct: 100, searches: 4, high: 0`), `todos` (`add_content`, `first_searches`, `add_context`, `save_test_prompts`), `open_fixes: ["add_context"]`, `breakdown`, `history`.
- **`selflearning_query_log(band="all")`** (`1198.0 ms`):
  Returned `total: 4`, `page: 1`, `has_more: false`, `rows[0].id = "e2ffbc90-0011-4fa4-8cdd-3ed04211ade1"`.
- **`selflearning_verify(log_id="e2ffbc90-0011-4fa4-8cdd-3ed04211ade1")`** (`3489.7 ms`):
  Returned `test_prompt_id`, `before: {"band": "low", "best_score": null}`, `after: {"band": "high", "best_score": 0.9037}`, `outcome: "improved"`, `top_results`.
- **Conclusion:** **VERIFIED.**

## T9 — Usage & Credits (U10)

- **Status:** **VERIFIED** (human-provided from Meko Portal Usage page on 2027-01-01, **Free tier**).

| Metric | Used | Cap | Remaining | Notes |
| --- | --- | --- | --- | --- |
| Datapacks | 2 | 10 | 8 | Watch limit: `demo`, `demo-base`, `eval-results` + `2×R` eval datapacks (delete `fixonce-spike` or old eval packs if needed before R=3 + stale scenario) |
| Conversation turns | 1 | 1,000 | 999 | Matches T6 (`conversation_add_message` ×1) |
| Workbench tokens | 0 | 10M | 10M | — |
| Total KB file storage | 209 B | 100 MB | ~100 MB | Matches `spike_doc.md` (209 B) |
| Memory searches | 19 | 1,000 | 981 | Matches T3×2 + T4×2 + T11×15 = 19 |
| KB searches | 1 | 1,000 | 999 | Matches T5 (`knowledgebase_search` ×1) |
| Memory adds | 2 | 10,000 | 9,998 | Matches T3×1 + T10×1 = 2 |

- **Conclusion:** **VERIFIED.** All current `.env` `QUOTA_MAX_*` defaults (`context_search=200`, `memory_search=100`, `memory_add=1000`, `kb_search=300`, `turns=300`) fit comfortably inside the Free-tier remaining caps. **Important planning note:** only **8 datapack slots** remain on the Free tier (`2 / 10` used).

## T10 — Delete & Update of Promoted Memories (U11)

- **`memory_add`** (`SPIKE-T10-DEL`, `1536.6 ms`): returned `id = "2185a9e4-8e48-4d18-85a3-980506f802bb"`.
- **`memory_promote`** (`1842.6 ms`): `{"inserted_ids": ["2185a9e4-8e48-4d18-85a3-980506f802bb"], "updated_ids": [], "not_found_ids": []}`.
- **`memory_delete_by_id`** on promoted `2185a9e4-...` (`1126.3 ms`):
  `{"error": "memory_is_promoted", "detail": "... Promoted memories are not yet mutable through MCP (GH #314): an api_server endpoint for deleting or updating a promoted memory is needed first (MEKO-220). Until then, use the Cloud UI's Learnings tab.", "promoted_row_id": "0c52a1dd-...", "operation": "deletion"}`
- **`memory_update`** on promoted `bffe5d97-...` (`1125.9 ms`):
  `{"error": "memory_is_promoted", "detail": "... Promoted memories are not yet mutable through MCP (GH #314): ... (MEKO-220).", "promoted_row_id": "ef3b2c29-...", "operation": "update"}`
- **Conclusion:** **BLOCKED (for promoted memories).** Upstream limitation (GH #314 / MEKO-220). Fallback per §13 selected: **`correction_only`** (`[CORRECTION]` memories + Scout supersession filter).

## T11 — Rate Limits (U13)

- **Request:** 15 consecutive `memory_search` calls (no sleep between calls).
- **Results:** **15 / 15 succeeded (`isError: false`, 0 errors, 0 HTTP 429s).**
  - Latency: min **1649.7 ms**, median **1739.9 ms**, max **2047.7 ms**.
  - Note: Script stdout printed `rate_limited=1` solely due to a naive `"429"` substring match against `T11.12`'s float `score = 0.9358291447714296`. Inspection of all 15 responses confirmed zero rate-limit responses.
- **Conclusion:** **VERIFIED (no rate limit triggered at 15 sequential calls / ~0.57 req/s).**

---

## Contract Table

| Tool | Exact argument names used | Response fields read (JSON path) | Status | Fallback |
| --- | --- | --- | --- | --- |
| `conversation_create` | `agent_id`, `session_id`, `datapack_id`, `title`, `metadata` (JSON str) | `$.id`, `$.agent_id`, `$.title`, `$.metadata` | VERIFIED | — |
| `conversation_add_message` | `conversation_id`, `agent_id`, `datapack_id`, `input`, `output`, `reasoning`, `plan` | `$.status`, `$.message_id`, `$.conversation_id` | VERIFIED | — |
| `conversation_get` | `conversation_id`, `agent_id`, `include_messages`, `datapack_id` | `$.id`, `$.message_count`, `$.messages[].{message_id,input,output,reasoning,plan}` | VERIFIED | Note async flush lag (~4–6 s) |
| `context_search` | `query`, `datapack_id`, `conversation_id`, `agent_id`, `limit` | `$.results.memory[].{id,memory,score,raw_similarity_score,metadata,agent_id}`, `$.results.knowledge_base[]`, `$.results.conversation.hits[]`, `$.results.conversation.thread[]`, `$.match_quality` | VERIFIED | — |
| `memory_add` | `text`, `datapack_id`, `agent_id`, `conversation_id`, `run_id`, `metadata` (JSON str) | `$.results[0].id`, `$.results[0].memory`, `$.results[0].event` | VERIFIED | — |
| `memory_search` | `query`, `datapack_id`, `conversation_id`, `agent_id`, `limit` | `$.results[].{id,memory,score,raw_similarity_score,metadata,agent_id}` | VERIFIED | — |
| `memory_promote` | `conversation_id`, `memory_ids`, `agent_id`, `datapack_id` | `$.inserted_ids`, `$.updated_ids`, `$.not_found_ids` | VERIFIED | — |
| `memory_delete_by_id` | `memory_id`, `conversation_id`, `agent_id`, `datapack_id` | `$.error` (`memory_is_promoted`), `$.promoted_row_id` | BLOCKED | `correction_only` (§13 U11: `[CORRECTION]` memories + Scout filter) |
| `memory_update` | `memory_id`, `text`, `conversation_id`, `agent_id`, `datapack_id` | `$.error` (`memory_is_promoted`), `$.promoted_row_id` | BLOCKED | `correction_only` (§13 U11) |
| `knowledgebase_upload_document` | `filename`, `size`, `content_hash`, `conversation_id`, `content_head_base64`, `datapack_id`, `agent_id` | `$.url`, `$.fields`, `$.key`, `$.already_uploaded` (+ multipart POST to `$.url` → HTTP 204) | VERIFIED | — |
| `knowledgebase_document_status` | `document_key`, `conversation_id`, `datapack_id` | `$.document_status`, `$.state`, `$.chunks_processed`, `$.document_key`, `$.filename` | VERIFIED | — |
| `knowledgebase_search` | `query`, `conversation_id`, `datapack_id`, `limit` | `$.results[].{id,chunk_text,document_id,distance,match_type,rerank_score,metadata_filters}`, `$.count` | VERIFIED | — |
| `track_token_usage` | `conversation_id`, `name`, `input_tokens`, `output_tokens`, `total_tokens`, `model`, `datapack_id`, `message_id` | `$.recorded` | VERIFIED | — |
| `artifact_put` | `filename`, `content_base64`, `content_type`, `conversation_id`, `datapack_id`, `agent_id` | `$.artifact_id`, `$.content_hash`, `$.filename`, `$.content_type`, `$.size_bytes`, `$.stored_in` | VERIFIED | — |
| `artifact_get` | `content_hash`, `conversation_id`, `datapack_id`, `agent_id` | `$.artifact_id`, `$.content_hash`, `$.content_base64`, `$.size_bytes`, `$.stored_in` | VERIFIED | — |
| `selflearning_status` | `datapack_id`, `conversation_id` | `$.quality`, `$.todos`, `$.open_fixes`, `$.breakdown`, `$.history` | VERIFIED | — |
| `selflearning_query_log` | `datapack_id`, `band`, `conversation_id` | `$.total`, `$.page`, `$.has_more`, `$.rows[].{id,query,band,best_score,reason,category}` | VERIFIED | — |
| `selflearning_verify` | `datapack_id`, `log_id`, `conversation_id` | `$.test_prompt_id`, `$.before`, `$.after`, `$.outcome`, `$.top_results` | VERIFIED | — |
| `datapack_create` (REST `POST /datapacks`) | `name`, `description` | `$.data.datapack_id`, `$.data.name` (HTTP 201) | VERIFIED | REST verified; MCP requires `conversation_id` |
| `datapack_describe` | `datapack_id`, `include_status`, `conversation_id` | `$.memory_count`, `$.collective_memory_count`, `$.learnings_count`, `$.knowledge_base_file_count`, `$.knowledge_chunk_count`, `$.shared_knowledge_count`, `$.status.{agent_count,knowledge_base_count,knowledge_base_document_count,status}` | VERIFIED | Pass `conversation_id` |

*(No empty status cells. `memory_delete_by_id` and `memory_update` are marked `BLOCKED` specifically for promoted memories per upstream GH #314 / MEKO-220; unpromoted memory deletion was not tested in T10.)*

---

## Decisions (copy into `.env` / P2.2)

- **`SHARING_MODE`:** `implicit` *(T3 confirmed `memory_scout` sees `curator`'s unpromoted memory immediately via `context_search`.)*
- **`MEMORY_VISIBILITY_DELAY_S`:** `4` *(`ceil(1.5 * 2.34) = 4`, minimum 2.)*
- **Delete strategy (U11):** `correction_only` *(Promoted memories cannot be deleted/updated via MCP per GH #314 / MEKO-220; `[CORRECTION]` memories + Scout supersession filter used instead.)*
- **`context_search` bucket key map & `PATHS` (U12, for `app/meko/models.py` in P2.2):**
  ```python
  PATHS = {
      "conversation_create_id": "$.id",
      "datapack_create_rest_id": "$.data.datapack_id",
      "memory_add_ids": "$.results[*].id",
      "memory_search_items": "$.results",
      "memory_item_id": "id",
      "memory_item_text": "memory",
      "memory_item_score": "score",
      "memory_item_metadata": "metadata",
      "context_memory_bucket": "$.results.memory",
      "context_kb_bucket": "$.results.knowledge_base",
      "context_conversation_bucket": "$.results.conversation.hits",
      "kb_search_items": "$.results",
      "kb_item_id": "id",
      "kb_item_text": "chunk_text",
      "kb_item_score": "rerank_score",
      "kb_item_metadata": "metadata_filters",
      "datapack_memory_count": "$.memory_count",
      "datapack_collective_count": "$.collective_memory_count",
      "datapack_learnings_count": "$.learnings_count",
      "datapack_kb_file_count": "$.knowledge_base_file_count",
      "datapack_kb_chunk_count": "$.knowledge_chunk_count",
      "datapack_shared_knowledge_count": "$.shared_knowledge_count",
  }
  ```
- **Knowledge-base upload path (U6):** MCP `knowledgebase_upload_document` (with `size`, `content_hash`, `content_head_base64`, `conversation_id`) → multipart `POST` to presigned S3 `url` with ordered `fields` and `file` last (no Meko Auth header) → poll `knowledgebase_document_status(document_key=key)`.
- **Portal deep-link pattern (U7):** `MEKO_PORTAL_URL=https://cloud.mekodata.ai` with deep-link pattern `{MEKO_PORTAL_URL}/datapacks/{datapack_id}/conversations/{conversation_id}` (**VERIFIED** from `spike t6 trace`).
- **Quota & credit numbers (U10 / T9):** **VERIFIED** — Free tier caps: 10 datapacks (2 used, **8 remaining**), 1,000 conversation turns (1 used), 10M workbench tokens (0 used), 100 MB KB storage (209 B used), 1,000 memory searches (19 used), 1,000 KB searches (1 used), 10,000 memory adds (2 used). Keep conservative `.env` `QUOTA_MAX_*` defaults for dev; update to remaining quota before P6.5 cost gate.
- **Note on U14 (`output_config` with `parse`):** Not tested in P0.3; resolved in P2.4.
