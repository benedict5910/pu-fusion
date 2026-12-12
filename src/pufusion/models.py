"""Baselines and the proposed reliability-gated late fusion.

All models share one interface: ``fit(table)`` and ``predict_proba(table)``,
where ``table`` is a dict with fv, fc (features), qv, qc (quality indicators),
y and bearing. All models use the *same* expert classifier family and receive
the *same* training rows, so differences come from the fusion rule only.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import minimize
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    ExtraTreesClassifier,
)
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from .splits import inner_group_folds

N_CLASSES = 3
EPS = 1e-9


def _clip(z):
    return np.clip(z, -8, 8)


def make_expert(kind="logreg", seed=0):
    if kind == "logreg":
        clf = LogisticRegression(
            C=0.1,
            max_iter=3000,
            class_weight="balanced"
        )

    elif kind == "hgb":
        clf = HistGradientBoostingClassifier(
            max_iter=200,
            learning_rate=0.05,
            class_weight="balanced",
            random_state=seed
        )

    elif kind == "rf":
        clf = RandomForestClassifier(
            n_estimators=200,
            max_depth=None,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=seed,
            n_jobs=-1
        )

    elif kind == "svm":
        clf = SVC(
            C=1.0,
            kernel="rbf",
            probability=True,
            class_weight="balanced",
            random_state=seed
        )

    elif kind == "extra":
        clf = ExtraTreesClassifier(
            n_estimators=200,
            min_samples_leaf=2,
            class_weight="balanced",
            random_state=seed,
            n_jobs=-1
        )

    else:
        raise ValueError(f"Unknown expert: {kind}")

    return make_pipeline(
        StandardScaler(),
        FunctionTransformer(_clip),
        clf
    )

def _full_proba(model, X):
    """predict_proba padded to all 3 classes (a fold may miss a class)."""
    p = np.zeros((len(X), N_CLASSES))
    p[:, model.classes_] = model.predict_proba(X)
    return p


def _entropy(p):
    return -(p * np.log(p + EPS)).sum(1, keepdims=True)


class SingleSensor:
    def __init__(self, modality, kind="logreg", seed=0):
        self.key = {"vib": "fv", "cur": "fc"}[modality]
        self.m = make_expert(kind, seed)
        self.name = f"{modality}_only"

    def fit(self, t):
        self.m.fit(t[self.key], t["y"])
        return self

    def predict_proba(self, t):
        return _full_proba(self.m, t[self.key])


class EarlyFusion:
    """Concatenate both feature vectors into one classifier."""
    name = "early_fusion"

    def __init__(self, kind="logreg", seed=0):
        self.m = make_expert(kind, seed)

    def fit(self, t):
        self.m.fit(np.hstack([t["fv"], t["fc"]]), t["y"])
        return self

    def predict_proba(self, t):
        return _full_proba(self.m, np.hstack([t["fv"], t["fc"]]))


class _LateBase:
    def __init__(self, kind="logreg", seed=0):
        self.kind, self.seed = kind, seed

    def _experts(self, t):
        ev = make_expert(self.kind, self.seed).fit(t["fv"], t["y"])
        ec = make_expert(self.kind, self.seed).fit(t["fc"], t["y"])
        return ev, ec

    def _oof(self, t):
        """Out-of-fold expert probabilities, grouped by bearing (no self-prediction)."""
        pv = np.zeros((len(t["y"]), N_CLASSES))
        pc = np.zeros_like(pv)
        for tr, va in inner_group_folds(t["bearing"], t["y"], k=3, seed=self.seed):
            sub = {k: v[tr] for k, v in t.items()}
            ev, ec = self._experts(sub)
            pv[va] = _full_proba(ev, t["fv"][va])
            pc[va] = _full_proba(ec, t["fc"][va])
        return pv, pc

    def _probs(self, t):
        return _full_proba(self.ev, t["fv"]), _full_proba(self.ec, t["fc"])


class LateAverage(_LateBase):
    name = "late_average"

    def fit(self, t):
        self.ev, self.ec = self._experts(t)
        return self

    def predict_proba(self, t):
        pv, pc = self._probs(t)
        return 0.5 * (pv + pc)


class LateStacked(_LateBase):
    """Static learned combination: logistic regression on expert log-probs."""
    name = "late_stacked"

    def fit(self, t):
        pv, pc = self._oof(t)
        self.meta = LogisticRegression(C=1.0, max_iter=2000, class_weight="balanced")
        self.meta.fit(np.hstack([np.log(pv + EPS), np.log(pc + EPS)]), t["y"])
        self.ev, self.ec = self._experts(t)
        return self

    def predict_proba(self, t):
        pv, pc = self._probs(t)
        return _full_proba(self.meta, np.hstack([np.log(pv + EPS), np.log(pc + EPS)]))


class ReliabilityGated(_LateBase):
    """Proposed: per-window expert weights from label-free quality indicators.

    p(y|x) = w_vib(z) * p_vib(y|x) + w_cur(z) * p_cur(y|x),  w = softmax(z A + b)
    z = [quality(vib), quality(cur), entropy and max-prob of each expert].
    A, b are fitted by penalised maximum likelihood on out-of-fold expert
    outputs. With ``hard_mask`` a channel that is plainly dead (NaN / flat) gets
    weight zero regardless of the gate.
    ``use`` selects gate inputs for the ablation: "quality", "confidence", "both".
    """

    def __init__(self, kind="logreg", seed=0, use="both", hard_mask=True, l2=1e-2):
        super().__init__(kind, seed)
        self.use, self.hard_mask, self.l2 = use, hard_mask, l2
        self.name = f"gated_{use}" + ("" if hard_mask else "_nomask")

    def _z(self, t, pv, pc):
        parts = []
        if self.use in ("quality", "both"):
            parts += [t["qv"], t["qc"]]
        if self.use in ("confidence", "both"):
            parts += [_entropy(pv), _entropy(pc), pv.max(1, keepdims=True), pc.max(1, keepdims=True)]
        return np.hstack(parts)

    @staticmethod
    def _dead(q):
        return (q[:, 0] > 0.5) | (q[:, 1] > 0.95)

    def fit(self, t):
        pv, pc = self._oof(t)
        self.oof_pv, self.oof_pc = pv.copy(), pc.copy()
        z = self._z(t, pv, pc)
        self.mu, self.sd = z.mean(0), z.std(0) + 1e-6
        z = np.clip((z - self.mu) / self.sd, -8, 8)
        P = np.stack([pv, pc], 1)                      # (n, 2, K)
        Py = P[np.arange(len(t["y"])), :, t["y"]]      # (n, 2)
        d = z.shape[1]

        def loss(theta):
            A, b = theta[:2 * d].reshape(d, 2), theta[2 * d:]
            s = z @ A + b
            s -= s.max(1, keepdims=True)
            w = np.exp(s); w /= w.sum(1, keepdims=True)
            py = (w * Py).sum(1) + EPS
            L = -np.log(py).mean() + self.l2 * (A ** 2).sum()
            g_s = -(w * (Py - py[:, None])) / py[:, None] / len(py)
            gA = z.T @ g_s + 2 * self.l2 * A
            return L, np.concatenate([gA.ravel(), g_s.sum(0)])

        res = minimize(loss, np.zeros(2 * d + 2), jac=True, method="L-BFGS-B")
        self.A, self.b = res.x[:2 * d].reshape(d, 2), res.x[2 * d:]
        self.prior = np.bincount(t["y"], minlength=N_CLASSES) / len(t["y"])
        self.ev, self.ec = self._experts(t)
        return self

    def weights(self, t, pv=None, pc=None):
        if pv is None:
            pv, pc = self._probs(t)
        z = np.clip((self._z(t, pv, pc) - self.mu) / self.sd, -8, 8)
        s = z @ self.A + self.b
        s -= s.max(1, keepdims=True)
        w = np.exp(s); w /= w.sum(1, keepdims=True)
        if self.hard_mask:
            dv, dc = self._dead(t["qv"]), self._dead(t["qc"])
            w[dv & ~dc] = [0.0, 1.0]
            w[dc & ~dv] = [1.0, 0.0]
        return w

    def predict_proba(self, t):
        pv, pc = self._probs(t)
        w = self.weights(t, pv, pc)
        p = w[:, :1] * pv + w[:, 1:] * pc
        if self.hard_mask:
            both = self._dead(t["qv"]) & self._dead(t["qc"])
            p[both] = self.prior
        return p


class ReliabilityGatedGuarded(ReliabilityGated):
    """Reliability gate with an additional out-of-distribution quality penalty."""

    name = "gated_guarded"
    def __init__(self, kind="logreg", seed=0):
        super().__init__(kind=kind, seed=seed, use="both", hard_mask=True)
        self.name = "gated_guarded"
    def fit(self, t):
        super().fit(t)

        # Learn normal quality-indicator ranges from training data.
        # Columns: NaN fraction, flat fraction, clipping fraction, spike level.
        cols = [0, 1, 2, 5]
        self.q_cols = cols

        self.q_stats = {}
        floors = np.array([0.01, 0.02, 0.05, 1.0])

        for key in ("qv", "qc"):
            q = np.asarray(t[key])[:, cols]
            median = np.median(q, axis=0)
            mad = np.median(np.abs(q - median), axis=0)

            # Robust scale with numerical safeguards.
            scale = np.maximum(1.4826 * mad, floors)
            self.q_stats[key] = (median, scale)

        return self

    def weights(self, t, pv=None, pc=None):
        # Start with the original learned gate.
        w = super().weights(t, pv, pc)

        # Estimate abnormality independently for each sensor.
        penalties = []

        for key in ("qv", "qc"):
            q = np.asarray(t[key])[:, self.q_cols]
            median, scale = self.q_stats[key]

            robust_z = (q - median) / scale

            # Only penalize unusually high degradation indicators.
            excess = np.maximum(robust_z - 3.0, 0.0)
            penalties.append(excess.max(axis=1))

        # Apply a conservative penalty to the affected sensor.
        logits = np.log(w + EPS)
        logits[:, 0] -= 2.0 * penalties[0]
        logits[:, 1] -= 2.0 * penalties[1]

        logits -= logits.max(axis=1, keepdims=True)
        adjusted = np.exp(logits)
        adjusted /= adjusted.sum(axis=1, keepdims=True)

        return adjusted

class ReliabilityGatedAdaptive(ReliabilityGated):
    """Gate that learns sensor-specific prediction-error risk."""

    def __init__(self, kind="logreg", seed=0, penalty=4.0):
        super().__init__(kind=kind, seed=seed, use="both", hard_mask=True)
        self.name = "gated_adaptive"
        self.penalty = penalty

    @staticmethod
    def _risk_features(q, p):
        return np.hstack([
            q,
            _entropy(p),
            p.max(axis=1, keepdims=True)
        ])

    def fit(self, t):
        super().fit(t)

        self.risk_models = {}
        self.base_error = {}

        for key, p in (
            ("qv", self.oof_pv),
            ("qc", self.oof_pc)
        ):
            y_pred = np.argmax(p, axis=1)
            errors = (y_pred != t["y"]).astype(int)

            X = self._risk_features(t[key], p)
            self.base_error[key] = float(errors.mean())

            # A constant fallback handles datasets with only one error class.
            if len(np.unique(errors)) < 2:
                self.risk_models[key] = None
            else:
                risk_model = make_pipeline(
                    StandardScaler(),
                    LogisticRegression(C=0.5, max_iter=1000)
                )
                risk_model.fit(X, errors)
                self.risk_models[key] = risk_model

        return self

    def weights(self, t, pv=None, pc=None):
        w = super().weights(t, pv, pc)

        if pv is None:
            pv, pc = self._probs(t)

        logits = np.log(w + EPS)

        for i, (key, p) in enumerate((
            ("qv", pv),
            ("qc", pc)
        )):
            model = self.risk_models[key]

            if model is None:
                predicted_error = np.full(
                    len(p), self.base_error[key]
                )
            else:
                X = self._risk_features(t[key], p)
                predicted_error = model.predict_proba(X)[:, 1]

            # Penalize only error risk above the training baseline.
            excess_risk = np.maximum(
                predicted_error - self.base_error[key], 0.0
            )

            normalized_risk = excess_risk / (
                1.0 - self.base_error[key] + EPS
            )

            logits[:, i] -= self.penalty * np.clip(
                normalized_risk, 0.0, 1.0
            )

        logits -= logits.max(axis=1, keepdims=True)
        adjusted = np.exp(logits)
        adjusted /= adjusted.sum(axis=1, keepdims=True)

        return adjusted


class ReliabilityGatedHybrid(ReliabilityGatedAdaptive):
    """Adaptive error-risk gate with clean-data clipping thresholds."""

    def __init__(
        self,
        kind="logreg",
        seed=0,
        penalty=4.0,
        clip_penalty=4.0
    ):
        super().__init__(
            kind=kind,
            seed=seed,
            penalty=penalty
        )
        self.name = "gated_hybrid"
        self.clip_penalty = clip_penalty

    def fit(self, t):
        super().fit(t)

        self.clip_thresholds = {}

        # Estimate normal clipping levels from clean training samples.
        for key in ("qv", "qc"):
            values = np.asarray(t[key])[:, 2]

            # The normal signal's clipping indicator is very close
            # to zero. Use a conservative upper bound.
            self.clip_thresholds[key] = max(
                float(np.percentile(values, 50)) + 1e-4,
                1e-4
            )

        return self

    def weights(self, t, pv=None, pc=None):
        w = super().weights(t, pv, pc)

        logits = np.log(w + EPS)

        for i, key in enumerate(("qv", "qc")):
            clip_values = np.asarray(t[key])[:, 2]
            threshold = self.clip_thresholds[key]

            excess_clip = np.maximum(
                clip_values - threshold,
                0.0
            )

            penalty = self.clip_penalty * np.clip(
                excess_clip / (1.0 - threshold + EPS),
                0.0,
                1.0
            )

            logits[:, i] -= penalty

        logits -= logits.max(axis=1, keepdims=True)

        adjusted = np.exp(logits)
        adjusted /= adjusted.sum(axis=1, keepdims=True)

        return adjusted

class ReliabilityGatedQualityRisk(ReliabilityGatedAdaptive):
    """
    Adaptive reliability gate with an additional supervised,
    monotonic clipping-risk estimator.

    Uses OOF prediction errors from training data only.
    """

    def __init__(
        self,
        kind="logreg",
        seed=0,
        penalty=4.0,
        quality_penalty=4.0,
        min_clip_samples=20
    ):
        super().__init__(
            kind=kind,
            seed=seed,
            penalty=penalty
        )

        self.name = "gated_quality_risk"
        self.quality_penalty = quality_penalty
        self.min_clip_samples = min_clip_samples

    def fit(self, t):
        super().fit(t)

        self.clip_models = {}
        self.clip_baselines = {}

        for key, probabilities in (
            ("qv", self.oof_pv),
            ("qc", self.oof_pc)
        ):
            clip_values = np.asarray(t[key])[:, 2]

            errors = (
                np.argmax(probabilities, axis=1) != t["y"]
            ).astype(int)

            # Fit only when training data contains enough
            # variation and enough clipped observations.
            clipped = clip_values > 1e-4

            if (
                clipped.sum() >= self.min_clip_samples
                and len(np.unique(clip_values)) >= 2
            ):
                estimator = IsotonicRegression(
                    increasing=True,
                    y_min=0.0,
                    y_max=1.0,
                    out_of_bounds="clip"
                )

                estimator.fit(clip_values, errors)

                self.clip_models[key] = estimator
            else:
                self.clip_models[key] = None

            self.clip_baselines[key] = float(errors.mean())

        return self

    def weights(self, t, pv=None, pc=None):
        if pv is None or pc is None:
            pv, pc = self._probs(t)

        w = super().weights(t, pv, pc)

        logits = np.log(w + EPS)

        for i, (key, probabilities) in enumerate((
            ("qv", pv),
            ("qc", pc)
        )):
            estimator = self.clip_models[key]

            if estimator is None:
                continue

            clip_values = np.asarray(t[key])[:, 2]

            clipping_risk = estimator.predict(clip_values)

            # Combine learned error risk with the explicit
            # clipping-risk estimate conservatively.
            learned_risk_model = self.risk_models[key]

            if learned_risk_model is not None:
                features = self._risk_features(
                    t[key],
                    probabilities
                )

                learned_risk = (
                    learned_risk_model
                    .predict_proba(features)[:, 1]
                )
            else:
                learned_risk = np.full(
                    len(probabilities),
                    self.base_error[key]
                )

            combined_risk = np.maximum(
                learned_risk,
                clipping_risk
            )

            excess_risk = np.maximum(
                combined_risk - self.base_error[key],
                0.0
            )

            normalized_risk = excess_risk / (
                1.0 - self.base_error[key] + EPS
            )

            logits[:, i] -= self.quality_penalty * np.clip(
                normalized_risk,
                0.0,
                1.0
            )

        logits -= logits.max(axis=1, keepdims=True)

        adjusted = np.exp(logits)
        adjusted /= adjusted.sum(axis=1, keepdims=True)

        return adjusted

def model_zoo(kind="logreg", seed=0):
    return [
        SingleSensor("vib", kind, seed),
        SingleSensor("cur", kind, seed),
        EarlyFusion(kind, seed),
        LateAverage(kind, seed),
        LateStacked(kind, seed),
        ReliabilityGated(kind, seed, use="both"),
        ReliabilityGatedGuarded(kind, seed),
        ReliabilityGatedAdaptive(kind, seed),
        ReliabilityGatedQualityRisk(kind, seed),
        ReliabilityGatedHybrid(kind, seed),
    ]

def ablation_zoo(kind="logreg", seed=0):
    return [
        ReliabilityGated(kind, seed, use="quality"),
        ReliabilityGated(kind, seed, use="confidence"),
        ReliabilityGated(kind, seed, use="both", hard_mask=False),
    ]
