<div align="center">

# FootNote

### Ask your reports a question. Get the answer beside the page that proves it.

[![Tests](https://github.com/aviralsoni22/Footnote/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/aviralsoni22/Footnote/actions/workflows/tests.yml)
![Next.js 16](https://img.shields.io/badge/Next.js-16-2b3fe0)
![Python 3.12+](https://img.shields.io/badge/Python-3.12+-2b3fe0)
![FastAPI](https://img.shields.io/badge/API-FastAPI-2b3fe0)
![Postgres 18 and pgvector](https://img.shields.io/badge/Postgres_18-pgvector-2b3fe0)
![Docker](https://img.shields.io/badge/runs_in-Docker-2b3fe0)
[![MIT license](https://img.shields.io/badge/license-MIT-2b3fe0)](LICENSE)

**[Try the live demo](https://footnote-steel.vercel.app)** &nbsp;·&nbsp; **[Scroll through how it works](https://footnote-steel.vercel.app/about)** &nbsp;·&nbsp; **[Run it yourself](docs/setup.md)**

<img src="docs/images/demo.gif" width="100%" alt="A question about Apple's cash is typed into FootNote. The answer, $136,056 million, appears beside page 36 of the annual report, with both figures it came from marked in yellow.">

<sub>A real answer, played back with a shorter wait. The demo needs no account of your own, and can take a minute to wake up.</sub>

</div>

**FootNote is an AI assistant for long company reports.** One number can hide in more than a hundred pages. AI tools find it
fast, but they can be wrong and still sound sure. FootNote answers only from the reports you choose, opens the page behind
each figure, and lets code check every number before you see it. Inside is a retrieval-augmented generation (RAG) system with
hybrid search, an AI agent and access control down to the page.

| **45 of 50** | **3 seconds** | **$0.0006** | **600+** |
|:---:|:---:|:---:|:---:|
| harder questions right | for an answer | for a question | tests |

<sub>Measured on five US annual reports. [How we measured](#results)</sub>

## What it does

<img src="docs/images/what-it-does.png" width="100%" alt="Four real answers: a margin worked out in several steps, a question the reports cannot answer, and the same question about pay asked by an employee, who gets nothing, and by an admin, who gets the figure and its page.">

- **Shows its proof.** The cited page opens beside the answer, with the checked figures in yellow.
- **Does not guess.** If the reports do not hold the answer, it says so.
- **Works in several steps.** An AI agent searches, reads statements and calculates, and shows each step as it happens.
- **Knows who may read what.** Each person has a role and groups, and a report manager can keep single pages private.
- **Reads what offices have.** PDF, Word, text and web page files, with their tables, and the charts in a PDF.
- **Keeps costs small.** There is a daily limit for the office and for each person, and a repeated question is free for 24 hours.

## High level architecture

<img src="docs/images/high-level-architecture.png" width="100%" alt="People use a web page built with Next.js. It talks to a FastAPI server, which checks who is asking, looks in the cache, searches the reports, asks the AI model and checks every figure. The server uses a Postgres database and AI models through OpenRouter.">

## System design

<img src="docs/images/system-design.png" width="100%" alt="The seven steps of one question: check the person, look in the cache, check the budget, search, answer, check the answer, save and send. Each step is joined to the part of the database or the AI model it uses. Below it are the five steps of adding a report.">

### Decisions behind it

| Decision | Why |
|---|---|
| **Filter first, then search** | The chosen reports and the person's groups are applied inside Postgres with row-level security. Text a person may not read never reaches the AI model |
| **Two searches, merged** | BM25 finds exact names and figures. Vectors find the same idea in other words. Each gets half of the places |
| **Code does the maths** | The model only names the figures and the operation. Code finds each figure on its page, calculates, and shows the working |
| **Every answer is checked** | Each citation must be real and each number must be on a cited page. If not, the person sees a warning |
| **One database** | Reports, vectors, access rules, cache and upload queue are all in Postgres, so there is one thing to secure and back up |
| **A cache that respects access** | A saved answer goes only to people with exactly the same groups, and never outlives a change to the reports or the code |
| **A small agent, no framework** | One loop and three tools that can only read, with limits on steps, tokens, time and money |
| **No names in the code** | No company, currency or kind of report is written into it, and a test keeps it that way |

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
| Search by meaning in 100 made-up reports, 40,000 passages | 35 ms |

The 50 harder questions were also used to improve the system, and an AI assistant wrote the questions, so this is not an
independent test. Every saved run is in [evals/results](evals/results).

## Built with

| Part | Tools |
|---|---|
| Web page | Next.js 16, React 19, TypeScript |
| Server | Python, FastAPI |
| Search and data | Postgres 18 with pgvector, BM25, row-level security |
| AI models | Mistral 5 Flash and Qwen3 Embedding 8B, through OpenRouter. Another answer model is one setting |
| Quality | pytest, ruff and GitHub Actions on every push, and our own evals for answers |
| Hosting | Docker, Caddy. The live demo runs on Vercel, Render and Neon |

## Explore the code

```
backend/app/          the server: one small file for each step
  search.py           both searches, and how they are merged
  agent.py, tools.py  questions with several steps
  calculator.py       checks the figures and does the sums
  saved.py            the cache
  migrations/         the database, with its access rules
backend/tests/        tests with stand-in models, so they cost nothing
frontend/             the web page
evals/                test questions and saved results
deploy/               load balancer, two servers, database and daily backups
docs/                 setup, going online, and an explainer page
```

**Next:** [run it on your computer](docs/setup.md) or [put it online](docs/deploy.md).

An AI model can still be wrong, so the page is always there to check. Released under the [MIT license](LICENSE).
