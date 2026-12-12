
from pathlib import Path

import pandas as pd
import matplotlib.pyplot as plt

# Input and output paths
BASE = Path("results/experiments_v2")
INPUT = BASE / "five_algorithm_summary.csv"
OUT = BASE / "figures"
OUT.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(INPUT)

# Consistent algorithm order: best Macro-F1 first
df = df.sort_values("Macro-F1 Mean", ascending=False).reset_index(drop=True)

# 1. Macro-F1 with standard deviation
plt.figure(figsize=(10, 6))
plt.bar(
    df["Algorithm"],
    df["Macro-F1 Mean"],
    yerr=df["Macro-F1 SD"],
    capsize=5
)
plt.ylabel("Macro-F1")
plt.xlabel("Algorithm")
plt.title("Macro-F1 Comparison Across Five Classifiers")
plt.xticks(rotation=20, ha="right")
plt.ylim(0, 1)
plt.tight_layout()
plt.savefig(OUT / "01_macro_f1_comparison.png", dpi=300)
plt.close()

# 2. Balanced accuracy with standard deviation
plt.figure(figsize=(10, 6))
plt.bar(
    df["Algorithm"],
    df["Balanced Accuracy"],
    yerr=df["Balanced Accuracy SD"],
    capsize=5
)
plt.ylabel("Balanced Accuracy")
plt.xlabel("Algorithm")
plt.title("Balanced Accuracy Comparison")
plt.xticks(rotation=20, ha="right")
plt.ylim(0, 1)
plt.tight_layout()
plt.savefig(OUT / "02_balanced_accuracy.png", dpi=300)
plt.close()

# 3. Training time
plt.figure(figsize=(10, 6))
plt.bar(df["Algorithm"], df["Mean Fit Time (s)"])
plt.ylabel("Mean Training Time (seconds)")
plt.xlabel("Algorithm")
plt.title("Classifier Training Time Comparison")
plt.xticks(rotation=20, ha="right")
plt.tight_layout()
plt.savefig(OUT / "03_training_time.png", dpi=300)
plt.close()

# 4. Performance versus training time
plt.figure(figsize=(10, 6))
plt.scatter(
    df["Mean Fit Time (s)"],
    df["Macro-F1 Mean"],
    s=100
)

for _, row in df.iterrows():
    plt.annotate(
        row["Algorithm"],
        (row["Mean Fit Time (s)"], row["Macro-F1 Mean"]),
        xytext=(6, 6),
        textcoords="offset points"
    )

plt.xlabel("Mean Training Time (seconds)")
plt.ylabel("Mean Macro-F1")
plt.title("Performance vs Computational Cost")
plt.grid(True, alpha=0.3)
plt.tight_layout()
plt.savefig(OUT / "04_performance_vs_time.png", dpi=300)
plt.close()

print("All four graphs generated successfully.")
print(f"Output folder: {OUT.resolve()}")
