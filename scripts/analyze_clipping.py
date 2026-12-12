import pandas as pd

path = "results/experiments_v2/hybrid_logreg"
df = pd.read_csv(path)

df = df[df["model"].isin(["gated_adaptive", "gated_hybrid"])].copy()

df = df[df["corruption"].astype(str).str.contains("clipping", case=False)]

print("\nCLIPPING RESULTS BY SENSOR AND SEVERITY\n")

summary = (
    df.groupby(["corruption", "model"])["macro_f1"]
    .agg(["mean", "std", "count"])
    .round(4)
)

print(summary.to_string())

print("\nPAIRED HYBRID IMPROVEMENT\n")

paired = df.pivot_table(
    index=["fold", "corruption", "held_condition"],
    columns="model",
    values="macro_f1"
).dropna()

paired["improvement"] = (
    paired["gated_hybrid"] - paired["gated_adaptive"]
)

print(
    paired.groupby(level="corruption")["improvement"]
    .agg(["mean", "count"])
    .round(4)
    .to_string()
)