# PR builder

Every week it turns everything that passed into a proposed partner request. Ahmed approves the list; nothing goes to the
partner without him.

## Steps

1. Read `intl_pr_ready`. This needs Ahmed's admin session on the board page, or SQL access through Claude.
   Every row is sized by the rules:
   - quantity = expected net daily sales × the selling window to day 150;
   - proven items use 2× their history;
   - tested items use the planned spend ÷ (confirm CPO × 1.3) × the lane's delivery rate.

2. Group the rows by lane. For each row, show:
   - the FOB to ask for and the quantity;
   - the line value;
   - the day it sells out;
   - the test result;
   - its flags.

3. **Hold back** rows flagged as follows, unless Ahmed says otherwise:
   - `rejection_high`: customers reject it more than its lane allows.
   - `past_day_180`: it can't sell out in time. Propose the quantity that sells out by day 150.
   - `no_fob`, `rejection_unknown` (fewer than 8 resolved orders): wait.

   **Merge** rows flagged `under_min_line` (under $3K). Combine them with another item from the same supplier or
   lane, or keep them for a small air batch.

4. **Mode:**
   - Sea when the sea line is at least $3K and clears day 180.
   - Split when an air batch should start selling while the bulk comes by sea.
   - Air otherwise.

5. Send Ahmed the list. After he approves (all or some refs):
   ```sql
   select intl_raise_pr('PR-2026-12-14', array['IN-…', 'AFTTV', …], 'Ahmed');
   ```
   Then export `intl_pr_sheet where batch = 'PR-2026-12-14'` to the partner sheet. It has the same columns as the
   6 Dec request, plus the China reference link.
