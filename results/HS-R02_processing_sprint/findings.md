# HS-R02 processing sprint findings (exploratory)

Exploratory sprint branch; nothing here is authoritative.
Not reproduced. Not for merging science claims into main as confirmed.

## Prior exposure
- Retained HS-R02 official-SRF package (bounded/null under matched L2).
- Frozen Interesting gate left unchanged.

## Sequence executed
1. OWT strata (train-fold AVW-quartile SAM archetypes)
2. Derivatives (`HS_deriv_l2` Savitzky-Golay d1/d2 + matched L2)
3. Unmixing-style NMF abundances (`HS_nmf5`, negatives clipped for NMF only)

## Notes
- Chla/site_kfold OWT counts: Q2_blue_green_AVW=888, Q3_green_AVW=719, Q4_reddest_AVW=684, Q1_bluest_AVW=549
- Chla/dataset_kfold OWT counts: Q2_blue_green_AVW=879, Q3_green_AVW=714, Q4_reddest_AVW=690, Q1_bluest_AVW=557
- Chla primary completed=2840 excluded=4732 negative_rrs=308 b0_paired=2800
- TSS/site_kfold OWT counts: Q2_blue_green_AVW=900, Q3_green_AVW=793, Q4_reddest_AVW=761, Q1_bluest_AVW=584
- TSS/dataset_kfold OWT counts: Q2_blue_green_AVW=884, Q3_green_AVW=840, Q4_reddest_AVW=736, Q1_bluest_AVW=578
- TSS primary completed=3038 excluded=4534 negative_rrs=31 b0_paired=3027
- aCDOM440/site_kfold OWT counts: Q2_blue_green_AVW=733, Q4_reddest_AVW=714, Q3_green_AVW=710, Q1_bluest_AVW=552
- aCDOM440/dataset_kfold OWT counts: Q3_green_AVW=752, Q4_reddest_AVW=691, Q2_blue_green_AVW=639, Q1_bluest_AVW=627
- aCDOM440 primary completed=2709 excluded=4863 negative_rrs=264 b0_paired=2677

## Stop decision
- HS-R02 Interesting gate was NOT retuned; flags below are exploratory observations only.
- Global Chla Ridge HS_401_l2 vs S3+B0 Interesting-like on both holdouts: False
- OWT strata with Chla HS vs S3 delta<=-0.03 and CI<0: site_kfold:Q2_blue_green_AVW delta=-0.1029, site_kfold:Q3_green_AVW delta=-0.0672, dataset_kfold:Q2_blue_green_AVW delta=-0.0374, dataset_kfold:Q4_reddest_AVW delta=-0.0336
- Derivatives vs matched S3 (delta<=-0.03 & CI<0): site_kfold, dataset_kfold
- Derivatives vs B0_ratio paired (delta<=-0.03 & CI<0): site_kfold, dataset_kfold
- Chla Ridge HS_deriv_l2 Interesting-like vs S3+B0 on both holdouts (exploratory only): True
- NMF5 unmixing vs matched S3 (delta<=-0.03 & CI<0): none
- STOP CONDITION NOT MET for null-closure: OWT concentration and/or derivative arms showed exploratory matched-gain flags (derivatives look Interesting-like for Chla Ridge vs S3+B0 here). Record as prior exposure; any confirmatory claim requires promote/* + new pre-registration (never merge this sprint). Do not expand NMF endmember libraries on this branch after the weak/negative NMF probe.
