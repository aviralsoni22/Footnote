# Run FootNote on your computer

These steps are for Windows and PowerShell. To put FootNote online instead, follow [deploy.md](deploy.md).

You need [Git](https://git-scm.com), [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org) 22 or newer,
[Docker Desktop](https://www.docker.com/products/docker-desktop/) and an [OpenRouter](https://openrouter.ai) key with a little credit.

## Start it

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

As manager or admin you can add more reports in the page, as PDF, Word (.docx), text or web page files. Two small made-up
ones are in `samples`.

## Use real accounts

Take `DEMO_LOGIN=true` out of `backend/.env` and make the first admin with `uv run python -m app.people YOURNAME`. The admin adds
the others in the page, and gives each a type: a role and the groups it may read. They sign in with a username and a
password. No email is needed, and every change of access is recorded.

With `DEMO_LOGIN=true` everyone can read the passwords of the demo accounts, so do not load private files into a demo.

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

## Learn more

Open [index.html](index.html) from this folder in a browser. It explains how reports are read, cut, searched and checked.
