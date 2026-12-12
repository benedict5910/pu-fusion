
import sys
from pathlib import Path

import numpy as np
from sklearn.metrics import brier_score_loss

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "src")
)

from pufusion.dataset import load_tables, subset, concat
from pufusion.models import (
    ReliabilityGated,
    ReliabilityGatedGuarded,
    ReliabilityGatedAdaptive,
    ReliabilityGatedHybrid,
)
from pufusion.splits import p1_folds
from pufusion.config import BEARINGS

FEATURES = "data/features_local_v2.npz"


def row_key(t, i):
    return tuple(
        str(t[k][i])
        for k in ("bearing", "stem", "win", "condition")
    )


def print_clip_stats(title, data, keys=("qv", "qc")):
    print(f"\n{title}")

    for key in keys:
        values = np.asarray(data[key])[:, 2]

        print(
            f"{key}: "
            f"mean={values.mean():.6f}, "
            f"p95={np.percentile(values, 95):.6f}, "
            f"p99={np.percentile(values, 99):.6f}, "
            f"max={values.max():.6f}"
        )


def predicted_risk(model, key, probabilities, data):
    risk_model = model.risk_models[key]

    if risk_model is None:
        return np.full(
            len(probabilities),
            model.base_error[key]
        )

    features = model._risk_features(
        data[key],
        probabilities
    )

    return risk_model.predict_proba(features)[:, 1]


def sensor_errors(probabilities, labels):
    predictions = np.argmax(probabilities, axis=1)
    return (predictions != labels).astype(int)


def risk_report(name, predicted, actual):
    predicted = np.asarray(predicted)
    actual = np.asarray(actual).astype(int)

    empirical = actual.mean()
    mean_risk = predicted.mean()
    gap = mean_risk - empirical

    brier = brier_score_loss(actual, predicted)

    print(
        f"{name:<12} "
        f"predicted={mean_risk:.4f} | "
        f"actual={empirical:.4f} | "
        f"gap={gap:+.4f} | "
        f"Brier={brier:.4f}"
    )


def main():
    tables = load_tables(FEATURES)

    clean = tables["clean"]
    available = set(np.unique(clean["bearing"]))

    fold = None

    for f in p1_folds(5):
        tr = [
            b for b in f["train"]
            if b in available
        ]

        te = [
            b for b in f["test"]
            if b in available
        ]

        if (
            {BEARINGS[b][0] for b in tr} == {0, 1, 2}
            and
            {BEARINGS[b][0] for b in te} == {0, 1, 2}
        ):
            fold = {
                **f,
                "train": tr,
                "test": te
            }
            break

    if fold is None:
        raise RuntimeError("No valid P1 fold found.")

    train = subset(
        clean,
        np.isin(clean["bearing"], fold["train"])
    )

    if "aug" in tables:
        train = concat(
            train,
            subset(
                tables["aug"],
                np.isin(
                    tables["aug"]["bearing"],
                    fold["train"]
                )
            )
        )

    test = subset(
        clean,
        np.isin(clean["bearing"], fold["test"])
    )

    corr = subset(
        tables["corr"],
        np.isin(
            tables["corr"]["bearing"],
            fold["test"]
        )
    )

    models = [
        ReliabilityGated("logreg", use="quality"),
        ReliabilityGated("logreg", use="confidence"),
        ReliabilityGated("logreg", use="both"),
        ReliabilityGated(
            "logreg",
            use="both",
            hard_mask=False
        ),
        ReliabilityGatedGuarded("logreg"),
        ReliabilityGatedAdaptive("logreg"),
        ReliabilityGatedHybrid("logreg"),
    ]

    clean_lookup = {
        row_key(test, i): i
        for i in range(len(test["y"]))
    }

    clip_tags = sorted({
        str(tag)
        for tag in np.unique(corr["tag"])
        if "clipping" in str(tag).lower()
    })

    print(f"Fold: {fold['name']}")
    print(f"Training windows: {len(train['y'])}")
    print(f"Clean test windows: {len(test['y'])}")
    print(f"Clipping conditions: {len(clip_tags)}")

    for model in models:
        print(f"\n{'=' * 75}")
        print(f"MODEL: {model.name}")
        print(f"{'=' * 75}")

        model.fit(train)

        clean_w = model.weights(test)

        adaptive = hasattr(model, "risk_models")

        if model.name == "gated_hybrid":
            print("\nHYBRID CLIPPING THRESHOLDS:")

            for key in ("qv", "qc"):
                print(
                    f"{key}: "
                    f"{model.clip_thresholds[key]:.6f}"
                )

            print_clip_stats(
                "CLEAN TEST CLIPPING INDICATORS",
                test
            )

            print_clip_stats(
                "TRAINING CLIPPING INDICATORS",
                train
            )

        if adaptive:
            clean_pv, clean_pc = model._probs(test)

            clean_rv = predicted_risk(
                model, "qv", clean_pv, test
            )

            clean_rc = predicted_risk(
                model, "qc", clean_pc, test
            )

            clean_ev = sensor_errors(
                clean_pv, test["y"]
            )

            clean_ec = sensor_errors(
                clean_pc, test["y"]
            )

            print("\nBASELINE TRAINING ERROR RATES:")
            print(
                f"Vibration={model.base_error['qv']:.4f} | "
                f"Current={model.base_error['qc']:.4f}"
            )

            print("\nCLEAN TEST RISK CALIBRATION:")
            risk_report("Vibration", clean_rv, clean_ev)
            risk_report("Current", clean_rc, clean_ec)

        for tag in clip_tags:
            ids = np.flatnonzero(corr["tag"] == tag)

            pairs = [
                (clean_lookup[row_key(corr, i)], i)
                for i in ids
                if row_key(corr, i) in clean_lookup
            ]

            if not pairs:
                print(f"\n{tag}: no matching clean windows")
                continue

            ci = np.array([p[0] for p in pairs])
            ri = np.array([p[1] for p in pairs])

            wc = clean_w[ci]

            corr_sub = subset(
                corr,
                np.isin(
                    np.arange(len(corr["y"])),
                    ri
                )
            )

            wr = model.weights(corr_sub)

            print(
                f"\n{tag} | n={len(pairs)} | "
                f"clean vib={wc[:, 0].mean():.3f}, "
                f"cur={wc[:, 1].mean():.3f} | "
                f"corrupt vib={wr[:, 0].mean():.3f}, "
                f"cur={wr[:, 1].mean():.3f} | "
                f"delta vib={(wr[:, 0] - wc[:, 0]).mean():+.3f}, "
                f"delta cur={(wr[:, 1] - wc[:, 1]).mean():+.3f}"
            )

            if model.name == "gated_hybrid":
                print_clip_stats(
                    "CORRUPTED CLIPPING INDICATORS",
                    corr_sub
                )

                print("HYBRID CLIPPING PENALTY ACTIVATION:")

                for i, key in enumerate(("qv", "qc")):
                    values = np.asarray(corr_sub[key])[:, 2]
                    threshold = model.clip_thresholds[key]

                    excess = np.maximum(
                        values - threshold,
                        0.0
                    )

                    penalty = model.clip_penalty * np.clip(
                        excess / (1.0 - threshold + 1e-9),
                        0.0,
                        1.0
                    )

                    print(
                        f"{key}: "
                        f"threshold={threshold:.6f}, "
                        f"mean penalty={penalty.mean():.4f}, "
                        f"max penalty={penalty.max():.4f}, "
                        f"activated={(excess > 0).sum()}/{len(excess)}"
                    )

            if adaptive:
                corr_pv, corr_pc = model._probs(corr_sub)

                corrupt_rv = predicted_risk(
                    model, "qv", corr_pv, corr_sub
                )

                corrupt_rc = predicted_risk(
                    model, "qc", corr_pc, corr_sub
                )

                corrupt_ev = sensor_errors(
                    corr_pv, corr_sub["y"]
                )

                corrupt_ec = sensor_errors(
                    corr_pc, corr_sub["y"]
                )

                print("\nRISK CALIBRATION:")
                risk_report(
                    "Vibration",
                    clean_rv[ci],
                    clean_ev[ci]
                )
                risk_report(
                    "Vibration",
                    corrupt_rv,
                    corrupt_ev
                )

                risk_report(
                    "Current",
                    clean_rc[ci],
                    clean_ec[ci]
                )
                risk_report(
                    "Current",
                    corrupt_rc,
                    corrupt_ec
                )


if __name__ == "__main__":
    main()
