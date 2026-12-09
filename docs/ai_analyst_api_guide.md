# AI Analyst API — End-to-End Guide

**Entry file:** `ai_analyst/main.py`
**Runs on:** port **8060**
**Start command:** `uvicorn ai_analyst.main:app --reload --port 8060` (run from the project root)
**Docker:** `ai_analyst/Dockerfile` runs the same command on `0.0.0.0:8060`

**What it does, in one sentence:** after the Prediction API (port 8000) scores a claim, the web page sends the result here. This service:

1. checks the claim against the live **Thynk** rule engine;
2. looks up related rules in a **rule knowledge base** (RAG);
3. asks **Gemini** to write an analyst-style summary;
4. starts a background **3-agent** review;
5. lets the user **chat** about the claim.

Everything is saved in **PostgreSQL**.

---

## 1. The big picture

```
Browser (frontend/js/chat.js + api.js)
   │ 1. POST /analyst/session   { claim_intelligence }
   ▼
main.py → AnalystService.create_session()
   ├─ in parallel ─┬─ Thynk live API  (thynk_client.py → thynk_client_base.py)
   │               └─ RAG search      (rag/retriever.py → rag/embedder.py → ChromaDB)
   ├─ PostgreSQL: new session + claim intelligence   (session_manager.py)
   ├─ background thread: 3-agent pipeline            (agent/orchestrator.py)
   └─ Gemini: initial summary                        (llm_reasoner.py)
   │
   ▼ { session_id, initial_summary, thynk_validation }
Browser shows the summary + Thynk tab, then:
   │ 2. POST /analyst/chat   (each question)
   │ 3. GET  /analyst/session/{id}/agent-analysis   (polled every 5 s)
   │ 4. DELETE /analyst/session/{id}                (when the claim is cleared)
```

### Outside systems it talks to

| System | Used for | Where configured |
|---|---|---|
| **PostgreSQL** | Sessions, chat messages, claim evidence | `DATABASE_URL` |
| **ChromaDB** (local folder, no server) | The rule knowledge base (vectors) | `ai_analyst/rag/chroma_store_uae/`, `chroma_store_ksa/` (override: `CHROMA_STORE_PATH_UAE` / `_KSA`) |
| **Google Gemini** — chat model | Summary, chat answers, agents | `GEMINI_API`, `GEMINI_MODEL` (default `gemini-2.5-flash`); agents can use `AGENT_LLM_PROVIDER`, `AGENT_LLM_MODEL`, `AGENT_LLM_TEMPERATURE` |
| **Google Gemini** — embeddings | Turning text into vectors for RAG | model `gemini-embedding-001` (3,072 numbers per text) |
| **Thynk API** (Santechture) | Live rule validation of the claim | `THYNK_UAE_*` / `THYNK_KSA_*` (base URL, login path, validate path, username, company key, token TTL, validation params) |

All settings come from `ai_analyst/.env`.

---

## 2. Files and what each one does

| File | Main contents | Role |
|---|---|---|
| `main.py` | FastAPI `app`, `lifespan()`, 12 endpoints | Front door: startup, routing, error handling |
| `schemas.py` | `AnalystSessionRequest/Response`, `AnalystChatRequest/Response` | Request/response shapes |
| `analyst_service.py` | class `AnalystService` | The business logic: create session, chat, start agents |
| `session_manager.py` | class `SessionManager` | All PostgreSQL reads and writes |
| `llm_reasoner.py` | class `LLMReasoner`, `SYSTEM_PROMPT` | Builds prompts and calls Gemini |
| `region_config.py` | `Region`, `RegionConfig`, `UAE_CONFIG`, `KSA_CONFIG`, `get_region_config()` | Region names (regulator, currency, system name) used in prompts |
| `db/database.py` | `engine`, `SessionLocal`, `Base`, `init_db()` | Database connection |
| `db/models.py` | 4 table classes | Database tables |
| `rag/embedder.py` | class `Embedder` | Calls the Gemini embedding model |
| `rag/rule_store.py` | `_get_collection`, `init_rule_store`, `upsert_rules_batch`, `similarity_search`, `count_rules` | ChromaDB access |
| `rag/retriever.py` | class `Retriever`, `_SHAP_FEATURE_LABELS` | Builds the search text, searches, formats results for the prompt |
| `rag/ingest.py` | `run_ingest()` and helpers | Loads rule files → embeds → saves to ChromaDB |
| `thynk_client.py` | `validate()`, `_build_thynk_payload()`, `_convert_to_analyst_format()` | Turns our claim into a Thynk request and the reply into our format |
| `thynk_client_base.py` | class `ThynkClient` | HTTP calls to Thynk: login, token cache, validate, one retry |
| `thynk_normalizer.py` | `normalize_response()` | Turns the raw Thynk reply into a standard dict |
| `thynk_config.py` | `region_config()` | Thynk URLs, credentials and parameters per region |
| `thynk_lookup.py` | `_normalise()`, `find()` | Sorts Thynk findings into claim / activity / diagnosis groups. `find()` reads a saved JSON file but is **not called anywhere** |
| `agent/orchestrator.py` | class `SMEOrchestrator` | Runs the 3 agents in order |
| `agent/rule_matching_agent.py`, `gap_analyser_agent.py`, `sme_agent.py` | one class each | The 3 agents |
| `agent/agent_schemas.py` | Pydantic result models | The exact JSON each agent must return |
| `agent/llm_factory.py` | `get_chat_model()` | Builds the LangChain chat model (switch provider by config) |
| `agent/thynk_retriever.py` | class `ThynkRuleRetriever` | RAG search for the agents, returning LangChain `Document`s |

Present but **not used** by the running service: `rag/claim_store.py`, `rag/claim_retriever.py`, `rag/orchestrator.py`, `cache/*` (empty files), `test_gemini.py`, `flow.txt`.

---

## 3. What happens at startup — `lifespan()`

| Step | What | If it fails |
|---|---|---|
| 1 | `init_db()` creates any missing PostgreSQL tables | **Server stops.** PostgreSQL is required. |
| 2 | `init_rule_store("uae")` and `init_rule_store("ksa")` open both ChromaDB collections; `count_rules()` counts the rules | Prints a warning. RAG is switched **off**, and the server keeps running. |
| 3 | If at least one rule exists in UAE + KSA, it creates a global `Retriever(region="uae")` | RAG is switched **off**. |
| 4 | `LLMReasoner()` (needs `GEMINI_API`), then `AnalystService(...)` | **Server stops.** |

The global `retriever` acts as an **on/off switch**. If it is `None`:

- no RAG search happens anywhere;
- the background agent pipeline never starts.

The real searches always build a fresh `Retriever` for the request's region.

A special case: when ChromaDB opens a collection, `_get_collection()` checks the stored vector size. If it doesn't match the current embedding size (3,072), it **deletes the collection**, and the rules must be ingested again.

---

## 4. Endpoints

| Method + path | Function | Purpose | Used by the page? |
|---|---|---|---|
| `GET /health` | `health()` | Service, LLM and RAG status + number of **UAE** rules indexed | yes (top badge) |
| `POST /analyst/session` | `create_analyst_session()` | Start a session for one claim | yes |
| `POST /analyst/chat` | `analyst_chat()` | Ask a question about the claim | yes |
| `GET /analyst/session/{id}/agent-analysis` | `get_agent_analysis()` | Get the background agent results | yes (polled) |
| `DELETE /analyst/session/{id}` | `delete_session()` | Delete the session and everything linked to it | yes |
| `POST /analyst/ingest-rules` | `ingest_rules()` | Rebuild the rule knowledge base for a region | no (admin) |
| `POST /analyst/global-rag/search` | `global_rag_search()` | Search the rule knowledge base by text | yes (Knowledge Base tab) |
| `GET /analyst/global-rag/rules` | `global_rag_browse()` | Page through all indexed rules, with optional severity/package filters | yes (Knowledge Base tab) |
| `GET /stats/summary` | `stats_summary()` | 4 dashboard numbers | yes (every 60 s) |
| `GET /stats/trend` | `stats_trend()` | Daily average denial % for the last 14 days | yes (every 60 s) |
| `GET /stats/model-metrics` | `stats_model_metrics()` | ROC AUC, PR AUC, accuracy… read from `models/.../metrics.json` | yes (every 60 s) |

The **region** comes from the `X-Region` header (`uae` or `ksa`). Any other value, or no header, becomes `uae`.

---

## 5. Data shapes (schemas)

### Requests and responses — `schemas.py`

| Model | Fields |
|---|---|
| `AnalystSessionRequest` | `claim_intelligence`: any JSON object (accepted as-is, not checked further) |
| `AnalystSessionResponse` | `session_id`, `message`, `initial_summary` (text or null), `rag_used` (bool), `thynk_validation` (object or null) |
| `AnalystChatRequest` | `session_id`, `message`, `use_rag` (default true — **ignored**: RAG always runs if it is on) |
| `AnalystChatResponse` | `session_id`, `answer`, `rag_used` |

`rag_used` in the **session** response is set to `true` whenever a summary was produced. It does **not** tell you whether RAG found rules. In the **chat** response, it does mean rules were found.

### The "claim intelligence" object the page sends — built by `_buildCI()` in `frontend/js/chat.js`

```json
{
  "claim": {
    "claim_id": "...", "primary_diagnosis_code": "E55.9", "icd_category": "Endocrinology",
    "patient_age": 45, "gender": "Male", "encounter_type": "...", "length_of_stay": 0,
    "claim_gross": 0, "claim_net": 0, "clinician_profession": "...", "facility_type": "...",
    "payer_classification": "...", "payer_name": "...", "payer_id": "...", "receiver_id": "...",
    "network": "...", "provider_id": null, "member_id": null,
    "activities": [ { "activity_code": "...", "activity_quantity": 1, "activity_gross": 0,
                      "diagnoses": [ { "diagnosis_code": "...", "diagnosis_type": "secondary" } ] } ]
  },
  "prediction": {
    "claim_denial_probability_pct": 61.2, "claim_risk_level": "MEDIUM",
    "highest_activity_risk_pct": 71.0, "average_activity_risk_pct": 38.0, "activity_count": 3,
    "activity_predictions": [ { "activity_code": "...", "cpt_category": "...", "denial_probability": 0.71,
        "predicted_denial": true, "predicted_denial_reason": "...", "reason_confidence": 0.64,
        "reason_drivers": [ ... ] } ]
  },
  "top_shap_contributions": [ { "feature": "activity_code", "shap_value": 0.42, "direction": "increases_denial" } ]
}
```

The service adds two keys and saves them back:

- **`thynk_validation`** — added at session creation (can be `null`).
- **`agent_analysis`** — added later by the background agents.

### `thynk_validation` shape (after conversion)

```json
{
  "found": true, "claim_id": "...", "source": "live_api",
  "claim_level": [...], "activity_level": [...], "diagnosis_level": [...], "all": [...],
  "summary": { "total": 3, "critical": 0, "severe": 2, "warning": 1, "info": 0 }
}
```

Each item has these fields:

- `ruleId`, `severity`, `shortMessage`, `longMessage`;
- `objectType` (`claim` / `activity` / `diagnosis`), `objectId`;
- `activityType`, `code`, `packageName`, `denialCodes`, `source`.

Each list is sorted CRITICAL → SEVERE → WARNING → INFO.

### Agent result shapes — `agent/agent_schemas.py`

| Model | Key fields |
|---|---|
| `RuleMatchingResult` | `status`, `findings[]` (`RuleFinding`: `rule_id`, `applicability` APPLICABLE/NOT_APPLICABLE/UNCERTAIN, `violation`, `severity`, `affected_object`, `evidence[]`, `explanation`), `uncovered_risks[]` |
| `GapAnalysisResult` | `status`, `gaps[]` (`GapFinding`: `condition`, `affected_fields`, `risk_reason`, `related_prediction`, `existing_rule_coverage`, `evidence`, `confidence` 0–1), `analysis_summary` |
| `SMEAgentResult` | `overall_summary`, `confirmed_violations[]`, `uncovered_conditions[]` (`ProposedCondition`: name, problem, trigger fields, logic, expected violation, fix, severity HIGH/MEDIUM/LOW, examples, evidence, source status), `corrective_actions[]`, `missing_information[]`, `approval_status` |

---

## 6. Flow 1 — Creating a session (`POST /analyst/session`)

`create_analyst_session()` in `main.py`:

1. reads the region from `X-Region`;
2. calls `AnalystService.create_session(claim_intelligence, region, auto_summarize=True)`;
3. reads the saved `thynk_validation` back from the database;
4. returns `session_id`, `initial_summary` and `thynk_validation`.

Inside `AnalystService.create_session()`:

### Step A — Thynk and RAG run **at the same time** (2 threads)

**Thread 1, `_fetch_thynk()`**, calls `thynk_client.validate(claim_intelligence, region)`:

1. **Credential check.** If `THYNK_UAE_COMPANY_KEY` (or the KSA one) is not set, it returns `None` straight away, with no call made.
2. **`_build_thynk_payload()`** turns our claim into Thynk's format:
   - **UAE:** `Header` + `Claim`, with `Diagnosis[]`, `Activity[]`, `Encounter`, `Patient`.
   - **KSA:** `header` + `claims[]`, with `diagnosis[]`, `activity[]`, `patient`, `encounter`.
   - Missing values get safe defaults: "UNSPECIFIED", `0.0`, the current time.
3. **`ThynkClient.validate_claim()`** does the HTTP work:
   - It gets a login token from the cache, or logs in (POST to the login URL with username + company key).
   - The token's expiry is read from the JWT. If it isn't there, it falls back to `expires_in` in the reply, then the configured TTL, then 1 hour.
   - A token is reused until 60 seconds before it expires.
   - It POSTs the claim to the validate URL with `Authorization: Bearer <token>`.
   - On HTTP **400 or 401**, it throws the token away, logs in again and retries **once**.
4. **`normalize_response()`** reads Thynk's `code`:
   - `1` (or `success: true`) means success;
   - `-2002` means an authentication error;
   - `-2000` means a provider error.
5. **`_convert_to_analyst_format()`** handles the result:
   - Anything but success becomes `None`.
   - Success with no findings becomes an empty result where `found` is true.
   - Otherwise it converts the findings to the camelCase items and groups them with `thynk_lookup._normalise()`.

**Thread 2, `_fetch_rag()`**, runs only if RAG is on:

1. **Builds a search text** from:
   - the denied activity codes and the other billed codes;
   - the primary diagnosis and up to 6 secondary diagnoses;
   - the ICD category;
   - the predicted denial reasons;
   - the top 3 positive SHAP features, translated to plain words through `_SHAP_FEATURE_LABELS`. For example, `payer_id` becomes "payer insurance company".
   - If there are no denials and no diagnosis, it adds the top 5 SHAP drivers with their values.
2. Thynk messages are **not** used here, because Thynk is still running in the other thread.
3. **`Retriever.query(text, top_k=8)`**: 1 embedding call, then a ChromaDB search. Rules with similarity **below 0.40 are dropped**. The rest are formatted into a "RETRIEVED RULEBOOK CONTEXT" text block.

The code waits for **both** threads to finish before moving on.

### Step B — Save to PostgreSQL

1. `thynk_validation` is added to the claim intelligence. It is `null` if Thynk was skipped or failed.
2. `SessionManager.create_session()` makes a new UUID and inserts:
   - **1 row** into `analyst_sessions` (status "active");
   - **1 row** into `analyst_claim_intelligence` (the full JSON).

### Step C — Start the background agents (only if RAG is on)

`_run_agent_pipeline_async()` starts a background thread (see Flow 3) and returns **immediately**. It never delays the response.

### Step D — The Gemini summary

1. `LLMReasoner.generate_initial_summary()`:
   - builds a prompt with `build_initial_summary_prompt()`. The prompt includes the regulator name from `region_config.py` (UAE: "DoH/DHA", system "Thynk"; KSA: "CHI", system "Nphies"), the risk numbers, the denied codes, the top 3 Thynk findings, the **full claim intelligence JSON** and the RAG block;
   - makes **1 Gemini call** (`temperature 0.2`, system prompt `SYSTEM_PROMPT`).
2. The required output has these sections: **Risk Assessment**, **Key Issues**, **Recommendations**, **Relevant Thynk Rules** and **Ask Me Anything**, in under 320 words, with no raw ICD codes, and every denied code must be covered.
3. The summary is saved as an `assistant` row in `analyst_messages`.
4. **If Gemini fails, the summary is `null`.** The session is still created, and the page keeps its own placeholder greeting.

---

## 7. Flow 2 — Chatting (`POST /analyst/chat`)

`AnalystService.chat(session_id, user_message, use_rag, region)`:

1. **Load the claim intelligence** from PostgreSQL. An unknown session gives `ValueError`, which becomes **HTTP 404**.
2. **RAG**, if it is on:
   - `Retriever.build_query()` makes a search text from the question plus 7 layers of claim signal: codes, diagnoses, ICD category, reasons, **Thynk fired-rule messages and severities** (available now), and SHAP words;
   - `Retriever.query(top_k=4)` makes 1 embedding call and a ChromaDB search, keeping only results with similarity ≥ 0.40.
3. **Save the question** as a `user` row in `analyst_messages`.
4. **Load the whole conversation** in time order.
5. **`LLMReasoner.generate_response()`** builds a prompt with `build_prompt()` and makes **1 Gemini call** (`temperature 0.1`). The prompt contains:
   - the full claim intelligence JSON;
   - the RAG block;
   - the **entire** chat history;
   - the question;
   - the rules for answering: lead with the highest priority, name exact codes and rule IDs, label sources as **[Model]**, **[Thynk]**, **[RAG · Rule Lookup]** or **[Agent Analysis]**, and use `agent_analysis` if it is completed.
6. **Save the answer** as an `assistant` row and return it.

If Gemini fails, the request returns **HTTP 500**. The user's question is already saved; the answer is not.

---

## 8. Flow 3 — The background 3-agent pipeline

It runs in a separate thread after session creation, only when RAG is on.

1. **`SMEOrchestrator.from_config(region, top_k=6)`** builds two things:
   - the chat model, through `llm_factory.get_chat_model()` — Gemini by default, configurable;
   - a `ThynkRuleRetriever`: 1 embedding call, keeps similarity ≥ 0.40, top 6 results. Unlike the main retriever, **errors are not hidden** here.
2. **Three short JSON texts are built** from the claim:
   - claim facts;
   - the risk level and the denied activities;
   - the top 8 SHAP items.
3. **`SMEOrchestrator.run()`** makes a search text from all three, retrieves the rules, then calls the agents **one after another**:

| # | Agent | Input | Question it answers | Output |
|---|---|---|---|---|
| 1 | `RuleMatchingAgent` | claim, predictions, SHAP, rules | Which retrieved rules apply, and which are truly violated? | `RuleMatchingResult` |
| 2 | `GapAnalyserAgent` | the above + agent 1 result | Which risks does no rule cover? | `GapAnalysisResult` |
| 3 | `SMEAgent` | claim, predictions, SHAP, agent 1 + 2 results | Final view, fixes, and proposed new rule conditions for an expert to approve | `SMEAgentResult` |

Each agent uses `llm.with_structured_output(<schema>)`, so Gemini must return JSON matching the Pydantic model.

4. **The result is saved** into the session's claim intelligence under `agent_analysis` (`status: "completed"`, `region`, the 3 results, and the rule count), with `SessionManager.update_claim_intelligence()`.
5. **On any error**, it saves `{"status": "failed", "error": "..."}`.

`GET /analyst/session/{id}/agent-analysis` returns one of:

- `{"status": "pending"}` until `agent_analysis` exists;
- the saved result;
- the failure.

---

## 9. Flow 4 — Building the rule knowledge base (`POST /analyst/ingest-rules`)

`run_ingest(region)` in `rag/ingest.py`:

1. **Reads two files.** For UAE, these are `Thynk/uae/thynk-claimlookup.json` and `Thynk/uae/thynk-rag-rules.json`. For KSA, it reads `ksa-*` and falls back to `nphies-*`.
   - `_extract_rules()` collects the unique rules found in the saved claim responses (`thynk_response` items).
   - `_load_rag_rules()` reads a flat rule list. It accepts both `shortMessage/longMessage` and `summary/rule_name` style fields.
2. **Merges** the two lists. If a rule ID appears in both, the RAG-file rule wins. Rule IDs listed in `_EXCLUDED_RULE_IDS` are removed (currently `K215.01_Lab_Panel_Bundling_Check`).
3. **`_build_chunk()`** makes the text to embed. It contains:
   - rule ID, package, severity, applies-to;
   - code, activity type;
   - short and long message.
4. **`Embedder.embed_batch()`** embeds **one rule per call, one at a time**. If one embedding fails, that rule gets a **vector of zeros**, which makes it unfindable.
5. **`upsert_rules_batch()`** saves everything into ChromaDB. The rule ID is the document ID, so running it again updates rows instead of duplicating them.
6. **The endpoint builds a new `Retriever`** for that region and plugs it into the live service, which turns RAG on.

You can also run it from the command line: `python -m ai_analyst.rag.ingest --region uae`.

---

## 10. The other endpoints in detail

- **`POST /analyst/global-rag/search`**
  - Body: `{query, top_k}`. `top_k` is capped at 20.
  - It embeds the query, searches the region's collection and returns rules with similarity ≥ **0.25**, a looser cut-off for browsing.
  - It embeds the query **twice**: the result of the first `Retriever.query()` call is thrown away.
- **`GET /analyst/global-rag/rules`**
  - Reads stored rules straight from ChromaDB with `col.get()`.
  - Optional filters: `severity` and `package`. Paging: `page` and `limit` (max 50).
- **`GET /stats/summary`** — raw SQL over the `evidence` JSON in `analyst_claim_intelligence`:
  - total claims and today's count;
  - average denial % overall and for the last 7 days, giving a change value;
  - the most common positive SHAP feature;
  - the payer with the highest average denial %.

  On any SQL error it returns zeros and "—" instead of failing.
- **`GET /stats/trend`** — the daily average denial % for the last 14 days. On error it returns `[]`.
- **`GET /stats/model-metrics`** — reads `models/uae/prediction_score/metrics.json`, falling back to `models/xgboost/metrics.json`. **The region is fixed to `uae`**: the `?region=` the page sends is ignored.
- **`DELETE /analyst/session/{id}`** — deletes the session row. The database **cascades** the delete to its messages and claim intelligence. Unknown ID → 404.
- **`GET /health`** — `rag_rules_indexed` counts **UAE only**. It is `-1` if ChromaDB is unavailable.

---

## 11. Database — PostgreSQL (`db/database.py`, `db/models.py`)

**Connection:**
- `create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=1800)` — it checks connections before use and recycles them every 30 minutes.
- Each `SessionManager` method opens its own short database session and closes it at the end. On error it rolls back.

**Tables** (created automatically by `init_db()` → `Base.metadata.create_all`):

| Table | Columns | Written when |
|---|---|---|
| `analyst_sessions` | `session_id` (UUID, key), `model_version`, `llm_model` (both currently always empty), `status` ("active"), `created_at`, `updated_at` | Session created; `updated_at` changes with each new message |
| `analyst_claim_intelligence` | `session_id` (key, linked to sessions, delete cascades), `evidence` (JSON — the whole claim intelligence), `created_at`, `updated_at` | Session created; updated when the agent result arrives |
| `analyst_messages` | `id` (UUID), `session_id` (indexed, cascades), `role` (`user`/`assistant`), `content`, `created_at` | Initial summary, each question, each answer |
| `analyst_request_logs` | request ID, endpoint, status, latency, model, error, metadata | **Never written** — the table exists but no code fills it |

**Row count per action:**

| Action | Rows written |
|---|---|
| New session | 2 rows + 1 message (if the summary worked) + 1 update later (agents) |
| Each chat turn | 2 messages (question + answer) |
| Delete | removes all rows for that session |

The stats endpoints read the `evidence` JSON directly, using fields such as `evidence → prediction → claim_denial_probability_pct`, `top_shap_contributions` and `claim → payer_name`.

---

## 12. Outside calls — how many, retries and time limits

### Per user action

| User action | Thynk calls | Embedding calls | Gemini text calls |
|---|---|---|---|
| Open chat (create session), RAG **on** | 0–4 (see below) | 2 (initial RAG + agent retriever) | 1 summary + 3 agents (background) = **4** |
| Open chat, RAG **off** | 0–4 | 0 | **1** (summary only; agents don't run) |
| Each chat question | 0 | 1 (if RAG on) | **1** |
| Knowledge Base search | 0 | **2** (one is wasted) | 0 |
| Ingest | 0 | 1 per rule (e.g. 25 rules = 25 calls) | 0 |

**Thynk calls for one session:**
- **0** — the company key is not set.
- **1** — the token is cached.
- **2** — a login, then a validate.
- **Up to 4** — login, validate, a 400/401 reply, a new login, and validate again.

### Retries

| Call | Retries | Where defined |
|---|---|---|
| Thynk validate | **1 retry**, only on HTTP 400 or 401, after a fresh login. Timeouts and network errors are **not** retried. | `thynk_client_base.py` `validate_claim()` |
| Thynk login | No retry | `_login()` |
| Gemini summary + chat (`llm_reasoner.py`) | **None.** One attempt. The installed `google-genai` library only retries if `retry_options` is set, and it isn't. | `LLMReasoner.generate_response()` / `generate_initial_summary()` |
| Gemini embeddings (`rag/embedder.py`) | **None.** One attempt. | `Embedder.embed()` |
| Gemini for the 3 agents (LangChain) | `max_retries=2`. In the installed `langchain-google-genai` this means **2 attempts in total** (1 retry), only on 408 / 429 / 500 / 502 / 503 / 504 or network errors, with exponential back-off starting at about 1 s. | `agent/llm_factory.py` |
| PostgreSQL | `pool_pre_ping` re-checks a dead connection. Queries are not retried. | `db/database.py` |

### Timeouts set in code

| Call | Time limit |
|---|---|
| Thynk login | **30 s** (`ThynkClient(timeout=30)` in `thynk_client.py`) |
| Thynk validate | **30 s** per attempt |
| Gemini summary / chat | **none set.** The library default is no time limit, so it can wait indefinitely. |
| Gemini embeddings | **none set** |
| Gemini agents (LangChain) | **none set** (`timeout` defaults to `None`) |
| Page → analyst (any call) | **30 s** (`AnalystAPI` in `frontend/js/api.js`) |
| Page → prediction API | **25 s** |
| Page polling for agent results | every **5 s**, at most **10 times** (50 s), then it stops quietly |
| Page KPI refresh | every **60 s** |

**Worst case for creating a session:** Thynk alone can take up to about **120 s** (login 30 + validate 30 + login 30 + validate 30). That runs in parallel with RAG, and then the Gemini summary (no limit) runs after it. The page gives up after **30 s** (see section 15).

---

## 13. Fallbacks — what happens when something breaks

| If this fails… | …the service does this | Visible to the user as |
|---|---|---|
| PostgreSQL at startup | Server refuses to start | Analyst offline |
| ChromaDB at startup / no rules indexed | RAG off for every request; agents never run | Answers without the rule context; no agent bubble |
| Thynk credentials missing | Skip Thynk | `thynk_validation: null` → empty Thynk tab |
| Thynk HTTP 400/401 | New login + 1 retry, then give up | Empty Thynk tab if still failing |
| Thynk timeout / network / bad reply | Return `None` (logged), session continues | Empty Thynk tab |
| Static Thynk lookup file | **Not used.** The comments say "fall back to the static JSON lookup", but `thynk_lookup.find()` is never called | — |
| RAG search error (main retriever) | Swallowed. Treated as "no rules" | Answer without rule context |
| RAG search error (agent retriever) | Raised. The agent run fails | Agent status "failed" |
| One embedding fails during ingest | That rule stored with a zero vector | Rule can't be found |
| Gemini fails during the summary | Summary is `null`; session still created | The page keeps its own rule-based greeting |
| Gemini fails during chat | HTTP 500 | The page switches to its **built-in rule-based answers** (`_rule()` in `chat.js`) |
| An agent fails | Saved as `status: "failed"` | The "running deep rule analysis" note disappears |
| Stats SQL fails | Returns zeros / empty list | KPI strip shows 0 / "—" |
| Unknown region header | Treated as `uae` | — |

---

## 14. How the web page uses this service

**`frontend/js/api.js` → object `AnalystAPI`.** Every call goes to `http://127.0.0.1:8060`, has a 30-second timeout, and carries the `X-Region` header from the region toggle.

| Function | Calls | Notes |
|---|---|---|
| `createSession(ci)` | `POST /analyst/session` | Returns `session_id`, `initial_summary`, `rag_used`, `thynk_validation` |
| `chat(id, msg)` | `POST /analyst/chat` | Always sends `use_rag: true` |
| `agentAnalysis(id)` | `GET /analyst/session/{id}/agent-analysis` | |
| `deleteSession(id)` | `DELETE /analyst/session/{id}` | Fire-and-forget, no timeout |
| `health()` / `stats()` | `/health`, `/stats/summary` | |
| `globalRag.search()` / `.browse()` | Knowledge Base endpoints | Used by `knowledgebase.js` (search waits 400 ms after typing stops) |

**`frontend/js/chat.js`, object `Chat`:**

1. **`init()`**, called right after a prediction, shows an instant **rule-based greeting** written in the browser.
2. **`_initLLM()`** calls `createSession(_buildCI())`. If it succeeds:
   - the chat switches to **LLM mode**;
   - the greeting is replaced by the **Gemini summary**;
   - `thynk_validation` is stored and the **Thynk tab** draws from it (`ThynkTab.renderFromChat()`). The Thynk tab makes no calls of its own;
   - a "⏳ Running deep rule analysis…" note appears, and **`_pollAgentAnalysis()`** starts.
3. **`_respond()`** sends each question to `chat()`. If that fails, it answers with the **built-in rule engine** `_rule()`.
4. **`_pollAgentAnalysis()`** checks every 5 s, up to 10 times. When the result is ready, **`_renderAgentAnalysis()`** shows the violations, gaps, fixes and proposed rules as a chat bubble.
5. **`clear()`** deletes the session on the server.

**`frontend/js/app.js`:**
- `loadLiveKPIs()` calls `/stats/summary`, `/stats/trend` and `/stats/model-metrics` every 60 s.
- The top badge checks `/health` on both services.

---

## 15. Known issues and gotchas

1. **Session creation can take longer than the page waits.**
   - The page aborts after 30 s. Thynk can take up to about 120 s, and the Gemini summary has no time limit.
   - When the page aborts, it never gets the `session_id`. The chat stays in rule-based mode, the **Thynk tab stays empty**, and agent results are never polled, even though the server finishes and saves everything.
   - This is the most likely reason Thynk results sometimes don't show up.
2. **There is no static Thynk fallback**, despite the comments in `thynk_client.py`. If the live call fails or credentials are missing, `thynk_validation` is simply `null`.
3. **No time limit and no retry on the main Gemini calls** (summary, chat, embeddings). A slow or rate-limited Gemini call blocks the request or fails it on the first error.
4. **The full chat history and full claim JSON go into every chat prompt**, so prompts grow with each turn. Nothing trims them.
5. **`/stats/model-metrics` ignores `?region=ksa`.** It always returns the UAE metrics.
6. **`/health` counts UAE rules only.**
7. **The Knowledge Base search embeds every query twice.** The first result is unused.
8. **An unknown session ID on `/agent-analysis` returns HTTP 500**, not 404. `get_claim_intelligence()` raises `ValueError`, which the generic handler catches.
9. **`rag_used` in the session response really means "a summary was generated".**
10. **`use_rag` in chat is ignored.**
11. **`analyst_request_logs` is never written**, and `model_version` / `llm_model` on sessions are always empty.
12. **A failed embedding during ingest stores a zero vector** instead of skipping the rule.
13. **A new `Retriever`, and with it a new Gemini client, is created on every request.** This works, but it is extra overhead.
14. **The rule-matching agent's prompt says "UAE"** even for KSA claims.
15. **Comments mention `text-embedding-004` / 768 dimensions**, but the code uses `gemini-embedding-001` with 3,072.
16. **The RAG rule source is still the small `Thynk/uae/thynk-rag-rules.json` file** plus rules seen in saved claim responses. The new converter output (`Thynk/thynk_rule_converter/output/thynk_rules_rag.json`, 2,916 rules) is not wired in yet.
17. **No authentication, and CORS is open to all origins.** Fine locally, but it needs protection before wider use.
