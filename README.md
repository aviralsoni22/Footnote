# FootNote

Ask a question about a company's annual report and get the answer with the page it came from.

> **How big a stake does Microsoft own in the maker of ChatGPT?**
>
> Microsoft holds an approximate 25% interest in OpenAI on an as-converted basis, accounted for under
> the equity method. **[Microsoft 10-K, page 60]**

The question never says "OpenAI". If the reports do not hold the answer, FootNote says so. Asked how
many iPhones Apple sold, it answers "not found", because the report does not give that number.

## Results so far

| What we measured | Result | Keep in mind |
|---|---|---|
| Correct answers, first 12 questions | 12 of 12 | Includes two it should refuse, and did |
| Correct answers, 20 new questions | 18 of 20 | Checked by hand against the filings |
| Correct answers, 50 harder questions | 38 of 50 | Two more were right but marked wrong by a faulty answer key |
| Refusing when there is no answer | 8 of 8 | Part of the 50 |
| Correct answers, 20 newest questions | 20 of 20 | Asked after the search fix. They lean towards the main financial statements |
| Correct answers, 16 questions that take several steps | 14 of 16 | Asked of the agent. Both misses were right when checked by hand. Nearly all use the main statements |
| Cost per question | About $0.0006, or $0.0007 for the agent | With Mistral 5 Flash |
| Time per question | 2 to 3 seconds, or 8 for the agent | Middle value. The first figure is for the model's reply alone |

Comparing two companies was the weakest part, at 3 of 7. Most misses happened because search did not
find the main financial statement. That has since been changed: the needed figures now reach the model
for 19 of 19 new questions, and the old search found them for 10. The 50 harder questions have not been
asked again since. The questions were written by the AI assistant used to build this, and
the newest 86 have not been reviewed by a person yet.

## How it works

```
10-K filings (HTML)
   |  filings.py      read pages, sections and tables
   v
1,957 passages
   |  chunks.py       split by paragraph, table, section and page; a table is never cut
   v
Two indexes in Qdrant
   |  store.py        BM25 for exact words, and vectors for meaning
   v
About 14 passages
   |  search.py       the best matches, plus the main statements of each company named
   v
Answer with page numbers
      ask.py          the model answers from those passages only, then code checks it
      calculator.py   code does any maths, after checking each figure
```

1. **Read.** Each report becomes pages, sections and tables, so every number keeps its headings.
2. **Chunk.** A passage never crosses a page, so a citation always means one page.
3. **Index.** Qwen3 Embedding 8B turns each passage into 4,096 numbers. BM25 word weights sit beside
   them.
4. **Search.** Both searches run together, limited to the company named and to passages the user may
   see. The company's balance sheet, income statement and cash flow statement are always added.
5. **Answer and check.** The model must cite a passage for each fact. Code then checks that each
   citation is real and that every number appears in a cited passage. If not, you see a warning.

**Harder questions.** Some take several steps, such as how much a margin changed over two years. The
agent handles these: the model picks tools (search, read a statement, calculate), code runs them, and
the answer lists the steps and pages. It has limits on steps, tokens, cost and time. With a real
model it got 14 of 16 such questions by the automatic score, and all 16 after a check by hand.

**Calculations.** The model never does arithmetic. It names an operation and the figures, and code
checks that each figure is printed in its passage before working out the result. The answer shows the
working and the page of each figure. In the first test with a real model, 12 of 15 calculations were
right and three used the wrong figures. In the second, after the fixes, all 11 were right.

All models are reached through OpenRouter and chosen in settings.

**See it in pictures:** open [docs/index.html](docs/index.html) in a browser. **Why it is built this
way:** read [JOURNEY.md](JOURNEY.md).

## Why Qdrant

It can index the full 4,096 numbers of each vector. The usual alternative, pgvector, stops at 2,000,
or 4,000 at half precision. It also filters by company and owner, and takes a new filing without
rebuilding the rest.

| One whole search, middle value | Plain files | Qdrant |
|---|---|---|
| Our 1,957 passages | 5 ms | 23 ms |
| 50,000 made-up passages | 144 ms | 43 ms |

The database pays off with size. The 50,000 passages are noisy copies of ours, searched one at a time
on one laptop, so this says nothing about answer quality at that size or many users at once. The
index is approximate: when forced on for our real passages, it found 97.8% of the true top 10.

## Set it up (Windows, PowerShell)

You need [Git](https://git-scm.com), [uv](https://docs.astral.sh/uv/),
[Docker Desktop](https://www.docker.com/products/docker-desktop/) and an
[OpenRouter](https://openrouter.ai) key with a little credit.

**1. Get the code and packages**

```powershell
git clone https://github.com/aviralsoni22/Footnote.git
cd Footnote/backend
uv sync
```

**2. Add your key.** This makes your own settings file. Open it and replace the placeholder.

```powershell
Copy-Item .env.example .env
notepad .env
```

**3. Download the filings.** Make the folder, then open each link, choose the 10-K for the date shown
and save the main document into `data/filings` as "Webpage, HTML Only".

```powershell
New-Item -ItemType Directory -Force ../data/filings
```

| Company | Year ended |
|---|---|
| [Apple](https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=AAPL&type=10-K) | 26 Sep 2026 |
| [Microsoft](https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=MSFT&type=10-K) | 30 Jun 2026 |
| [NVIDIA](https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=NVDA&type=10-K) | 25 Jan 2026 |
| [Walmart](https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=WMT&type=10-K) | 31 Jan 2026 |
| [Coca-Cola](https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=KO&type=10-K) | 31 Dec 2025 |

If the page opens in the SEC's viewer, choose "Open as HTML" from its menu first.

**4. Start the database.** Open Docker Desktop first and wait until it is running.

```powershell
docker compose -f ../docker-compose.yml up -d
```

**5. Read, index and load the filings.** Only the second command costs anything, less than one US cent.

```powershell
uv run python -m app.filings ../data/filings
uv run python -m app.search
uv run python -m app.load
```

**6. Ask**

```powershell
uv run python -m app.ask "What was Apple's net income in 2026?"
```

## Commands

Run these from `backend`. Those marked $ spend OpenRouter credit.

| Command | What it does | |
|---|---|---|
| `uv run python -m app.ask "question"` | Answers a question | $ |
| `uv run python -m app.agent "question"` | Answers a question that takes several steps | $ |
| `uv run python -m app.search` | Indexes new or changed passages | $ |
| `uv run python -m app.evaluate` | Tests search. Add `--answers` to test answers too | $ |
| `uv run python -m app.evaluate --larger` | Tests answers on the 50 draft questions | $ |
| `uv run python -m app.evaluate --heldout` | Tests answers on the 20 newest questions | $ |
| `uv run python -m app.evaluate --steps` | Tests the agent on 16 questions | $ |
| `uv run python -m app.compare --limit 0.10` | Compares models, up to a limit in dollars | $ |
| `uv run python -m app.filings ../data/filings` | Reads the filings | Free |
| `uv run python -m app.load` | Copies the index into the database | Free |
| `uv run python -m app.benchmark` | Compares the database with plain files | Free |
| `uv run python -m app.explainer` | Updates the facts on the explainer page | Free |
| `uv run pytest` | Runs the tests | Free |

To add a filing, save it in `data/filings` and repeat step 5. Only the new text is paid for.

## What is where

```
backend/
  app/              one small file per step, plus settings, model calls and measuring
  tests/            tests that need no key and no network
  .env.example      the settings you can change
data/               filings and indexes, kept out of Git
docs/               the explainer page
evals/              test questions and saved results
docker-compose.yml  the Qdrant database
JOURNEY.md          what we decided, why, and what went wrong
```

## Known limits

- Search can still miss figures in the notes to the accounts.
- The model can pick a real figure that answers a different question, and code cannot always tell.
- Only the agent can use one calculated result in another. It has been tried on 16 questions.
- Only the latest 10-K of each company is loaded, so older years are missing.
- The number check shows that a figure is in a cited passage, not that it is the right row or year.
- A list that runs over several passages may be only partly found.
- It has been tested on five filings. Others may mark page breaks or name their statements differently.
- A corrected filing (10-K/A) replaces the original, and a year in the question does not filter the search.
- It reads only 10-K web files, not PDF, Word or Excel.
- Report text is sent to outside model providers, so do not load private files yet.
- There is no web interface or login yet. Owner filtering is built and tested, but private uploads
  are not.

More are in [JOURNEY.md](JOURNEY.md#known-limits).

## What is next

FootNote is being built for office teams. Next come many more reports and a simpler way to load them, then
a public demo where you choose which reports to use. After that: uploads inside the app, PDFs included, and
sign-in, with roles and groups that decide who sees which report.

## License

[MIT](LICENSE)
