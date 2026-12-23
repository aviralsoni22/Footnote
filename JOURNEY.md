# FootNote: journey and decisions

_Last updated: 24 Dec 2026_

FootNote answers questions about companies' annual reports (SEC 10-K filings) and shows the page each
answer came from.

This file records what we built, what we decided and why. It is updated with every piece of work.

## Where things stand

| Piece | Status |
|---|---|
| Filing reader (pages, sections, tables) | Done |
| Search and cited answers | Working from the command line |
| Model comparison | First round done |
| Better way to combine the two searches | Built and measured. It fixed the known failure, but tied with the old method on new questions |
| Explainer page that keeps its own facts current | In use, and covers the database |
| Qdrant vector database, for scale | In use. Matches the old search, and faster at 50,000 made-up passages |
| README, with setup steps | First version ready |
| Calculator: the model picks the figures, code does the maths | Works with a real model. It now refuses the kind of wrong total we found |
| Search for the main financial statements | Built and measured for free. Not yet tried with a real model |
| Larger question set, 50 questions | Run once: 38 of 50. Waiting for the owner to review |
| Agent, MCP server, login and private uploads, security tests | Planned, 26-27 Dec |
| Live demo, monitoring, automatic checks before each merge, growing the test set to 300, FinanceBench | Planned, from 28 Dec |
| Slack bot, chart retrieval, Terraform, video | Planned, by 7 Jan |

**Latest result (23 Dec):** 38 of 50 new questions correct, or 40 after two faulty answer keys are
allowed for, at about $0.0004 per question. The 12 original questions are still all correct. The
questions were written by an AI assistant and have not been reviewed by the owner yet.

**Spent on OpenRouter so far:** about $0.19.

## How it works

```
10-K filing (HTML)
   |  filings.py     read pages, sections and tables
   v
Parsed filings
   |  chunks.py      split into 1,957 passages; a table is never cut
   v
Saved index, copied into the Qdrant database by load.py
   |  store.py       find passages by exact words and by meaning
   v
About 14 passages: the best matches, plus the main statements of each company named (search.py)
   |  ask.py         the model answers from these only, and cites them
   |  calculator.py  if a sum is needed, check each figure and work it out
   v
Answer, page numbers, and a warning if a figure is not in a cited passage
```

The question takes the same route: `embeddings.py` turns it into numbers, then `store.py` searches
Qdrant by meaning and by words at the same time, only in passages the user may see.

`llm.py` and `embeddings.py` are the only files that send text to a model. `config.py` sets which
models are used. The [README](README.md) has the setup steps and every command.

## Decisions

Newest first. When a decision changes, we add a new row and mark the old one as replaced. Decisions
1 to 13 were made on 22 Dec 2026, 14 to 18 on 23 Dec, and the rest on 24 Dec.

| # | Decision | Why | What we gave up |
|---|---|---|---|
| 20 | The calculator refuses to add, average or subtract figures when some are printed in brackets and others are not, unless one table shows how they fit together | Brackets mean a minus sign in one table and nothing special in another. It gave a wrong total for Coca-Cola | It will sometimes refuse a calculation that was fine |
| 19 | When a question names a company, always give the model that company's latest balance sheet, income statement and cash flow statement. When it names several, search each one separately, with 6 places each. Adds to 14 | These long tables rank low in search, yet hold many of the answers. It needs no new embeddings | About twice as much text per question, so more cost, and more for the model to be distracted by |
| 18 | The model asks for a calculation as JSON, naming one of seven operations and the figures. Code checks each figure and does the maths. Replaces 10 | The model never does arithmetic, and it works with any model, not only those with tool calling | Free-form formulas. A question needing a sum of a sum cannot be answered yet |
| 17 | Leave int8 compression off | At 50,000 passages it was no faster, and held more memory that cannot be freed. Worth testing again when the vectors no longer fit in memory | Nothing yet |
| 16 | Use Qdrant as the vector database, for both meaning and keyword search. Replaces 11, at the owner's request | We are building for scale. It can index our full 4,096 numbers, while pgvector stops at 2,000, or 4,000 at half precision. It also filters by company and owner on the server | Simplicity: it needs Docker running, and users and accounts will need a separate database |
| 15 | Explain the project with a web page whose facts are read from the code and saved results | A slide deck goes out of date and has to be corrected by hand | A little more code, and one command to run after each piece of work |
| 14 | Give each search half of the 10 places the model reads. Places left over go to the best of the merged ranking. Kept for now: it is not proven better | Merging equally hid passages that only one search found | About 20% more cost per question. Passages ranked fairly well by both searches can now miss out |
| 13 | Use Mistral 5 Flash for answers. This is the current default, suggested by Claude, and can be changed in settings | All four models tested got 12 of 12. It is cheap, and one host served every answer | DeepSeek V4.1 Flash was slightly cheaper and faster, but seven hosts served it |
| 12 | Use Qwen3 Embedding 8B, through OpenRouter, for search by meaning | Tied for the best score on the harder questions, at about a twelfth of the cost of OpenAI 3-large. No download | Working offline |
| 11 | Store the index as plain files. Replaced by 16. The files stay as the saved copy that fills the database | Enough for five filings, and easy to explain | A vector database, until size calls for one |
| 10 | The model quotes figures and never calculates. Replaced by 18 | Language models make arithmetic mistakes. A calculator comes later | Sums, growth and ratios, for now |
| 9 | Check every answer in code | A citation can look right and be wrong | Nothing significant |
| 8 | Search by exact words and by meaning together. The equal merging is replaced by 14 | Each finds passages the other misses | Simplicity |
| 7 | Never split a table, or let a passage cross a page | Numbers keep their headings, and citations stay exact | Some passages are long |
| 6 | Start with Apple, Microsoft, NVIDIA, Walmart and Coca-Cola | Suggested by Claude: well known, and different enough to compare | Wider coverage, for now |
| 5 | Read the HTML filings, not PDFs | Tables stay intact, and page breaks give page numbers | Documents that only exist as PDFs |
| 4 | Reach all models through OpenRouter | Models change in settings, not code, so we are not tied to one model provider | Direct provider accounts. We now depend on OpenRouter |
| 3 | Use uv for Python packages | Fast, with exact versions locked | pip and requirements.txt |
| 2 | Keep every planned feature, and build tests of answer quality from the start | The demo and the score come before the extras | A lighter schedule |
| 1 | Build a financial report analyst | Easy to explain, and correct numbers can be checked | Wikipedia-scale search, and a multi-company assistant |

## Journey

### 22 Dec 2026: from idea to first cited answers

**Set up the project.** Created the repo with a `backend` folder, a uv environment, and ignore rules
that keep keys and filings out of Git.

**Built the filing reader.** It turns each report into pages, sections and tables.
- Revenue and net income for all five companies matched the raw filings, on the right page.
- All 7,456 officially tagged numbers in the filings came through on the right page.
- Bug fixed: cells covering several rows put headings over the wrong columns. Checking against the
  raw filings caught it.
- Trap avoided: small footnote marks sit right beside numbers, so 100 with note 1 could be read as
  1001. They now appear as `[1]`.

**Built search and answers.** The model answers only from the passages that search finds. Code then
checks that every number in the answer appears in a cited passage. The first real run got 12 of 12
right, including two questions it correctly refused because the filings do not have the answer.

**Compared models.** We wrote 20 harder questions in everyday words, and fixed them before seeing any
results. This is how many had a right page in the top 5:

| Search model | On its own | Combined with keyword search |
|---|---|---|
| Keyword only (no model) | 8 | n/a |
| Qwen3 8B | 19 | 14 |
| OpenAI 3-large | 19 | 12 |
| Qwen3 4B | 17 | 14 |
| OpenAI 3-small | 17 | 13 |
| BGE-M3 | 17 | 12 |

These questions avoid the filings' own wording, which makes them hard for keyword search. The gaps
between the five models are too small to name a clear winner. Four answer models all scored 12 of 12,
so harder questions are needed to separate them. Full results are in [evals/results](evals/results).

**What went wrong.** On the harder questions, combining both searches equally made results worse.
Asked how big a stake Microsoft owns in the maker of ChatGPT, the app said "not found", although page
60 has the answer (about 25%). Search by meaning ranked that passage 5th, but combining dropped it to
21st (22nd when repeated on 23 Dec), and the model sees only the top 8. Search by meaning alone is not the fix: it misses Microsoft's
advertising expense.

**What we learned.** Adding a second search method does not automatically help. Measuring each part
separately is what exposed the problem.

### 23 Dec 2026: a fairer way to combine the searches

**Wrote the test first.** Before changing any code, we wrote 20 new questions: half use the filings'
exact terms and half use everyday words. Their pages come from the raw filings. They are only for
checking the change, not for tuning it. One wrong page was caught and removed before the questions
were fixed.

**Changed how passages are chosen.** Each search now gets half of the 10 places. The old method is
still in the code, so the two can be compared.

**Early sign, from results we already had.** On the 30 earlier questions with Qwen3 8B, a right page
reaches the model for 29 of them. The old method managed 26 with 8 passages, and 27 with
10. We chose the new method using these same questions, so this is not proof.

**The real test: a tie.** This is how many of the 20 new questions had a right page among the
passages the model reads:

| Method | Exact terms (10) | Everyday words (10) | Total (20) |
|---|---|---|---|
| Old, 8 passages | 10 | 9 | 19 |
| Old, 10 passages | 10 | 9 | 19 |
| New, 10 passages | 10 | 9 | 19 |
| Keyword search only, 10 passages | 10 | 8 | 18 |
| Search by meaning only, 10 passages | 10 | 10 | 20 |

The new method found NVIDIA's staff numbers, which the old one missed. It lost the Walmart+ page,
which the old one found.

**Asked the real model.** The original 12 were all correct again. The Microsoft and OpenAI question
is now answered correctly (about 25%, page 60). Of the 20 new questions, 18 were correct when checked
by hand against the raw filings. The two that failed:
- **Coca-Cola's five largest bottlers:** it said "not found". The list on page 5 is split over
  several passages, and the one naming most of them was not picked. The old method misses it too.
- **Walmart's yearly shopping plan:** it described Sam's Club membership instead of Walmart+. The
  Walmart+ passage was not picked. Our question was also vague.

**Why the old merge failed.** With our settings, a passage found by both searches scored at least
2/110, and a passage found by only one at most 1/61. So a passage only one search found always ranked
below every passage both found.

**What we learned.** A fix for one failure can cause another, so new questions matter. Also, finding
the right page is not the same as finding the right passage on it. Full results are in
[evals/results](evals/results).

**Replaced the slide deck with an explainer page.** The deck was static and skipped chunking and
indexing. The page is [docs/index.html](docs/index.html), and it opens straight from disk. One
command, `app.explainer`, collects the facts for the page from the code, the filings, the index and
the saved results. A test fails when they are out of date. While checking the output we found one
question set showing a score based on a single question. A score now needs the whole set.

**Built the vector database.** Qdrant will hold every passage with its meaning vector, its keyword
weights and its owner. Company filings are public. Every search must say whose passages it may see, so
private uploads cannot leak later. Loading reuses the vectors we already paid for, so it is free, and
adding a filing embeds only that filing.

**Checked it against the current search**, using Qdrant's in-memory mode and all 52 saved questions.
With our 10-place rule, 517 of 520 places matched. The differences we traced were exact ties in score. We used stored passage vectors in place of question
vectors, to spend nothing. This tests that the results are the same, not speed or scale.

**Tested the real server and switched the app to it.** On our five filings, 517 of 520 places matched
again. Every difference was an exact tie in score. The database is slower at this size, but both are
tiny next to the seconds the model takes to answer.

Then we tried 50,000 passages. They are made up: noisy copies of our own. Times are the middle value
of 100 searches by meaning, or 40 whole searches, on one laptop.

| Test | Plain files | Qdrant |
|---|---|---|
| Whole search, our 1,957 passages | 5 ms | 23 ms |
| Whole search, 50,000 made-up passages | 144 ms | 43 ms |
| Search by meaning only, 50,000, comparing every vector | not timed | 88 ms |
| Search by meaning only, 50,000, using the database's index | n/a | 10 ms |

The index (HNSW) is fast because it skips most vectors, so it can miss some. It found 99% of the true
top 10 on the made-up data (100% in an earlier run), and 97.8% on our real passages. With a company
named in the question, it found the same texts as the files every time. Results are in
[evals/results/database](evals/results/database), and `app.benchmark` repeats the test for free. The explainer page
now shows them.

**A false alarm.** At 50,000 passages, only 55% of the chosen passages had the same ID in both
searches. The made-up data holds about 25 copies of each text, and copies tie on keywords. Comparing
the texts instead gave 98.75%.

**Wrote the README and a settings example.** The app now needs Docker, a key and five downloaded
filings, and nothing explained how to set that up.

**Built the calculator.** It does growth, average yearly growth, difference, share, ratio, sum and
average. Before any maths, code checks that each figure is printed in the passage it is said to come
from, under the right year where the table shows one. It refuses if the figure is missing, the units
do not mix, or growth would start from zero or a negative number. The answer shows the working and the
page and row of each figure.

**Drafted 50 new questions** before asking the app any of them: 12 plain lookups, 10 in everyday words,
13 calculations, 7 comparing two companies and 8 with no answer in the filings. A dry run found that
the answer key had missed some correct pages, so a right answer would have been marked wrong. We fixed
the key. The review sheet is [evals/review_sheet.csv](evals/review_sheet.csv).

**Asked the real model all 62 questions, once.** The first score, before correcting anything:

| Type | Correct |
|---|---|
| Plain lookups | 11 of 12 |
| Everyday words | 7 of 10 |
| Calculations | 9 of 13 |
| Comparing two companies | 3 of 7 |
| Should be refused | 8 of 8 |
| **All new questions** | **38 of 50** |
| The 12 original questions | 12 of 12, as before |

Every miss was checked by hand:
- **Search, 8.** The figure was not among the 10 passages. Most of these needed a main financial
  statement: the balance sheet, income statement or cash flow statement.
- **Calculator, 1.** Coca-Cola's dividends came out as $9,187 million instead of $25,090 million. One
  passage prints them in brackets and another does not, so one year was subtracted. It should have
  refused.
- **Model, 1.** It sent back an empty reply, twice.
- **Faulty answer key, 2.** The app was right both times.

The model wrote a readable request every time it asked for a calculation, 15 in all, and 12 of the
results were right. The other three used the wrong figures. Results are in
[evals/results/answers](evals/results/answers).

**What we learned.** Correct maths on the wrong figure still looks convincing. Three wrong answers came
with no warning, and one comparison was slightly off because it used a rounded figure.

### 24 Dec 2026: fixing what the 50 questions found

**Why search missed the statements.** A balance sheet is one long table. Any single row in it is a small
part of the whole, so it matches a question weakly. By keywords, Microsoft's balance sheet ranked 27th
and Apple's cash flow statement 112th. In comparisons, two companies also shared 10 places.

**Search fix.** Code labels the three main statements from their printed titles: 15 tables in 5 filings.
They are now always included for a company the question names. We wrote 20 new questions before
building the fix and did not change them after seeing results. Is the needed figure on a right page the
model is given?

| Free test, keyword search only | Before | After |
|---|---|---|
| The 42 answerable questions of the 50 | 29 | 39 |
| 19 new answerable questions | 12 | 19 |

The new questions lean towards statements, which is what the fix adds, so 19 of 19 is flattering. Of the
8 search misses, 6 are now covered. The other two are a Microsoft footnote (26.7 billion still owed) and
Coca-Cola's tax rate.

**Calculator fix.** The Coca-Cola dividend total of $9,187 million is now refused. The calculator also
warns when it mixes an exact figure with a rounded one, adds a total to its own parts, or divides a
figure in brackets by one without.

**Three wrong answers had no warning.** The dividend total is now refused. The other two, about
Microsoft, quoted a real figure that answered a different question: finance leases instead of unpaid
bills, and the total cost of equipment instead of the year's spending. We found no general check for
that. The statements should help with the second.

**Empty replies.** The cause is not proven. An earlier test shows this model writes far more tokens than
the words it returns, which suggests hidden reasoning. If that reaches the 2,000-token limit, the reply
is empty. The error now says how many tokens were used, so the next one will tell us. Test runs also
save the model's own text and token counts.

**The scoring rule was loosened after we saw the first results.** The first rule wanted one exact table
row, and marked good results as misses when the same figure was printed in another table. The looser
rule accepts the figure on any right page. Both rules were applied to before and after alike:

| Rule | The 50 questions (42 answerable) | New questions (19 answerable) |
|---|---|---|
| Strict, used first | 23 to 36 | 11 to 17 |
| Looser, used above | 29 to 39 | 12 to 19 |

Two answer keys in the 50 questions were corrected. The saved results of the first run are unchanged.

## Known limits

- The scale test used made-up passages on one laptop, one question at a time. It says nothing about
  answer quality at that size, or about many users at once.
- The app needs Docker and Qdrant running. If they are not, it says which command to run.
- Some passages are only a repeated line, such as "See accompanying notes". They tie with each other and
  could take up places the model reads. We have not measured how often.
- Word rarity in Qdrant is counted over everything stored, including private uploads later. The average
  passage length is fixed when the database is first filled.
- The new way of combining the searches is not proven better than the old one. A passage ranked about
  7th by meaning and 9th by keywords can now miss out.
- Search ranks can shift by a place or two between runs, because the search model does not return
  exactly the same numbers for the same text each time.
- The search test did not save the passages found by meaning, so the explainer page cannot show them.
- Descriptions of method on the explainer page are written by hand beside the code. Only the numbers
  are read automatically.
- A list that runs over several passages can be only partly found.
- The number check can raise a false alarm. It flagged the year 2025 in a correct answer.
- The search fix has not been tried with a real model. More text could distract it.
- Only titles standing on a line of their own are recognised as main statements. Only the latest filing's
  are added.
- Figures in the notes to the accounts can still be missed.
- The model can pick the wrong row. The answer shows the row, but code cannot always catch it.
- The model sometimes sends back an empty reply: 3 times in 64 calls. The app shows an error.
- A year can only be checked where a table or row heading gives one. Otherwise the answer says so.
- It cannot use one result in another calculation, such as the change in a margin.
- The number check confirms a figure is in a cited passage, not that it is the right row or year.
- All 122 test questions were written by the AI assistant used to build this. The newest 70 have not
  been reviewed by a person.
- One Microsoft debt table (page 72) has ranges split across columns.
- Filings from other companies may mark page breaks differently and need changes to the reader.

## Next

Try both fixes with the real model on the 20 new questions and the 12 original ones, once the owner has
approved the cost, about $0.02. After that, start on the agent.

## Words we use

| Word | Meaning |
|---|---|
| 10-K | The annual report a US-listed company files with the SEC, the US markets regulator |
| Passage (chunk) | A short piece of a filing, or one whole table |
| Keyword search (BM25) | Finds passages that share the question's words |
| Search by meaning (embeddings) | Turns text into numbers, so passages with a similar meaning can be found |
| Top 5 | A right page is among the first five results |
| FinanceBench | A public set of questions about company filings, used to compare systems |
| MCP server | A standard way to let AI assistants use a tool like this one |
