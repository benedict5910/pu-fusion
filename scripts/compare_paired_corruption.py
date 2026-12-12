
from pathlib import Path
import pandas as pd

BASE = Path("results/experiments_v2")

FILES = {
    "logreg": BASE / "comparison_logreg.csv",
    "hgb": BASE / "comparison_hgb.csv",
    "rf": BASE / "comparison_rf.csv",
}

OUTPUT = BASE / "paired_corruption"
OUTPUT.mkdir(parents=True, exist_ok=True)

all_pairs = []
all_summaries = []

for algorithm, path in FILES.items():
    if not path.exists():
        print(f"SKIPPED: {path} not found")
        continue

    df = pd.read_csv(path)

    required = {"fold", "model", "macro_f1", "corruption"}
    missing = required - set(df.columns)

    if missing:
        print(f"{algorithm}: missing columns {missing}")
        print("Available columns:", list(df.columns))
        continue

    # Keep corrupted observations only.
    corrupted = df[df["corruption"].notna()].copy()

    corruption_family = (
        corrupted["corruption"].astype(str).str.split(":").str[1]
    )

    corrupted = corrupted[
        corruption_family.str.lower().ne("clean")
        & corruption_family.str.lower().ne("none")
    ].copy()

    # Match on the same fold and exact corruption condition.
    keys = ["fold", "corruption"]

    # Include held_condition when available.
    if "held_condition" in corrupted.columns:
        keys.append("held_condition")

    early = corrupted[corrupted["model"] == "early_fusion"].copy()

    if early.empty:
        print(f"{algorithm}: no Early Fusion corruption rows found")
        continue

    if early.duplicated(keys).any():
        print(f"{algorithm}: duplicate Early Fusion matching keys.")
        print("Cannot safely pair these rows. Check the CSV.")
        continue

    gated_models = sorted(
        m for m in corrupted["model"].dropna().unique()
        if "gated" in str(m).lower()
    )

    for gated_name in gated_models:
        gated = corrupted[corrupted["model"] == gated_name].copy()

        if gated.duplicated(keys).any():
            print(f"{algorithm}/{gated_name}: duplicate matching keys; skipped")
            continue

        paired = early[keys + ["macro_f1"]].merge(
            gated[keys + ["macro_f1"]],
            on=keys,
            how="inner",
            suffixes=("_early", "_gated")
        )

        if paired.empty:
            print(f"{algorithm}/{gated_name}: no matched rows")
            continue

        paired["algorithm"] = algorithm
        paired["gated_model"] = gated_name
        paired["delta_macro_f1"] = (
            paired["macro_f1_gated"] - paired["macro_f1_early"]
        )

        # Also compare balanced accuracy if present.
        if "bal_acc" in early.columns and "bal_acc" in gated.columns:
            early_bal = early[keys + ["bal_acc"]]
            gated_bal = gated[keys + ["bal_acc"]]

            bal = early_bal.merge(
                gated_bal,
                on=keys,
                how="inner",
                suffixes=("_early", "_gated")
            )

            paired = paired.merge(bal[keys + [
                "bal_acc_early", "bal_acc_gated"
            ]], on=keys, how="left")

            paired["delta_bal_acc"] = (
                paired["bal_acc_gated"] - paired["bal_acc_early"]
            )

        paired["corruption_family"] = (
            paired["corruption"].astype(str).str.split(":").str[1]
        )

        all_pairs.append(paired)

        summary = {
            "algorithm": algorithm,
            "gated_model": gated_name,
            "matched_conditions": len(paired),
            "mean_delta_macro_f1": paired["delta_macro_f1"].mean(),
            "median_delta_macro_f1": paired["delta_macro_f1"].median(),
            "win_rate_pct": (
                paired["delta_macro_f1"].gt(0).mean() * 100
            ),
            "mean_early_macro_f1": paired["macro_f1_early"].mean(),
            "mean_gated_macro_f1": paired["macro_f1_gated"].mean(),
        }

        if "delta_bal_acc" in paired.columns:
            summary["mean_delta_bal_acc"] = (
                paired["delta_bal_acc"].mean()
            )

        all_summaries.append(summary)

if not all_pairs:
    raise SystemExit(
        "No matched comparisons found. Check the CSV columns and model names."
    )

pairs_df = pd.concat(all_pairs, ignore_index=True)
summary_df = pd.DataFrame(all_summaries)

pairs_df.to_csv(OUTPUT / "paired_corruption_details.csv", index=False)
summary_df.to_csv(OUTPUT / "paired_corruption_summary.csv", index=False)

# Break down results by corruption family.
family_summary = (
    pairs_df.groupby(
        ["algorithm", "gated_model", "corruption_family"],
        dropna=False
    )
    .agg(
        matched_conditions=("delta_macro_f1", "size"),
        mean_delta_macro_f1=("delta_macro_f1", "mean"),
        win_rate_pct=(
            "delta_macro_f1",
            lambda x: x.gt(0).mean() * 100
        )
    )
    .reset_index()
)

family_summary.to_csv(
    OUTPUT / "paired_corruption_by_family.csv",
    index=False
)

print("\n=== PAIRED CORRUPTION COMPARISON ===")
print(summary_df.round(4).to_string(index=False))

print("\n=== RESULTS BY CORRUPTION FAMILY ===")
print(family_summary.round(4).to_string(index=False))

print("\nSaved results to:", OUTPUT)
