# @accounting

Tag anything about money with `@accounting`, and the accounting desk picks it up. That can be a text, an email or something said on a call. You get a text with what it read and a code. Answer `yes CODE` and it goes on the ledger. Answer `no CODE` and it's dropped.

The desk tracks money. It never pays, sends, invoices or moves anything. It never marks a line paid either. "Paid" or "sent" in your words makes a line **sent**. A line is paid when a statement or receipt shows it.

## Where the tag works

| Where | How | Filed under |
|---|---|---|
| An artist's florra chat on your Mac (not the other lines yet) | Anyone you listed in `sources.imessage.allow`, or you, writes `@accounting` in the message | That artist |
| Your text-yourself thread | Text yourself `@accounting paid Sam $300 for Riverside fan pages` | The artist the words name, or the house desk |
| Apple Mail on this Mac | `@accounting` in your own words or in the subject, sent or received | The artist the subject or words name, or the house desk |
| The drop folder | Save an email as `.eml` into the folder, such as Gmail's ⋮ → **Download message** | Same as mail |
| A call transcript | On the call, say "at accounting" and then the money. Import transcripts with `mimh calls scan` | That call's artist |
| By hand | `mimh accounting add "the label owes us $2,000 CAD"`, with `-a slug` to file it under an artist | That artist or the house desk |

A tag that only appears in a quoted reply doesn't count, so a thread isn't picked up again with every reply. A tag in the subject counts once per thread.

## What it reads from the words

- **In or out.** "owes us", "invoice them", "got paid" mean in. "We owe", "paid", "Zelle'd", "invoice from" mean out.
- **Amount and currency.** `$300`, `£2,400`, `1150 USD`, `CAD 500`, `1.2k`, `€1.500,00`. A bare `$` reads as USD unless the words say CAD or you set `--dollar CAD`. A bare `1.2k` is flagged so you can check the currency. An amount that could be read two ways, such as `$1,50`, `€1.500` or `$5 million`, is flagged "amount format" so you can check it.
- **Who.** The name after "paid", "to", "from" or "invoice", or before "owes".
- **Due date.** "due Jan 15", "by Friday", "net 30", "before 1/5".

Anything it can't read is listed under "check:" in your text and in the ledger notes. Nothing is guessed.

## Always on

- **Numbers are cut.** Account, card, routing and IBAN numbers are cut before anything is stored or texted. That includes an email's subject and sender.
- **Payee changes are held.** A message that changes who gets paid, or where money goes, is held as **PAYEE CHANGE**. So is one with bank details next to a number, even if nothing says it changed. A text yes can't log it. Call the sender on a number you already have. Then, at the Mac, run `mimh accounting answer CODE yes --called`.
- **Repeats need your yes.** The same message is never queued twice. A line with the same counterparty, amount, currency and due date as one already logged, such as a monthly payment, says "same as the line logged on DATE". Your yes logs it again.
- **Only yes or no.** Any other answer, such as a typo, changes nothing. Codes are random, so no sender can work theirs out.
- **Its own texts don't count.** The harness's own notes, cards and signed replies are never read as new tags. Neither is `@accounting` inside a link or an email address.
- **Agents never see it.** The queue and ledger live in `acts/_accounting/`, next to the acts and outside every act's work folder.

## Set it up

1. **Allow reading Messages and Mail.** Open System Settings → Privacy & Security → Full Disk Access and turn on the app that runs `mimh`, such as Terminal. The florra chat needs the same setting.
2. **Text yourself once** from your phone, any message.
3. **Turn the desk on:**

   ```sh
   python3 -m mimh accounting setup --approve-from +15551234567 --notify --mail --house "Harbor Management"
   ```

   - `--notify` texts each item to your own thread and takes your yes or no there. Without it, answer at the Mac.
   - `--mail` reads Apple Mail on this Mac. Trash, junk and drafts are skipped.
   - `--drop ~/Accounting` also reads `.eml` files you save into that folder.
   - `--house` names the desk for items that name no artist.

   It starts from now. Earlier texts, mail and calls are left alone.
4. **Keep it listening.** `python3 -m mimh -a riverside imessage watch` checks the florra chat and the accounting desk together. Without a florra chat, run `python3 -m mimh accounting watch`. Either one stops when you close the window. Mail is checked every five minutes.

## Day to day

```sh
python3 -m mimh accounting list               # everything tagged and where it stands
python3 -m mimh accounting answer a1b2c3d yes # or no
python3 -m mimh accounting ledger             # the logged lines
python3 -m mimh accounting scan               # one pass right now
```

`acts/_accounting/ledger.csv` uses the Money Radar columns (Florra's shared money ledger, so it imports straight in): Item, Direction, Counterparty, Amount, Currency, Desk, Due, Status, Last checked, Source and Notes. Import it into Notion or a sheet. A cell that starts with `=`, `+`, `-` or `@` gets a leading `'`, so a spreadsheet shows it as text and never runs it as a formula. To move a line on to sent, paid, late or disputed, change it there once a statement, receipt or reply shows it.

## What it keeps

`acts/_accounting/state.json` holds each tagged item: where it came from, the words with numbers cut, what it read, and your answer. `config.json` holds the settings. Nothing else from your texts or mail is kept. It reads the Messages database and the Mail folder read-only, needs no model or network, and installs no background job.
