"""
experiments/ccsr_secdiagnosis_exp.py
------------------------------------
CCSR secondary-diagnosis experiments for the UAE activity denial model.

  EXP1  the 38 production features
        + pauth_present + highcost_flag + 554 CCSR classifications
  EXP2  the 17 base features (production features WITHOUT the 21 high-level
        secondary_* diagnosis groups)
        + pauth_present + highcost_flag + 554 CCSR classifications

Both experiments use the same claim-level train/test split and the same
XGBoost settings as the production model, so their metrics are comparable.

Self-contained: everything is read from and written to THIS folder only.

    experiments/
        ccsr_secdiagnosis_exp.py      this script
        ccsr_uae_sd_exp.parquet       input (only with --source parquet)
        m3_outputs/
            exp1_all38_pauth_highcost_ccsr/   model, encoder, metrics,
            exp2_base17_pauth_highcost_ccsr/  feature schema, importance
            comparison.csv / comparison.json

Data source (default: PostgreSQL, read-only):
    python experiments/ccsr_secdiagnosis_exp.py                    # from Postgres
    python experiments/ccsr_secdiagnosis_exp.py --limit 50000      # quick trial
    python experiments/ccsr_secdiagnosis_exp.py --source parquet   # from the parquet

The database URL comes from the DENIAL_DB_URL environment variable, else
the local default used by data/dataconversion.py. Only the columns the
experiments need are selected; CCSR columns are stored as int8 while
loading, so the full table fits in memory.
"""

import argparse
import json
import os
import sys
from pathlib import Path

import joblib
import pandas as pd

from category_encoders import TargetEncoder
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from xgboost import XGBClassifier


# ==========================================================
# CONFIG — all paths are inside this script's folder
# ==========================================================

EXP_DIR = Path(__file__).resolve().parent

DATA_FILE = "ccsr_uae_sd_exp.parquet"

DB_URL = os.getenv(
    "DENIAL_DB_URL",
    "postgresql://postgres:2004@localhost:5432/Denial-prediction",
)
DB_SCHEMA = "public"
DB_TABLE = "claim_activity_denial_model_v3_ccsr"
DB_CHUNK_SIZE = 50_000
OUTPUT_DIR = EXP_DIR / "m3_outputs"

TARGET = "activity_denied"
CLAIM_ID = "haad_claim_id"

RANDOM_STATE = 42
TEST_SIZE = 0.20

EXPECTED_CCSR_COUNT = 554

# The 38 features of the production UAE model
# (models/uae/prediction_score/feature_columns.json), copied here so the
# experiment does not read outside its folder.
HIGH_LEVEL_SECONDARY = [
    "secondary_infectious",
    "secondary_oncology",
    "secondary_oncology_hematology",
    "secondary_endocrinology",
    "secondary_psychiatry",
    "secondary_neurology",
    "secondary_eye_ear",
    "secondary_cardiology",
    "secondary_pulmonology",
    "secondary_gastroenterology_dental",
    "secondary_dermatology",
    "secondary_musculoskeletal",
    "secondary_genitourinary",
    "secondary_obgyn",
    "secondary_pediatrics",
    "secondary_congenital",
    "secondary_general_symptoms",
    "secondary_trauma_burns_poisoning",
    "secondary_external_causes",
    "secondary_factors_influencing_health_status",
    "secondary_unknown_icd_category",
]

BASE_FEATURES = [
    "activity_code",
    "activity_quantity",
    "patient_age",
    "gender",
    "encounter_type",
    "length_of_stay",
    "clinician_profession",
    "facility_type",
    "payer_classification",
    "primary_diagnosis_code",
    "primary_diagnosis_category",
    "secondary_dx_count",
    "cpt_category",
    "payer_name",
    "network",
    "payer_id",
    "receiver_id",
]

PRODUCTION_38 = BASE_FEATURES[:12] + HIGH_LEVEL_SECONDARY + BASE_FEATURES[12:]

CAT_COLS = [
    "activity_code",
    "gender",
    "encounter_type",
    "clinician_profession",
    "facility_type",
    "payer_classification",
    "primary_diagnosis_code",
    "primary_diagnosis_category",
    "cpt_category",
    "payer_name",
    "network",
    "payer_id",
    "receiver_id",
]

FLAG_COLS = ["pauth_present", "highcost_flag"]

XGB_PARAMS = dict(
    objective="binary:logistic",
    eval_metric="aucpr",
    n_estimators=1000,
    max_depth=8,
    learning_rate=0.03,
    subsample=0.8,
    colsample_bytree=0.8,
    min_child_weight=5,
    gamma=0.2,
    tree_method="hist",
    random_state=RANDOM_STATE,
    n_jobs=-1,
)


def inside_exp_dir(path: Path) -> Path:
    """Refuse any path outside this experiment folder."""
    resolved = path.resolve()
    if resolved != EXP_DIR and EXP_DIR not in resolved.parents:
        raise RuntimeError(f"Refusing to use a path outside {EXP_DIR}: {resolved}")
    return resolved


def find_data_file() -> Path:
    """The named parquet, else the only parquet in this folder."""
    named = EXP_DIR / DATA_FILE
    if named.exists():
        return inside_exp_dir(named)
    found = sorted(EXP_DIR.glob("*.parquet"))
    if len(found) == 1:
        return inside_exp_dir(found[0])
    if not found:
        sys.exit(f"No parquet file found. Put '{DATA_FILE}' in {EXP_DIR}")
    sys.exit(f"Several parquet files in {EXP_DIR}: {[p.name for p in found]}. "
             f"Name the one to use '{DATA_FILE}'.")


# ==========================================================
# LOAD + VALIDATE
# ==========================================================

def _compact(chunk: pd.DataFrame) -> pd.DataFrame:
    """Shrink a loaded chunk: 0/1 CCSR columns to int8, flags to small ints."""
    ccsr = [c for c in chunk.columns if c.lower().startswith("ccsr")]
    if ccsr:
        chunk[ccsr] = chunk[ccsr].fillna(0).astype("int8")
    return chunk


def load_from_postgres(limit=None) -> pd.DataFrame:
    """Read the experiment columns of the CCSR table, in chunks (read-only)."""
    from sqlalchemy import create_engine, text

    engine = create_engine(DB_URL, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            columns = [r[0] for r in conn.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = :schema AND table_name = :table "
                "ORDER BY ordinal_position"
            ), {"schema": DB_SCHEMA, "table": DB_TABLE})]
        if not columns:
            sys.exit(f"Table {DB_SCHEMA}.{DB_TABLE} not found or has no columns.")

        wanted = set([TARGET, CLAIM_ID] + PRODUCTION_38 + FLAG_COLS)
        selected = [c for c in columns if c in wanted or c.lower().startswith("ccsr")]
        missing = sorted(wanted - set(selected))
        if missing:
            sys.exit(f"Missing columns in {DB_TABLE}: {missing}")

        quoted = ", ".join('"' + c.replace('"', '""') + '"' for c in selected)
        query = f'SELECT {quoted} FROM "{DB_SCHEMA}"."{DB_TABLE}"'
        if limit:
            query += f" LIMIT {int(limit)}"

        chunks, total = [], 0
        with engine.connect().execution_options(
            stream_results=True, max_row_buffer=DB_CHUNK_SIZE,
        ) as conn:
            for chunk in pd.read_sql_query(text(query), conn, chunksize=DB_CHUNK_SIZE):
                chunks.append(_compact(chunk))
                total += len(chunk)
                print(f"  loaded {total:,} rows", flush=True)
    finally:
        engine.dispose()

    if not chunks:
        sys.exit(f"{DB_TABLE} returned no rows.")
    return pd.concat(chunks, ignore_index=True)


parser = argparse.ArgumentParser(description="CCSR secondary-diagnosis experiments")
parser.add_argument("--source", choices=["postgres", "parquet"], default="postgres",
                    help="where to read the training data (default: postgres)")
parser.add_argument("--limit", type=int, default=None,
                    help="read at most this many rows from Postgres (quick trial)")
parser.add_argument("--experiments", nargs="+", default=["exp1", "exp2"],
                    choices=["exp0", "exp1", "exp2", "exp3", "exp4"],
                    help="which experiments to run (default: exp1 exp2). exp3 "
                         "needs exp1's feature_importance.csv")
parser.add_argument("--top-ccsr", type=int, default=100,
                    help="number of CCSR codes kept in exp3 (default: 100)")
parser.add_argument("--seed", type=int, default=RANDOM_STATE,
                    help="claim split + model seed (default 42). Other seeds write "
                         "to m3_outputs/seed_<n>/ and pick exp3's CCSR codes "
                         "on that seed's training claims")
args = parser.parse_args()

if args.seed != RANDOM_STATE:
    RANDOM_STATE = args.seed
    XGB_PARAMS["random_state"] = args.seed
    OUTPUT_DIR = EXP_DIR / "m3_outputs" / f"seed_{args.seed}"
SELECT_ON_THIS_SPLIT = args.seed != 42

inside_exp_dir(OUTPUT_DIR)

print("=" * 72)
print("CCSR SECONDARY-DIAGNOSIS EXPERIMENTS")
print("=" * 72)
print(f"Experiment folder: {EXP_DIR}")

if args.source == "postgres":
    print(f"Data source:       PostgreSQL {DB_SCHEMA}.{DB_TABLE}"
          + (f" (limit {args.limit:,})" if args.limit else ""))
    df = load_from_postgres(args.limit)
else:
    DATA_PATH = find_data_file()
    print(f"Data source:       {DATA_PATH.name}")
    df = _compact(pd.read_parquet(DATA_PATH))
print(f"Dataset shape:     {df.shape}")
print(f"Memory:            {df.memory_usage(deep=True).sum() / 1024**2:,.0f} MB")

CCSR_COLS = [c for c in df.columns if c.lower().startswith("ccsr")]

required = [TARGET, CLAIM_ID] + PRODUCTION_38 + FLAG_COLS
missing = [c for c in required if c not in df.columns]
if missing:
    sys.exit(f"Missing columns in the data: {missing}")
if len(CCSR_COLS) != EXPECTED_CCSR_COUNT:
    print(f"WARNING: found {len(CCSR_COLS)} CCSR columns, expected {EXPECTED_CCSR_COUNT}.")
if df[TARGET].isna().any():
    sys.exit(f"{TARGET} has missing values. Clean these rows first.")
if df[CLAIM_ID].isna().any():
    sys.exit(f"{CLAIM_ID} has null values. Resolve them before the claim-level split.")
if not set(df[TARGET].unique()) <= {0, 1} or df[TARGET].nunique() != 2:
    sys.exit(f"{TARGET} must contain both 0 and 1, and nothing else.")

df[TARGET] = df[TARGET].astype(int)
df[CCSR_COLS] = df[CCSR_COLS].fillna(0).astype("int8")
df[FLAG_COLS] = df[FLAG_COLS].fillna(0).astype(int)
for col in CAT_COLS:
    df[col] = df[col].astype("string").fillna("__missing__").astype(object)
df = df.copy()   # defragment the wide frame

print(f"CCSR columns:      {len(CCSR_COLS)}")

# Data sanity: the experiments compare secondary-diagnosis encodings, so
# they mean nothing if almost no row has a secondary diagnosis.
ccsr_rows = int((df[CCSR_COLS].sum(axis=1) > 0).sum())
group_rows = int((df[HIGH_LEVEL_SECONDARY].sum(axis=1) > 0).sum())
print(f"Rows with any CCSR:            {ccsr_rows:,} ({ccsr_rows / len(df):.2%})")
print(f"Rows with any secondary group: {group_rows:,} ({group_rows / len(df):.2%})")
if ccsr_rows < 0.01 * len(df):
    print("WARNING: under 1% of rows have a CCSR secondary diagnosis; the "
          "comparison will not be meaningful. Check the source table.")
print(f"pauth_present:     rate {df['pauth_present'].mean():.2%}")
print(f"highcost_flag:     rate {df['highcost_flag'].mean():.2%}")


# ==========================================================
# CLAIM-LEVEL SPLIT (shared by both experiments)
# ==========================================================

claim_key = df[CLAIM_ID].astype(str)
unique_claims = claim_key.drop_duplicates().tolist()
train_claims, test_claims = train_test_split(
    unique_claims, test_size=TEST_SIZE, random_state=RANDOM_STATE,
)
train_set, test_set = set(train_claims), set(test_claims)
if train_set & test_set:
    raise RuntimeError("Claim leakage detected between train and test.")

train_mask = claim_key.isin(train_set)
test_mask = claim_key.isin(test_set)
y_train = df.loc[train_mask, TARGET]
y_test = df.loc[test_mask, TARGET]
scale_pos_weight = int((y_train == 0).sum()) / int((y_train == 1).sum())

print(f"\nUnique claims:     {len(unique_claims):,}")
print(f"Train rows:        {int(train_mask.sum()):,}  (denial rate {y_train.mean():.2%})")
print(f"Test rows:         {int(test_mask.sum()):,}  (denial rate {y_test.mean():.2%})")
print(f"scale_pos_weight:  {scale_pos_weight:.3f}")


# ==========================================================
# EXPERIMENT RUNNER
# ==========================================================

def run_experiment(name: str, description: str, feature_cols: list) -> dict:
    out_dir = inside_exp_dir(OUTPUT_DIR / name)
    out_dir.mkdir(parents=True, exist_ok=True)

    feature_cols = list(dict.fromkeys(feature_cols))
    cat_cols = [c for c in CAT_COLS if c in feature_cols]

    print("\n" + "=" * 72)
    print(f"{name}")
    print(description)
    print(f"Features: {len(feature_cols)}  (categorical {len(cat_cols)})")
    print("=" * 72)

    X_train = df.loc[train_mask, feature_cols].copy()
    X_test = df.loc[test_mask, feature_cols].copy()

    encoder = TargetEncoder(cols=cat_cols, handle_missing="value", handle_unknown="value")
    X_train = encoder.fit_transform(X_train, y_train)
    X_test = encoder.transform(X_test)

    leftover = X_train.select_dtypes(include=["object", "string"]).columns.tolist()
    if leftover:
        raise ValueError(f"String columns left after encoding: {leftover}")

    print("Training XGBoost...")
    model = XGBClassifier(scale_pos_weight=scale_pos_weight, **XGB_PARAMS)
    model.fit(X_train, y_train)

    y_prob = model.predict_proba(X_test)[:, 1]
    y_pred = (y_prob >= 0.5).astype(int)

    metrics = {
        "experiment": name,
        "description": description,
        "roc_auc": float(roc_auc_score(y_test, y_prob)),
        "pr_auc": float(average_precision_score(y_test, y_prob)),
        "accuracy": float(accuracy_score(y_test, y_pred)),
        "precision": float(precision_score(y_test, y_pred, zero_division=0)),
        "recall": float(recall_score(y_test, y_pred, zero_division=0)),
        "f1": float(f1_score(y_test, y_pred, zero_division=0)),
        "feature_count": len(feature_cols),
        "ccsr_feature_count": len([c for c in feature_cols if c in CCSR_COLS]),
        "high_level_secondary_count": len([c for c in feature_cols if c in HIGH_LEVEL_SECONDARY]),
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "train_unique_claims": len(train_claims),
        "test_unique_claims": len(test_claims),
        "random_state": RANDOM_STATE,
        "test_size": TEST_SIZE,
        "scale_pos_weight": float(scale_pos_weight),
    }

    for key in ("roc_auc", "pr_auc", "accuracy", "precision", "recall", "f1"):
        print(f"  {key:<10}: {metrics[key]:.4f}")

    importance = (
        pd.DataFrame({"feature": feature_cols, "importance": model.feature_importances_})
        .sort_values("importance", ascending=False)
    )
    print("\nTop 15 features:")
    print(importance.head(15).to_string(index=False))

    joblib.dump(model, out_dir / "model.joblib")
    joblib.dump(encoder, out_dir / "target_encoder.joblib")
    importance.to_csv(out_dir / "feature_importance.csv", index=False)
    with open(out_dir / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=4)
    with open(out_dir / "feature_columns.json", "w", encoding="utf-8") as f:
        json.dump({
            "feature_columns": feature_cols,
            "categorical_columns": cat_cols,
            "flag_columns": FLAG_COLS,
            "ccsr_columns": [c for c in feature_cols if c in CCSR_COLS],
            "target": TARGET,
            "claim_id": CLAIM_ID,
        }, f, indent=4)
    print(f"Saved to {out_dir}")
    return metrics


# ==========================================================
# EXPERIMENTS
# ==========================================================

EXP_NAMES = {
    "exp0": "exp0_baseline38_same_split",
    "exp1": "exp1_all38_pauth_highcost_ccsr",
    "exp2": "exp2_base17_pauth_highcost_ccsr",
    "exp3": f"exp3_all38_pauth_highcost_top{args.top_ccsr}ccsr",
    "exp4": "exp4_all38_pauth_highcost",
}


def top_ccsr_from_exp1(n: int) -> list:
    """The n CCSR codes Exp 1 relied on most. Exp 1's importance comes from
    its training fit only, so choosing features with it does not see the
    test claims."""
    path = inside_exp_dir(OUTPUT_DIR / EXP_NAMES["exp1"] / "feature_importance.csv")
    if not path.exists():
        sys.exit("exp3 needs Exp 1's feature_importance.csv; run exp1 first.")
    imp = pd.read_csv(path)
    ranked = imp[imp["feature"].isin(CCSR_COLS)].sort_values("importance", ascending=False)
    return ranked["feature"].head(n).tolist()


def top_ccsr_on_train_split(n: int) -> list:
    """Rank CCSR codes with a quick model fitted on THIS split's training
    claims only (used for seeds other than 42, where Exp 1's importance came
    from a different split and would have seen these test claims)."""
    print(f"\nSelecting top {n} CCSR codes on this split's training claims (quick model)...")
    features = PRODUCTION_38 + FLAG_COLS + CCSR_COLS
    cats = [c for c in CAT_COLS if c in features]
    X = df.loc[train_mask, features].copy()
    X = TargetEncoder(cols=cats, handle_missing="value", handle_unknown="value").fit_transform(X, y_train)
    quick = XGBClassifier(**{**XGB_PARAMS, "n_estimators": 300, "max_depth": 6, "learning_rate": 0.1},
                          scale_pos_weight=scale_pos_weight)
    quick.fit(X, y_train)
    imp = pd.Series(quick.feature_importances_, index=features)
    return imp[CCSR_COLS].sort_values(ascending=False).head(n).index.tolist()


def build(key: str):
    if key == "exp0":
        return ("38 production features only (live model's feature set), same split",
                PRODUCTION_38)
    if key == "exp1":
        return ("38 production features + pauth_present + highcost_flag + 554 CCSR",
                PRODUCTION_38 + FLAG_COLS + CCSR_COLS)
    if key == "exp2":
        return ("17 base features (no high-level secondary groups) + pauth_present + highcost_flag + 554 CCSR",
                BASE_FEATURES + FLAG_COLS + CCSR_COLS)
    if key == "exp4":
        return ("38 production features + pauth_present + highcost_flag (no CCSR)",
                PRODUCTION_38 + FLAG_COLS)
    top = (top_ccsr_on_train_split(args.top_ccsr) if SELECT_ON_THIS_SPLIT
           else top_ccsr_from_exp1(args.top_ccsr))
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(inside_exp_dir(OUTPUT_DIR) / "exp3_selected_ccsr.json", "w", encoding="utf-8") as f:
        json.dump(top, f, indent=2)
    how = "picked on this split's training claims" if SELECT_ON_THIS_SPLIT else "by Exp 1 importance"
    return (f"38 production features + pauth_present + highcost_flag + top {len(top)} CCSR ({how})",
            PRODUCTION_38 + FLAG_COLS + top)


for key in sorted(set(args.experiments)):
    description, features = build(key)
    run_experiment(EXP_NAMES[key], description, features)


# ==========================================================
# COMPARISON (every experiment saved in m3_outputs)
# ==========================================================

results = []
for metrics_path in sorted(OUTPUT_DIR.glob("exp*/metrics.json")):
    with open(inside_exp_dir(metrics_path), encoding="utf-8") as f:
        results.append(json.load(f))

cols = ["experiment", "feature_count", "ccsr_feature_count", "high_level_secondary_count",
        "roc_auc", "pr_auc", "accuracy", "precision", "recall", "f1", "train_rows"]
comparison = pd.DataFrame(results)[cols]
comparison.to_csv(OUTPUT_DIR / "comparison.csv", index=False)
with open(OUTPUT_DIR / "comparison.json", "w", encoding="utf-8") as f:
    json.dump(results, f, indent=4)

print("\n" + "=" * 72)
print("COMPARISON (same claim split)")
print("=" * 72)
print(comparison.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
base = next((r for r in results if r["experiment"] == EXP_NAMES["exp0"]), None)
if base:
    print("\nDifference from the same-split baseline (exp0):")
    for r in results:
        if r is not base:
            print(f"  {r['experiment']:<42} " + ", ".join(
                f"{k} {r[k] - base[k]:+.4f}" for k in ("roc_auc", "pr_auc", "f1", "recall", "precision")))
print(f"\nOutputs: {OUTPUT_DIR}")
