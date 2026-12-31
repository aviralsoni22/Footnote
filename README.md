# FootNote

Ask a question about your reports in your own words, and get the answer beside the page it came from.

**[Try the live demo](https://footnote-steel.vercel.app)** or **[see how it works, as you scroll](https://footnote-steel.vercel.app/about)**. The demo can take a minute to wake up.

> **How big a stake does Microsoft own in the maker of ChatGPT?**
>
> Microsoft holds an approximate 25% interest in OpenAI on an as-converted basis, accounted for under
> the equity method. **[Microsoft 10-K, page 60]**

**The problem.** One number can be buried in a report of more than a hundred pages. AI tools find it fast, but
they can be wrong and still sound sure, so people check by hand anyway.

**The solution.** FootNote answers only from the reports you choose, shows the page behind each figure, and lets
code do the sums and the checks. If the reports do not hold the answer, it says so.

## Strengths

- **The page behind every figure.** The cited page opens beside the answer, with the checked figures in yellow. A PDF page can
  also be shown as printed.
- **Checked by code.** Every citation must be real, and every number must be on a cited page. If not, or if its
  year or unit cannot be confirmed, you see a warning.
- **Sums done by code.** The model names the figures and the operation. Code confirms each figure, then calculates
  and shows the working.
- **You choose the reports.** They are fixed before the search starts, and nothing else is read.
- **Access down to the page.** A report manager can keep some pages for a smaller group. Each passage carries the group
  that may read it, Postgres checks this on every row, and what a person may not read never reaches the model.
- **Questions with several steps.** An agent searches, reads statements and calculates, within limits on steps, time and cost.
- **Made for any report.** The code names no company, currency or kind of report, and a test keeps it that way.
- **Saved answers.** The same question is answered at once and for free for 24 hours, but only for people in exactly
  the same groups.
- **Real accounts.** An admin adds people and gives each a type, such as Finance analyst: a role and the groups it may read.
  They sign in with a username and a password. No email is needed. Every change of access is recorded.
- **PDF, Word, text and web page files.** Tables keep their headings, so a figure keeps its row and year.
- **Charts in a PDF.** A model describes each chart once. Figures it reads from a chart are never shown as checked.
- **Low cost.** A question costs about $0.0006, and daily spending limits are built in.
- **One database.** Postgres holds the reports, both kinds of search and the access rules.

## Results

| What we measured | Result |
|---|---|
| Simple questions | 32 of 32 right |
| Harder questions | 45 of 50 right, checked by hand |
| Saying "not found" when there is no answer | 8 of 8, part of the harder 50 |
| Questions with several steps, asked of the agent | 15 of 16 right |
| Finding the right page | 29 of 29 questions |
| Time for the model's answer, middle value | About 3 seconds, or 10 for the agent |
| Time for one search, middle value | 16 ms |

Tested on five US annual reports. The 50 harder questions were also used to improve the system, and an AI assistant wrote
the questions, so this is not an independent test. The saved runs are in [evals/results](evals/results).

## How it works

```
Report  →  pages, tables and sections  →  passages that never cross a page  →  Postgres

Question
  →  the chosen reports this person may read
  →  search by exact words (BM25) and by meaning (vectors), plus the main financial statements
  →  the model answers from those passages only
  →  code does the sums and checks every citation and number
  →  answer, with its pages beside it
```

For more, open [docs/index.html](docs/index.html) in a browser.

| Part | Built with |
|---|---|
| Web page | Next.js, React, TypeScript |
| Server | Python, FastAPI |
| Database and search | Postgres with pgvector, row-level security |
| Answers | Mistral 5 Flash, through OpenRouter. Any other model is one setting |
| Search by meaning | Qwen3 Embedding 8B, through OpenRouter |
| Tests | pytest, ruff and GitHub Actions |

## Quick start (Windows, PowerShell)

You need [Git](https://git-scm.com), [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org) 22 or newer,
[Docker Desktop](https://www.docker.com/products/docker-desktop/) and an [OpenRouter](https://openrouter.ai) key with a little credit.

**1. Get the code, and put your key in the file that opens**

```powershell
git clone https://github.com/aviralsoni22/Footnote.git
cd Footnote/backend
uv sync
Copy-Item .env.example .env
notepad .env
```

**2. Save one or more annual reports.** Open a 10-K on [SEC EDGAR](https://www.sec.gov/edgar/search/) and save its main document
in `data/filings` as "Webpage, HTML Only".

```powershell
New-Item -ItemType Directory -Force ../data/filings
```

**3. Start the database and load the reports.** Docker Desktop must be running. Only the third command uses credit,
less than one US cent for five reports.

```powershell
docker compose -f ../docker-compose.yml up -d --wait
uv run python -m app.reports ../data/filings
uv run python -m app.search
uv run python -m app.load
uv run uvicorn app.server:app
```

**4. Start the page** in a second window, from the `Footnote` folder. Then open http://localhost:3000 and sign in with a demo account.

```powershell
cd frontend
npm install
npm run dev
```

As manager or admin you can add more reports in the page, as PDF, Word (.docx), text or web page files. Two small made-up ones are in `samples`.

For real accounts, take `DEMO_LOGIN=true` out of `.env` and make the first admin with `uv run python -m app.people YOURNAME`.

To put FootNote online, follow [docs/deploy.md](docs/deploy.md).

## Commands

Run these from `backend`. Those marked $ use OpenRouter credit. All settings are in `backend/app/config.py`.

| Command | What it does | |
|---|---|---|
| `uv run python -m app.ask "question"` | Answers a question | $ |
| `uv run python -m app.agent "question"` | Answers a question with several steps | $ |
| `uv run python -m app.upload "file.html" Everyone` | Adds a report for one group | $ |
| `uv run python -m app.evaluate --answers` | Tests search and answers | $ |
| `uv run python -m app.migrate` | Brings the database up to date | |
| `uv run pytest` | Runs the server tests. They need the database, but no key | |
| `npm run check`, `npm test` | Check the web page, from `frontend` | |

GitHub runs all tests on every push.

## What is where

```
backend/app/          the server: one small file for each step
  reports.py          reads a report into pages, sections and tables
  database.py         people, reports and both searches
  ask.py, agent.py    answer simple questions, and those with several steps
  calculator.py       checks the figures and does the sums
  migrations/         the database, with its access rules
backend/tests/        tests with stand-in models
frontend/             the web page
evals/                test questions and saved results
samples/              two made-up reports for the demo
deploy/               a load balancer, two servers, the page, the database and its backups
docs/                 the explainer page, and how to go online
```

## Good to know

- With `DEMO_LOGIN=true` everyone can read the passwords of the demo accounts, so do not load private files into a demo.
- On a public demo, visitors may change things only if it [puts itself back](docs/deploy.md#a-demo-that-visitors-may-change).
- An AI model can still be wrong, so check the page beside the answer.

## License

[MIT](LICENSE)
