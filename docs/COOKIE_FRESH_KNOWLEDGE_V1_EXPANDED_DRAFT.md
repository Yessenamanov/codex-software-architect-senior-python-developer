# Cookie Fresh — Knowledge & Deal Policy v1 (EXPANDED DRAFT)

Status: approved deal-intelligence design. Stage 1 runtime knowledge and GPU extraction are
implemented; market pricing, scoring and collector changes remain future work.

This expands the original owner-review draft into an implementation package. The exact deterministic algorithm is in DEAL_RANKING_ALGORITHM_V1_DRAFT.md; validated runtime policy data is in resources/deal_policy.v1.json; static hardware/family normalization is in resources/hardware_catalog.v1.json. The policy is loaded but not evaluated yet.

## 1. Product goal

Cookie Fresh must be useful from zero human labels. It should scan many OLX summary cards inside the existing bounded/approved collection limits, rank them cheaply, open details only for the best candidates plus a small exploration sample, estimate quick-sale economics, and surface mainly Hot/Potential opportunities.

The user should not have to open the application and manually clear a pile of the first ten listings.

## 2. Confirmed owner strategy

- Soft target purchase budget: 40,000–180,000 KZT.
- Default geography: Ekibastuz.
- Optional only when selected: Pavlodar + Aksu, Astana, Almaty.
- Fast sale is the first priority; maximum practical margin is second.
- <=7 days resale is excellent; 8–21 days is acceptable.
- 10,000 KZT baseline preparation reserve applies practically always.
- 5,000 KZT minor-repair reserve units are added when evidence warrants it.
- 15,000+ KZT expected net margin is clearly attractive.
- 8,000–10,000 KZT is still valid profit, especially when better options are absent.
- No hard CPU-generation cutoff.
- Dell, Lenovo, Asus, HP, Acer are soft preferred brands.
- HYDRA is an explicit no-name reject seed; other unknown brands are penalized/uncertain rather than automatically rejected.
- Cosmetic wear is acceptable.
- Missing key is a material negative.
- Missing charger is acceptable if deal economics remain good.
- Weak battery is acceptable on gaming laptops unless severe; negative on non-gaming.
- Cracked/broken display, liquid damage, no-boot/no-display, severe board/power fault, and parts-only listings are hard rejects.

## 3. Existing real calibration seeds

The repository already preserves three real owner outcomes:

- Lenovo IdeaPad S340: bought 50k, sold 83k, profit 33k.
- Acer Swift 3 SF314-54: asking 35k, bought 15k, repair/upgrade 20k, sold 52k, all-in 35k, profit 17k.
- Dell Latitude 7420: asking 170k, effective purchase 107k after refund, confirmed resale 120k, profit before any unreported extra costs 13k.

They are high-quality historical evidence, but three deals are not enough to become permanent market-price norms.

## 4. Static knowledge expansion

The expanded hardware catalog contains:
- 98 explicitly normalized CPU entries;
- 74 GPU entries;
- 39 laptop-family records.

The catalog uses coarse ordinal comparison tiers rather than pretending to have exact benchmark truth. CPU power segment and GPU kind remain separate comparator dimensions.

Important rules:
- AMD 7000 mobile models use exact architecture mapping; 7520U must not be ranked from the leading 7 as if it were a Zen 4 7840HS.
- Laptop GPU TGP materially changes gaming value; unknown TGP reduces confidence.
- Integrated-only and discrete-gaming systems do not share the same market comparator pool.
- Old hardware is not a reject by itself.

## 5. Market learning instead of hard-coded prices

Static files do not contain a table such as “ThinkPad T480 = X KZT”. Those values become stale quickly.

Cookie Fresh learns local price distributions from:
1. sufficiently complete user-confirmed sold deals (city + actual sale time + comparable hardware);
2. current same-city asking prices collected from summary/detail evidence.

The three preserved seed imports are calibration examples and are not automatically live price
samples because their market-comparable metadata is incomplete. Disappearance is not used as sale,
time-to-sale or liquidity evidence in v1.

It does not silently expand or pool geography beyond the candidate's own city.

## 6. Exact quick-sale estimator

For each compatible comparable price:

    weight = source_weight * similarity_weight * evidence_weight * 0.5 ** (age_days / 45)

Source weights:
- eligible confirmed user sale: 3.0;
- active asking price: 1.0.

Evidence weights:
- detail/OCR-confirmed compatible hardware: 1.0;
- explicit exact-model + CPU/GPU summary evidence: 0.75;
- compatible but partial family/hardware summary evidence: 0.50;
- ambiguous hardware: 0 (exploration only).

An eligible confirmed user sale requires actual sale time, city and sufficient hardware metadata.

Similarity weights:
- A exact/near-exact: 1.0;
- B family: 0.8;
- C close hardware: 0.6;
- D broad fallback: 0.4.

Use the existing 1.5×IQR outlier rule first, then weighted quantiles.

If Kish effective sample size is at least 4:
- low quick-sale estimate = weighted Q20;
- base = weighted Q30;
- high = weighted Q40.

If sample evidence remains below 4 after comparator level D, price remains unknown rather than invented.

## 7. Deal economics

    quick_sale_price
    - asking_price
    - 10,000 baseline preparation
    - conditional repair/accessory reserve
    = expected net margin

Store low/base/high margin when price or repair evidence is uncertain.

## 8. Decision bands

### Hot
- margin base >=25k;
- margin low >=15k;
- medium/high confidence;
- no high condition/seller risk;
- fast liquidity, or normal liquidity with base margin >=30k.

### Potential
- base margin >=15k with acceptable/unknown liquidity; or
- 8–15k with fast liquidity when fewer than 3 clearly stronger alternatives exist; or
- high-margin case with low confidence that justifies manual verification.

### Ordinary
Positive but lower-priority economics, or insufficient evidence without a hard reject.

### Bad
Hard reject, confidently negative economics, or very slow/weak economics under the exact algorithm.

Unknown is not automatically Bad.

## 9. Summary pre-ranking and exploration

For detail target 10:
- 8 exploitation slots;
- 2 exploration slots.

The pre-rank is lexicographic:
1. hard reject;
2. numeric market estimate availability;
3. provisional net margin;
4. liquidity prior;
5. market/evidence confidence;
6. risk;
7. verified price-drop signal;
8. recency.

## 10. Required collector architecture change

Protocol 1.0 asks for needs_detail immediately after each summary, so it cannot rank the whole bounded candidate set first.

Implementation should use a versioned two-phase protocol:
- summary collection/acknowledgement;
- summary_phase_complete;
- desktop-generated ordered detail_plan;
- normal detail collection and strict ingestion.

This must be a protocol version bump, not an in-place semantic change under 1.0. Protocol 2.0
also needs explicit handshake capability/build identity so a stale cached extension is rejected
before a run.

The submitted provisional envelope permits one search/category page per run. Multi-city support
must rotate one city/search per run until written authorization allows more; summary ranking must
not expand traffic.

## 11. Human feedback / self-learning

Bootstrap usefulness does not depend on manual labeling.

- 0 labels: static knowledge + automatic market learning works;
- ~50 varied labels: first experimental offline calibration can be evaluated;
- ~300 current varied labels remains the preferred robust evaluation target.

Never use the system's own prediction as a training label.

## 12. Separation from exact-model knowledge base

Keep:
- resources/knowledge_base.json for exact curated model aliases/provenance;
- hardware normalization in the new hardware catalog;
- owner economics/risk thresholds in the new deal policy;
- changing market evidence in SQLite.

## 13. Implementation sequence

1. Add validated loaders for the two new static resources.
2. Expand Analyzer parsing for GPU and broader CPU/RAM/SSD aliases.
3. Add lightweight summary-market persistence and bounded coverage evidence.
4. Implement comparator selection + weighted quick-sale estimator.
5. Implement explainable deal evaluation and persistence.
6. Bump collector protocol and add summary-then-detail planning.
7. Wire Hot/Potential views and notifications to the calibrated policy.
8. Add feedback export/calibration later; do not block bootstrap usefulness on it.

The Stage 1 runtime files enable hardware extraction only; they do not activate deal scoring.

### Parser-safety amendment

Catalog aliases are not raw substrings. The implementation must use token/boundary-aware,
longest-specific matching. Bare numeric GPU aliases are forbidden; short/ambiguous CPU/family
aliases require context. Free-text defect signals require positive assertion/negation handling.
