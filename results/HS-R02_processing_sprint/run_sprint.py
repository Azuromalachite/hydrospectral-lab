"""Exploratory HS-R02 processing sprint: OWT strata → derivatives → unmixing.

Status: exploratory only. Never merge sprint/* into main.
Discloses HS-R02 prior exposure; does not retune the Interesting gate.
Scratch caches and bulky intermediates stay outside Git (config/local_paths.yaml).
"""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import numpy as np
import pandas as pd
import yaml

from hydrospectral.color import classify_owt_by_sam
from hydrospectral.gloria import build_target_cohort, load_gloria_tables
from hydrospectral.provenance import (
    CohortCounts,
    build_manifest,
    collect_runtime_info,
    inspect_git_provenance,
    sha256_file,
    write_manifest,
)
from hydrospectral.radiometry import compute_avw, normalize_unit_l2, spectral_derivative
from hydrospectral.splits import (
    compute_regression_metrics,
    make_group_kfold_splits,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_REL_PATH = "results/HS-R02_processing_sprint/run_sprint.py"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent
SEED = 2026
N_BOOTSTRAP = 2000
SUPPORT_REL_TOL = 1e-6
RIDGE_ALPHAS = tuple(float(a) for a in np.logspace(-4, 4, 17))
ARCHETYPE_LABELS = (
    "Q1_bluest_AVW",
    "Q2_blue_green_AVW",
    "Q3_green_AVW",
    "Q4_reddest_AVW",
)


def _load_hs_r02_helpers() -> Any:
    path = REPO_ROOT / "results" / "HS-R02_official_srf_retrieval" / "run_hs_r02.py"
    spec = importlib.util.spec_from_file_location("hs_r02_ref", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load HS-R02 helpers from {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def resolve_paths(repo_root: Path) -> dict[str, Path]:
    local_cfg = repo_root / "config" / "local_paths.yaml"
    if not local_cfg.is_file():
        raise FileNotFoundError(f"missing {local_cfg}")
    doc = yaml.safe_load(local_cfg.read_text(encoding="utf-8"))
    ds = doc.get("datasets", {})
    scratch = doc.get("workspace", {}).get("scratch_dir")
    if not scratch:
        raise ValueError("workspace.scratch_dir must be set outside the repository")
    scratch_path = Path(scratch)
    if not scratch_path.is_absolute():
        scratch_path = (repo_root / scratch_path).resolve()
    repo_res = repo_root.resolve()
    scratch_res = scratch_path.resolve()
    if scratch_res == repo_res or repo_res in scratch_res.parents:
        raise ValueError(f"scratch_dir must be outside the repository, got {scratch_path}")
    out: dict[str, Path] = {"scratch_dir": scratch_path}
    for key in ("gloria_2022_zip", "esa_s2_msi_srf_xlsx", "esa_s3a_olci_srf_nc4"):
        raw = ds.get(key)
        if not raw:
            raise ValueError(f"config/local_paths.yaml missing datasets.{key}")
        p = Path(raw)
        out[key] = p if p.is_absolute() else (repo_root / p).resolve()
    return out


def load_manifest_sha256(repo_root: Path, rel_path: str) -> str:
    doc = yaml.safe_load((repo_root / rel_path).read_text(encoding="utf-8"))
    if not doc.get("digest_verified", False):
        raise ValueError(f"source manifest {rel_path} is not digest_verified=true")
    return str(doc["sha256"])


def _l2_with_log_norm(arr: np.ndarray) -> np.ndarray:
    nrm = np.linalg.norm(arr, axis=1)
    if np.any(nrm <= 0.0) or not np.isfinite(nrm).all():
        raise ValueError("zero-norm or non-finite row in L2 feature builder")
    return np.column_stack([normalize_unit_l2(arr), np.log10(nrm)])


def build_derivative_arm(X_rrs: np.ndarray, wl: np.ndarray) -> np.ndarray:
    """Matched-preprocessing derivative features: L2(savgol d1)+log||d1|| + L2(savgol d2)."""
    d1 = spectral_derivative(
        X_rrs, wl, order=1, method="savgol", window_length=11, polyorder=3
    )
    d2 = spectral_derivative(
        X_rrs, wl, order=2, method="savgol", window_length=11, polyorder=3
    )
    if not np.isfinite(d1).all() or not np.isfinite(d2).all():
        raise ValueError("derivative features contain non-finite values")
    return np.column_stack([_l2_with_log_norm(d1), normalize_unit_l2(d2)])


def build_owt_archetypes(
    X_rrs: np.ndarray,
    wl: np.ndarray,
    train_idx: np.ndarray,
) -> tuple[np.ndarray, tuple[str, ...]]:
    """Train-fold AVW-quartile median archetypes (exploratory; not Spyrakos/pyOWT)."""
    avw = np.asarray(
        compute_avw(X_rrs[train_idx], wl, require_nonnegative=True), dtype=float
    )
    ok = np.isfinite(avw)
    if int(ok.sum()) < 20:
        raise ValueError(f"too few finite AVW rows in train fold for OWT archetypes ({ok.sum()})")
    qs = np.quantile(avw[ok], [0.25, 0.5, 0.75])
    bins = [
        avw <= qs[0],
        (avw > qs[0]) & (avw <= qs[1]),
        (avw > qs[1]) & (avw <= qs[2]),
        avw > qs[2],
    ]
    refs = []
    for mask in bins:
        use = mask & ok
        if int(use.sum()) < 1:
            raise ValueError("empty AVW quartile while building OWT archetypes")
        refs.append(np.median(X_rrs[train_idx][use], axis=0))
    return np.vstack(refs), ARCHETYPE_LABELS


def assign_owt_labels(
    X_rrs: np.ndarray,
    wl: np.ndarray,
    ref: np.ndarray,
    labels: tuple[str, ...],
) -> np.ndarray:
    owt = classify_owt_by_sam(
        X_rrs,
        ref,
        list(labels),
        wavelengths_nm=wl,
        max_angle_rad=None,
    )
    return np.asarray(owt["assigned_label"], dtype=object)


def assign_oof_owt(
    X_rrs: np.ndarray,
    wl: np.ndarray,
    splits: list[tuple[np.ndarray, np.ndarray]],
) -> np.ndarray:
    labels = np.empty(X_rrs.shape[0], dtype=object)
    for tr, te in splits:
        ref, lab = build_owt_archetypes(X_rrs, wl, tr)
        labels[te] = assign_owt_labels(X_rrs[te], wl, ref, lab)
    return labels


def fit_nmf_abundances(
    X_rrs: np.ndarray,
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    *,
    n_components: int = 5,
    seed: int = SEED,
) -> tuple[np.ndarray, np.ndarray]:
    """Fold-safe NMF abundances on clipped-nonnegative Rrs (disclose: clip for NMF only)."""
    from sklearn.decomposition import NMF

    x_nn = np.clip(X_rrs, 0.0, None)
    model = NMF(
        n_components=n_components,
        init="nndsvda",
        random_state=seed,
        max_iter=2000,
    )
    w_tr = model.fit_transform(x_nn[train_idx])
    w_te = model.transform(x_nn[test_idx])
    return w_tr, w_te


def evaluate_ridge_oof(
    hs: Any,
    X: np.ndarray,
    y_log10: np.ndarray,
    splits: list[tuple[np.ndarray, np.ndarray]],
    inner_groups: np.ndarray,
) -> np.ndarray:
    _, preds, _ = hs.evaluate_nested_cv(
        X,
        y_log10,
        splits,
        estimator_name="Ridge",
        inner_groups=inner_groups,
        require_outer_disjoint_groups=True,
        seed=SEED,
    )
    return preds


def evaluate_nmf_ridge_oof(
    hs: Any,
    X_rrs: np.ndarray,
    y_log10: np.ndarray,
    splits: list[tuple[np.ndarray, np.ndarray]],
    inner_groups: np.ndarray,
    *,
    n_components: int = 5,
) -> np.ndarray:
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import StandardScaler

    n = X_rrs.shape[0]
    oof = np.full(n, np.nan, dtype=float)
    for tr, te in splits:
        w_tr, w_te = fit_nmf_abundances(
            X_rrs, tr, te, n_components=n_components, seed=SEED
        )
        g_tr = inner_groups[tr]
        in_splits = hs._inner_splits(g_tr, len(tr), n_splits=5, seed=SEED)
        best_alpha = RIDGE_ALPHAS[0]
        best_loss = float("inf")
        y_tr = y_log10[tr]
        for alpha in RIDGE_ALPHAS:
            in_oof = np.empty(len(tr), dtype=float)
            for in_tr, in_va in in_splits:
                scaler = StandardScaler()
                xtr = scaler.fit_transform(w_tr[in_tr])
                xva = scaler.transform(w_tr[in_va])
                model = Ridge(alpha=float(alpha))
                model.fit(xtr, y_tr[in_tr])
                in_oof[in_va] = model.predict(xva)
            loss = hs._score_predictions(y_tr, in_oof, g_tr)
            if loss < best_loss:
                best_loss = loss
                best_alpha = alpha
        scaler = StandardScaler()
        xtr = scaler.fit_transform(w_tr)
        xte = scaler.transform(w_te)
        model = Ridge(alpha=float(best_alpha))
        model.fit(xtr, y_tr)
        oof[te] = model.predict(xte)
    if not np.isfinite(oof).all():
        raise RuntimeError("NMF Ridge OOF predictions incomplete")
    return oof


def metrics_row(
    *,
    target: str,
    split: str,
    arm: str,
    truth: np.ndarray,
    pred: np.ndarray,
    groups: np.ndarray,
) -> dict[str, Any]:
    m = compute_regression_metrics(truth, pred, groups=groups)
    return {
        "target": target,
        "split": split,
        "estimator": "Ridge",
        "arm": arm,
        "n": int(m["n"]),
        "n_groups": int(m["n_groups"]),
        "equal_group_log10_rmse": float(m["equal_group_log10_rmse"]),
        "pooled_log10_rmse": float(m["pooled_log10_rmse"]),
        "raw_mdsa": float(m["raw_mdsa"]),
    }


def delta_row(
    hs: Any,
    *,
    target: str,
    split: str,
    contrast: str,
    truth: np.ndarray,
    pred_arm: np.ndarray,
    pred_ref: np.ndarray,
    groups: np.ndarray,
) -> dict[str, Any]:
    d = hs.paired_delta_hs_minus_ref(
        truth,
        pred_arm,
        pred_ref,
        groups=groups,
        n_bootstrap=N_BOOTSTRAP,
        seed=SEED,
    )
    return {
        "target": target,
        "split": split,
        "estimator": "Ridge",
        "contrast": contrast,
        "n": int(truth.size),
        "n_groups": int(d["n_groups"]),
        "delta": float(d["delta_hs_minus_ref"]),
        "ci_low": float(d["ci_low"]),
        "ci_high": float(d["ci_high"]),
        "p_boot_two_sided": float(d["p_boot_two_sided"]),
        "ci_strictly_below_zero": bool(d["ci_strictly_below_zero"]),
        "meets_003_magnitude": bool(d["meets_003_magnitude"]),
        "n_bootstrap": int(d["n_bootstrap"]),
    }


def strata_metrics(
    *,
    target: str,
    split: str,
    arm: str,
    truth: np.ndarray,
    pred: np.ndarray,
    groups: np.ndarray,
    stratum_labels: np.ndarray,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for label in sorted({str(x) for x in stratum_labels if x is not None}):
        mask = stratum_labels == label
        if int(mask.sum()) < 8:
            continue
        m = compute_regression_metrics(truth[mask], pred[mask], groups=groups[mask])
        rows.append(
            {
                "target": target,
                "split": split,
                "estimator": "Ridge",
                "arm": arm,
                "stratum_type": "avw_quartile_owt",
                "stratum_value": label,
                "n": int(mask.sum()),
                "n_groups": int(m["n_groups"]),
                "equal_group_log10_rmse": float(m["equal_group_log10_rmse"]),
                "pooled_log10_rmse": float(m["pooled_log10_rmse"]),
                "raw_mdsa": float(m["raw_mdsa"]),
            }
        )
    return rows


def strata_deltas(
    hs: Any,
    *,
    target: str,
    split: str,
    contrast: str,
    truth: np.ndarray,
    pred_arm: np.ndarray,
    pred_ref: np.ndarray,
    groups: np.ndarray,
    stratum_labels: np.ndarray,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for label in sorted({str(x) for x in stratum_labels if x is not None}):
        mask = stratum_labels == label
        n = int(mask.sum())
        n_g = int(pd.Series(groups[mask]).nunique())
        if n < 20 or n_g < 5:
            rows.append(
                {
                    "target": target,
                    "split": split,
                    "estimator": "Ridge",
                    "contrast": contrast,
                    "stratum_type": "avw_quartile_owt",
                    "stratum_value": label,
                    "n": n,
                    "n_groups": n_g,
                    "delta": np.nan,
                    "ci_low": np.nan,
                    "ci_high": np.nan,
                    "p_boot_two_sided": np.nan,
                    "ci_strictly_below_zero": False,
                    "meets_003_magnitude": False,
                    "skipped_reason": "insufficient_n_or_groups",
                }
            )
            continue
        d = delta_row(
            hs,
            target=target,
            split=split,
            contrast=contrast,
            truth=truth[mask],
            pred_arm=pred_arm[mask],
            pred_ref=pred_ref[mask],
            groups=groups[mask],
        )
        rows.append(
            {
                **d,
                "stratum_type": "avw_quartile_owt",
                "stratum_value": label,
                "skipped_reason": "",
            }
        )
    return rows


def run(out_dir: Path, *, targets: tuple[str, ...]) -> None:
    hs = _load_hs_r02_helpers()
    paths = resolve_paths(REPO_ROOT)
    scratch = paths["scratch_dir"] / "runs"
    scratch.mkdir(parents=True, exist_ok=True)

    gloria_sha = load_manifest_sha256(REPO_ROOT, "manifests/sources/gloria-2022.yaml")
    s2_sha = load_manifest_sha256(REPO_ROOT, "manifests/sources/esa-s2a-msi-srf.yaml")
    s3_sha = load_manifest_sha256(REPO_ROOT, "manifests/sources/esa-s3a-olci-srf.yaml")
    for key, want in (
        ("gloria_2022_zip", gloria_sha),
        ("esa_s2_msi_srf_xlsx", s2_sha),
        ("esa_s3a_olci_srf_nc4", s3_sha),
    ):
        got = sha256_file(paths[key])
        if got != want:
            raise ValueError(f"{key} digest mismatch: got {got}, want {want}")

    tables = load_gloria_tables(paths["gloria_2022_zip"], expected_sha256=gloria_sha)
    sensor_mats = hs.build_sensor_matrices(
        np.arange(400.0, 801.0, 1.0),
        paths["esa_s2_msi_srf_xlsx"],
        paths["esa_s3a_olci_srf_nc4"],
        s2_sha256=s2_sha,
        s3_sha256=s3_sha,
        support_rel_tol=SUPPORT_REL_TOL,
    )

    metric_rows: list[dict[str, Any]] = []
    delta_rows: list[dict[str, Any]] = []
    strata_rows: list[dict[str, Any]] = []
    strata_delta_rows: list[dict[str, Any]] = []
    findings: list[str] = []
    manifest_counts: dict[str, CohortCounts] = {}

    for target in targets:
        print(f"=== target {target} ===", flush=True)
        cohort = build_target_cohort(
            tables,
            target_col=target,
            min_nm=400,
            max_nm=800,
            require_unflagged=True,
            require_all_qc_tested=False,
            exclude_optically_derived_chla=True,
        )
        manifest_counts[f"{target}_primary_400_800"] = cohort["counts"]
        x = np.asarray(cohort["X_rrs"], dtype=float)
        wl = np.asarray(cohort["wavelengths_nm"], dtype=float)
        y_log10 = np.log10(np.asarray(cohort["y"], dtype=float))
        site = np.asarray(cohort["site_groups"], dtype=object)
        dataset = np.asarray(cohort["dataset_ids"], dtype=object)
        if np.any(pd.isna(dataset)) or any(v is None for v in dataset):
            raise ValueError(f"{target}: missing Dataset_ID in primary cohort")
        meta_idx = pd.Index(cohort["gloria_ids"].astype(str))
        meta_rows = tables.meta.set_index(tables.id_col).loc[meta_idx].reset_index()

        arms, masks = hs.build_feature_arms(
            x, wl, meta_rows, target_col=target, sensor_mats=sensor_mats
        )
        paired_idx = np.flatnonzero(masks["b0_ok"])
        manifest_counts[f"{target}_b0_paired"] = CohortCounts(
            attempted=int(cohort["counts"].completed),
            completed=int(paired_idx.size),
            failed=0,
            excluded=int(cohort["counts"].completed) - int(paired_idx.size),
            exclusion_reasons={"missing_b0_ratio_or_avw": int((~masks["b0_ok"]).sum())},
        )
        deriv = build_derivative_arm(x, wl)

        split_defs = {
            "site_kfold": (make_group_kfold_splits(site, n_splits=5), site),
            "dataset_kfold": (make_group_kfold_splits(dataset, n_splits=5), dataset),
        }
        for split_name, (splits, groups) in split_defs.items():
            print(f"  split {split_name}", flush=True)
            preds: dict[str, np.ndarray] = {}
            for arm_name in ("HS_401_l2", "S3_SRF_l2", "S2_SRF_l2"):
                print(f"    arm {arm_name}", flush=True)
                preds[arm_name] = evaluate_ridge_oof(
                    hs, arms[arm_name], y_log10, splits, groups
                )
                metric_rows.append(
                    metrics_row(
                        target=target,
                        split=split_name,
                        arm=arm_name,
                        truth=y_log10,
                        pred=preds[arm_name],
                        groups=groups,
                    )
                )

            print("    arm HS_deriv_l2", flush=True)
            preds["HS_deriv_l2"] = evaluate_ridge_oof(hs, deriv, y_log10, splits, groups)
            metric_rows.append(
                metrics_row(
                    target=target,
                    split=split_name,
                    arm="HS_deriv_l2",
                    truth=y_log10,
                    pred=preds["HS_deriv_l2"],
                    groups=groups,
                )
            )

            print("    arm HS_nmf5", flush=True)
            preds["HS_nmf5"] = evaluate_nmf_ridge_oof(
                hs, x, y_log10, splits, groups, n_components=5
            )
            metric_rows.append(
                metrics_row(
                    target=target,
                    split=split_name,
                    arm="HS_nmf5",
                    truth=y_log10,
                    pred=preds["HS_nmf5"],
                    groups=groups,
                )
            )

            # B0 comparisons on complete-case paired subset
            groups_p = groups[paired_idx]
            splits_p = make_group_kfold_splits(groups_p, n_splits=5)
            y_p = y_log10[paired_idx]
            print("    arm B0_ratio (paired)", flush=True)
            pred_b0 = evaluate_ridge_oof(
                hs, arms["B0_ratio"][paired_idx], y_p, splits_p, groups_p
            )
            pred_hs_p = evaluate_ridge_oof(
                hs, arms["HS_401_l2"][paired_idx], y_p, splits_p, groups_p
            )
            pred_deriv_p = evaluate_ridge_oof(
                hs, deriv[paired_idx], y_p, splits_p, groups_p
            )
            pred_nmf_p = evaluate_nmf_ridge_oof(
                hs, x[paired_idx], y_p, splits_p, groups_p, n_components=5
            )
            metric_rows.append(
                metrics_row(
                    target=target,
                    split=split_name,
                    arm="B0_ratio",
                    truth=y_p,
                    pred=pred_b0,
                    groups=groups_p,
                )
            )

            contrasts = [
                ("HS_401_l2_vs_S3_SRF_l2", preds["HS_401_l2"], preds["S3_SRF_l2"], y_log10, groups),
                ("HS_deriv_l2_vs_S3_SRF_l2", preds["HS_deriv_l2"], preds["S3_SRF_l2"], y_log10, groups),
                ("HS_deriv_l2_vs_HS_401_l2", preds["HS_deriv_l2"], preds["HS_401_l2"], y_log10, groups),
                ("HS_nmf5_vs_S3_SRF_l2", preds["HS_nmf5"], preds["S3_SRF_l2"], y_log10, groups),
                ("HS_nmf5_vs_HS_401_l2", preds["HS_nmf5"], preds["HS_401_l2"], y_log10, groups),
                ("HS_401_l2_vs_B0_ratio_paired", pred_hs_p, pred_b0, y_p, groups_p),
                ("HS_deriv_l2_vs_B0_ratio_paired", pred_deriv_p, pred_b0, y_p, groups_p),
                ("HS_nmf5_vs_B0_ratio_paired", pred_nmf_p, pred_b0, y_p, groups_p),
            ]
            for name, a, b, truth, g in contrasts:
                delta_rows.append(
                    delta_row(
                        hs,
                        target=target,
                        split=split_name,
                        contrast=name,
                        truth=truth,
                        pred_arm=a,
                        pred_ref=b,
                        groups=g,
                    )
                )

            # Phase 1: fold-safe OWT strata
            owt_labels = assign_oof_owt(x, wl, splits)
            for arm_name in ("HS_401_l2", "S3_SRF_l2", "HS_deriv_l2", "HS_nmf5"):
                strata_rows.extend(
                    strata_metrics(
                        target=target,
                        split=split_name,
                        arm=arm_name,
                        truth=y_log10,
                        pred=preds[arm_name],
                        groups=groups,
                        stratum_labels=owt_labels,
                    )
                )
            for contrast, a, b in (
                ("HS_401_l2_vs_S3_SRF_l2", preds["HS_401_l2"], preds["S3_SRF_l2"]),
                ("HS_deriv_l2_vs_S3_SRF_l2", preds["HS_deriv_l2"], preds["S3_SRF_l2"]),
                ("HS_nmf5_vs_S3_SRF_l2", preds["HS_nmf5"], preds["S3_SRF_l2"]),
            ):
                strata_delta_rows.extend(
                    strata_deltas(
                        hs,
                        target=target,
                        split=split_name,
                        contrast=contrast,
                        truth=y_log10,
                        pred_arm=a,
                        pred_ref=b,
                        groups=groups,
                        stratum_labels=owt_labels,
                    )
                )
            vc = pd.Series(owt_labels).value_counts()
            findings.append(
                f"{target}/{split_name} OWT counts: "
                + ", ".join(f"{k}={int(v)}" for k, v in vc.items())
            )

        findings.append(
            f"{target} primary completed={cohort['counts'].completed} "
            f"excluded={cohort['counts'].excluded} "
            f"negative_rrs={cohort['n_with_negative_rrs']} "
            f"b0_paired={int(paired_idx.size)}"
        )

    metrics_df = pd.DataFrame(metric_rows)
    deltas_df = pd.DataFrame(delta_rows)
    strata_df = pd.DataFrame(strata_rows)
    strata_deltas_df = pd.DataFrame(strata_delta_rows)

    out_dir.mkdir(parents=True, exist_ok=True)
    metrics_df.to_csv(out_dir / "metrics.csv", index=False)
    deltas_df.to_csv(out_dir / "paired_deltas.csv", index=False)
    strata_df.to_csv(out_dir / "owt_strata_metrics.csv", index=False)
    strata_deltas_df.to_csv(out_dir / "owt_strata_deltas.csv", index=False)

    stop_notes: list[str] = []
    chla = deltas_df[deltas_df["target"] == "Chla"] if not deltas_df.empty else deltas_df

    def _cell(contrast: str, split: str) -> pd.Series | None:
        sub = chla[(chla["contrast"] == contrast) & (chla["split"] == split)]
        return None if sub.empty else sub.iloc[0]

    interesting_like = []
    for split in ("site_kfold", "dataset_kfold"):
        hs_s3 = _cell("HS_401_l2_vs_S3_SRF_l2", split)
        hs_b0 = _cell("HS_401_l2_vs_B0_ratio_paired", split)
        if hs_s3 is not None and hs_b0 is not None:
            interesting_like.append(
                bool(hs_s3["meets_003_magnitude"] and hs_s3["ci_strictly_below_zero"])
                and bool(hs_b0["meets_003_magnitude"] and hs_b0["ci_strictly_below_zero"])
            )

    owt_hits: list[str] = []
    if not strata_deltas_df.empty:
        sub = strata_deltas_df[
            (strata_deltas_df["target"] == "Chla")
            & (strata_deltas_df["contrast"] == "HS_401_l2_vs_S3_SRF_l2")
            & (strata_deltas_df["skipped_reason"] == "")
        ]
        for _, row in sub.iterrows():
            if bool(row["ci_strictly_below_zero"]) and bool(row["meets_003_magnitude"]):
                owt_hits.append(
                    f"{row['split']}:{row['stratum_value']} delta={float(row['delta']):.4f}"
                )

    deriv_vs_s3 = []
    deriv_vs_b0 = []
    nmf_beats = []
    for split in ("site_kfold", "dataset_kfold"):
        d = _cell("HS_deriv_l2_vs_S3_SRF_l2", split)
        if d is not None and bool(d["ci_strictly_below_zero"]) and bool(d["meets_003_magnitude"]):
            deriv_vs_s3.append(split)
        db = _cell("HS_deriv_l2_vs_B0_ratio_paired", split)
        if db is not None and bool(db["ci_strictly_below_zero"]) and bool(db["meets_003_magnitude"]):
            deriv_vs_b0.append(split)
        n = _cell("HS_nmf5_vs_S3_SRF_l2", split)
        if n is not None and bool(n["ci_strictly_below_zero"]) and bool(n["meets_003_magnitude"]):
            nmf_beats.append(split)
    deriv_interesting_like = (
        set(deriv_vs_s3) >= {"site_kfold", "dataset_kfold"}
        and set(deriv_vs_b0) >= {"site_kfold", "dataset_kfold"}
    )

    stop_notes.append(
        "HS-R02 Interesting gate was NOT retuned; flags below are exploratory observations only."
    )
    stop_notes.append(
        "Global Chla Ridge HS_401_l2 vs S3+B0 Interesting-like on both holdouts: "
        f"{all(interesting_like) if interesting_like else False}"
    )
    stop_notes.append(
        "OWT strata with Chla HS vs S3 delta<=-0.03 and CI<0: "
        + (", ".join(owt_hits) if owt_hits else "none")
    )
    stop_notes.append(
        "Derivatives vs matched S3 (delta<=-0.03 & CI<0): "
        + (", ".join(deriv_vs_s3) if deriv_vs_s3 else "none")
    )
    stop_notes.append(
        "Derivatives vs B0_ratio paired (delta<=-0.03 & CI<0): "
        + (", ".join(deriv_vs_b0) if deriv_vs_b0 else "none")
    )
    stop_notes.append(
        "Chla Ridge HS_deriv_l2 Interesting-like vs S3+B0 on both holdouts (exploratory only): "
        f"{deriv_interesting_like}"
    )
    stop_notes.append(
        "NMF5 unmixing vs matched S3 (delta<=-0.03 & CI<0): "
        + (", ".join(nmf_beats) if nmf_beats else "none")
    )
    if (
        (not owt_hits)
        and (not deriv_vs_s3)
        and (not deriv_vs_b0)
        and (not nmf_beats)
    ):
        stop_notes.append(
            "STOP CONDITION MET: OWT/derivatives/unmixing did not reopen a clear matched "
            "hyperspectral advantage under this exploratory Ridge probe. Do not expand "
            "endmember libraries or estimator grids on this sprint branch."
        )
    else:
        stop_notes.append(
            "STOP CONDITION NOT MET for null-closure: OWT concentration and/or derivative "
            "arms showed exploratory matched-gain flags (derivatives look Interesting-like "
            "for Chla Ridge vs S3+B0 here). Record as prior exposure; any confirmatory claim "
            "requires promote/* + new pre-registration (never merge this sprint). Do not "
            "expand NMF endmember libraries on this branch after the weak/negative NMF probe."
        )

    findings_text = "\n".join(
        [
            "# HS-R02 processing sprint findings (exploratory)",
            "",
            "Exploratory sprint branch; nothing here is authoritative.",
            "Not reproduced. Not for merging science claims into main as confirmed.",
            "",
            "## Prior exposure",
            "- Retained HS-R02 official-SRF package (bounded/null under matched L2).",
            "- Frozen Interesting gate left unchanged.",
            "",
            "## Sequence executed",
            "1. OWT strata (train-fold AVW-quartile SAM archetypes)",
            "2. Derivatives (`HS_deriv_l2` Savitzky-Golay d1/d2 + matched L2)",
            "3. Unmixing-style NMF abundances (`HS_nmf5`, negatives clipped for NMF only)",
            "",
            "## Notes",
            *[f"- {x}" for x in findings],
            "",
            "## Stop decision",
            *[f"- {x}" for x in stop_notes],
            "",
        ]
    )
    (out_dir / "findings.md").write_text(findings_text, encoding="utf-8")

    output_sha = {
        name: sha256_file(out_dir / name)
        for name in (
            "metrics.csv",
            "paired_deltas.csv",
            "owt_strata_metrics.csv",
            "owt_strata_deltas.csv",
            "findings.md",
        )
    }
    git_info = inspect_git_provenance(REPO_ROOT, SCRIPT_REL_PATH)
    manifest = build_manifest(
        experiment_id="HS-R02-processing-sprint",
        title=(
            "Exploratory HS-R02 follow-on: OWT strata, spectral derivatives, "
            "and NMF unmixing-style arms (never merge as confirmed)"
        ),
        status="exploratory",
        script_path=SCRIPT_REL_PATH,
        script_sha256=sha256_file(Path(__file__).resolve()),
        inputs={
            "src.gloria-2022": gloria_sha,
            "src.esa-s2a-msi-srf": s2_sha,
            "src.esa-s3a-olci-srf": s3_sha,
        },
        counts=manifest_counts,
        units={
            "Chla": "ug/L",
            "TSS": "mg/L",
            "aCDOM440": "m^-1",
            "Rrs": "sr^-1",
            "equal_group_log10_rmse": "log10(target_unit)",
            "delta": "log10(target_unit)",
            "raw_mdsa": "percent",
        },
        git_commit=git_info["git_commit"],
        git_tree_clean=git_info["git_tree_clean"],
        random_seed=SEED,
        pairing_rule=(
            "Matched L2 optical arms on primary cohort; B0 contrasts on b0 complete-case "
            "intersection with paired group CV rebuilt on that subset"
        ),
        prior_exposure=(
            "HS-R02 official-SRF retained package (results/HS-R02_official_srf_retrieval/) "
            "and protocol/amendment pre-registrations/2026-11-26-hs-r02-official-srf-retrieval.md; "
            "Interesting gate not retuned on this sprint branch"
        ),
        extra={
            "bootstrap_sign_convention": (
                "RMSE(candidate)-RMSE(reference); negative values favor candidate"
            ),
            "decision_rule_summary": (
                "No confirmatory Interesting adjudication. Stop if OWT/derivatives/unmixing "
                "do not reopen a clear matched HS vs S3/B0 gain under this Ridge probe."
            ),
            "output_sha256": output_sha,
            "owt_method": "train-fold AVW-quartile SAM archetypes (not Spyrakos/pyOWT)",
            "script_in_commit": git_info["script_in_commit"],
            "stop_notes": stop_notes,
            "targets": list(targets),
        },
        runtime=collect_runtime_info(),
    )
    write_manifest(manifest, out_dir / "manifest.json")

    for name in list(output_sha) + ["manifest.json"]:
        (scratch / name).write_bytes((out_dir / name).read_bytes())
    print(f"Wrote {out_dir}", flush=True)
    print("\n".join(stop_notes), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--targets",
        default="Chla,TSS,aCDOM440",
        help="comma-separated targets",
    )
    args = parser.parse_args(argv)
    targets = tuple(t.strip() for t in str(args.targets).split(",") if t.strip())
    run(args.out_dir, targets=targets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
