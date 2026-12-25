# FootNote: journey and decisions

_Last updated: 25 Dec 2026_

FootNote answers questions about companies' annual reports (SEC 10-K filings) and shows the page each
answer came from. This file records what we built, decided and learned. The [README](README.md) explains
how it works and how to run it.

## Where things stand

| Piece | Status |
|---|---|
| Reading filings, search and cited answers | Working from the command line |
| Qdrant vector database | In use. Postgres will replace it |
| Calculator | Works with a real model |
| Main financial statements added to search | Works with a real model |
| Agent for questions that take several steps | Works with a real model |
| Test questions | 138 written. The owner still has to review the newest 86 |
| Move search to Postgres with access rules, no hard-coded parts, one way to load an uploaded file | Planned, 26 to 27 Dec |
| Backend routes, web page with role choice at login, access tests, public demo | Planned, 28 to 29 Dec |
| Real accounts, uploading and removing reports in the app | Planned, 30 to 31 Dec |
| PDF files, 20 people at once, polish, FinanceBench, monitoring | Planned, 1 to 3 Jan |
| MCP server, Slack bot, charts, Terraform, final README, video | Planned, 4 to 7 Jan |

**Latest result (24 Dec):** the agent got 14 of 16 questions that take several steps by the automatic
score, and 16 after a check by hand. The simple path got 20 of 20 new questions, which lean towards the
main statements. On a broader set of 50, asked before the latest fixes, it got 38.

**Spent on OpenRouter so far:** about $0.22.

## Decisions

Newest first. A replaced decision stays in the list. 1 to 13 were made on 22 Dec 2026, 14 to 18 on 23
Dec, 19 to 22 on 24 Dec, and 23 to 30 on 25 Dec.

| # | Decision | Why | What we gave up |
|---|---|---|---|
| 30 | Make the first version a minimum lovable product. In the demo, people pick a role at login | Few features, but a pleasure to use, and anyone can see access control work | Polish takes time. Real accounts come after the demo |
| 29 | Move search from Qdrant into Postgres, keeping 2,000 of the 4,096 numbers in each vector. Replaces 16 once built | The owner knows Postgres. One database can hold the passages and the rules on who sees them | Qdrant's built-in keyword search. Our real passages still have to be checked inside Postgres |
| 28 | Reports come in only by upload, PDFs included. FootNote never downloads reports or searches the internet | The owner wants people to choose what goes in, and the files they have are often PDFs | Someone has to upload each new report |
| 27 | Control access with roles (what you may do) and groups (what you may see), checked inside the search | Text the model never sees cannot leak | Access is for a whole report. Sign-in is needed earlier, and an admin has to create accounts and reset passwords, because we ask nobody for an email |
| 26 | Let people tick which reports an answer uses. Filter first, then search only those | Control, fewer similar tables compete, and no money goes on reports nobody chose | A busier screen |
| 25 | Build for offices with 100 or more changing reports, and detect details instead of hardcoding them. Changes the order in 24 | The owner wants a production tool | The web page starts later |
| 24 | Put an early public version online before accounts and the MCP server | Deploying early shows problems while they are small | Some features come later |
| 23 | Treat bracketed payments in a cash flow statement as amounts, when dividing | The brackets mean money going out, and the old warning was false | Nothing: other brackets still give a warning |
| 22 | The agent has its own command | Simple questions stay fast and cheap | The user has to choose |
| 21 | Build the agent as a plain loop with three read-only tools and set limits, not a framework | Every line can be explained, and any model works | Ready-made features |
| 20 | The calculator refuses to add or subtract figures when only some are in brackets, unless one table explains them | It gave a wrong total for Coca-Cola | Some fine sums are refused |
| 19 | Always give the model the main statements of a company named, and search each company separately | These long tables hold many answers but rank low | About twice the text to read |
| 18 | The model asks for a calculation, and code checks the figures and does it. Replaces 10 | Models make arithmetic mistakes | Free-form formulas |
| 17 | Leave vector compression off | No faster at 50,000 passages | Nothing yet |
| 16 | Use Qdrant, at the owner's request. Replaces 11. To be replaced by 29 | Built for scale, and it indexes our long vectors in full | It needs Docker |
| 15 | Explain the project with a web page that reads its own facts | Slides go out of date | One command to run after each change |
| 14 | Give each search half of the 10 places | Equal merging hid good passages. Not proven better | About 20% more cost |
| 13 | Use Mistral 5 Flash for answers | Cheap, and as accurate as three others | A slightly cheaper model with less steady hosting |
| 12 | Use Qwen3 Embedding 8B to search by meaning | Joint best, at a twelfth of the cost of OpenAI's | Working offline |
| 11 | Store the index as files. Replaced by 16 | Enough for five filings | A database |
| 10 | The model never calculates. Replaced by 18 | Models make arithmetic mistakes | Sums and growth |
| 9 | Check every answer in code | A citation can look right and be wrong | Nothing much |
| 8 | Search by words and by meaning. Equal merging replaced by 14 | Each finds what the other misses | Simplicity |
| 7 | Never split a table or cross a page | Numbers keep their headings, and citations stay exact | Some long passages |
| 6 | Start with Apple, Microsoft, NVIDIA, Walmart and Coca-Cola | Well known, and different | Wider coverage |
| 5 | Read HTML filings, not PDFs | Tables stay intact | PDF-only documents |
| 4 | Reach all models through OpenRouter | Not tied to one provider | We depend on OpenRouter |
| 3 | Use uv for Python packages | Fast, with exact versions | pip |
| 2 | Keep every planned feature, and test answers from the start | Quality comes before extras | A lighter schedule |
| 1 | Build a financial report analyst | Correct numbers can be checked | Wikipedia-scale search |

## Journey

**22 Dec.** Built the filing reader, search and cited answers: 12 of 12 first questions right. Compared
five search models and four answer models. Merging two searches equally can hide the answer.

**23 Dec.** Gave each search its own places, which fixed that case but only tied on new questions. Moved
to Qdrant: slower than files today (23 ms against 5), faster at 50,000 made-up passages (43 against 144).
Built the calculator. The first 50 harder questions scored 38: search missed the figure 8 times, one
dividend total was wrong, one reply was empty, and two answer keys were wrong.

**24 Dec.** Fixed search and the calculator. The model got all 20 new questions. The old search found the
figures for 10 of the 19 with an answer, the new one for all 19. We loosened that
scoring rule after seeing the first results. The strict one gives 17 of 19. Built the agent and asked it 16
questions, at about $0.0007 and 8 seconds each.

**25 Dec.** Both of the agent's misses were right answers: one key was too strict, and one warning was
false. Both are fixed, and the raw score of 14 stays on record. The goal is
now a tool for offices, with many people and changing reports. A code check showed that storage should
cope with 100 reports, but telling companies, years and versions apart will not. In a quick test, official
tags found the balance sheet and cash flow statement in all five reports.

Then we checked whether Postgres could do the search too. Its vector index stops at 2,000 numbers, so we cut
our saved vectors and tried 29 questions, for free. The right page was still found for 28 by meaning, the
same as with all 4,096, and for 29 with both searches, against 28. In a throwaway Postgres, our keyword scores
as plain SQL chose the same passages as today, and a rule on each passage kept hidden reports out. A second
trial used 40,000 made-up passages. Comparing every one took about 35 ms, so we start without a vector index.

Every test result is in [evals/results](evals/results).

## What we learned

- Adding a second search does not always help. Measure each part on its own.
- Write the test questions before the fix. A fix for one failure can cause another.
- Correct maths on the wrong figure still looks convincing.
- Check perfect scores and misses by hand. Four "wrong" answers were right.

## Known limits

- An AI assistant wrote all the test questions. A person has not reviewed the newest 86.
- The latest tests lean towards the main statements. The notes are barely tested, and the 50 harder
  questions have not been asked again.
- Code proves a figure is on the cited page, not that it is the right one.
- Only five 10-K web files are loaded. PDF, Word and Excel files cannot be read.
- "Google" does not find Alphabet, search ignores the year in a question, unusual statement titles are
  missed, and a corrected report (10-K/A) replaces the original.
- Report text is sent to outside model providers. The app does not yet limit it to those that keep nothing,
  so no private file should go in.
- Three of the first 64 replies were empty. The cause is not proven.
- A list spread over several passages may be only partly found, and the number check sometimes gives a
  false alarm.
- A database or search error partway through an agent question loses the answer. This has
  to be fixed before the web page.
- Many people at once is not tested. There is no web page or sign-in yet, and the app needs Docker.

## Next

The owner reviews the marked questions and commits. Then we get ready for many reports.
