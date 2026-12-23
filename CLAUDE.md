# FootNote

## Keep JOURNEY.md up to date

`JOURNEY.md` is the owner's record of the project. Update it as part of every piece of work that
builds something, makes or changes a decision, or finds a problem. Do it before reporting back.

- Update "Last updated", "Where things stand", "Next" and the OpenRouter spend.
- Add each decision to the top of the table: what, why, and what we gave up. Never delete an old
  decision; mark it as replaced.
- Add a short entry under today's date in "Journey", including failures and lessons.
- Add new problems to "Known limits" and remove fixed ones, noting the fix in "Journey".
- Write plain, short English for a reader who was not there. Record only what was decided or
  measured. No keys, nothing from `backend/.env`, no personal details, no em dashes.
- Keep this the only journey or decisions file, readable in about five minutes.

## Keep the explainer page current

`docs/data.js` is generated, so never edit it by hand. After every piece of work, once `JOURNEY.md`
is updated, run `uv run python -m app.explainer` from `backend`. It is free. A test fails when the
file is out of date. If the work changes how something is done, also update the descriptions in
`backend/app/explainer.py`.

## Keep the README current

`README.md` is for someone seeing the project for the first time. When setup, commands, results or
limits change, update it in the same piece of work. Put results beside their limits, and leave
decisions and history to `JOURNEY.md`.

## Working agreements

- The owner commits and pushes. Do not do either unless asked.
- The owner downloads files. Give the link and the folder to save in.
- Ask before spending OpenRouter credit beyond an amount already approved.
