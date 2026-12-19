# Data card

## Files
| Day | File | Business date | Sections and rows |
|---|---|---|---|
| 0 | my_bank_16122026121212.csv | 16 Dec 2026 | customers 253, current 170, savings 290, loan 139, products 10, interest 6, eligibility 4 (full load) |
| 1 | my_bank_17122026121212.csv | 17 Dec 2026 | customers 44, current 18, savings 25, loan 18, interest 4 (delta) |
| 2 | my_bank_18122026121212.csv | 18 Dec 2026 | customers 44, current 18, savings 23, loan 19, interest 5 (delta) |

Format: pipe-separated. `HEADER|section|col...`, `DATA|values...`, `TRAILER|section|row_count`.
Products and eligibility are only in Day 0. Days 1 and 2 have no products or eligibility section.

## Reference data
- Products: PCA01/02 current (tariffs 4, 5), PSA01–04 savings (1, 2, 3, 1), PLN01–04 loans (4, 5, 4, 5).
- Rates Day 0: 1 = 1.0, 2 = 1.1, 3 = 1.2, 4 = 0.5, 5 = 0.6, 6 = 2.0. Day 1: 2 → 1.15, 3 → 1.25. Day 2: 1 → 1.1, 6 = 2.0 (unchanged), 7 = 2.1 (new).
- Rules: R01 married = Y → 6 (pri 20), R02 married = N → 1 (pri 10), R03 age > 60 → 7 (pri 30), R04 distinct_active_products >= 3 → 6 (pri 25). All from 2026-12-01, open-ended.
- C101 in the brief is **C00101** in the data: Isha Iyer, born 1951-11-25, married, savings SA000118 (PSA04, default tariff 1) and two PLN02 loans.

## Problems found and how they are handled
| Day | Row | Problem | Result |
|---|---|---|---|
| 0 | C00005 (line 252) | duplicate key, dob 1980-02-30 | `INVALID_DOB`; the valid C00005 row is kept |
| 0 | C00998 | blank dob | `INVALID_DOB` |
| 0 | C00999 | deceased = UNKNOWN | `INVALID_DECEASED` |
| 0 | SA999991 | customer C88888 does not exist | `UNKNOWN_CUSTOMER` |
| 0 | SA999992 | product PUNKNOWN | `UNKNOWN_PRODUCT` |
| 0 | SA999993 | opens 2026-12-20 (future), closes before it opens | `FUTURE_OPEN_DATE` |
| 1 | C00009 | exact duplicate row | `DUPLICATE_EXACT` |
| 1 | SA999994 | same account, same holder, two different products, same timestamp | both `DUPLICATE_CONFLICT` |
| 1 | interest 2 = -0.5 | negative rate (1.15 also sent) | `INVALID_RATE`; 1.15 applies |
| 1 | interest BAD = 1.7 | not a tariff | `INVALID_TARIFF` |
| 2 | C00001 "Late Arrival" | last_updated 16 Dec 07:00, older than stored | `STALE_UPDATE` |
| 2 | C00012 | blank contact | `WARN_MISSING_CONTACT` (loaded) |
| 2 | interest 7 twice | exact duplicate | `DUPLICATE_EXACT` |
| 2 | interest 8 = not_a_rate | not a number | `INVALID_RATE` |
| 2 | LN999999 | opens 2026-12-19 (future), closes 18 Dec | `FUTURE_OPEN_DATE` |

No joint accounts exist in the real files; joint handling is tested with hand-made golden files
(`tests/helpers.py`).
