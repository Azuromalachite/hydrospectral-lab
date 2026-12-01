# HS-R02 processing sprint (`exploratory`)

Exploratory sprint branch; nothing here is authoritative.

Follow-on to the retained HS-R02 official-SRF package (`results/HS-R02_official_srf_retrieval/`). Sequence from the sprint plan: **OWT strata → derivatives → unmixing**. Ridge-only nested group CV; matched L2 preprocessing; Interesting gate **not** retuned. **Do not merge this `sprint/*` branch into `main`.** Surviving ideas need a fresh `promote/*` branch + new dated pre-registration.

## Prior exposure

- HS-R02 bounded/null under matched L2 (Chla Ridge beat matched `S3_SRF_l2` on both holdouts but not site `B0_ratio`; TSS/aCDOM440 matched-S3 nulls).
- Protocol + 2026-11-28 amendment in `pre-registrations/2026-11-26-hs-r02-official-srf-retrieval.md`.
- OWT labels here are **train-fold AVW-quartile SAM archetypes** (Q01-style), not Spyrakos 13-type or Bi & Hieronymi / pyOWT (`OPT-04` / `OPT-15`).

## Arms

| Arm | Meaning |
| --- | --- |
| `HS_401_l2` / `S3_SRF_l2` / `S2_SRF_l2` | Matched HS-R02 optical baselines |
| `B0_ratio` | Physical ratio + AVW on complete-case paired subset |
| `HS_deriv_l2` | Savitzky–Golay d1/d2 + matched L2 shape features |
| `HS_nmf5` | Fold-fit 5-component NMF abundances (negatives clipped for NMF only) |

## Exploratory observations (not confirmed)

1. **OWT strata:** Chla `HS_401_l2` vs matched S3 gains concentrate in some AVW-quartile types (site `Q2`/`Q3`, study `Q2`/`Q4`) with delta ≤ −0.03 and CI &lt; 0. Global `HS_401_l2` Interesting-like (beat S3 **and** B0 on both holdouts) remains false (site vs B0 CI still crosses 0).
2. **Derivatives:** Under this Ridge probe, Chla `HS_deriv_l2` clears delta ≤ −0.03 with CI &lt; 0 vs matched `S3_SRF_l2` **and** vs paired `B0_ratio` on **both** site and study holdouts (exploratory Interesting-like). This is prior exposure for a future `promote/*` protocol — not a confirmed claim, not an HGB check, and not Spyrakos/pyOWT-conditioned.
3. **Unmixing:** `HS_nmf5` does **not** clear matched-S3; several fits hit the iteration ceiling. Stop expanding endmember libraries on this sprint branch.

Stop decision is recorded in [`findings.md`](findings.md). Scratch downloads/caches stay outside Git via `workspace.scratch_dir`.

## Files

| File | Role |
| --- | --- |
| [`run_sprint.py`](run_sprint.py) | Regenerator (reuses helpers from `run_hs_r02.py`) |
| [`metrics.csv`](metrics.csv) | Per-arm equal-group / pooled log10 RMSE |
| [`paired_deltas.csv`](paired_deltas.csv) | Cluster-bootstrap contrasts |
| [`owt_strata_metrics.csv`](owt_strata_metrics.csv) / [`owt_strata_deltas.csv`](owt_strata_deltas.csv) | OWT-stratum tables |
| [`findings.md`](findings.md) | Notes + stop decision |
| [`manifest.json`](manifest.json) | Provenance (`status: exploratory`) |
