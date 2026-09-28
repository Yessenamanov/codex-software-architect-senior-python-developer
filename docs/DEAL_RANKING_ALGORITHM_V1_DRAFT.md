# AI Laptop Hunter — Deal Ranking Algorithm v1 (DRAFT)

Status: implementation-ready design draft. It is not active runtime behavior yet.

This document turns the owner-confirmed resale strategy into deterministic, explainable rules. Unknown evidence stays unknown, hard defects are not scored away, and the system must be useful before any personalized model is trained.

## 1. Product objective

The program should:
1. scan a bounded set of summary cards within the already-approved OLX navigation budget;
2. cheaply normalize and rank summaries;
3. open details only for best candidates plus a small exploration sample;
4. estimate conservative quick-sale value from local market evidence and real completed deals;
5. subtract realistic preparation/repair costs;
6. surface mainly Hot and Potential deals;
7. learn market prices automatically;
8. use human labels only for later preference calibration.

## 2. Confirmed policy

- Soft target purchase budget: 40,000–180,000 KZT; not a deal-engine hard reject.
- Default geography: Ekibastuz.
- Optional only when enabled: Pavlodar + Aksu, Astana, Almaty.
- <=7 days resale is excellent; 8–21 days acceptable; >21 days low liquidity.
- Baseline preparation reserve: 10,000 KZT.
- Minor-repair reserve unit: 5,000 KZT, capped at 10,000 KZT unless a known cost overrides it.
- 15,000+ KZT net margin is clearly attractive.
- 8,000–10,000 KZT is still valid profit when stronger options are scarce.
- No hard CPU-generation cutoff.
- Dell, Lenovo, Asus, HP, Acer are soft preferred brands.
- HYDRA is an explicit no-name reject seed.
- Cracked display, liquid damage, no boot/no display, severe board/power fault, and parts-only state are hard rejects.

## 3. Historical calibration evidence

Use completed user deals as strong evidence, not permanent market norms:
- Lenovo IdeaPad S340: 50k purchase -> 83k sale, 33k profit.
- Acer Swift 3 SF314-54: 35k ask, 15k purchase, 20k repair/upgrade, 52k sale, 17k profit.
- Dell Latitude 7420: 170k ask, 107k effective purchase after refund, 120k confirmed resale, 13k before unreported extras.

## 4. Separation of concerns

Keep separate:
1. hardware knowledge;
2. market knowledge;
3. deal policy;
4. personal calibration.

Do not hard-code live OLX prices into the static hardware catalog.

## 5. Summary-phase pipeline

For every bounded run:
1. Chrome scans the permitted summary page(s) only within the approved navigation/run budget.
   Under the currently submitted provisional envelope this means **one search/category page per
   run**. If multiple cities are enabled, rotate one selected city/search per run until written
   authorization explicitly permits more search pages.
2. Every valid summary is acknowledged but not opened immediately.
3. Desktop stores lightweight market evidence and computes pre-rank components.
4. After summary phase, desktop selects an ordered detail plan.
5. Chrome opens only selected detail pages under existing safety limits.

Protocol 1.0 cannot do global ranking because it returns needs_detail immediately per summary. Implementation therefore requires a protocol-breaking 2.0 two-phase contract:
- listing_summary -> summary_ack;
- summary_phase_complete;
- detail_plan with ordered listing IDs;
- strict existing detail ingestion/progress semantics after selection.

Do not silently change semantics under protocol 1.0.

## 6. Summary normalization

Use only evidence actually present. Parsing is token/boundary-aware, longest-specific first;
bare numeric GPU aliases are forbidden, and short/ambiguous aliases require CPU/GPU/brand
context. Defect hard rejects require a positive assertion with local negation handling.

- listing ID/URL;
- title;
- asking price;
- city/location;
- preview presence;
- previous observations/price history;
- explicit brand/family/model/CPU/GPU/RAM/SSD tokens.

Normalize case/whitespace/punctuation variants but preserve meaningful CPU/GPU suffixes. AMD 7000 mobile architecture must come from exact model mapping, not the leading digit. Desktop and laptop GPU names are not automatically equivalent.

## 7. Hard gates

A candidate cannot enter exploitation if:
- seller is already ineligible;
- explicit no-name hard reject matches;
- explicit hard-reject defect exists;
- price invalid/zero;
- city outside enabled geography;
- unchanged listing already fully processed with no meaningful content/price change.

Unknown hardware/condition is not a hard reject.

## 8. Detail-slot allocation

Let T = configured detail target.

    exploration_slots = max(1, round(T * 0.20))
    exploitation_slots = T - exploration_slots

At T=10: 8 exploitation + 2 exploration.

Exploration priority:
1. unknown model/family with recognizable CPU/GPU;
2. known family but insufficient local comparables;
3. unusual low asking price with incomplete specs;
4. previously unseen hardware class.

## 9. Deterministic pre-rank

Sort lexicographically, not by one opaque score:
1. hard_reject false first;
2. numeric_market_estimate_available true first;
3. provisional_margin_base descending;
4. liquidity_prior fast > normal > unknown > slow;
5. market_confidence high > medium > low;
6. evidence_confidence high > medium > low;
7. risk low > medium > high;
8. verified price-drop signal descending;
9. first_seen_at newest first.

Unknown-market candidates compete for exploration rather than being discarded.

## 10. Comparator selection

Comparables are same-city only. Optional enabled cities are separate markets; there is no
automatic cross-city pooling. Start at A and expand one level at a time inside the candidate city.

A — exact model/config neighborhood:
- exact normalized model;
- same discrete GPU or both integrated-only;
- CPU tier delta <=1;
- RAM bucket delta <=1;
- SSD bucket delta <=1.

B — same family/use class:
- same product family;
- same device class;
- GPU tier delta <=1, or both integrated-only;
- CPU tier delta <=1.

C — close hardware class:
- same device class;
- same GPU kind;
- GPU tier delta <=1;
- CPU tier delta <=1;
- RAM bucket delta <=1;
- SSD bucket delta <=1.

D — broad fallback:
- same device class;
- same GPU kind;
- GPU tier delta <=2;
- CPU tier delta <=2.

Gaming/discrete and integrated-only office machines are never merged into one comparator set.

## 11. Market-price weights

For each comparable:

    weight = source_weight * similarity_weight * evidence_weight * recency_weight

Source weights:
- eligible user closed_sold deal: 3.0;
- active asking price: 1.0.

A closed-sold deal is eligible for the 3.0 weight only when it has the actual sale timestamp,
city, and sufficient comparable hardware/configuration evidence. The three preserved seed imports
do not automatically qualify.

Evidence weights:
- detail/OCR-confirmed compatible hardware: 1.0;
- explicit exact-model + CPU/GPU summary evidence: 0.75;
- compatible partial family/hardware summary evidence: 0.50;
- ambiguous hardware: 0 (not a numeric comparator; exploration only).

Similarity weights:
- A 1.0;
- B 0.8;
- C 0.6;
- D 0.4.

Recency:
    recency_weight = 0.5 ** (age_days / 45)

Ignore live-estimate observations older than 180 days. For confirmed sales, recency is measured
from the actual sale timestamp, not the date the user happened to enter/confirm the record.

## 12. Outliers and effective sample

Before weighted quantiles:
1. one current price per listing identity;
2. drop null/zero;
3. exclude known hard-defect/no-name records from normal-market comparables;
4. apply existing IQR outlier filtering, multiplier 1.5;
5. calculate Kish effective sample:

    n_eff = (sum(weights) ** 2) / sum(weight ** 2)

Thresholds:
- high sample support: n_eff >= 8;
- medium: 4 <= n_eff < 8;
- insufficient: n_eff < 4.

Expand A -> A+B -> A+B+C -> A+B+C+D. If still below 4, numeric quick-sale price is unknown.

## 13. Quick-sale estimate

After filtering:
- quick_sale_low = weighted Q20;
- quick_sale_base = weighted Q30;
- quick_sale_high = weighted Q40.

This deliberately targets the lower part of the asking-price distribution because fast resale is the owner's priority.

## 14. Market confidence

High:
- n_eff >= 8;
- best comparator level A/B;
- (Q80 - Q20) / Q50 <= 0.35.

Medium:
- n_eff >= 4;
- best level A/B/C.

Low: otherwise.

## 15. Liquidity

v1 evidence priority:
1. actual time-to-sale from a user deal **only when explicit purchase/listing-start and actual
   sold-at timestamps are available**;
2. static family liquidity prior;
3. otherwise unknown.

Bands:
- fast <=7 days;
- normal 8–21;
- slow >21;
- unknown insufficient.

Disappearance-based liquidity is disabled in v1. Bounded newest-first search coverage cannot
prove that an absent listing sold; a listing may simply have aged off the scanned page. A future
version may add direct revalidation or a formally complete coverage contract before using absence.

## 16. Cost model

For asking price P:

    all_in_cost_base = P + 10,000 + conditional_reserves + known_extra_costs

Rules:
- missing keyboard key: +5k, condition risk high;
- weak battery non-gaming: +5k, risk medium;
- weak battery gaming: no automatic reserve unless severe;
- missing charger non-gaming: known cost or 5k fallback;
- missing charger gaming: known cost or 10k fallback;
- structural hinge/case damage: +10k and risk high;
- cosmetic wear: no extra reserve;
- generic minor uncertainty: +5k.

Hard rejects stop processing instead of receiving a giant negative score.

## 17. Margin range

When quick-sale range exists:

    margin_low  = quick_sale_low  - all_in_cost_high
    margin_base = quick_sale_base - all_in_cost_base
    margin_high = quick_sale_high - all_in_cost_low

Show the range in UI when uncertainty exists.

## 18. Evidence confidence

High:
- model or family known;
- CPU known;
- GPU state known;
- RAM known;
- storage known.

Medium:
- CPU known;
- GPU state known;
- RAM or storage known.

Low: otherwise.

Final confidence = minimum(market confidence, evidence confidence, condition confidence).

## 19. Final decision bands

Apply in order.

BAD if any:
- hard reject;
- margin_high < 0;
- margin_base <=0 with medium/high confidence;
- liquidity slow AND margin_base <8k with medium/high confidence.

Unknown alone is not Bad.

HOT requires all:
- no hard reject;
- margin_base >=25k;
- margin_low >=15k;
- medium/high confidence;
- condition risk not high;
- seller risk not high;
- liquidity fast OR (normal AND margin_base >=30k).

POTENTIAL if no hard reject and any:
1. margin_base >=15k, margin_high >0, liquidity fast/normal/unknown;
2. 8k <= margin_base <15k, liquidity fast, medium/high confidence, and stronger alternatives scarce;
3. margin_base >=25k but confidence low.

ORDINARY:
- positive economics not meeting Hot/Potential; or
- numeric margin unknown, no hard reject, and not high-priority exploration.

Exact scarcity rule:
A stronger alternative is margin_base >=15k + liquidity fast/normal + medium/high confidence.
If fewer than 3 stronger alternatives exist in the current ranked set, an 8–15k fast-liquidity deal may be Potential. Otherwise it remains Ordinary.

## 20. User-facing ordering

1. Hot > Potential > Ordinary > Bad;
2. fast > normal > unknown > slow;
3. margin_base descending;
4. confidence descending;
5. lower condition/seller risk;
6. newer observation.

Every Hot/Potential item must explain asking price, quick-sale range, baseline preparation, repair/accessory reserve, expected margin range, liquidity, confidence, positives, and unknowns.

## 21. Automatic market learning

Every bounded summary scan should update lightweight market observations even when detail is not opened. Do not download photos or run OCR just to store market evidence.

Persist at minimum, subject to the approved source-evidence retention/redaction period:
- listing ID;
- normalized title;
- asking price;
- city;
- first/last seen;
- coverage/run identity;
- parsed hardware tokens;
- active/disappearance-proxy state.

## 22. Human learning

Human labels personalize preference after bootstrap policy already works.

Never train on the system's own predicted label.

Progression:
- 0 labels: static policy + market learning functional;
- ~50 varied labels: first experimental offline calibration;
- 100+ varied labels: stronger evaluation;
- ~300 current varied labels: preferred robust evaluation target.

Any learned candidate policy must be evaluated on untouched holdout split by listing identity/time before activation.

## 23. Required implementation-stage data/model changes

The current schema already contains manufacturer/model/CPU/RAM/SSD/GPU fields, price history, ratings, seller eligibility, deals, deal costs, and label events.

Likely additions:
1. summary-market observation storage;
2. collection coverage/run records (for diagnostics/retention, not disappearance-as-sale);
3. versioned deal-evaluation output with margin range/liquidity/confidence/risks/explanations/policy version;
4. parser support for GPU and broader aliases;
5. validated loaders for hardware catalog and deal policy;
6. protocol 2.0 two-phase selection.

Do not repurpose resources/knowledge_base.json for these responsibilities.

## 24. Acceptance tests before activation

At minimum:
- CPU/GPU alias normalization;
- AMD 7000 architecture regression (7520U != 7840HS class);
- integrated-vs-discrete comparator separation;
- IQR outlier handling;
- weighted quantile and Kish effective-sample tests;
- no price estimate when n_eff <4 after D;
- 10k baseline reserve always;
- condition reserve and hard-reject boundaries;
- Hot/Potential/Ordinary/Bad boundaries including 8–10k scarcity behavior;
- no geography expansion unless enabled;
- summary ranking proves first-10 order is not used;
- 8/2 exploit/explore split for target 10;
- unchanged listing deduplication;
- disappearance never from one partial/failed scan;
- self-predictions cannot become human-label training data;
- Chrome pairing/reload regression stays covered after protocol bump.

## 25. Non-goals for v1

- no neural network requirement;
- no cloud inference;
- no hard-coded universal resale-price table;
- no automatic purchase/contacting sellers;
- no claim that disappearance equals sale;
- no benchmark-score worship;
- no rejection solely because a CPU is old.

## 26. Bootstrap heuristics are versioned, not facts

The following exact numbers make the first deterministic policy reproducible but are not claimed
as empirically optimal market truths:
- Q20/Q30/Q40 quick-sale quantiles;
- 45-day recency half-life;
- source/similarity/evidence weights;
- effective-sample thresholds 4/8;
- the “fewer than three stronger alternatives” rule for promoting an 8–15k fast-liquidity deal.

Persist the policy version with every evaluation so future tuning does not rewrite history.
