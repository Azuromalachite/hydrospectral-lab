# SPRINT_LOG — `sprint/hs-r02-processing-arms`

Exploratory sprint branch; nothing here is authoritative.

## Question

Does optical-water-type (OWT) stratification, spectral derivatives, or simple unmixing-style features reopen a matched-preprocessing hyperspectral advantage that standalone `HS_401_l2` missed under the frozen HS-R02 Interesting gate?

## Prior exposure (must stay disclosed)

- Full HS-R02 official-SRF package (`results/HS-R02_official_srf_retrieval/`, status `exploratory`): bounded/null under matched L2; Chla Ridge beat matched `S3_SRF_l2` on both holdouts but not site `B0_ratio`; TSS/aCDOM440 matched-S3 nulls; preprocessing >> spectral resolution.
- Protocol + 2026-11-28 amendment (`pre-registrations/2026-11-26-hs-r02-official-srf-retrieval.md`): Interesting gate not retuned here.
- Plan: `/cursor/stores/.../docs/hs-r02-processing-sprint-plan.md` (OWT → derivatives → unmixing).

## Allowed shortcuts (evidence gates only)

- Ridge only (no HGB grid).
- Exploratory AVW-quartile SAM OWT archetypes (Q01-style), **not** Spyrakos 13-type or Bi & Hieronymi / pyOWT libraries (`OPT-04`/`OPT-15` remain separate).
- Nested group CV + matched L2 arms reused from the frozen HS-R02 runner helpers; Interesting threshold not re-tuned or used as a success claim.
- Scratch downloads, caches, and bulky intermediates live under `workspace.scratch_dir` outside Git.

## Explicit stop condition

Stop after the sequenced OWT → derivatives → unmixing probe if either:

1. OWT strata show no OWT with adequate sample size where matched `HS_401_l2` clearly beats both `S3_SRF_l2` and `B0_ratio` on site **and** study holdouts, **and** derivatives / unmixing do not produce a larger, CI-stable matched gain than HS-R02’s retained Chla Ridge S3 contrast; or
2. Derivatives already explain the null (no gain vs matched S3/B0) and a light unmixing arm agrees — then do not expand endmember libraries or estimator grids on this branch.

Any surviving method needs a fresh `promote/*` branch from `main` plus a new dated pre-registration. **Never merge this `sprint/*` branch into `main`.**

## Outcome of this sprint run (exploratory)

Executed OWT → derivatives → unmixing Ridge probe into `results/HS-R02_processing_sprint/` (`status: exploratory`).

- OWT: Chla HS vs matched S3 gains concentrate in some AVW-quartile strata.
- Derivatives: Chla `HS_deriv_l2` looks Interesting-like vs matched S3 **and** B0 on both holdouts under Ridge (prior exposure only).
- Unmixing: `HS_nmf5` weak/negative vs matched S3; do not expand endmember libraries here.

Null-closure stop condition **not** met (derivative signal). Confirmatory follow-up must be a new `promote/*` + dated protocol, never a merge of this branch.
