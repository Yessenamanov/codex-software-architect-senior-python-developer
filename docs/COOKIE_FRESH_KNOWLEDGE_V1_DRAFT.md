# Cookie Fresh — Knowledge & Deal Policy v1 (DRAFT)

Status: draft for owner review. Do not commit/activate yet.

## 1. Goal

Cookie Fresh must be useful from zero human labels. It should scan many OLX summary cards, rank them cheaply, open details only for the most promising candidates plus a small exploration sample, perform full analysis, and surface mainly Hot/Potential deals. Human labels later personalize the policy; the system must never train on its own predictions.

Priority order:
1. Fast resale probability.
2. Net margin.
3. Confidence / risk.

## 2. Owner profile (confirmed)

- Default purchase budget: 40,000–180,000 KZT.
- Default city: Ekibastuz.
- Optional cities, enabled only by user: Pavlodar, Aksu, Astana, Almaty.
- Preferred brands (soft prior, not a hard ranking): Dell, Lenovo, Asus, HP, Acer, then others.
- Explicit no-name reject seed: HYDRA. Unknown brands are not automatically rejected; they receive a trust penalty/manual-review status until curated.
- Serious defects: reject.
- Cracked display/matrix: reject.
- Cosmetic wear: acceptable.
- Missing key: material negative.
- Missing charger: acceptable only if deal economics remain good.
- Weak battery: acceptable on gaming laptops if the rest is good; meaningful negative on non-gaming laptops.
- Baseline refurbishment reserve: 10,000 KZT on practically every purchase.
- Conditional minor-repair reserve: +5,000 KZT when minor repair evidence/uncertainty exists.
- Desired resale speed: <=7 days is excellent; 8–21 days is acceptable; >21 days is low liquidity.
- Margin: 15,000+ KZT is clearly attractive, but 8,000–10,000 KZT is still profit and must not be hidden when better options are absent.
- No hard CPU-generation cutoff. Old hardware may be a good deal if the purchase price is low enough.
- Gaming and office laptops use the same deal-economics principle, with class-specific market comparables.

## 3. Deal economics

Primary calculation:

    conservative_quick_sale_price
    - purchase_price
    - 10,000 KZT baseline_refurbishment
    - conditional_repair_reserve
    - known_extra_costs (e.g. charger)
    = expected_net_margin

Use ranges where evidence is incomplete:
- margin_low
- margin_base
- margin_high

Do not turn an uncertain estimate into a single fake-precise number.

## 4. Decision bands

### HOT
Typical conditions:
- predicted resale <=21 days, preferably <=7;
- expected net margin usually >=25,000 KZT;
- no hard-reject defect;
- confidence medium/high;
- good demand/liquidity for the class.

### POTENTIAL
Any of:
- expected net margin >=15,000 KZT with acceptable liquidity;
- 8,000–15,000 KZT with fast liquidity and no materially better current alternatives;
- high apparent margin but incomplete evidence that requires review.

### ORDINARY
- positive economics but low priority;
- typically 0–15,000 KZT when stronger candidates exist;
- slow liquidity or weak confidence;
- technically decent laptop but no meaningful resale edge.

### BAD
- negative expected net margin;
- hard-reject defect;
- explicit no-name reject;
- implausible/high-risk listing;
- very poor liquidity combined with weak economics.

Important: 8–10k profit is not BAD. Candidate class is relative to available alternatives.

## 5. Ranking philosophy

Avoid a single opaque 0–100 score as the sole truth. Store these components separately:
- liquidity_band: fast / normal / slow / unknown
- expected_net_margin_low/base/high
- market_confidence: low / medium / high
- hardware_class
- brand/model-family trust
- seller risk
- condition risk
- evidence completeness
- deal_band: hot / potential / ordinary / bad
- explanation reasons

Sort lexicographically:
1. remove hard rejects;
2. liquidity band (fast > normal > unknown > slow);
3. expected net margin base, descending;
4. confidence, descending;
5. lower risk.

## 6. Summary pre-ranking (before opening detail pages)

From OLX summary card use only cheap evidence:
- listing id/url
- title
- asking price
- city
- image preview presence
- previous observations / price history
- title-parsed brand/model/CPU/GPU/RAM/SSD when explicit

Do not infer defects from preview unless an explicit rule later has validated visual evidence.

Collection target example when max_detail_pages = 10:
- 8 exploitation slots: highest pre-ranked candidates
- 2 exploration slots: uncertain/new classes that help market learning

Never simply open the first 10 accepted cards.

## 7. Market learning (automatic, no human labels required)

Cookie Fresh learns asking-price distributions and disappearance timing from its own observations.

Comparable hierarchy:
1. exact model + close configuration in enabled city;
2. same model family + close CPU/GPU class in enabled city;
3. close hardware class in enabled city;
4. broader enabled-city pool with explicit low confidence.

No automatic geographic expansion beyond cities selected by the user.

Quick-sale bootstrap estimate (until enough historical disappearance data exists):
- >=8 strong comparables: weighted ~30th percentile of active asking prices;
- 4–7 strong comparables: median of lower half;
- <4: broaden comparator class, reduce confidence, apply conservative haircut.

Active asking prices are not confirmed sale prices. Disappearance is only a weak sale proxy. Never label a disappearance as a confirmed transaction without evidence.

As history accumulates, estimate time-to-disappearance by class and use it to classify:
- fast: likely <=7 days
- normal: 8–21 days
- slow: >21 days

## 8. Static hardware knowledge v1

Purpose: comparison and filtering, not synthetic-benchmark worship.

### CPU buckets

LEGACY / LOW DEMAND
- Intel Atom families
- Intel Celeron N/J families
- Intel Pentium N/J families
- AMD E-series / old A-series
- Intel Core <=7th gen U-series generally treated as old, but not hard-rejected

BASIC / BUDGET
- Intel Core 8th gen i3
- Intel Core 8th–10th gen U-series i5
- Intel 10th gen low-power i3/i5 Ice Lake
- Ryzen 3 3xxxU / 4xxxU
- Ryzen 5 3500U

MAINSTREAM / LIQUID
- Intel 11th gen Core i3/i5 U/G-series
- Intel 12th–13th gen U-series i3/i5
- Ryzen 5 4500U, 4600U, 5500U, 5600U, 5625U, 7530U
- Ryzen 7 4700U, 5700U, 5800U

PERFORMANCE / GAMING-CAPABLE CPU CLASS
- Intel H/HK families from 8th gen onward
- Intel 12th–14th gen H/P/Core Ultra H families
- Ryzen 5/7 H/HS families from 4xxx onward
- Ryzen 7 6800H/HS, 7735HS, 7840HS and similar

Notes:
- CPU bucket influences comparator selection and liquidity prior, not deal decision by itself.
- Suffix matters: U/P/H/HS/HX are separate performance/use classes.
- AMD 7000-series must not be ranked by first digit alone.

### GPU buckets

INTEGRATED / BASIC
- Intel HD/UHD generations
- Intel Iris Xe
- AMD Vega integrated graphics
- Radeon 610M/660M/680M/760M/780M class

ENTRY DISCRETE
- GeForce 920M/930M/940M
- MX110/MX130/MX150/MX230/MX250/MX330/MX350/MX450/MX550
- Radeon 5xx mobile class

OLDER GAMING / BUDGET GAMING
- GTX 960M/965M/970M
- GTX 1050/1050 Ti laptop
- GTX 1650/1650 Ti laptop
- GTX 1660 Ti laptop

RTX GAMING
- RTX 2050 laptop
- RTX 2060 laptop
- RTX 3050 / 3050 Ti laptop
- RTX 3060 laptop
- RTX 4050 laptop
- RTX 4060 laptop

Rules:
- Exact GPU is a high-value comparator feature.
- TGP/power limits can materially change gaming-laptop value; treat unknown TGP as uncertainty.
- Do not compare integrated-only laptops directly against discrete-GPU gaming laptops.

## 9. RAM / storage priors

RAM:
- 4 GB: material negative unless very cheap / upgradeable.
- 8 GB: acceptable baseline for budget machines.
- 16 GB: strong positive for resale convenience.
- 32 GB: positive but do not overpay if the class does not monetize it.
- soldered/non-upgradeable RAM: liquidity/risk penalty when capacity is low.

Storage:
- eMMC: strong negative.
- HDD-only: negative; upgrade cost/risk should be considered.
- 128 GB SSD: weak.
- 256 GB SSD: acceptable budget baseline.
- 512 GB SSD: preferred mainstream baseline.
- 1 TB+: positive but only partly monetized in resale.

## 10. Brand / family priors v1

Preferred/trusted mainstream brands:
- Dell
- Lenovo
- Asus
- HP
- Acer

Business families:
- Dell Latitude
- Lenovo ThinkPad T/L/X/E families
- HP EliteBook
- HP ProBook

Mainstream consumer families:
- Dell Inspiron
- Lenovo IdeaPad
- Asus VivoBook
- Acer Aspire
- HP Pavilion

Gaming families:
- Lenovo Legion / LOQ
- Asus TUF / ROG
- Acer Nitro / Predator
- HP Victus / Omen
- Dell G-series

Unknown brands:
- not automatically rejected solely for being Chinese;
- mark trust=unknown and penalize liquidity until curated;
- explicit no-name reject seed: HYDRA.

## 11. Defect policy v1

HARD REJECT
- cracked/broken display matrix
- severe motherboard/power fault evidence
- liquid damage evidence
- device does not boot / no display when stated
- explicit parts-only / donor state

MAJOR NEGATIVE
- missing keyboard key
- missing charger
- hinge/case structural damage
- non-gaming laptop with clearly weak/dead battery

MINOR / ACCEPTABLE
- cosmetic wear / scratches
- gaming laptop with weak battery if otherwise sound
- ordinary age-related wear

Cost treatment:
- baseline refurbishment: 10,000 KZT always
- minor repair uncertainty: +5,000 KZT when applicable
- missing charger: add explicit charger reserve when model/power class is known; otherwise use a conservative placeholder and low confidence

## 12. Explainability requirements

Every surfaced candidate should show at least:
- purchase price
- estimated quick-sale range
- baseline refurbishment
- extra repair reserve
- expected net margin range
- liquidity band
- confidence
- top positive reasons
- top risks / unknowns

## 13. Human learning

Human labels remain:
- hot
- potential
- ordinary
- bad

Use labels only for later calibration/personalization. Never feed the model its own predicted labels.

## 14. Proposed implementation split

Do NOT overload the current resources/knowledge_base.json. Add separate versioned resources:
- resources/deal_policy.v1.json
- resources/hardware_catalog.v1.json
- keep resources/knowledge_base.json for exact curated model aliases/spec provenance

New market-learning data belongs in SQLite, not static JSON.

## 15. First implementation milestone

1. Parse GPU in addition to CPU/RAM/SSD.
2. Add hardware catalog + deal policy loaders.
3. Add explainable deal evaluation with margin range + liquidity + confidence.
4. Change collector selection from first-10 to batch summary ranking: 8 best + 2 exploration.
5. Persist market statistics.
6. Surface only Hot/Potential by default; keep Ordinary/Bad in archive.
7. Keep current human-label screen but make labels personalization input, not a prerequisite for usefulness.

## 16. 2026-09-28 audit corrections

These corrections override ambiguous earlier wording in this draft:

- v1 market comparables are **same-city only**. Optional cities are independent markets.
- disappearance/last-seen timing is **not** a sale or liquidity signal in v1 because bounded
  newest-first coverage cannot prove absence.
- a user `closed_sold` deal receives confirmed-sale market weight only if city, actual sale time,
  and sufficient comparable hardware metadata are present. The three preserved seed imports are
  calibration evidence and are not automatically live comparables.
- summary-only hardware evidence receives a lower evidence weight than detail/OCR-confirmed
  hardware; ambiguous summary parsing is exploration-only.
- GPU normalization forbids bare numeric aliases and raw substring matching. Matching is
  token/boundary-aware and longest/specific first.
- free-text defect signals require positive/context-aware evidence. Negated text such as
  “не залит” must not cause a hard reject.
- under the submitted provisional OLX envelope, one search/category page remains the per-run
  search budget. Multiple optional cities rotate one city/search per run; the removed
  approval/reference gate does not expand this budget.
- Q20/Q30/Q40, 45-day recency half-life and the “fewer than three stronger alternatives” rule are
  deterministic bootstrap heuristics, not validated market facts.
