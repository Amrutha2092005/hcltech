# Decisions and assumptions

The brief leaves these rules open on purpose. Each answer is deliberate; most can be switched in
`config/settings.yaml` without code changes.

| # | Question | Decision | Why |
|---|---|---|---|
| A1 | Rule priority | **Highest priority number wins.** Rules come from the file's eligibility section (R01 married → 6, pri 20; R02 unmarried → 1, pri 10; R03 age > 60 → 7, pri 30; R04 3+ distinct products → 6, pri 25). Equal priority → lower rule_id wins. Switch: `resolution.policy: lowest_priority`. | In this data the priority order follows the rates (30 → 2.1%, 25/20 → 2.0%, 10 → 1.0%), so "highest wins" gives each customer the best reward they qualify for. With "lowest wins", R03 and R04 can never win (everyone matches R01 or R02 first) and the Day 2 tariff 7 test would show nothing. |
| A2 | Product count | `distinct_active_products` = number of distinct prod_id across the customer's accounts active that day (current, savings and loan). | Matches the rule text and counts only active accounts. |
| A3 | Customer vs account | Eligibility is decided per customer per day. Pricing is per account. A joint account pays the best tariff among its holders. | Relationship pricing is about the customer; one account can only pay one rate. |
| A4 | Missing rate | A matched rule whose tariff has no rate that day is rejected as `MISSING_RATE` and the next rule is tried. If none is left, the product default applies. If even the default has no rate, the account-day goes to `dq_exceptions` (`MISSING_DEFAULT_RATE`) and is not priced. | Never invent a rate, never skip silently. Tariff 7 has no rate until Day 2 (trap 1). |
| A5 | Deceased | From the version where deceased = Y: no preferential tariff (`DECEASED`), accounts priced at product default, excluded from acquisition counts. History kept. | Rewards are for active relationships. |
| A6 | Eligibility dates | Rules carry their own effective_from / effective_to (blank = open). Rules are evaluated fresh for every as-of date with the data valid that day. | Point-in-time answers stay correct; turning 61 is picked up with no data change. |
| A7 | Loans | Preferential pricing applies to **savings only**. Loans are priced at the product default tariff. Holding a loan still counts for R04. | A higher "preferential" rate would hurt a borrower. Open question for the bank. |
| A8 | Rate effective dates | The interest section has no date, so a rate starts on the business date of its batch; the old version ends the day before. Tariffs absent from a delta keep their rate. Same value resent → no new version. | The brief says Day 2 is incremental, not a full replacement. |
| A9 | Negative cost / floor | **No-worse-off floor**: a rule's tariff is applied to a savings account only if its rate beats the product default (`winning_rule = FLOOR` otherwise, `floor_applied = TRUE`). So incremental cost is never negative. Switch: `resolution.no_worse_off_floor`. | R02 gives tariff 1 (1.0%), lower than Plus (1.1%) and Premium (1.2%) savings defaults. |
| A10 | Balances | None in the data. Cost uses an **assumed** 10,000 per savings account per day (`balance.assumed_daily_balance`), shown as `balance_source = assumed`. A file `acc_id,balance_date,closing_balance` can be set in `balance.balance_file`. | The brief requires an approved assumption or extra data. |
| A11 | Onboarding date | Earliest open_date across all of the customer's accounts. | The data has no onboarding date. |
| A12 | Married blank | Neither R01 nor R02 applies; logged as `WARN_MARRIED_BLANK`. | We do not guess. |
| A13 | Duplicates | Same key in one batch: exact copies → first kept, rest `DUPLICATE_EXACT`; otherwise latest last_updated wins (`DUPLICATE_SUPERSEDED`); a tie that still differs → all `DUPLICATE_CONFLICT`. Interest has no last_updated, so differing rates for one tariff are a conflict. | Deterministic: every replay gives the same answer. |
| A14 | SCD Type 2 | dim_customer and dim_account (plus dim_product, account_holder and interest_rate_history effective-dated the same way). Change detection hashes the tracked columns, **excluding last_updated**. | Replays and last_updated-only changes create no versions. |
| A15 | Stale updates | A row whose last_updated is older than the stored version is quarantined as `STALE_UPDATE` (C00001 on Day 2). | A late file must not overwrite newer data. |
| A16 | Active account | Active on date d when open_date ≤ d and (close_date is blank or close_date > d). Future open dates are quarantined. | Count only accounts active on the report date. |
| A17 | Batch order | Batches run in business-date order. Re-running the latest batch is a replay. An older batch after a newer one is refused; rebuild with `--all --reset`. | Keeps history intervals clean. |

## Open questions for the bank
1. Is "highest priority wins" the intended reading? (We follow the data's priority-rate pattern.)
2. Should loans ever receive a preferential (lower) rate?
3. Can real daily balances be supplied for the cost report?
4. C00012 on Day 2 arrives with a different name and date of birth ("Missing Contact"). We accept it as a real update and warn on the missing contact. Confirm.
