# Prediction API — End-to-End Guide

**File:** `main.py` (project root)
**Runs on:** port **8000**
**Start command:** `uvicorn main:app --reload --port 8000`
**What it does, in one sentence:** it takes one insurance claim, scores every line item (activity) for the chance of being denied, predicts *why* it would be denied, explains both answers with SHAP, and sends the result back to the web page.

---

## 1. The big picture

```
Browser (frontend/js/api.js)
   │  POST /predict  (UAE)   or   POST /ksa/predict  (KSA)
   ▼
main.py ── validators/schemas.py         → checks the request shape
        ── preprocessing/feature_engineering.py
              └─ preprocessing/categorial_conversion.py  → turns the claim into model columns
        ── models/uae/... or models/ksa/...  (XGBoost files loaded at startup)
        ── explainability/shap_engine.py     → explains each prediction
   │
   ▼  JSON response: claim score + one result per activity
Browser renders the Overview, SHAP and Interactions tabs,
then hands the result to the AI Analyst service (port 8060).
```

Things this service does **not** do:

- It does **not** save anything to a database. Every request is calculated and forgotten.
- It does **not** call any LLM, Thynk or outside API.
- It does **not** check logins or API keys. Anyone who can reach port 8000 can call it.

---

## 2. Files involved

| File | Role |
|---|---|
| `main.py` | The FastAPI app: startup, endpoints, scoring logic, response building |
| `validators/schemas.py` | Pydantic request models (`ClaimRequest`, `KSAClaimRequest`, …) |
| `preprocessing/feature_engineering.py` | Builds one table row per activity/service (`build_activity_dataframe`, `build_service_dataframe`) |
| `preprocessing/categorial_conversion.py` | Turns raw codes into categories (ICD chapter, CPT range, secondary-diagnosis flags) |
| `explainability/shap_engine.py` | `ShapEngine` class: works out which features pushed each prediction up or down |
| `models/uae/prediction_score/` | UAE denial model (`model.joblib`) + its encoder (`target_encoder.joblib`) |
| `models/uae/denial_reason/` | UAE reason model, encoder and label encoder |
| `models/ksa/prediction_score/model_pipeline.joblib` | KSA denial pipeline (encoder built in) |
| `models/ksa/denial_reason/` | KSA reason pipeline + label encoder |
| `frontend/` | The web page, served by this same app at `http://127.0.0.1:8000/` |

Not used by `main.py`, although they sit in the same folders: `preprocessing/feature_contract.py`, `preprocessing/build_claim_dataframe.py`, `preprocessing/recommendation_engine.py`.

---

## 3. What happens at startup — `lifespan()`

When the server starts, `lifespan()` loads every model into memory **once** and keeps it in global variables, so requests are fast.

**UAE (required — the server stops if any of these is missing):**

| Global variable | Loaded from | What it is |
|---|---|---|
| `MODEL` | `models/uae/prediction_score/model.joblib` | XGBoost "will it be denied?" model |
| `ENCODER` | `models/uae/prediction_score/target_encoder.joblib` | Turns text columns (codes, payer…) into numbers |
| `SHAP_ENGINE` | built from `MODEL` | Explainer for the denial model |
| `REASON_MODEL` | `models/uae/denial_reason/model.joblib` | XGBoost "why would it be denied?" model (many classes) |
| `REASON_ENCODER` | `models/uae/denial_reason/target_encoder.joblib` | Encoder for the reason model |
| `REASON_LABEL_ENCODER` | `models/uae/denial_reason/label_encoder.joblib` | Turns class numbers back into reason names |
| `REASON_SHAP_ENGINE` | built from `REASON_MODEL` | Explainer for the reason model |

**KSA (optional — if the files are missing, the server still starts and `/ksa/predict` returns HTTP 503):**

| Global variable | Loaded from |
|---|---|
| `KSA_SCORE_PIPELINE` | `models/ksa/prediction_score/model_pipeline.joblib` |
| `KSA_REASON_PIPELINE` | `models/ksa/denial_reason/model.joblib` |
| `KSA_REASON_LABEL_ENCODER` | `models/ksa/denial_reason/label_encoder.joblib` |
| `KSA_SCORE_SHAP`, `KSA_REASON_SHAP` | `ShapEngine` built on the **last step** of each pipeline (the raw XGBoost model) |

KSA models are scikit-learn *pipelines*: the encoder is inside the file, so there is no separate encoder object.

When the server shuts down, all globals are set back to `None`.

---

## 4. Middleware (runs on every request)

| Name | What it does |
|---|---|
| `CORSMiddleware` | Allows calls from **any** website (`allow_origins=["*"]`), any method, any header. Needed because the analyst service and page may live on other ports. |
| `no_cache_static()` | For `/`, `.html`, `/css/` and `/js/` files, tells the browser **not to cache** them, so a code change shows up after a refresh. |

---

## 5. Endpoints

| Method + path | Function | What it returns |
|---|---|---|
| `GET /health` | `health()` | `status`, and whether the UAE model, encoder and SHAP are loaded |
| `GET /model-info` | `model_info()` | Model type, feature count (38) and the UAE feature list |
| `POST /predict` | `predict()` | UAE prediction (see section 7) |
| `GET /ksa/health` | `ksa_health()` | Whether the KSA pipelines and SHAP are loaded |
| `GET /ksa/model-info` | `ksa_model_info()` | KSA feature count (38) and list |
| `POST /ksa/predict` | `predict_ksa()` | KSA prediction — same response shape as UAE |
| `GET /` and static files | `StaticFiles` mount | The web page from `frontend/` (mounted **last**, so API routes win) |

---

## 6. Request schemas — `validators/schemas.py`

FastAPI checks every request against these Pydantic models **before** your code runs. A wrong type or missing required field gives **HTTP 422** automatically.

### UAE — `ClaimRequest`

| Field | Type | Required | Used by the models? |
|---|---|---|---|
| `claim_id` | text | yes | no (echoed back) |
| `patient_age` | whole number | yes | yes |
| `gender` | text | yes | yes |
| `encounter_type` | text | yes | yes |
| `length_of_stay` | whole number | yes | yes |
| `claim_gross`, `claim_net` | number | no | **no** — kept for the page only |
| `clinician_profession` | text | yes | yes |
| `facility_type` | text | yes | yes |
| `payer_classification` | text | yes | yes |
| `payer_name` | text | yes | denial model only |
| `payer_id` | text | yes | denial model only |
| `receiver_id` | text | yes | yes |
| `network` | text | yes | yes |
| `primary_diagnosis_code` | text | yes | yes |
| `activities` | list of `Activity` | yes | yes |

`Activity`: `activity_code` (text), `activity_quantity` (number), `activity_gross` (number — page only, not a model input), `diagnoses` (list of `Diagnosis`).

`Diagnosis`: `diagnosis_code` (text), `diagnosis_type` (text — `"secondary"` is the only value the code looks for; anything else is ignored for secondary flags).

### KSA — `KSAClaimRequest`

Same idea, with KSA names:

- Line items are `services` (`KSAService`: `service_code`, `service_quantity`, `service_gross`, `diagnoses`).
- Extra claim fields: `facility`, `department`, `claim_type`, `claim_subtype`, `policy_name`, `clinician_category`.
- There is no `network`, `payer_name` or `clinician_profession`.
- Optional, used only by Thynk on the analyst side: `provider_id`, `member_id`, `date_of_birth`, `patient_id`, `encounter_start`, `encounter_end`.

Fields the schema does not know (for example `nationality`, which the page sometimes sends) are **silently ignored**.

---

## 7. `POST /predict` step by step (UAE)

### Step 1 — Build one row per activity: `build_activity_dataframe(request)`

For **each activity** in the claim, it makes one row that contains:

- the activity's own values: `activity_code`, `activity_quantity` (and `activity_gross` for the page);
- the claim-level values copied onto every row: age, gender, encounter type, length of stay, clinician profession, facility type, payer fields, network;
- `cpt_category` — from `convert_cpt_category(activity_code)`;
- the diagnosis features — from `generate_diagnosis_features(primary, secondaries)`, where the secondaries are the activity's diagnoses whose type is `"secondary"`.

So a claim with 3 activities becomes a table with 3 rows.

### Step 2 — Pick the columns each model expects

- The denial model takes the **38 columns** in `FEATURE_ORDER`.
- The reason model takes the **36 columns** in `REASON_FEATURE_ORDER`. That's the same list without `payer_name` and `payer_id`.
- If any column is missing, the request fails with a clear "Missing columns" message (HTTP 500).

### Step 3 — Encode

- `ENCODER.transform(...)` and `REASON_ENCODER.transform(...)` turn text values into numbers the models understand.
- These are target encoders: each code becomes a number learned from historical denial rates.

### Step 4 — Explain the denial score: `SHAP_ENGINE.explain(df_encoded)`

For each row, this gives the **top 5 features** that pushed the denial chance up or down (see section 9).

### Step 5 — Score

`MODEL.predict_proba(...)[:, 1]` gives each activity a **denial probability from 0 to 1**.

### Step 6 — Predict the reason

- `REASON_MODEL.predict_proba(...)` gives the chance of each reason class.
- `REASON_MODEL.predict(...)` picks the most likely class.
- `REASON_SHAP_ENGINE.explain_multiclass(...)` explains that chosen class with its top 5 features.
- `REASON_LABEL_ENCODER.inverse_transform(...)` turns the class number into its name, for example "Medical Necessity".

### Step 7 — Decide per activity

| Output field | Rule |
|---|---|
| `denial_probability` | The model score, rounded to 4 decimals |
| `predicted_denial` | `true` when the score is **≥ 0.40** |
| `predicted_denial_reason` | The reason name, **only** when `predicted_denial` is true; otherwise `null` |
| `reason_confidence` | The highest reason-class probability, only when a reason is shown |
| `top_drivers` | Top 5 SHAP items for the denial score |
| `reason_drivers` | Top 5 SHAP items for the predicted reason |

### Step 8 — Score the whole claim

```
max_risk   = highest activity probability
avg_risk   = average activity probability
claim_risk = 0.7 × max_risk + 0.3 × avg_risk
```

The worst activity counts most, because one bad line can get the whole claim queried.

| `claim_risk` | `claim_risk_level` |
|---|---|
| ≥ 0.70 | `HIGH` |
| ≥ 0.40 | `MEDIUM` |
| below 0.40 | `LOW` |

### Step 9 — Send the response

```json
{
  "claim_id": "CLM-001",
  "claim_summary": {
    "claim_denial_probability": 0.6123,
    "claim_denial_probability_pct": 61.23,
    "claim_risk_level": "MEDIUM",
    "highest_activity_risk": 0.71,
    "average_activity_risk": 0.38,
    "activity_count": 3
  },
  "activity_predictions": [
    {
      "activity_code": "82306",
      "denial_probability": 0.71,
      "predicted_denial": true,
      "predicted_denial_reason": "Medical Necessity",
      "reason_confidence": 0.64,
      "reason_drivers": [ { "feature": "...", "value": "...", "shap_value": 0.21, "impact": "increase_reason_probability" } ],
      "top_drivers":    [ { "feature": "...", "value": "...", "shap_value": 0.42, "impact": "increase_risk" } ]
    }
  ]
}
```

---

## 8. How raw codes become features — `preprocessing/categorial_conversion.py`

### `convert_cpt_category(activity_code)` — what kind of procedure is it?

| Code | Category |
|---|---|
| empty | `Unknown_CPT` |
| contains letters (HCPCS, e.g. `J1100`) | `HCPCS_Supplies` |
| 100 – 1999 | `Anesthesia` |
| 10000 – 69999 | `Surgery` |
| 70000 – 79999 | `Radiology` |
| 80000 – 89999 | `Pathology_Laboratory` |
| 99202 – 99499 | `Evaluation_Management` |
| other numbers ≥ 90000 | `Medicine` |
| anything else | `Unknown_CPT` |

### `convert_icd_category(diagnosis_code)` — which body system?

This uses the **first letter** of the ICD-10 code:

| Letter | Category | Letter | Category |
|---|---|---|---|
| A, B | Infectious | M | Musculoskeletal |
| C | Oncology | N | Genitourinary |
| D | Oncology_Hematology | O | OBGYN |
| E | Endocrinology | P | Pediatrics |
| F | Psychiatry | Q | Congenital |
| G | Neurology | R | General_Symptoms |
| H | Eye_Ear | S, T | Trauma_Burns_Poisoning |
| I | Cardiology | V, W, X, Y | External_Causes |
| J | Pulmonology | Z | Factors_Influencing_Health_Status |
| K | Gastroenterology_Dental | anything else | Unknown_ICD |
| L | Dermatology | | |

### `generate_diagnosis_features(primary, secondaries)`

It calls two helpers:

- **`build_primary_features()`** gives `primary_diagnosis_code` (the raw code) and `primary_diagnosis_category` (its category).
- **`build_secondary_features()`** gives:
  - `secondary_dx_count`, the number of secondary codes;
  - **21 yes/no flags** (`secondary_infectious` … `secondary_unknown_icd_category`). A flag is `1` if any secondary code falls in that category.

### KSA versions

- `get_ksa_icd_category()` is like the UAE version, with three differences:
  - It splits **H** codes into Eye (H00–H59) and Ear (H60–H95).
  - It splits **D** codes into Neoplasms (D00–D48) and Blood/Immune (D50+).
  - It maps **U** codes to Special_Purposes.
- `generate_ksa_diagnosis_features()` gives the following, with **no** count column:
  - `primary_diagnosis` and its category;
  - 22 `secondary_dx_*` flags.
- KSA has **no** CPT category feature.

### The UAE feature lists

- **Denial model, 38 columns:**
  - activity code and quantity;
  - age, gender;
  - encounter type, length of stay;
  - clinician profession, facility type;
  - payer classification;
  - primary diagnosis code and category;
  - secondary count;
  - the 21 secondary flags;
  - CPT category;
  - payer name, network, payer ID, receiver ID.
- **Reason model, 36 columns:** the same list without payer name and payer ID.

---

## 9. The explainer — `explainability/shap_engine.py`, class `ShapEngine`

SHAP shows how much each feature pushed **this** prediction up (positive number) or down (negative number).

| Method | Used for | What it returns per row |
|---|---|---|
| `__init__(model)` | startup | Builds a `shap.TreeExplainer` for an XGBoost model |
| `explain(df, top_n=5)` | denial score | Top 5 features by size: `feature`, `value`, `shap_value`, `impact` (`increase_risk` / `decrease_risk`). Handles both old and new SHAP output formats. |
| `explain_multiclass(df, predicted_classes, original_df, top_n=5)` | denial reason | Same, but only for the class that was predicted. `impact` is `increase_reason_probability` / `decrease_reason_probability`. |
| `interaction_values(df)` | **not used** (commented out in `main.py`) | Top 5 feature pairs that act together |

### KSA reason SHAP — `_ksa_reason_shap()` in `main.py`

The KSA reason pipeline uses one-hot encoding. That turns 38 input columns into **1,808** columns, for example one column per possible service code. Here is how the function handles it:

1. It transforms the data with the pipeline's preprocessor.
2. It runs SHAP on the 1,808 columns.
3. It works out which original column each expanded column came from, by stripping the `categorical__` / `numeric__` prefix and matching the longest original column name.
4. It **adds the SHAP values back up** per original column, so the page still sees 38 readable features.
5. It returns the top 5 per row.

---

## 10. `POST /ksa/predict` — what is different from UAE

`predict_ksa()` works like `/predict`, with these differences:

1. It uses `build_service_dataframe()` (services, not activities).
2. The score model uses `KSA_FEATURE_ORDER` (38 columns, includes `facility`). The reason model uses `KSA_REASON_FEATURE_ORDER` (38 columns, includes `policy_name` instead of `facility`).
3. There is no separate encode step. The pipelines encode internally (`pipeline.predict_proba(df)`).
4. SHAP for the score model runs on data that was first transformed by the pipeline's first step.
5. Reason SHAP uses `_ksa_reason_shap()` (section 9).
6. Each `service_code` is returned under the key **`activity_code`**, so the page can use the same code for both regions.
7. The threshold is also **0.40**. A code comment explains why: the KSA model is weak (ROC AUC about 0.57), and its scores cluster between 0.20 and 0.48.

The claim score formula, risk bands and response shape are identical to UAE.

---

## 11. Errors

| Situation | HTTP code | Detail |
|---|---|---|
| Wrong/missing field in the request | 422 | FastAPI's automatic validation message |
| UAE model not loaded | 500 | "Model not loaded" |
| KSA models not loaded | 503 | "KSA models not loaded. Drop model files into models/ksa/ and restart." |
| Missing feature columns | 500 | "Missing columns for … model: [...]" |
| Any other failure (encoding, SHAP, …) | 500 | The Python error text |

On `/predict`, every error, including the "Model not loaded" one, is caught by one `except Exception` block and returned as HTTP 500 with the error text.

---

## 12. Database

**There is no database in this service.** Nothing about the claim or the prediction is stored here.

Results only get stored when the web page passes them to the **AI Analyst service** (port 8060). It saves them in PostgreSQL (see `docs/ai_analyst_api_guide.md`).

---

## 13. How the web page uses this API

### The calling code — `frontend/js/api.js`, object `API`

| Function | What it does |
|---|---|
| `predict(payload)` | Looks at the region toggle (`window.regionManager`) and calls `_predictUAE` or `_predictKSA` |
| `_predictUAE(payload)` | Builds a `ClaimRequest` from the form. It fills blanks with defaults: `payer_classification` → "Insurance"; `payer_name`, `payer_id`, `receiver_id` → "Unknown"; `network` → "Unknown Network". If an activity has no diagnoses, it adds the primary diagnosis as type "Principal". |
| `_predictKSA(payload)` | Same for KSA. Many blanks become "Unknown". |
| `_sendPredict(url, body)` | Sends the POST and turns the answer into `{ ok, claim_id, claim_summary, predictions }`. Note: it **renames** `activity_predictions` to `predictions`. |
| `_fetchTimeout(url, options)` | Adds a **25-second timeout** and an `X-Region` header. This API does not read that header; it only matters to the analyst service. |
| `health()`, `modelInfo()` | Call `/health` and `/model-info` |
| `deriveIcdCategory(code)` | The same first-letter ICD map as the backend, used by the page |

Possible results the page handles:

| Result | When |
|---|---|
| `ok: true` | HTTP 200 |
| `kind: 'validation'` | HTTP 422 — the page lists the field errors |
| `kind: 'http'` | Any other HTTP error — the page shows an alert with `detail` |
| `kind: 'timeout'` | No answer within 25 s — "SHAP calculation can be slow on first run — please retry." |
| `kind: 'connection'` | The server cannot be reached |

### What the page does with a good result — `frontend/js/app.js`

1. **`_enrichPredictions()`** adds a CPT category and a recommendation to each prediction **in the browser**.
2. **`updateVerdict()`** and **`renderOverview()`** show the gauge (overall %) and the per-activity table.
3. **`renderSHAPTab()`** draws the SHAP charts and returns a "contributions" list.
4. **`Chat.init(payload, result, contributions)`** starts the AI Analyst chat. This is the hand-off to port 8060.
5. **`Interactions.*`** draws the interaction heat maps and tables.
6. **The top bar health badge** calls `/health` here and `/health` on the analyst service. It shows "online" only when both are healthy.

---

## 14. Things worth knowing

- **For text columns, the `value` in UAE SHAP drivers is the encoded number**, not what the user typed. Number columns such as age show their real value. `explain()` runs on the encoded table. `explain_multiclass()` only uses the original values in its old-SHAP-format branch. So `"activity_code": "0.4123"` means the target-encoded value of the code.
- **The 0.40 threshold is hard-coded** in two places, `/predict` and `/ksa/predict`. So are the 0.70 / 0.40 risk bands and the 0.7 / 0.3 claim weighting.
- **Financial fields are never model inputs.** `activity_gross`, `claim_gross` and `claim_net` are only carried along for the page.
- **The `X-Region` header is ignored here.** The region is chosen by which URL the page calls.
- **Interaction SHAP is switched off** (`interaction_enabled: false` in `/model-info`).
- **No authentication and open CORS:** fine for local use. Put this behind a gateway before exposing it.
