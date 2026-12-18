# Money desk

The money desk drafts invoices, tracks the costs you fronted for an artist, and builds the year-end 1099 list for your CPA. It never pays, never moves money and never marks an invoice paid without proof. An invoice goes out only after your yes.

It builds on what the journal already has: receivables, receipts, excluded amounts and the **fronted** stage. The `money list`, `money add` and `money stage` commands work as before.

## Set it up once

1. **Name who issues invoices.** One number sequence per issuer: `PREFIX-YYYY-MMDD`, then `-B`, `-C` for more on the same day. A void number is never reused.

   ```sh
   python3 -m mimh money issuer hbm --name "Harbor Management LLC" --prefix HBM \
     --address "1 Example Way, Long Beach, CA" --email billing@harbormgmt.example
   ```

   Add one for an artist's company too, if it invoices in its own name:

   ```sh
   python3 -m mimh money issuer harbor-co --name "Harbor Lights Co" --prefix HLC
   ```

2. **Put your payment details in a file.** One file per issuer, `acts/_money/remittance/hbm.txt`. Write it yourself in a text editor. Start with the name on the account:

   ```text
   Account holder: Harbor Management LLC
   Bank: Example Bank
   Account: ...
   Routing: ...
   ```

   The desk reads it only when it prints or sends an invoice. If the account holder isn't the issuer's name, every invoice says "check" until they match. A payment to a mismatched name can bounce or stall.

3. **Set each artist's profile.** Your commission rate, and who bills what.

   ```sh
   python3 -m mimh -a harbor-lights money profile --commission 15 --issuer hbm \
     --artist-issuer harbor-co --getback-issuer hbm
   ```

   `--issuer` bills your commission and other invoices. `--artist-issuer` bills tour deposits in the artist's name. `--getback-issuer` bills fronted costs back: your company, or the artist's. `--issuer` on any invoice overrides it.

## Log money that came in

Commission is billed on money that actually arrived. Log what's owed, then mark it collected when it lands, with the payment reference:

```sh
python3 -m mimh -a harbor-lights money add "Show fee" "Promoter" 5000 --evidence "offer"
python3 -m mimh -a harbor-lights money stage ID collected --evidence "wire ref"
```

`money add` prints the entry's ID. Collected records a receipt for what's left on it, dated today.

## Bill your commission

```sh
python3 -m mimh -a harbor-lights money invoice commission --through 2026-12-15
```

It bills commission on what actually came in, from the journal's receipts. Excluded amounts come off first, the same way the journal estimates commission. An entry's own agreed rate wins over the profile rate. No rate on the entry or in your profile? You get a check line. Never a guess. Fronted reimbursements are never commissioned.

A receipt is billed once. Run it again next month and only new receipts show up. A reversed receipt comes back as a credit line. If the credits take the total below zero, you get a **credit note** instead of an invoice: it says "CREDIT NOTE", "Total credit" and "Nothing to pay", and carries no payment details. It goes out after your yes like any invoice. Lines in two currencies need `--currency`: one invoice each.

## Bill fronted costs back

Spend you fronted for an artist goes in the journal as **fronted**, with the payer as the counterparty.

```sh
python3 -m mimh -a harbor-lights money add "Ad spend, Night Swim" "North Star Records" 2000 --stage fronted --evidence "Meta receipt 88"
```

**A shared vendor.** One bill split by a rule into a fronted line on each artist:

```sh
python3 -m mimh money split "Sam" 1000 --currency USD --entry "Fan pages, November" \
  --share harbor-lights=50 --share atlas-choir=50 \
  --payer harbor-lights="North Star Records" --payer atlas-choir="Atlas Choir LLC" --evidence "Sam invoice 14"
```

The shares add up to 100. Each rounds down, and an odd cent goes to the first artist listed. The same bill can't be split twice.

A split records what each payer owes you back. It doesn't record your payment to the vendor. Log the vendor payment too, as a paid expense in the journal or an [@accounting](accounting.md) line, or the vendor won't be on the 1099 list.

**What the payer authorized.** Record the cap and where they said yes. `all` means everything fronted.

```sh
python3 -m mimh -a harbor-lights money cap "North Star Records" 1500 --currency USD --evidence "Label email 11/02"
python3 -m mimh -a harbor-lights money float
```

The float shows each artist and payer: fronted, billed, paid, authorized, **bill now** and **hold**. Bill now stops at the cap, oldest spend first. The rest holds in the float until they authorize more. With no cap recorded, nothing is billable.

```sh
python3 -m mimh -a harbor-lights money invoice getback "North Star Records"
```

When it's paid, `money paid` also records receipts on those fronted lines in the journal.

## Invoice an agency for tour deposits

For an agency holding deposits for the artist. Export the agency's statement as a CSV, one show per row:

| Column | What it holds |
|---|---|
| Date, Show | The show date (YYYY-MM-DD) and the city or venue |
| Fee | The artist fee, if the statement shows it |
| Withheld | What the promoter withheld at source, for the record |
| Deposit received | What the agency actually received for the show |
| Agency commission, Tax on commission | The agency's cut and the tax on it |
| Commission deducted | `yes` when the deposit is already net of commission |

```sh
python3 -m mimh -a harbor-lights money invoice tour statement.csv --to "North Star Agency" \
  --currency USD --agency-rate 10 --tax-rate 13 --no-convert
```

Each show is due its deposit less commission and tax. A deposit already net of commission is never cut twice, and the invoice notes it. `--agency-rate` and `--tax-rate` fill only blank cells. `--no-convert` adds "Pay in USD. Do not convert." Add your own with `--note`. One currency per invoice.

## Other invoices

Marketing work or a vendor rebill, line by line:

```sh
python3 -m mimh -a harbor-lights money invoice lines --to "Harbor Lights" --line "Fan page posts, November=1200"
```

## Send it after your yes

Every invoice prints to `acts/_money/invoices/NUMBER.html` and a `.txt` twin, with your payment details. Open the HTML in a browser to print or save a PDF. To email it, queue it:

```sh
python3 -m mimh money queue HBM-2026-1217 --email ops@harborlights.example --source "contract, notices clause"
python3 -m mimh money show HBM-2026-1217        # prints it fresh: open the .html or .txt it names
python3 -m mimh -a harbor-lights answer CODE yes
python3 -m mimh -a harbor-lights send CODE
```

The batch shows who the invoice bills, the total and the address it goes to, so you can answer from your phone. The queue and the batch show only "remittance from your file" for your payment details, and agents see only that an invoice exists. `send` puts your payment details in at send time, from the file, and sends that exact invoice once. With sending off, `send` hands it to you: send the printed copy yourself. Sending works like [the outreach emails](outreach.md#sending-after-your-yes).

If the payment details or the address change after you queue it, the yes no longer counts. Queue it again and answer the new code.

```sh
python3 -m mimh money invoices                                   # every invoice and where it stands
python3 -m mimh money paid HBM-2026-1217 --reference NSR-77 --date 2026-12-16 --evidence "Bank statement Dec 16"
python3 -m mimh money void HBM-2026-1217 --reason "Wrong month"
```

Paid needs the payment reference and the day it arrived, from a statement or receipt.

## Year-end 1099 list

```sh
python3 -m mimh money payee "Sam" --w9 yes --method zelle --evidence "W-9 received 2026-02-01"
python3 -m mimh money 1099 2026
```

It lists every payee paid in the year, from the [@accounting](accounting.md) ledger's paid-out lines and each artist's paid expenses. It writes `acts/_money/1099-2026.csv` and a short summary. `--out` writes it somewhere else, but never inside an artist's work folder or the harness's own folder. This is a list for your CPA, not tax advice.

- **By how they were paid.** Zelle, ACH, wire, check and cash in one column. Card, PayPal, Venmo and Cash App in another; the payment company usually reports those. The words on the line decide. A payee's usual `--method` fills a gap. Anything else is "method unknown".
- **The threshold.** It flags payees at USD 600 and at the year's threshold: $600 through 2025, $2,000 for 2026, indexed for inflation after. For 2027 on, the list uses $2,000 and the summary says to check that year's indexed threshold. Your CPA confirms it. Change it with `--threshold`, a positive amount in USD.
- **W-9 on file.** yes, no or unknown, from `money payee`.
- **Check.** The same amount in the ledger and a journal, a line naming no payee, or a missing W-9.

A ledger line's date is the day it was logged. Other currencies stay separate and say "check: not USD". Nothing is converted.

## Always on

- **Nothing goes out without your yes.** An invoice is an approval like any draft. A void or paid invoice can't be approved.
- **Payment details stay in your file.** Never in the journal, the money desk's state, the approvals queue, the batch, a handoff file, a log or an agent's view. Only the printed copies in `acts/_money/invoices/` and the email itself carry them.
- **No tax IDs.** A tax ID or an account, card or routing number in any field is refused. One found in the ledger or a journal is cut from the 1099 list.
- **In your name.** Invoice text that mentions AI is refused: AI wording, an AI company or model by name (OpenAI, Anthropic, GPT and the like), or "generated by AI".
- **Agents never see it.** `acts/_money/` sits next to the acts, outside every work folder. The queue shows agents only that an invoice exists.
- **Spreadsheet safe.** A 1099 cell that starts with `=`, `+`, `-` or `@` gets a leading `'`.

## What it keeps

`acts/_money/state.json` holds the issuers, profiles, caps, payees and every invoice: its lines, total, status, the approval code and a fingerprint of the payment details it was queued with. `remittance/` holds your payment files. `invoices/` holds the printed copies. It needs no model or network, and installs no background job.
