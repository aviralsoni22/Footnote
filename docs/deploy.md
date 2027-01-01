# Put FootNote online

Three parts: a Postgres database, the server (`backend`) and the web page (`frontend`). They can be with
different hosts. Visitors only ever open the page. The page passes their questions to the server, so logins
work even when the two have different addresses.

**This is for a public demo with public reports.** Everyone can read the passwords of its accounts, so do not load private files.

**Tried on one computer (27 Dec 2026), with stand-in models:** both packages, the load balancer, and stopping a server
while it answers. **In use since 31 Dec 2026:** the [live demo](https://footnote-steel.vercel.app), with Vercel for the page,
Render for the server and Neon for the database.

There are two ways. **With hosts** that run the parts for you, follow steps 1 to 5. **On one computer of your own**, do
step 1 and then go to [One computer of your own](#one-computer-of-your-own).

## What each host needs

| Part | It must have |
|---|---|
| Database | Postgres with the `vector` add-on. We tested Postgres 18 with `vector` 1.0.0 and 0.8.7 |
| Server | Runs a Dockerfile, uses https, and allows a request to last two minutes |
| Page | Runs Next.js 16 on Node.js 22, uses https, and adds the visitor's address to `X-Forwarded-For` |

## 1. Protect the OpenRouter account

- **Privacy:** at [openrouter.ai/settings/privacy](https://openrouter.ai/settings/privacy), switch on zero data
  retention and choose "ZDR only". The app asks for this with every call. The account setting is a second lock.
  Do this before any private file is loaded.
- **A key of its own:** make a new key for the demo, with a small credit limit. If all else fails, this is the
  most that can be spent.

## 2. Set up the database

Run these as the database owner, in the host's SQL window. Choose your own long password.

```sql
create extension if not exists vector;
create role footnote_app login password 'choose-a-long-password';
```

If the first line is refused, turn on `vector` in the host's settings. The owner needs no superuser rights.

Then fill the database from your computer, in the `backend` folder. This step is free: it uses the index you
already built. The addresses count only in this window, so close it afterwards.

```powershell
$env:DATABASE_OWNER_URL = "postgresql://OWNER:PASSWORD@HOST/DATABASE?sslmode=require"
$env:DATABASE_URL = "postgresql://footnote_app:PASSWORD@HOST/DATABASE?sslmode=require"
$env:DEMO_LOGIN = "true"
uv run python -m app.load
```

The three roles show a difference only if the two made-up private files are there too. Add them in the same
window. This costs far less than a cent:

```powershell
uv run python -m app.upload ../samples/department-budget.html Finance
uv run python -m app.upload ../samples/salary-review.html Leadership
```

If the host offers a "pooled" and a "direct" address, use the direct one for the owner.

## 3. Start the server

Make two different secrets. Run this twice:

```powershell
uv run python -c "import secrets; print(secrets.token_hex(32))"
```

Give the host the `backend` folder, which holds the `Dockerfile`, and these settings:

| Setting | Value |
|---|---|
| `OPENROUTER_API_KEY` | The demo's own key |
| `DATABASE_URL` | The `footnote_app` address |
| `SESSION_SECRET` | The first secret. It signs the login cookies |
| `PAGE_SECRET` | The second secret. The server then answers only your page |
| `SESSION_HTTPS_ONLY` | `true` |
| `DEMO_LOGIN` | `true`, so the login screen shows three accounts for visitors. Without it they do not work |
| `DEMO_ADMIN` | `true` lets the demo's admin change people and types. Leave it out if changes are off |
| `ALLOW_CHANGES` | `false`, so visitors cannot change anything. To let them, see [below](#a-demo-that-visitors-may-change) |
| `SERVERS` | How many copies may run at once. All of them need the same two secrets |
| `STOP_SECONDS` | How long to let running answers finish before a stop. The default is 120. Some hosts allow only 10 seconds: then choose 4, because it is used twice |
| `DAILY_SPENDING_LIMIT` | US dollars a day for everyone together. The default is 0.25 |
| `DAILY_LIMIT_PER_PERSON` | US dollars a day for each person. In a demo, for each visitor's address. The default is 0.05 |

Leave `DATABASE_OWNER_URL` out while `ALLOW_CHANGES` is `false`. Then the server cannot change a report, even
if someone breaks in. The server will not start if a secret is missing, short, or used twice.

The host can check two addresses. `/alive` says that the program runs: if it fails, start it again. `/health` says that
it can also reach the database: if it fails, send no questions there.

Each server uses up to `DATABASE_CONNECTIONS` (10) connections, and a few more for uploads. Keep the total below what
the database allows.

Open `/health` on the server's address. It should say `ok`. Everything else should say "Please use the web page."

## 4. Start the page

Give the host the `frontend` folder and these settings. Set them **before** it builds:

| Setting | Value |
|---|---|
| `BACKEND_URL` | The server's https address, with no `/` at the end |
| `PAGE_SECRET` | The same as on the server |
| `NEXT_PUBLIC_IS_DEMO` | Only for a demo on a server that sleeps: `true`. Visitors then see that it is waking up |

## 5. Check it

1. Sign in with each demo account. Admin should list seven reports, Report manager six and Employee five.
2. Ask one of the example questions.
3. Look for "Upload a report". It should not be there.
4. Log in 11 times within one minute. The last try should be refused.
5. Look at the cost on OpenRouter.

## One computer of your own

The `deploy` folder starts everything with Docker: Caddy as the load balancer, two servers, the page and Postgres.
Only Caddy can be reached from outside.

1. Copy `deploy/.env.example` to `deploy/.env` and fill it in.
2. In the `deploy` folder, run `docker compose up -d --build --wait`.
3. Fill the database from the index you already built. This is free:

   ```powershell
   docker compose run --rm -v ../data:/srv/data:ro server python -m app.load
   ```

4. Make the first backup of it: `docker compose exec backup sh /backup.sh now`
5. Make the first admin. It asks for a password: `docker compose run --rm server python -m app.people YOURNAME`
6. Open http://localhost:8080, sign in, and add the others under "People and types".

- **More servers:** change `SERVERS` in `deploy/.env` and run step 2 again.
- **A new version:** run `sh deploy/update.sh` (on Windows, in Git Bash). It starts new servers before it stops the old ones.
- **If a server fails:** answers it was writing are lost, and the page asks the person to try again. The other server
  carries on, and reads a waiting upload from the beginning.
- **What it does not protect from:** if this computer or its database stops, FootNote stops. Two servers help when one
  of them fails or is updated. For the rest, see Backups.

### Backups

The `backup` service copies the whole database once a day to `deploy/backups` and keeps the newest 14 copies. After
each good backup it deletes older ones for good. Copies you make yourself with `now` count too, so move one that you
want to keep to another folder. `BACKUP_HOURS`, `BACKUPS_KEPT` and `BACKUP_FOLDER` in `deploy/.env` change this.

- **Copy them to another computer too.** If this one is lost, its backups are lost with it. Choose a `BACKUP_FOLDER`
  that is copied elsewhere each day, or copy the folder yourself.
- **They hold the text of every report, private pages included, and are not encrypted.** Anyone who can open the folder
  can read them. On Linux that is the administrator. On Windows it is everyone who may open the folder, so check that.
- **Look for failures:** `docker compose ps` shows `unhealthy` when the newest backup is an hour late, and
  `docker compose logs backup` says `BACKUP FAILED`. Nobody gets a message by itself yet.

To put one back, run these in the `deploy` folder. The first lists the backups. The second shows what is in the one you
chose, and changes nothing until you type `yes`:

```powershell
docker compose exec backup sh /backup.sh restore
docker compose exec backup sh /backup.sh restore footnote-20261227-093000.dump
```

- **Everything since the backup is undone.** Mark again the pages that were made private since, remove again the
  reports that were removed, and switch off again the people who left. Until then, they can sign in and read them.
- The database from before is kept as `footnote_before_` and the time. It holds private text too, so delete it when you
  are sure: `docker compose exec database dropdb -U footnote_owner NAME`. A restore that failed can leave a
  `footnote_new_` in the same way. `docker compose exec database psql -U footnote_owner -l footnote` lists them all.
- If the backup is from an older version of FootNote, run `docker compose run --rm migrate` afterwards.
- **On a new computer:** start the setup there, copy the `.dump` file and the `.txt` file next to it into the backup
  folder, and restore as above.

**With a database host:** hosts usually make backups themselves. Check first how often, how long they are kept, and
whether your plan includes them. Restore into a new database, compare the reports and pages, then change
`DATABASE_URL` and `DATABASE_OWNER_URL` and start the server again. Try it once before you need it.

## A demo that visitors may change

Visitors can then upload reports, mark private pages, and add people, types and groups, as in an office. The demo goes back
to how it was at each start of the server, and some time after the first change. Until then others can see what a
visitor added.

| Setting | Value |
|---|---|
| `ALLOW_CHANGES`, `DEMO_ADMIN` | `true` |
| `DATABASE_OWNER_URL` | The owner's address. The server needs it to change reports and people |
| `DEMO_PUT_BACK_MINUTES` | For example `60`. Without it a public server refuses to start |
| `DEMO_UPLOADS_MOST` | How many reports visitors may have added at the same time. The default is 20 |
| `UPLOAD_MEGABYTES` | The largest file, on the server and on the page. Vercel lets through about 4 MB |

- **What cannot be changed:** the reports the demo began with, the account `admin`, and what its type gives. The three demo
  accounts cannot be switched off.
- **Update the database first** (see [Updating later](#updating-later)), then change the settings. Use one server.
- **Keep a copy of the database.** The server can now change it, so a mistake or a break-in could too.
- Uploads count towards the same daily limits as questions.

## If you allow uploads

- **Set** `ALLOW_CHANGES=true` and `DATABASE_OWNER_URL`. Without `DEMO_LOGIN`, only the people an admin added
  can log in, and adding people needs both settings too.
- **Keep one server always running, with its processor on between requests.** Reports are read in the background.
  A host that stops idle machines also stops that work.
- **Nothing is lost if it stops.** The file waits in the database, and the next server to start reads it from the
  beginning. The report says "Reading the file" until then. After three stops it asks for the file again.
- One server alone lets an idle database sleep. Several look for waiting files every 10 seconds, which keeps it awake.
- Some page hosts allow only small files, whatever `UPLOAD_MEGABYTES` says. If you change it, set it on both sides.

## Updating later

Run `uv run python -m app.migrate` with the owner's address first, then start the new server. Reports stay.

## What a stranger can still do

- Use up the day's budget from many addresses. The demo then stops until midnight UTC, and costs no more.
- Sign in with any demo account, because the login screen shows the passwords. Load only what everyone may read.
