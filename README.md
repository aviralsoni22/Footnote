# FootNote

Ask a question about your reports and get the answer with the page it came from.

> **How big a stake does Microsoft own in the maker of ChatGPT?**
>
> Microsoft holds an approximate 25% interest in OpenAI on an as-converted basis, accounted for under
> the equity method. **[Microsoft 10-K, page 60]**

The question never says "OpenAI". If it cannot find the answer, FootNote says so. Asked how
many iPhones Apple sold, it answers "not found", because the report does not give that number.

## Results so far

| What we measured | Result | Keep in mind |
|---|---|---|
| 32 simple questions | 32 right | They lean towards the main financial statements |
| 50 harder questions | 44 right, 45 by hand | It was 38 before the fixes. Those fixes came from this set's own misses, so this is not a fresh test |
| Refusing when there is no answer | 8 of 8 | Part of the 50 |
| 16 questions that take several steps | 15 right | Asked of the agent. The wrong one had no warning |
| Cost per question | About $0.0006, or $0.0008 for the agent | With Mistral 5 Flash |
| Time per question | About 3 seconds, or 10 for the agent | Middle value. The first figure is for the model's reply alone. In the web page, three questions took 4 to 9 seconds in all |

All were asked on 25 December, with search on Postgres. The 32 were asked again after our last changes, with
only companies that keep nothing, and got the same score. The rest have not been asked since. Of the 50, three replies were cut off,
one request could not be read and one calculation was refused. Each of those showed a warning or an error.
The questions were written by the AI assistant used to build this, and a person has not reviewed
86 of the 138.

## How it works

```
Reports (HTML)
   |  reports.py      read pages, sections and tables
   v
1,957 passages
   |  chunks.py       split by paragraph, table, section and page; a table is never cut
   v
Postgres
   |  database.py     BM25 for exact words, and vectors for meaning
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
3. **Index.** Qwen3 Embedding 8B turns each passage into 4,096 numbers, and we keep 2,000. A table of
   words sits beside them, for BM25.
4. **Search.** Both searches run together, inside the chosen reports the person may see, and only the
   company named. The company's balance sheet, income statement and cash flow statement are always added.
5. **Answer and check.** The model must cite a passage for each fact. Code then checks that each
   citation is real and that every number appears in a cited passage. If not, you see a warning.

**Harder questions.** Some take several steps, such as how much a margin changed over two years. The
agent handles these: the model picks tools (search, read a statement, calculate), code runs them, and
the answer lists the steps and pages. It has limits on steps, tokens, cost and time. In our
latest test it got 15 of 16 such questions right.

**Calculations.** The model never does arithmetic. It names an operation and the figures, and code
checks that each figure is printed in its passage before working out the result. The answer shows the
working and the page of each figure. In our latest tests, 11 of 13 harder
calculations and all 4 simple ones were right.

All models are reached through OpenRouter and chosen in settings. Text goes only to companies that promise
not to keep it or train on it. If none of them is free, the app says so and never uses another.

**See it in pictures:** open [docs/index.html](docs/index.html) in a browser.

## Why Postgres

One database holds the passages, both kinds of search, and the rules on who may see what. So every
search is also an access check. We used Qdrant first, then moved.

| One whole search of our 1,957 passages | Middle value |
|---|---|
| Qdrant, before | 22 ms |
| Postgres, now | 16 ms |
| Postgres, 20 searches at the same moment | 98 ms |

Both found the right page for 29 of 29 questions. Postgres keeps 2,000 of the 4,096 numbers in each
vector and compares every passage, so it has no index that could miss one. These times are from one
laptop, without the call that turns the question into numbers, and with only five reports.

## Who can see what

- **A role is what you may do. A group is what you may see.** The demo has three accounts: employee,
  manager and admin.
- **Filter first.** The reports for a question are fixed before the search, and nothing else is read. With
  no report chosen, there is no search and no model call.
- **Checked twice.** Our code limits each search, and Postgres limits it again on every row. The tests
  sign in as each role and try to reach what they should not see.

The command line acts as the admin. The web page asks you to pick a role.

## Made for any report

The code names no company, kind of report, currency or group, and a test fails if one appears. What differs
from one kind of report to the next is in two data files:

- `backend/app/rules.json`: kinds of report, official tags, statement titles, currencies, months and name endings.
- `backend/app/demo.json`: the demo accounts, groups and example questions.

A kind of report that is not listed still loads and can be searched. We tried a safety handbook with no year,
a quarterly report in euros, and a company and report type the code had never seen. All three were made up.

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

**5. Read, index and load the reports.** Only the second command costs anything, less than one US cent.

```powershell
uv run python -m app.reports ../data/filings
uv run python -m app.search
uv run python -m app.load
```

**6. Ask**

```powershell
uv run python -m app.ask "What was Apple's net income in 2026?"
```

**7. Or use the web page.** You also need [Node.js](https://nodejs.org) 22 or newer. Start the server:

```powershell
uv run uvicorn app.server:app
```

In a second window, from the `Footnote` folder, start the page. Then open http://localhost:3000.

```powershell
cd frontend
npm install
npm run dev
```

To see what each role may read, add the two made-up private files. Together they cost far less than a cent:

```powershell
uv run python -m app.upload ../samples/department-budget.html Finance
uv run python -m app.upload ../samples/salary-review.html Leadership
```

If the server is at another address, set `BACKEND_URL` before starting the page.

## Commands

Run these from `backend`. Those marked $ spend OpenRouter credit.

| Command | What it does | |
|---|---|---|
| `uv run python -m app.ask "question"` | Answers a question | $ |
| `uv run python -m app.agent "question"` | Answers a question that takes several steps | $ |
| `uv run python -m app.upload "file.html" Everyone` | Checks and loads one report, for one group | $ |
| `uv run uvicorn app.server:app` | Starts the web server. Open http://127.0.0.1:8000/docs to try each route | $ |
| `uv run python -m app.search` | Indexes new or changed passages | $ |
| `uv run python -m app.evaluate` | Tests search. Add `--answers` to test answers too | $ |
| `uv run python -m app.evaluate --larger` | Tests answers on the 50 draft questions | $ |
| `uv run python -m app.evaluate --heldout` | Tests answers on the 20 newest questions | $ |
| `uv run python -m app.evaluate --steps` | Tests the agent on 16 questions | $ |
| `uv run python -m app.compare --limit 0.10` | Compares models, up to a limit in dollars | $ |
| `uv run python -m app.reports ../data/filings` | Reads the reports | Free |
| `uv run python -m app.load` | Copies the index into the database. `--fresh` empties it first | Free |
| `uv run python -m app.migrate` | Brings the database up to date, keeping what is in it | Free |
| `uv run python -m app.explainer` | Updates the facts on the explainer page | Free |
| `uv run pytest` | Runs the tests | Free |
| `npm run check`, `npm test` | Check the web page, from `frontend` | Free |

GitHub runs all the tests on every push, with stand-in models and no key. No test can write to your own
database or `data` folder.

To add a filing, save it in `data/filings` and repeat step 5. Only the new text is paid for.

## What is where

```
backend/
  app/              one small file per step, plus settings, model calls and measuring
  tests/            tests that need no key. The access tests need the database running
  .env.example      the settings you can change
  Dockerfile        packs the server, for any host
frontend/           the web page: components, hooks, and lib/api.ts for every call to the server
data/               filings and indexes, kept out of Git
docs/               the explainer page, and how to put FootNote online
samples/            two made-up private files for the demo
evals/              test questions and saved results
docker-compose.yml  the Postgres database
```

## Known limits

- Search can still miss figures in the notes to the accounts. So "not found" does not prove that a report lacks
  the answer.
- The model can pick a real figure that answers a different question, and code cannot always tell.
- Only the agent can use one calculated result in another. It has been tried on 16 questions.
- Only the latest 10-K of each company is loaded, so older years are missing.
- The number check shows that a figure is in a cited passage, not that it is the right row or year.
- A list that runs over several passages may be only partly found.
- With real reports it has been tested on five US annual reports only. Others may mark page breaks
  differently.
- Numbers are read the way each report prints them, 1,234.56 or 1.234,56. If a report does not show clearly
  which it uses, a sum is refused, not guessed. Thousands parted by spaces, as in 1 234, are never used in sums.
- The lists of common words and of money paid out are English.
- A quarterly report often has a three month and a six month column. The code does not tell them apart.
- The wording sent to the model became more general on 25 December. Only the 32 simple questions have been
  asked since.
- Choosing the right year and keeping corrected filings (10-K/A) are tested only with made-up reports.
- Other names for a company, such as Google for Alphabet, are tested only with a stand-in model.
- Three of the 50 harder replies were cut off at the old length limit. The limit is now twice as long, but
  this has not been tried with a real model yet. A cut-off reply asks the person to try again.
- It reads only web page files (.html), not PDF, Word or Excel.
- Report text is sent to outside companies that run the models. The app picks only those that promise to keep
  nothing, but the demo login has no passwords, so do not load private files yet.
- We cannot check that promise. Only one company runs our answer model under it. If it is down, there are no
  answers.
- The server package (`backend/Dockerfile`) is written but has not been built yet.
- Only three questions have been asked in the web page with a real model.
- The demo login has no passwords, so anyone who can
  open it can pick Admin. Set `DEMO_LOGIN=false` to turn it off, or `ALLOW_CHANGES=false` to stop reports being
  added or removed.
- Questions stop for the day at $0.25 for each office and $0.05 for each person. `DAILY_SPENDING_LIMIT` and
  `DAILY_LIMIT_PER_PERSON` change this. On your own computer, clearing cookies starts a new personal limit. Online, the limit goes by address, so people in one office
  share it.
- One question can compare up to five companies.

## Put it online

The steps are in [docs/deploy.md](docs/deploy.md).

## License

[MIT](LICENSE)
