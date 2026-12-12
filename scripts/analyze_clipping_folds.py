import pandas as pd

df = pd.read_csv("results/experiments_v2/hybrid_logreg")

df = df[
    df["model"].isin(["gated_adaptive", "gated_hybrid"])
    & df["corruption"].astype(str).str.contains("clipping")
].copy()

paired = df.pivot_table(
    index=["fold", "corruption"],
    columns="model",
    values="macro_f1"
).dropna()

paired["delta"] = paired["gated_hybrid"] - paired["gated_adaptive"]

print("\nFOLD-WISE HYBRID IMPROVEMENT\n")
print(paired.reset_index().to_string(index=False))

print("\nCONSISTENCY BY CLIPPING CONDITION\n")
print(
    paired.groupby(level="corruption")["delta"]
    .agg(
        mean="mean",
        std="std",
        wins=lambda x: (x > 0).sum(),
        losses=lambda x: (x < 0).sum(),
    )
    .round(4)
)