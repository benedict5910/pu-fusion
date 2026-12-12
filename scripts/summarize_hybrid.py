import pandas as pd
from pathlib import Path

path = Path("results/experiments_v2/hybrid_logreg")
df = pd.read_csv(path)

print("\nTOTAL ROWS:", len(df))
print("MODELS:", sorted(df["model"].dropna().unique()))

# Identify clean and corrupted observations
family = df["corruption"].fillna("").astype(str).str.split(":").str[1].str.lower()
clean = df[family.isin(["clean", "none"])].copy()
corrupted = df[~family.isin(["clean", "none"])].copy()

# Clean performance
print("\n========== CLEAN PERFORMANCE ==========")
print(
    clean.groupby("model")
    .agg(
        macro_f1=("macro_f1", "mean"),
        macro_f1_sd=("macro_f1", "std"),
        balanced_accuracy=("bal_acc", "mean"),
        latency_s=("latency_s", "mean"),
        folds=("fold", "nunique"),
    )
    .sort_values("macro_f1", ascending=False)
    .round(4)
    .to_string()
)

# Corrupted performance
print("\n========== CORRUPTED PERFORMANCE ==========")
print(
    corrupted.groupby("model")
    .agg(
        macro_f1=("macro_f1", "mean"),
        macro_f1_sd=("macro_f1", "std"),
        balanced_accuracy=("bal_acc", "mean"),
        latency_s=("latency_s", "mean"),
        observations=("macro_f1", "count"),
    )
    .sort_values("macro_f1", ascending=False)
    .round(4)
    .to_string()
)

# Matched Hybrid vs Adaptive comparison
print("\n========== HYBRID VS ADAPTIVE (PAIRED) ==========")

keys = ["fold", "corruption", "held_condition"]

pair = corrupted[
    corrupted["model"].isin(["gated_hybrid", "gated_adaptive"])
].pivot_table(
    index=keys,
    columns="model",
    values="macro_f1",
    aggfunc="mean"
).dropna()

if pair.empty:
    print("No matched Hybrid/Adaptive observations found.")
else:
    pair["delta"] = pair["gated_hybrid"] - pair["gated_adaptive"]

    print("Matched observations:", len(pair))
    print("Adaptive mean Macro-F1:", round(pair["gated_adaptive"].mean(), 4))
    print("Hybrid mean Macro-F1:", round(pair["gated_hybrid"].mean(), 4))
    print("Mean improvement:", round(pair["delta"].mean(), 4))
    print("Hybrid win rate:", round((pair["delta"] > 0).mean() * 100, 2), "%")
    print("Ties:", int((pair["delta"] == 0).sum()))
    print("Hybrid losses:", int((pair["delta"] < 0).sum()))

    print("\nImprovement by corruption family:")
    pair["family"] = pair.index.get_level_values("corruption").map(
        lambda x: str(x).split(":")[1] if len(str(x).split(":")) > 1 else "unknown"
    )
    print(
        pair.groupby("family")["delta"]
        .agg(["mean", "count"])
        .round(4)
        .to_string()
    )

    output = Path("results/experiments_v2/hybrid_logreg_paired.csv")
    pair.to_csv(output)
    print("\nPaired results saved to:", output)
