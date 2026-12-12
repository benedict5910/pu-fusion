import pandas as pd

path = "results/experiments_v2/hybrid_logreg"
df = pd.read_csv(path)

models = ["gated_adaptive", "gated_hybrid"]

df = df[df["model"].isin(models)].copy()

# Compare clean and clipping performance
conditions = df[
    df["corruption"].astype(str).str.contains(
        "clipping", case=False
    )
]

print("\nCLIPPING PERFORMANCE BY SENSOR AND SEVERITY")

print(
    conditions.groupby(["model", "corruption"])["macro_f1"]
    .agg(["mean", "std", "count"])
    .round(4)
    .to_string()
)

print("\nCLEAN PERFORMANCE")

clean = df[
    df["corruption"].astype(str).str.contains(
        "clean", case=False
    )
]

print(
    clean.groupby("model")["macro_f1"]
    .agg(["mean", "std", "count"])
    .round(4)
)