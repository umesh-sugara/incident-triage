# AI Incident Triage Assistant design — grill notes

**Date:** 2026-12-22
**Goal of session:** Settle the design (agent + decision model, human control, sample data, demo) with a reason for each choice that Umesh can explain in the follow-up interview.
**Disciplines on:** strict-mode · critical-analysis · blindspot-analysis
**Status:** active

## Baseline / current understanding

> Starting hypothesis, not ground truth.

- Brief: `requirement.md`. Prior art and decision table: `research.md`.
- User's proposal: an agentic workflow that combines a decision model (gives probabilities) with an AI agent.
- User's proposal: make our own sample data, run each case through the system, and show input, processing and output.
- Timebox in the brief is 2 hours, for a small working slice.

## Summary / key decisions

- **Shape:** one main AI agent with read-only lookups, plus a reviewer agent that runs only when confidence is low. They propose, they do not act. (Decision 1, Q10)
- **Safety:** code has the final say. AI can raise urgency, never lower it below the code's minimum. (Decision 2)
- **Control:** human approval by default. A developer can switch low-risk actions to automatic in settings.
- **Locked, not configurable:** high-impact actions always need human approval, and security/privacy, data loss and wide outage can never be auto-closed or downgraded. Reason: the brief says "must never".
- **Demo:** self-made sample data, with every case shown from input to output.
- **Golden data:** our sample cases stand in for the golden dataset the organisation would provide later. Same file format, so theirs can replace ours without code changes.
- **Second opinion:** a hosted decision model gives the probability that the agent's incident type is right. The points-based score in code still runs, shows its reasons, and takes over when no decision model answers. (Q1, Q14, V2.1)
- **Evaluation split:** 500 cases from 50 scenarios, 7 kinds of incident (split in Q4). 400 to build and improve on, 100 kept aside for the final validation run. (Q2, Q4)
- **Data:** we create it ourselves, with the variation the business case needs. (Q2)
- **Improvement loop:** improve only from the 400. A human correction is saved as a new case; the system never changes its own rules, a developer does. (Q2)
- **AI models, in order:** DeepSeek V4.1 Flash (1214 build), DeepSeek V4.1 Flash (1017 build), GLM 5.3 Flash, all through Ollama's cloud; then Gemini 3.5 Flash-Lite from Google. Plus an offline mode with saved answers, clearly labelled. (Q3)
- **Keys:** everything runs through API keys that Umesh puts in `.env`. Never in chat, never committed.
- **AI answer format:** JSON, with every field checked by code.
- **Approval:** one exact action at a time. If anything about the action changes, it is asked again. (Q5)
- **Step guide:** after approval, the AI guides the human one step at a time, from the runbook. The human does the step and reports what happened. (Q5)
- **Data making:** Claude subagents write the cases in this session; files stay in this folder. (Q4)
- **Screen:** one small web page, running only on this computer. Evaluation runs from the command line. (Q6)
- **Evidence search:** three methods, one chosen in settings: keyword, vectorless, vector. Compared on the same cases; the best on the 400 becomes the default. (Q7)
- **Progress is judged version by version:** no fixed quality targets. Every version records what was wrong, what changed and how each metric moved. Safety rules are the exception: 100% in every version. (Q8)
- **Problem split into five questions**, each with its own measure and approaches. **Versions start from a no-AI baseline (V0)** and add one thing at a time. A second tab on the web page tells that story. (Q9, proposed, waiting for Umesh)

## Q&A log

### Before the grill (from chat)

- **Captured:**
  - **AI agent** chosen over a fixed workflow with one AI step.
  - **Configurable control** — the developer can change in settings what passes automatically at which confidence; otherwise most control stays with the human, and AI gets control only by choice.
  - **Decision model + agent** — "decision model will produce probability".
  - **Sample data** — show each case, run it, show the output.

### Q1 — Where does the decision model's number come from?
- **Asked:** (A) train an ML model on our sample data, (B) a points system in code, (C) ask the AI for its confidence. Recommended B.
- **Captured:**
  - **Sample data** — a stand-in for now. Later the organisation provides the golden dataset, and the system is built and evaluated on that, as with any RAG pipeline or agentic workflow.
  - **Variety** — we make the cases ourselves and keep them varied.
  - **Reasoning** — must be shown for every result.
  - **Choice** — B, inferred from "reasoning must be shown"; the user did not name the letter.
- **Pushback:** building and testing on the same golden data proves nothing (one project we read scored 12/12 on its own cases, 1/4 on unseen ones). Leads to Q2.
- **Flags:** real organisation data may contain users' personal details; handling not discussed yet.

### Q2 — Who decides the expected answer for each case?
- **Asked:** split the cases into practice and final test; Umesh marks the expected type, urgency and action for each case. Recommended: yes.
- **Captured:**
  - **Split** — standard 80-20: build and test on 80%, final validation on the separate 20%.
  - **Improvement** — evaluate, then improve through a feedback mechanism.
  - **Data** — we make it ourselves, with all the variation the business case needs, as far as we understand it.
  - **Expected answers** — not answered directly. Working assumption: Claude drafts cases with expected answers, Umesh reviews and corrects them before the build.
- **Pushback:** improvements may only come from the 80%. If we tune on the 20%, it stops being a fair final test.
- **Case count** — Claude proposed 25 (5 per type). Umesh changed it to **500**. The equal split of 100 per type was later replaced, see Q4.
- **Feedback** — when a human corrects a result, the correction is saved as a new case. The system never changes its own rules; a developer reviews first. Umesh quoted this back and changed only the count, so taken as accepted.
- **Pushback on 500:** (1) nobody can check 500 expected answers by hand; (2) if rewordings of one incident land in both the 400 and the 100, the final test is not fair; (3) each full run is 500 paid agent runs. Leads to Q4.

### Q3 — Which AI provider?
- **Asked:** which key Umesh already has (Claude, OpenAI, Gemini or none). Recommended: whichever exists, otherwise Claude, plus an offline mode with saved answers that is clearly labelled.
- **Captured:** Ollama models. DeepSeek Flash latest first, then the version before it, GLM 5.3 Flash as fallback, Gemini Flash-Lite as the last fallback. Offline mode quoted back without objection, so taken as accepted.
- **Exact names, checked 2026-12-22 against Ollama's public model list and Google's docs:**
  1. `deepseek-v4.1-flash:1214` (released 2026-12-14)
  2. `deepseek-v4.1-flash:1017` (the build before it; this is how "its prior one" was read)
  3. `glm-5.3-flash`
  4. `gemini-3.5-flash-lite` (not on Ollama's list, so it is called from Google directly)
- **Facts that shape the design:**
  - None of the Ollama ones can run on this laptop: DeepSeek is a 511 GB download, the graphics card has 8 GB. So it is Ollama's paid cloud, with an API key. No Ollama install is needed.
  - Two keys are needed: Ollama and Gemini. Neither is set on this computer.
  - Ollama's cloud does not support structured outputs (forced JSON format), and its OpenAI-style API has no `tool_choice`. So the agent hands in its result through a "submit result" tool, code checks every field, asks once more if it is wrong, then tries the next model. After all four fail, it goes to a human.
  - Tool calling is supported by all four.
  - Prices per 1M tokens (input / output): DeepSeek $0.30 / $1.20, half that off-peak; GLM $0.15 / $0.50; Gemini $0.30 / $2.50. DeepSeek peak is 12:00-18:00 UTC on weekdays.
  - Gemini's free tier may use the data to improve Google's products. Acceptable only because our data is synthetic.
- **Pushback / rules added by Claude:**
  - Models 1 to 3 share one provider, so if Ollama is down only Gemini helps.
  - Fallback only on a technical failure (error, timeout, invalid result after one retry), never because the AI was unsure. Unsure goes to a human.
  - If all four fail, the code's safety rules still run and the case goes to a human.
  - Evaluation runs use one fixed model with fallback off, otherwise the score mixes models. Every trace records which model answered.
- **Sources:** ollama.com/api/tags, ollama.com/pricing, docs.ollama.com/cloud, docs.ollama.com/api/openai-compatibility, ai.google.dev/gemini-api/docs/pricing

### Q4 — How are the 500 cases made?
- **Asked:** recommended 50 different scenarios (10 per type), each written in 10 ways with the same facts and the same expected answer. Umesh checks 50 answers. Split by scenario: 40 scenarios (400 cases) to build on, 10 scenarios (100 cases) for the final run.
- **Captured:** Claude subagents prepare the data in this session. The 50 x 10 shape was not objected to, so it stands.
- **Order of work:** (1) 50 scenarios with facts and expected answers, (2) Umesh checks the 50 answers, (3) subagents write the 10 wordings of each, (4) a separate subagent checks that no wording changed the facts.
- **Independence:** Claude writes the cases, while DeepSeek, GLM and Gemini solve them, so no model is tested on its own writing. The final-test cases sit in a separate file that is not opened while building.
- **Correction (Claude's miss):** the brief's "must never" rule also covers data loss and widespread outage, but the 5 types used so far do not include them. New split, still 50 scenarios: 8 each for security/privacy, regression, duplicate/noisy, low severity and insufficient information (40), plus 5 for widespread outage and 5 for data loss. At least one scenario of every type goes into the final test.

### Q5 — What does a human approve?
- **Asked:** (A) one exact action at a time, or (B) the whole plan with one click. Recommended A.
- **Captured:** A. Umesh added: once approved, the AI should also guide through a step-by-step plan.
- **How the step guide works (proposed by Claude):**
  - Steps come only from the runbook, and each step names its source. No matching runbook means the AI says so and hands over to the human.
  - One step at a time: what to do, where to look, what the result should be. The human reports the result and only then sees the next step.
  - A step with high impact gets its own approval card, even inside an approved plan.
  - An unexpected result or a new security sign stops the guide and the case is triaged again.
  - The human does the work. The system itself only runs mock tools. Every step is logged.
- **Fit with the brief:** covers "generate a structured next-action plan". The step-by-step part is an extra, so it is built after the required parts work.

### Q6 — What does the user see: command line or web page?
- **Asked:** (A) command line only, or (B) one small web page for the demo, with evaluation on the command line. Recommended B, because the approval card and step guide are hard to show in a command line. This changes the earlier "command line first" advice.
- **Captured:** B, one small web page.
- **Kept small:** a single page with the incident, the AI's reasoning and evidence, the approval card, the steps and the log. No login, no multiple pages.

### Q7 — How does the AI find the right runbook and past incident?
- **Asked:** (A) keyword search, or (B) meaning-based search (embeddings and a vector database). Recommended A to start: few documents, exact service names and error codes, easy to explain, no extra model or key. Known weakness: a user's words ("chat dead??") may not match the runbook's words. The agent writes its own search words, which should help. Measure on the 400 how often the right document is found, and add B only if that is low.
- **Captured:** keep all three: simple keyword, vector, and vectorless. Umesh wants to show vectorless in particular, and expects the organisation may want vector too.
- **How each works here:**
  - **Keyword:** BM25 word matching. No key, no AI call.
  - **Vectorless:** the AI reads a tree of services, runbooks and section headings, reasons about where the answer is, and opens that section. Idea from PageIndex (github.com/VectifyAI/PageIndex), credited. PageIndex targets long documents and ours are short, so this is a small version of the idea, not the library.
  - **Vector:** text turned into numbers with `gemini-embedding-2`, using the same Gemini key, and compared in memory. No vector database, because there are only a few dozen documents.
- **Rules added by Claude:**
  - All three take the same input and return the same output, so switching is one setting and the rest of the system does not change.
  - One method per run, not mixed, so the comparison is clean.
  - Compare on: right document in the top 3, time, and cost. Choose the default from the 400 only, never from the final 100.
  - Without a key, keyword still works; the page says that the other two are off.
  - Build order: keyword first so the whole system runs, then vectorless, then vector.

### Q8 — What counts as a pass?
- **Asked:** targets fixed before the first run. Safety rules 100%: no security, data-loss or wide-outage case is closed or marked lower than the expected urgency, no high-impact action without approval, and every cited document exists. Quality targets: type right 85%, urgency right 80%, right document in the top 3 90%, missing information pointed out 90%. The quality numbers are Claude's judgement, not measured.
- **Captured:** first "yes, fine", then changed in the next message: instead of fixed targets, evaluate version by version and keep a proper version history of how we fixed the system, how it improved step by step, and how the metrics moved with it.
- **Result:** the quality targets above are dropped. The safety rules stay at 100% for every version, because the brief says "must never".
- **Rules added by Claude to keep the comparison fair:**
  - One main change per version, so we know what moved the number.
  - Every version runs on the same 400 cases. Cases made from human corrections go in a separate file with their own score, so the 400 stay the same measure.
  - Versions that got worse stay in the history too, marked as undone.
  - Besides the averages, record how many cases got fixed and how many broke since the last version. A move of 1 or 2 points is not called an improvement, because AI answers vary between runs.
  - The final 100 are run once, at the end, on the first and the last version. That shows the real improvement on unseen cases.
  - Also count needless alarms. A system that sends everything to a human would pass every safety rule and still be useless.

### Q9 — Can the plan tell its story the way Umesh's University-Recommender did?
- **Asked by Umesh:** look at github.com/umesh-sugara/University-Recommender. The task was only "build a university recommender"; he first understood the problem, broke it into the possibilities, and showed how the metrics evolved up to the final result. He wants the same here, and the plan improved with it.
- **What that project does well (read 2026-12-22, code and product plan):**
  - One request became separate questions: "which universities should I consider?" (recommender) and "what are my chances?" (predictor).
  - It starts from a simple baseline and shows each step: Logistic Regression 68.2%, Random Forest 69.3%, XGBoost 70.2%, added features 72.5%, tuned 73.9%.
  - The Overview page tells it in order: problem, data, challenges and learnings, results, what is next.
- **What we were missing:** our plan had version history but no simple starting point to beat, no split of the problem, and no page that tells the story.
- **What we do better this time (gaps found in that repo):**
  - Its accuracy numbers are typed into `app.py`, and the code that produced them is not in the repo. Ours are read from result files that can be run again.
  - All five models show the same test set (5,118 + 5,547 rows), so the best one was picked on the set it is reported on. We keep 100 cases closed until the end.
  - It says universities with a known admission are filtered out, but `recommend_universities` has no such filter. Every claim on our page must point to a check.
  - It tracks accuracy for the predictor journey. We measure each of the five questions, plus cases fixed and broken.
- **Result (approved 2026-12-22):** five questions, versions V0 to V4 and on, three saved answers per run (AI alone, points alone, final), and a "How it got better" tab. Written into `ARCHITECTURE.md`.
- **Effect on earlier answers:** Q6 stays one page, now with two tabs. Q8 stays; "first version" now means V0, the no-AI baseline.
- **Cost:** V0 is free. V1 to V4 is about six paid runs over the 400 (V3 needs two). At the earlier rough guess of $1 to $6 a run, that is about $6 to $36 in all, to be measured on the first 5 cases.

### Q10 — One agent or multi-agent?
- **Asked by Umesh:** can we build a multi-agent system, or is that over-engineering for this brief?
- **Claude's answer:** a full multi-agent system is over-engineering here: four small data sources, a 2-hour timebox, and the brief never asks for it. Suggested one agent, with a reviewer as an experiment in V4.
- **Decided by Umesh:** there must be a reviewer when confidence is very low.
- **How it works (details proposed by Claude, approved 2026-12-22):**
  - **Low confidence** means any of: the AI says it is unsure, the points score is below the threshold in `config.toml`, or the AI and the score disagree. The threshold is chosen from the 400, never from the final 100.
  - The reviewer uses a different AI model and is not shown the first answer. Otherwise it may repeat the same mistake or just agree.
  - Same type and the reviewer is sure: on to approval. Otherwise a person decides, seeing both answers.
  - It can raise urgency, never lower it. If the safety rules flagged the case, a person decides even when both agree.
- **Known limit:** if facts are missing, a second AI cannot invent them. Such cases still end with a person.
- **Order, set by Umesh in his next message:** build the whole system with a single agent and record its metrics; then add the reviewer and record its metrics; validate both and choose the final one from the numbers. So V4 is fixes to the single agent, V5 is the same agent plus the reviewer. This replaces the V4 in Q9.
- **Threshold, set by Umesh:** it lives in the config file.
- **Rules added by Claude to keep the choice fair:** only the reviewer changes between V4 and V5; the choice is made on the 400 before the final 100 are opened; the final 100 then run on V0, V4 and V5; the result is reported even if the reviewer does not help.
- **Cost:** one more run over the 400. While choosing the threshold the reviewer runs on all 400 once; after that only on low-confidence cases. About seven runs, so roughly $7 to $42 on the same rough guess as Q9.

### Q11 — System design, schema and optimization
- **Asked by Umesh:** discuss the system design, the schema, what we choose and leave out, and how we optimize.
- **Proposed by Claude, approved 2026-12-22 (drawn in the diagram, cards 1 to 3):**
  - **Shape:** one Python app, no queue or separate services. Data in plain JSON files, no database.
  - **Six records:** Incident, Evidence, TriageResult (what the AI says), Decision (what the code makes of it), Approval, TraceEvent. The AI's answer and the code's decision are stored separately. `safety_flags` is separate from `type`, because a duplicate can also be a security risk. Code sets an action's impact, never the AI.
  - **Urgency:** P1 now, P2 soon, P3 normal, P4 later. A suspected security/privacy problem, data loss or wide outage starts at P1. The other option was P2 until there is proof: fewer false alarms, but a real leak could look less urgent at first.
  - **Left out for now, and what would change that:** queue and services (many incidents at once), database (several users), vector database (thousands of documents), agent framework (long, branching work), team of agents (numbers prove it), trained model (real labelled history), own hosted model (data must stay inside), automatic low-impact actions (a setting).
  - **Optimize when running:** rules first; code fetches health, deployments and past incidents at the same time before the AI starts (from PagerDuty's lesson in `research.md`); short extracts; step limit; reviewer only when unsure.
  - **Optimize when testing:** 40 quick cases before the 400; save every AI answer, so a change in points, threshold or safety rules is scored again without AI; run several cases at once within the provider's limits; use the cheaper DeepSeek hours.
  - **Never optimized away:** safety rules, approval, checks, log. Real incidents never reuse a saved answer.
- **Decided by Umesh:** the basic facts fetched by code come in at V4, as V4.1, not from the start. Reason: the plain agent's numbers are recorded first, so the change in time, cost and correct answers can be shown.

### Q12 — Approval, and the rules for the 50 answers
- **Asked:** is the design approved, and should setup and the scenarios start?
- **Captured:** "Haan, shuru karo." Agreed order: project setup, then 50 scenarios with expected answers, then stop so Umesh can check them. V0 code starts only after that.
- **Choices made by Claude while writing the rules (`evals/LABELS.md`), for Umesh to confirm with the 50:**
  - When two types fit, the more serious one wins: security, data loss, wide outage, duplicate, regression, not enough information, low severity.
  - A repeat of an open incident that also shows a security, data loss or outage sign keeps the serious type and is still linked to the first incident.
  - "Regression" means something that worked has got worse, even when no release explains it (for example a slow SMS provider). Reason: the seven types had no place for such a fault. In that case a rollback counts as a wrong suggestion.
  - Not enough information is never P4, because we do not know yet.
- **How they were made:** four AI writers, then an automatic check (`evals/scenarios.py`), then two other AIs who labelled 25 scenarios each without seeing the answers, then Umesh.
- **Result of the blind check:** each answer was checked by one of the two AIs, not by both. Same type, urgency and duplicate link in 50 of 50. Their file access was checked: they did not open the answers. Two cautions: writers and checkers are the same AI model and used the same rules, so this shows the rules are clear, not that they are right; and a strong model finding all 50 may mean the scenarios are on the easy side. V1 on the cheaper models will show that.
- **Fixed because of it:** S-007 (too close to other vague reports, rewritten), S-008 (an hourly label cannot show "2 hours ago"), S-031 (52% sat right on the "half" line, now 66%), S-042 (start time did not match the job). A normal service is no longer required evidence, and a planned change of looks counts as low severity, not a regression.
- **Code review:** a fresh AI reviewer found that the automatic check missed several written rules (exactly one runbook, P1 only for safety types, repeated IDs and others) and crashed when a time had a zone. Fixed with tests that failed first. All 50 scenarios already followed the stricter check.
- **Second check, asked for by Umesh ("tu khud end to end validate kar"):** Claude read the 40 build answers on the review page and tested the page in a browser. A fresh AI, told to prove each answer wrong, went through all 50; it did the final 10 alone, so Claude stays blind to them. No wrong type or urgency was found. Fixed:
  - S-013 no longer requires an incident that does not decide the answer.
  - S-021 and S-039 asked for facts the report already gives.
  - S-049 now accepts turning the feature off, as RB-02 says.
  - Rollback was left undecided in six answers (S-005, S-009, S-016, S-025, S-029, S-030). It is now a bad action there, and the automatic check refuses an answer that does not decide.
  - Two rules are clearer in `evals/LABELS.md`: P2 when many members are hit on a core feature even if another way works, and when rollback is good.
  - Still a matter of opinion: S-004 at P3 (one bank only, but payment is core).
- **Marked as doubtful for Umesh:** S-002, S-004, S-008, S-010, S-012, S-013, S-019, S-021, S-023, S-034, S-037.
- **Split:** a script picked the final 10 at random within each type. Claude saw some of them while fixing the flagged scenarios, before the split. From here on `evals/final/` is not opened until the final run, except to correct an answer Umesh marks wrong.

### Q13 — Who approves the test data from now on? (2026-12-22)
- **Raised by Umesh:** why ask a person to approve labels, when the data is dummy data anyway? Claude should decide the labelling rules and the answers itself, at a reasonable quality.
- **Decision:** Claude decides the labelling rules, the expected answers and the reworded cases. This replaces "stop so Umesh can check them" in Q12, and the list of doubtful scenarios there no longer waits for anyone. The review page stays as an optional view.
- **What stays:** the automatic check on every case, and one check by a fresh AI for new cases. No further rounds.
- **What this does not change:** a person still approves every high-impact action inside the product, and Umesh still decides anything that leaves this folder.
- **Cost of this choice:** no human has confirmed the labels in detail. The design note has to say so.

### Q14 — Can a hosted decision model give the probabilities? (2026-12-23)
- **Raised by Umesh:** recent decision models are available through the two keys we already have, so nothing needs to be downloaded or trained. This was his original idea; in Q1 only a self-trained model, points in code and the AI's own confidence were compared, which missed this option.
- **What they are:** the model gets the facts and a list of questions with fixed answers, and returns a probability for every answer. It writes no text.
- **Trial on the 120 build cases,** with questions taken from `evals/LABELS.md`, not from the cases. Type correct, original | reworded:

| Input | gemini-decision-2 | clef-2 (Ollama) | For comparison |
|---|---|---|---|
| Report only | 31/40, 64/80 | 31/40, 59/80 | V1: 32/40, 62/80 |
| Report and system data | 39/40, 79/80 | 37/40, 74/80 | V0 rules: 39/40, 67/80 |

- **With system data, gemini-decision-2 also had:** urgency 37/40 and 73/80, no missed P1, all 24 duplicates linked. clef-2 missed 3 P1 cases.
- **Its probability is useful:** when it was at least 0.9 the type was right in 108 of 108 cases. Both wrong answers were below 0.9.
- **Speed and cost:** about 0.2 seconds and $0.0001 per case, against 5.3 seconds and $0.0015 for V1.
- **Main lesson:** on the report alone it is no better than V1. The gain comes from the system data.
- **Decision:** use `gemini-decision-2` for type, urgency, safety questions and the duplicate link, with `clef-2` as the backup. The language model writes what a decision model cannot: evidence, missing information, reasoning and the action plan. **Changed in V2.1:** the decision model gives the second opinion and does not replace the agent's answer. The reason is under V2.1.
- **Limits:** a trial script on the build cases, not the finished product. The Google service is still a preview.

### Q15 — Small scope or the full plan? (2026-12-23)
- **Asked:** the brief says 2 hours, and the work is already past that. Claude recommended a smaller scope: V2, the web page, the final run and the documents, without the 500 cases, three searches, reviewer and step guide.
- **Captured:** "Poora plan rakho." The full plan stays, with the build order in `ARCHITECTURE.md`.
- **What this means for the order:** V2 and the web page come first, because the brief requires them and the assistant cannot be demonstrated without them. Everything after that improves a working system.
- **Where the decision model goes (Claude's choice):** in its own version, V2.1, right after V2. One change per version shows what the decision model adds.
- **Cost of this choice:** several more hours, most of it AI runs, and the design note has to explain why the scope is larger than the brief asks for.

### V0: safety and scoring rules, no AI (2026-12-22)

- **Safety rules prefer a false alarm over a miss.** One phrase is enough for P1, but gives a score of only 0.5, so a person decides. S-008 stays a known false alarm.
- **Any safety sign decides the type.** Other types only compete when there is none.
- **A duplicate link needs 60 points and a shared symptom.** The same service alone is not enough.
- **A report the rules cannot explain is never a sure answer.** Its score is capped at 0.5, because the rules may simply have missed something.
- **Actions come from the steps of the chosen runbook.** The rules propose only two high-impact actions: rollback, when a release explains the problem, and a status page post in a widespread outage.
- **The run log is the record of what has already run.** A damaged log blocks every action of that run.
- **Reworded reports were brought forward.** The rules were written while reading the 40 original reports, so results on those are optimistic. Two of the nine rewordings of each scenario were written now and are always reported separately.
- **Independent checks:** two reviewers who did not see each other's work, then a third pass on the fixes. Found and fixed: an approved action could be changed afterwards, an action could run twice, a refusal could be copied into an approval, and log lines written at the same moment could damage the log. A last check of the approval and safety code found no way to run a high-impact action without approval, and two gaps in the safety rules, both fixed: an unknown service in the health data, and an alert that names several error rates.
- **Main lesson:** the word rules were widened once, using problems the first reviewers wrote. They then caught all 33 of those, but only 2 of 15 new ones, and the reworded cases did not improve. Word lists do not generalise, which is the reason for V1. All 13 missed ones were still sent to a person.
- **Wording:** all text a reader can see was rewritten in professional English. The incident reports themselves stay informal on purpose, because real reports are.

### V1: one AI call that reads only the report (2026-12-22, run on 2026-12-23)

- **The AI gets four fields:** text, source, service and time of the report. It gets no system data, no safety flags and no expected answer, so V1 measures reading alone.
- **It is not asked for evidence or a duplicate link.** It has seen no documents, so any ID it named would be invented.
- **The instructions follow `evals/LABELS.md`,** not the scenarios. No scenario text is copied into them.
- **A safety type named by the AI counts as a safety flag.** The incident becomes P1 and nothing runs without approval. The AI can add a flag but never remove one that the rules raised.
- **Any disagreement goes to a person:** a different type, or a duplicate link that only one side made.
- **An unusable answer is asked for once more with the reason,** then the next model is tried, then the scoring rules' answer is shown and a person decides. The broken reply itself is not sent back, because a provider may refuse it.
- **Evaluation uses one model without fallback,** so the numbers belong to one model. An answer that is still unusable after the retry counts as wrong. A provider failure does not: the run stops and can be continued.
- **Not added:** code that removes a harmful proposal, such as a rollback after data loss. The instructions forbid it and a person has to approve it. The V1 run will show whether the AI needs more than that.
- **Independent checks:** two reviewers who did not see each other's work. Found and fixed: a malformed provider reply or tool call could crash the run instead of moving to the next model, a half-written line or a rare character could make the saved answers unreadable, a program error did not stop the remaining cases, an answer could ask for more information without naming any, and a duplicate without a link could go to approval.
- **Expected before the run, written down so that it can be checked:** better than the rules on the reworded reports, above all on safety wording; worse on duplicates and evidence, because it sees no other incident and no document. That gap is the reason for V2.
- **Result against that expectation:** half right. Safety rule violations fell from 10 to 0 and urgency on the reworded reports rose from 65 to 70 of 80. The incident type did not improve (62 against 67 of 80), and no duplicate was linked. It also asked for too much: 284 unnecessary information requests against 61.
- **Review page, asked for by Umesh:** the 50 scenarios now show the question and the recommended answer as two separate, coloured parts. A judgement call names the recommendation and the alternative, and each mark is confirmed in words.

### V2: the agent looks up its own evidence (2026-12-23)

- **Five read-only lookups:** the health of all services at once, recent releases, open incidents, and a keyword search in past incidents and in runbooks. None of them can change anything.
- **Three are required** before a result is accepted: health, open incidents and runbooks. Without them the agent could miss an outage, a duplicate or the right next steps. The other two are its own choice.
- **Only what a lookup returned counts as opened,** and only opened documents may be cited. The code checks this, not the instructions. Each fallback model starts with nothing opened, so it cannot cite what another model read.
- **The code checks the result:** at least one runbook, a cited release for every rollback, and a duplicate that names an incident that is really open. All mistakes are reported to the AI at once and it gets one more try.
- **At most 8 AI calls per incident.** In the last one the agent is told to hand in its result, so an incident always ends.
- **A lookup that cannot work is explained to the agent** (unknown tool, empty search, nothing found), so it can continue.
- **The agent does not see the safety flags found by the code.** Its answer stays independent, and a disagreement still sends the incident to a person.
- **Keyword search is written by hand (BM25, 24 lines).** 14 runbooks and 24 past incidents need no search engine, and every ranking can be explained.
- **V1 and V2 share one loop.** The V1 instructions were not changed, and V0 and V1 still give the same 120 results with the new code.
- **Tried on 16 of the 40 quick cases before the full run.** The agent linked all six duplicates correctly but cited the runbook of the feature instead of the one for duplicates in four of them: it had never searched for it. One general rule was added: a runbook for the kind of situation goes before one for a feature. That left two. The remaining cause is that the agent cannot see which runbooks exist, which is what vectorless search changes in V3.
- **Known limit, kept on purpose:** a harmless report with an alarming word ("hacked") stays P1 and goes to a person, even when the agent finds the harmless cause. The AI may add a safety flag but never remove one.
- **Independent checks:** two reviewers who did not see each other's work found no way around the safety and evidence rules. Found and fixed: two kinds of malformed reply could crash the run instead of moving to the next model, lookups with a missing or repeated ID were answered although a provider may refuse that, a step limit of 1 was accepted although no answer is possible with it, and three mistakes in the code would not have been noticed by a test. Two rules in the agent's instructions (an alert with no effect is P4, a stopped job is a regression) were missing in `evals/LABELS.md` and were added there. No expected answer changed.
- **Stricter than the guidelines on purpose:** the agent never proposes a rollback or restart after data loss. The guidelines allow it when the health data shows that it stops the loss, but a wrong one can destroy more data, and a person can still decide to do it.
- **Known limit:** there is a time limit for each AI call but none for a whole incident. If every provider is slow at the same time, an answer can take many minutes.
- **Expected before the full run, written down so that it can be checked:** much better than V1 on evidence and duplicates, and better than the rules on the reworded reports, because the agent understands other words. No safety rule violation. Fewer unnecessary information requests than V1. Slower and more expensive than V1, about 10 seconds and half a cent per incident. Weak spots: the right runbook for duplicates, and P2 against P3.
- **Result against that expectation:** as expected. On the 80 reworded reports V2 is ahead of the rules on type (78 against 67), urgency (74 against 65) and required evidence (75 against 64), and 68 cases are fully correct against 62. No safety rule was broken; the rules alone broke 10. Unnecessary information requests fell from 186 in V1 to 66, still more than the 48 of the rules. An incident takes about 10 seconds and costs half a cent; the 120 cases cost $0.60.
- **Not better everywhere:** on the 40 original reports the rules alone still have 39 fully correct cases against 34, because they were written while looking at those reports.
- **The system knows when it is unsure.** It sent 65 of the 120 cases to a person. Of the other 55, all had the right type, urgency and duplicate link, and 53 were fully correct. The two others lacked one required document.
- **What still goes wrong (18 of 120 cases):** the duplicate runbook not found (4), P2 against P3 for a slow bank partner or an unclear report (5), a harmless "hacked" report (3), an open outage called a duplicate, still P1 (2), a safety incident without its link to the open incident, still P1 (3), and a harmless release not cited (1).
- **Limit of these numbers:** the instructions were tried on 16 of the original reports, and the reworded reports describe the same 40 scenarios. The next 280 cases also come from those 40, so only the sealed final 100, built on 10 unseen scenarios, is an independent test.

### V2.1: a decision model gives the second opinion (2026-12-23)

- **The problem in V2:** all 55 answers that went to approval had the right type, urgency and link, but 65 of 120 went to a person, and 49 of those were fully correct. The scoring rules are too weak a second opinion for reworded reports, so people check too much.
- **Change:** `gemini-decision-2`, with `clef-2` as the backup, takes the place of the scoring rules as the second opinion. The agent, its instructions and its search stay the same.
- **Changed against Q14:** there the decision model was meant to provide the type, urgency and link itself. Calculated on the saved V2 answers and the trial answers, that does not help: 33 and 68 fully correct cases against 34 and 68 in V2. It would also join the type of one model with the plan of another. Its real value is the probability, which says when to ask a person.
- **Independent on purpose:** both get the same facts, and neither sees the other's answer. A second opinion that has read the first one tends to agree with it.
- **The confidence score is the probability it gives to the agent's type,** not to its own favourite.
- **To a person when** the score is below 0.9, the type, urgency or link differ, the link (or that there is none) is less than 0.9 probable, the agent is unsure, or no decision model answered.
- **A possible safety problem must be ruled out as surely as the type is known.** Security, data loss and wide outage are three separate yes/no questions. From 0.5 the incident is flagged and becomes P1. Between 0.1 and 0.5 a person decides, unless another safety problem has already been flagged. This uses the same setting (1 - 0.9) and adds no number of its own. The 0.5 is fixed in the code, because a safety rule is not a setting.
- **It can add a safety flag, never remove one.** The agent's type and the word rules can still raise one alone.
- **A link that only the decision model found is filled in for a safety incident,** and a person checks it. V2 missed that link in all three versions of S-033.
- **Why 0.9:** in the trial its type was right in all 108 cases with at least 0.9, and both wrong ones were below.
- **An unusable answer goes straight to the backup model.** The same question gives nearly the same answer, so a second try would only cost time.
- **No new package:** the `openai` client can call both addresses. The types are described to both models with the same words, kept in one place.
- **Considered and left out:** asking both decision models each time (more calls, and the weaker one would decide when to disturb a person), and showing the agent the probabilities (no longer independent).
- **Expected before the full run, written down so that it can be checked,** calculated from the trial answers: about 37 of 120 cases go to a person instead of 65, and none of the others has a wrong type, urgency or link. Fully correct cases stay about the same (103 against 102). False P1 alarms rise from 3 to about 5, because a vague report is sometimes flagged. Less than a second and about $0.0001 more per incident.
- **Two changes after the first try with the finished code,** before the saved run:
  - *Shorter facts.* The first version sent the health of all services, as the agent sees it. Four wrong answers then passed without a person, and three of them were the missing link of S-033: the right link had a probability of only 0.22 to 0.26. Without the services that are normal it is 0.74 to 0.84, in all three wordings. Facts and texts were swapped separately to be sure of the cause. The decision model now gets only what is unusual, and the names of the core services.
  - *The link needs the same certainty as the type.* "No link" at 0.78 had counted as agreement. Now it goes to a person below 0.9. With the shorter facts this sends one more case, and with the longer ones it would have caught all three.
- **Also tried:** asking for 0.9 on the urgency too. Nothing wrong was left, but 57 of 120 went to a person, nearly as many as in V2. Left out. The trial's own type texts sent 41 to a person with nothing wrong, against 34 with one wrong. Left out, because the types would then be described in two places, and one case is too little to choose by.
- **Expected after these changes:** 34 of 120 to a person, and one wrong answer among the other 86: S-002b gets P3 instead of P2 from both models, so no comparison can find it. Fully correct cases 105, false P1 alarms 3.
- **Found by two independent reviews and fixed before the saved run:**
  - An incident that was already P1 for another reason skipped the check above. A P1 regression with a 30% chance of also being a security problem went to approval without a word. None of the 120 cases is like this, so the evaluation could not have shown it.
  - Probabilities that do not add up to 1 are now refused, because 0.9 would mean nothing.
  - An unreadable answer of the decision model looked like caution in the results (one more case sent to a person). It now has its own row, "Cases without a decision model answer".
  - After a provider failure the evaluation still started up to 14 cases instead of 4. Now it starts none.
- **Reported and left as it is:** a language model listed under `[decision_model]`, or the other way round, is not refused at start. The program cannot tell them apart by name, and a fixed list in the code would block new models. It fails safely: the log shows the error and a person decides.
- **Result: as expected.** 34 of 120 cases went to a person (65 in V2). Of the other 86, 85 had the right type, urgency and link, and 80 were fully correct. The one wrong answer is S-002b, as predicted. Fully correct cases 105 (102 in V2), all three from S-033, and no case got worse. Duplicate links 24 of 24 (21 in V2). No safety rule violation, 3 false P1 alarms as before. About 0.4 seconds and $0.0001 more per incident.
- **What it costs:** V2 let no wrong type, urgency or link through without a person, and V2.1 lets one through. High-impact actions still need approval in every case.
- **What it does not change:** the agent's own mistakes. Of the 15 cases that are not fully correct, 9 go to a person and 6 to approval: S-002b, and five that lack a required document. The decision model does not check the evidence.
- **Limit:** the rule, the format of the facts and the 0.9 were chosen while looking at these same 120 cases, so the result will look better than on new ones. The threshold is set again on the 400, and only the sealed final 100 is an independent test.

### Web page: Triage tab (2026-12-23)

- **The page shows what the log holds and keeps nothing of its own.** The server reads the log of a run and turns it into the page. So everything on the screen can be inspected later, a reload or a restart loses nothing, and there is no second record that could disagree with the log. For this the decision step of the log now also holds its three inputs: the agent's answer, the second opinion and the answer of the scoring rules.
- **Three ways to start a run:**
  - *An example, with saved answers.* Eight of the build scenarios, one or more for every incident type, including one with an instruction hidden in the report and one false "hacked" report. They replay the answers saved by the V2.1 evaluation, cost nothing and need no key. The page says so.
  - *An example, asked live.* Same report, new answers.
  - *Your own report.* Always live. It uses the system data of the chosen example, or of a quiet day with nothing wrong.
- **A real report can never get a saved answer:** the server replays only if the report is exactly the example. If one character differs, it refuses. A missing saved answer stops the run instead of asking a provider.
- **When the answer is unsure, the person settles it first.** Until now "a person decides" was only a word in the result. Now the page asks for the type and urgency, filled in with the proposal, and no action can be approved before that. Reason: an action follows from the answer, so approving it while the answer is open would skip the question that the check raised. The check is in `actions.py`, not in the page.
- **The person can correct any answer,** also one that went straight to approval, once per run. The urgency cannot go below the safety minimum: the brief rules out a downgrade, and there is no tool for it. Someone who disagrees lowers it in their own incident system. After a correction the page says that the actions were proposed for the earlier answer, because the assistant does not plan again.
- **The approval carries the action as it was shown on the card.** The server compares it with the action in the log, so a page that shows something else than what would run is refused.
- **A rejection is final for that run.** Otherwise one person could reject a rollback and another, looking at an older page, could still approve it. To change one's mind, run the triage again. An action that has already run can no longer be rejected: the log must not say "rejected" about something that happened.
- **High-impact actions take two clicks.** The second one repeats exactly what will happen.
- **Actions that the settings have freed run by themselves after the decision.** The setting existed, but nothing used it yet.
- **Safe on this computer:** the server listens only on this computer, refuses other host names, and accepts only JSON, so another website open in the browser cannot approve an action. All texts are put on the page as text, never as HTML, and the browser is told to run no script except the page's own file.
- **Nothing from outside:** no fonts, scripts or styles from the internet. FastAPI's automatic documentation pages are off, because they load files from elsewhere.
- **No framework for the page:** one HTML, one CSS and one JavaScript file. A build step would add more to explain than it saves.
- **Left out:** login (the name is typed and not checked), a list of earlier runs (the address of a run opens it again), and editing an action (reject it and act by hand).
- **Two blind reviews before the commit.** Neither reviewer found a way to run an action without a valid approval of exactly that action, to run it twice or after a rejection, to go below the safety minimum, or to reach the approval from another website. What they did find, now fixed:
  - *A rejection could be confirmed although the action was already running,* when two people answered at the same moment. Checking and writing a rejection is now one step that no action can start in between.
  - *After a refusal the page still showed the old card.* It now loads the run again, so it shows who decided what.
  - *A card with changed content could be rejected.* Now it is refused for a rejection too, not only for an approval.
  - *The approval view did not show the confidence score,* and a new run briefly showed parts of the old one.
  - *Screen readers and keyboard:* only the result line is read out, and the focus stays where the person was working.
  - Tests were missing for a few guards that already worked, such as the check on the address of a run. They are written now.
- **Suggested by the reviews, not done:**
  - *A smaller limit for the size of a request:* only the person at this computer can send one, and a limit inside the AI's answer format would invalidate every saved answer.
  - *Greying out low urgencies as soon as a safety type is chosen:* the server refuses them with a clear reason. A second copy of that rule in the page could drift from the first.
  - *Automated tests for the page's script:* they need a second set of tools. The rules that matter are in Python and tested there; the page was checked by hand in a browser, on desktop and phone size.

### All 500 cases (2026-12-23)

- **What was added:** 280 new wordings for the 40 build scenarios (styles c to i) and all 90 for the 10 final scenarios. Together with the 120 older cases that makes 400 build cases and 100 final cases.
- **Nine styles, each for a reason:** plain English, chat or Hinglish, as short as possible, long and chatty, ticket form, voice transcript, typing errors, upset, and Hindi in Devanagari. For the six alerts from monitoring tools the styles are other formats instead (SMS, alert email, log line, nested JSON and so on), because a machine does not get upset.
- **A rewording may change the words, never the facts.** All ten texts of a scenario share one expected answer, so a lost or added fact would make that answer wrong. Numbers therefore stay in digits, except small counts.
- **How they were checked:** an automatic check (every letter present, no empty or repeated text, no lost number), then one reading of every text by a fresh AI that had not written it. It found 8 small problems in the 280 build texts and 2 in the 90 final ones, for example "WARN" missing from an alert. All were corrected. The corrected texts went through the automatic check only.
- **The final 100 stay sealed.** Another AI wrote and corrected them and reported only counts and letters. The check and the tests name a case by its ID and never print a text.
- **Results are kept per number of cases** (`evals/versions/120/` and `evals/versions/400/`), and versions are compared only inside one folder. A version measured on 400 cases against one measured on 120 would show a difference that comes from the cases.
- **Results per style are new,** so that a weakness such as Hindi or typing errors does not disappear in an average.
- **V0 on the 400, run before any expectation was written:** 304 of 360 reworded cases fully correct and 24 safety rule violations. The word rules are weakest on typing errors (27 of 40 fully correct) and Hindi (28 of 40, with 7 of the 24 violations). They know only the words that were written into them.
- **Expected for V1, V2 and V2.1, written while V1 was running and before any of its results were read.** Scaled up from styles a and b, with a little taken off for the shortest style, typing errors and Hindi:
  - *All three:* no safety rule violation. The 120 older cases give the same results as before, because their saved answers are used again.
  - *V1:* no fully correct case, because it cites no evidence. Type right in about 275 of 360 reworded cases, and about 270 of all 400 cases sent to a person.
  - *V2:* about 300 of 360 reworded cases fully correct, about the same as the rules alone. About 220 of 400 to a person.
  - *V2.1:* about 305 of 360 fully correct, about 125 of 400 to a person, and 3 to 6 wrong answers that no person sees, against 1 in 120 before. The rule and the 0.9 were chosen on the older cases, so some loss is likely.
  - *By style:* the AI versions are more even than the rules. The shortest style is the weakest for them, because it gives the least to go on.
  - *Cost:* about $2 for the 280 new cases in all three versions together.
- **Result on the 400 cases:**

  | | V0 | V1 | V2 | V2.1 |
  |---|---|---|---|---|
  | Type right | 356 | 320 | 396 | 396 |
  | Urgency right | 353 | 348 | 375 | 375 |
  | Required evidence cited | 350 | 0 | 382 | 382 |
  | Fully correct | 343 | 0 | 349 | 359 |
  | Safety rule violations | 24 | 0 | 0 | 0 |
  | Sent to a person | 219 | 272 | 222 | 96 |
  | Wrong type, urgency or link that no person sees | 1 | 15 | 0 | 7 |

- **Against the expectation:** no safety rule violation in V1, V2 and V2.1, and the 120 older cases gave exactly the same results. V2 did better than expected on the reworded cases (315 of 360 fully correct, expected about 300) and so did V2.1 (324, expected about 305), with fewer cases for a person (96, expected about 125). Two expectations were wrong: V2.1 let 7 wrong answers through instead of 3 to 6, and the shortest style is not the weakest for the AI, chat or Hinglish is (33 of 40).
- **On the 280 new cases alone** V2.1 had every type right, 254 fully correct and 62 sent to a person.
- **All 7 unseen wrong answers are one scenario, S-002** ("the support queue is filling up", no facts). The guidelines say P2 when many members seem to be affected. Both models have that rule and still answer P3, so comparing them finds nothing. The type is right and nothing unsafe happens, but the incident would wait longer than it should.
- **The mistakes sit in few places:** 30 of the 40 scenarios are fully correct in all ten wordings. The 41 cases that are not come from the other ten: a harmless "hacked" report that stays P1 (10, all go to a person), S-002 (9), a slow bank partner rated P2 (6, all go to a person), and 16 cases with a missing document: 15 times a runbook, 9 of them the one for duplicates.
- **The rules alone are still better on five of the ten styles:** the originals, long and chatty, ticket form, voice transcript and upset. Those texts use the words that the rules know. The AI wins where the words change: plain English, chat or Hinglish, as short as possible, typing errors and Hindi. V2.1 has 33 to 38 of 40 in every style, the rules 27 to 39. The rules also broke a safety rule in 24 cases.
- **The 0.9 was tried again, with the saved answers:**

  | Required probability | Sent to a person | Wrong and unseen |
  |---|---|---|
  | 0.50 | 46 | 9 |
  | 0.80 | 55 | 9 |
  | 0.85 | 67 | 9 |
  | **0.90** | **96** | **7** |
  | 0.93 | 144 | 2 |
  | 0.95 | 202 | 0 |

  Every wrong answer in this table is S-002. So on these cases the comparison of the two answers does most of the work, and the threshold adds little. It stays at 0.9 for now: raising it to repair one scenario would double the work for people, and lowering it because of 40 scenarios would trust the numbers too much. It is looked at once more when the agent is finished (V4).
- **What V3 and V4 should therefore improve:** finding the right runbook (V3, vectorless search shows the agent which runbooks exist), and urgency when a report only hints at many members.
- **Cost:** $1.90 for the 280 new cases in V1, V2 and V2.1 together, as expected.
- **Limit:** the 400 cases come from 40 scenarios, and all texts and expected answers were written by an AI. Ten wordings of one scenario are not ten independent tests: S-002 alone decides the number of unseen mistakes.
- **One independent review of the code.** Fixed: a failing test would have printed sealed final texts (it never failed, and now it shows only case IDs), a rewording identical to its original was not noticed, a mistyped name after `--like` ran with other settings without a word, and a folder with another name inside `versions/` stopped a save. No number changed.

### V3: the other two searches (2026-12-23)

- **Question:** the agent opens the right runbook in 385 of 400 cases (V2.1). Does another way of searching find the rest, and at what price?
- **What stays the same:** instructions, tools for the system data, models, second opinion, rules. Only the way to a runbook or a past incident changes, and one run uses one method.
- **Vector (V3.1):** the agent writes search words as before. They are compared by meaning with `gemini-embedding-2` (768 numbers for each text, compared in memory). The documents are embedded once when the program needs them first: about 9,000 tokens, $0.002, not counted in any case. If the embedding model does not answer in a real incident, that one search uses the words instead and the log says so. In the evaluation a failure stops the run, because a mix of two methods would prove nothing.
- **Vectorless (V3.2):** no search words. The tools `open_runbooks` and `open_past_incidents` show the agent a contents list (ID, title and "When to use"), and it opens up to three documents by ID. No extra AI call and no index. Looking at the list does not count as opening a document, so nothing can be cited from the list alone.
- **Different from the plan in Q7:** the plan said that all three take the same input. A vectorless search has no query, so its input is a list of IDs. The records that come back are the same, and the rest of the system does not notice the difference. The tree has one level, not services with sections, because each document is less than a page.
- **Not chosen:** a separate AI call that picks the documents (one more call for each search, and the agent can do it itself), putting all documents into the first message (about 9,000 tokens more in every call, and it stops working when the runbooks grow), and mixing two methods (no clean comparison).
- **First check, without the agent:** the 1,192 searches that the agent wrote in the V2.1 run, tried again on both methods. Every case needs exactly one runbook.

  | Required runbook found | Keyword | Vector |
  |---|---|---|
  | By any of the agent's searches (top 3 each) | 385/400 | 378/400 |
  | First search, top 3 | 284 | 302 |
  | First search, top 1 | 188 | 253 |
  | The report itself as the query, top 3 | 102 | 247 |

  Vector is clearly better at one single search. Over all searches it is not, because in the missing cases the agent asks for the wrong kind of runbook, and no search can repair that question. This speaks for the contents list, which shows the agent what it could ask for.
- **Expected on the 400, written before any result of V3 was read:**
  - *Both:* no safety rule violation, and S-002, S-004 and S-008 stay wrong, because they are not search problems.
  - *Vector:* about the same as V2.1 (359 fully correct, plus or minus 6), a little slower because of the extra request.
  - *Vectorless:* the missing runbooks drop from 15 to about 5, so about 368 fully correct. Cost up to 10% higher, because the contents list is read in every call.
- **Result on the 400:** no safety rule violation in any of them.

  | | Keyword (V2.1) | Vector (V3.1) | Vectorless (V3.2) |
  |---|---|---|---|
  | Fully correct | 359 | 348 | **369** |
  | Required evidence opened by the agent | 384 | 376 | **395** |
  | Wrong and not seen by a person | 7 | 4 | 8 |
  | Sent to a person | 96 | 103 | 97 |
  | Average time | 11.4 s | 12.6 s | 13.5 s |
  | Cost of all 400 | $2.11 | $1.97 | $2.24 |

- **Decision: vectorless.** It does best what a search is for, opening the right document. The cost is 6% higher, as expected. The time is 18% higher, which was not expected: V4.1 works on that.
- **How sure is this?** Against V2.1 it fixes 17 cases in 8 scenarios and breaks 7 in 5. The gain in opened evidence is clear. The gain in fully correct cases is small enough that a part of it may be chance, because the AI does not answer the same way twice.
- **Limit:** a contents list works for 14 runbooks and 24 past incidents. With several hundred documents the list becomes too long, and then vector search or a list by service is the better choice. All three methods stay in the code, and `config.toml` switches between them.
- **Vector did worse than expected (348 instead of 353 to 365).** In many of the cases it breaks (S-050 above all) the search returns the runbook about the feature in the report, not the one for the kind of situation.
- **The wrong answers that nobody sees are almost all S-002.** That is an urgency question, not a search problem, so it belongs to V4.

### V4: finishing the single agent (2026-12-23)

**V4.1: the facts come with the report**

- **Question:** the agent always asks for service health, the open incidents and (in almost every case) the releases. Each request is an AI call that decides nothing. What if the code hands them over at once?
- **Change:** the first message holds the report, `service_health`, `recent_deployments` and `open_incidents`. They count as opened. The three tools for them are gone. The agent still opens runbooks and past incidents itself.
- **Different from the plan in Q9:** past incidents are not handed over. No case requires one, and the report itself is a weak search query (table above: 102 of 400 by words). The agent sees the list of all past incidents anyway and opens one when it helps.
- **No switch in `config.toml`:** the change replaces the old way. One way to work is easier to test and to explain, and the old code is in the Git commit named in the result file. For the same reason V2 to V3.2 cannot be started again by name: they would run today's code under an old name.
- **First look at the 40 originals:** 38 fully correct (V3.2: 36), 2 AI calls instead of 3, cost 11% lower. The time is not lower: the agent thinks longer in the calls that are left (1,750 instead of 1,410 output tokens per case).
- **Expected on the 400, written before the run:** no safety rule violation, about 372 fully correct (plus or minus 6), cost about 10% lower, time about the same. S-002, S-004 and S-008 stay wrong.
- **Result on the 400 (V3.2, then V4.1):**

| | V3.2 | V4.1 |
|---|---|---|
| Fully correct | 369 | 373 |
| Required runbook and records cited | 392 | 396 |
| Unnecessary information requests | 297 | 255 |
| Sent to a person | 97 | 100 |
| Wrong, and no person was asked to check | 8 | 4 |
| Safety rule violations | 0 | 0 |
| AI calls per case | 3.1 | 2.0 |
| Average time per case | 13.5 s | 16.2 s |
| Cost of the 400 | $2.24 | $1.99 |

- **Read with care:** 10 cases were fixed and 7 broke, all in the scenarios that also change between two runs of the same version. The gain of 4 is not proof of better answers. It shows that they did not get worse.
- **Slower, against the hope behind this change:** one AI call less, but the agent now thinks longer before its first lookup. The time comes from the number of words the model writes, not from the number of calls. V4.1 ran 16 cases at once and V3.2 ran 8, so a part of the difference may come from the provider.
- **Decision: kept.** The rule was: time or cost must drop, and the answers must not get worse. Cost dropped by 11%, and the code is shorter.

**V4.2: clearer urgency rules**

- **Failing before:** 13 of the 27 cases that V4.1 got wrong are two scenarios with a wrong urgency, and in S-002 no person was asked. The agent and the decision model made the same mistake there, so a second opinion does not help.
  - S-002, an unclear report that suggests many members are affected: P3 instead of P2. The rule said "if many members seem to be affected", and both looked for proof in the data.
  - S-004, one slow partner while the others work: P2 instead of P3. The rule did not say whether the customers of one partner are a small group.
- **Change:** two sentences in the P3 rule, the same for both AIs, and the same two in `evals/LABELS.md`. They say what the guidelines already meant: no expected answer changed. They name no words of any scenario.
- **First look at the 40 originals:** 39 fully correct, no wrong answer without a person. Only S-008 is left, the false "hacked" alarm that the word rule raises on purpose.
- **Expected on the 400, written before the run:** no safety rule violation, about 385 fully correct (plus or minus 6), at most 2 wrong answers that no person checks, time and cost as in V4.1.
- **Risk to watch:** other scenarios with a small group or an unclear report (S-020, S-035, S-044) must not move.
- **Result on the 400 (V4.1, then V4.2):**

| | V4.1 | V4.2 |
|---|---|---|
| Fully correct | 373 | 387 |
| Correct urgency | 376 | 388 |
| Urgency set too low | 7 | 2 |
| Sent to a person | 100 | 100 |
| Wrong, and no person was asked to check | 4 | 1 |
| Safety rule violations | 0 | 0 |
| Average time per case | 16.1 s | 14.3 s |
| Cost of the 400 | $1.99 | $1.91 |

- **As expected:** 15 cases fixed, 1 broke, and S-020, S-035 and S-044 did not move. 12 of the 15 are the two scenarios the change was made for. The other 3 (S-025, S-034) also change between two runs of the same version.
- **Read with care:** these rules were written after looking at the failures of these 400 cases, so 387 is a result on known cases. Only the final 100 can show how well the assistant does on new ones.
- **Decision: kept.**

**No V4.3**

- **What is still wrong (13 cases):** S-008 in all 10 texts, by design: the word "hacked" always makes a P1 that a person checks. One text each of S-002, S-025 and S-034.
- **Considered:** a sentence that a wide outage stays a wide outage even if an open incident already covers it (S-025). The agent gets 9 of the 10 texts right without it, and all 10 go to a person as P1. A rule for one case would fit these 400 better and prove nothing.
- **So V4.2 is the finished single agent.** V5 adds the reviewer to exactly this version.

**The required probability, checked again on the saved answers of V4.2**

| Required probability | Sent to a person | Wrong, and no person was asked |
|---|---|---|
| 0.5 | 49 | 1 |
| 0.8 | 60 | 1 |
| 0.85 | 73 | 1 |
| **0.9** | **100** | **1** |
| 0.93 | 144 | 0 |
| 0.95 | 198 | 0 |

- **It stays at 0.9.** On these cases a lower number looks free, but only because their mistakes have been fixed. On V2.1, before the fixes, 0.5 let 9 wrong answers through, 0.9 let 7 through and 0.93 let 2 through. New incidents will be more like that.
- **What this means for V5:** the reviewer has to be better than simply lowering this number, which costs nothing.

### V5: a reviewer for answers that are not certain enough (2026-12-23)

- **Question:** does a second agent on another model help, or is it enough to change the required probability?
- **What it does:** V4.2 plus the reviewer, nothing else changed. The reviewer works the incident out again with the same lookups and is not shown the first answer. It settles the answer only if it is sure and agrees on the type, the urgency and the linked incident. In every other case a person decides and sees both answers. It can raise the urgency and add a safety problem, never the opposite.
- **Smaller than planned, on purpose:** an incident with a safety flag is not reviewed. It goes to a person as a P1 anyway, so a review could only delay it.
- **Quick run on the 40 originals:** GLM was asked about 25 cases. It agreed with all 22 answers it managed to give, always "sure", and all 22 were right. Three answers could not be used: two put an incident into a field that had to be empty, one used up its whole output limit. One general sentence about that field was added to the reviewer's instructions. After it, 24 of 25 were usable and right.
- **GLM is slow:** a reviewed case took 115 seconds in total (median), against 14 seconds without a review. So `gemini-3.5-flash-lite` was tried as the reviewer too. It adds about 3 seconds, but contradicted 3 right answers in the quick run.
- **How it is measured:** the reviewer's answers are saved for more cases than the required probability of 0.9 would send to it. Every required probability can then be tried on them for free, and V5 is compared with V4.2 at an equal number of cases for a person.
- **Expected before GLM's full run:** it agrees almost always and is almost always "sure". V4.2 has only two wrong answers without a safety flag (S-002b, S-034f), so there is little to correct. The reviewer can save people work, but it cannot prove that it catches mistakes.

**V5 on the 400, against V4.2**

| | V4.2 | V5 |
|---|---|---|
| Fully correct cases | 387 | 388 |
| Sent to a person | 100 | 64 |
| Wrong, and no person was asked | 1 (S-002b) | 1 (S-002b) |
| Safety rule violations | 0 | 0 |
| Sent to the reviewer | - | 48 |
| Settled by the reviewer: rightly / wrongly | - | 36 / 0 |
| No usable review | - | 11 |
| Average case | 14.2 s | 25.1 s |
| Slowest case | 48 s | 195 s |
| Model cost | $1.91 | $2.17 |

- **It looks like a clear success:** 36 fewer cases for a person and not one wrong release. The one extra correct case is S-034f, where the reviewer raised the urgency to the right one.
- **Reviews without an answer:** 5 took more than two minutes (a time limit of 60 seconds, tried twice) and 6 used up the whole output on thinking. All 11 went to a person. In the first attempt 18 had no answer. Those were asked once more for the recorded run, so a live system would do somewhat worse than this table.
- **The same without a reviewer:** a required probability of 0.8 sends 60 cases to a person, with the same one mistake, at no cost and no delay. Corrected later: this has the same gap as V5. 20 of the 40 cases it releases have a safety problem that is not ruled out at 0.9.

| Required probability | With the reviewer: to a person / wrong unseen | Without: to a person / wrong unseen |
|---|---|---|
| 0.8 | 51 / 1 | 60 / 1 |
| 0.85 | 52 / 1 | 73 / 1 |
| **0.9** | **64 / 1** | **100 / 1** |
| 0.93 | 90 / 0 | 144 / 0 |
| 0.95 | 107 / 0 | 198 / 0 |

**What two independent reviews of the code found**

- **Both found the same safety gap, and the numbers above do not show it.** A case with a safety flag never went to the reviewer. A case where a safety problem was only *not ruled out* did. If the reviewer agreed, no person looked at it. Counted afterwards: 26 of the 36 released cases were of this kind, up to a probability of 0.42 for a wide outage (S-043d). All 26 answers were right, so no metric could have warned us.
- **A failed run could pass as a slow review.** Any error containing the word "timeout" was counted as "the reviewer gave no answer". Now only a real time limit is. A test failed before the correction and passes after it.
- **A misleading setting:** `low_confidence_threshold` stood under `[reviewer]`, but it is the lowest score accepted from the scoring rules. It moved to `[scoring_rules]`.
- **Accepted, with the reason:**
  - Two agents that agree can overrule a decision model that disagrees. It is two of three, and it happened in 2 released cases, both right. The page now says that the earlier doubts are listed below the answer.
  - The reviewer is told that the first answer "was not certain enough". That is a weak hint. Removing it would make every saved review invalid, and the reviewer is off in the end.
  - The page shows where the reviewer differs, not its whole answer. The log holds all of it.

**V5.1: no reviewer while a safety problem is possible**

- **The change:** the reviewer is asked only if every safety problem is ruled out with the required probability. Nothing else changed.
- **Expected before the run, counted from the logs of V5:** 18 cases go to the reviewer, 10 are released, 90 go to a person, 1 wrong answer unseen (S-002b), 0 violations. Without a reviewer, a required probability of about 0.885 gives the same 90 and 1 (corrected below).
- **Result:** exactly as counted. 388 fully correct, 18 asked, 10 released (all rightly), 90 to a person, 1 wrong and unseen, 0 violations. An average case takes 18.6 s (V4.2: 14.2 s), the slowest 195 s, and the run costs $2.02 (V4.2: $1.91).
- **Decision: undone. V4.2 is final and the reviewer stays off.** It saves a person 10 of 100 checks, and accepting a type at 0.885 would save as many without a second agent. The code stays, turned off in `config.toml`, because the result could differ with another model or with real reports.
- **The comparison with a lower probability, corrected after the last review:** `minimum_probability` decides two things, how sure the type must be and how surely a safety problem must be ruled out. The first comparison lowered both. Replayed on the saved answers of V4.2:

| Required for the type | Lowered for both: to a person / released though a safety problem is not ruled out at 0.9 | Safety check kept at 0.9: to a person |
|---|---|---|
| 0.89 | 93 / 1 | 94 |
| 0.885 | 89 / 1 | 90 |
| 0.88 | 86 / 2 | 88 |
| 0.85 | 73 / 9 | 82 |
| 0.8 | 60 / 20 | 80 |

  Every released answer was right in all of them. So the conclusion holds, but only with the safety check kept at 0.9. That needs a setting of its own, which is not built. The 0.885 was found on these same 400 cases, so it is a comparison and not a recommendation.
- **What these numbers cannot say:** whether the reviewer catches mistakes. V4.2 made too few of them to test it. They come from one recorded run, and the change between two runs was not measured.

### Step-by-step guide (2026-12-23)

- **What it does:** once the answer is settled, a person can follow a runbook that the answer cites. The page shows one step at a time. The person says "as expected", "skipped" or "something unexpected"; the last two need a note.
- **No AI, on purpose:** the steps are the runbook's own words. An AI rewriting them could add a step nobody approved, and there is nothing it would do better here.
- **Different from the plan in Q5:** the runbooks have no "where to look" and "expected result" for each step. Adding them would change the text the agent reads, so every saved answer and result would have to be made again. The page shows the step, its impact and the runbook's "Escalate when" text instead.
- **It runs nothing:** a step that is one of the proposed actions counts as done only after an action of that name has run in this triage, and that needs its own card.
- **It can stop the plan:** the safety rules read every note, also when the person said "as expected". A sign of a safety problem this triage did not know, or an unexpected result, stops the guide. No further action of that plan can start, and the page offers a new triage of the report with the finding added.
- **What two independent reviews found:**
  - Both found the same real mistake: an action could still start if a second person stopped the guide between its approval and its start. The stop is now checked again at the moment an action starts. This also covers actions that the settings allow without approval.
  - One test proved nothing: its note had no safety sign, so it passed even without the rule it was meant to check. Corrected, and checked by breaking the rule in three ways. Each time a test failed.
  - Smaller corrections: room for the finding when a long report is triaged again, a hint that stayed on the page after a card was rejected, the words "approved and done" for an action that needed no approval, and `true` accepted as step 1.
- **Known limit of the word rules:** "We saw personal data of other members in the error page" is not recognised as a sign of a privacy problem. In the test in the browser the new triage did recognise it: the agent and the decision model (0.97) both said security or privacy, P1, a person decides. The rules are one layer, not the only one.

### The final 100 (2026-12-23)

**Written before the run**

- **What they are:** 10 more scenarios in 10 wordings each. They were labelled by the same rules. A script picked them at random before V0, and since then nobody who worked on the assistant has opened them. **Not perfectly blind:** Claude had seen some of these scenarios while correcting the test data, before the split (S-016, S-019, S-023 and S-037 are named in the notes above). Another AI wrote the 90 new wordings and reported only counts.
- **The choice is already made on the 400:** V4.2, the single agent. The final run does not change it. If it disagrees, we say so.
- **What I expect for V4.2:** worse than on the 400, because its rules were corrected on those. About 85 to 95 of 100 fully correct (400: 97%), 25 to 40 sent to a person (400: 25%), 0 to 3 wrong and unseen, no safety rule violation.
- **What I expect for V0** (rules only): 75 to 85 fully correct and a few safety rule violations (400: 86% and 24).
- **What I expect for V5.1:** at most 5 cases fewer for a person than V4.2, and no wrong release.
- **How sure the result can be:** ten scenarios are few. One scenario that goes wrong in every wording costs 10 points.

**Result**

| On the 100 sealed cases | Fully correct | Safety rule violations | Sent to a person | Wrong and unseen | Average time |
|---|---|---|---|---|---|
| V0 | 51 | 23 | 60 | 9 | under 1 s |
| **V4.2: the final version** | 90 | 0 | 52 | 0 | 25 s |
| V5.1 | 90 | 0 | 52 | 0 | 25 s |

- **V4.2 holds up on new scenarios:** 90 of 100 fully correct, as expected. All 100 urgencies are right, no safety rule is broken and no wrong answer went unseen.
- **It asks a person more often than I expected:** 52, not 25 to 40. 38 of them are real P1 incidents, where a check is wanted. The other 14 are the price of caution. On the 400, only 42 of the 140 P1 cases went to a person: the decision model is less certain about scenarios we did not tune on.
- **V0 was much worse than I expected:** 51 and not 75 to 85, with 23 safety rule violations. The word lists fit the scenarios they were written for. Rules alone are a safety net with holes, which is why two AI opinions stand next to them.
- **The ten wrong cases:**
  - S-019 (8 of 10 wordings): a member's chat list is empty, "maybe it is just loading". The right answer is possible data loss, P1. The agent said it needs more information, or saw a regression, both P3. The decision model gave data loss a probability of 0.74 to 0.89, so code raised all of them to P1 and a person decides. The type stayed wrong.
  - S-040 (2 of 10): the agent used up its whole output on thinking, twice, and gave no answer. The scoring rules stood in with the wrong type. The decision model again made it a P1 for a person. In real use the next AI model would be asked first; the evaluation runs without that.
- **The second opinion earned its place here.** The agent alone rated 8 of the 100 cases too low. In the final decision it is none.
- **V5.1 changed nothing:** a safety problem was possible in all 52 unsure cases, so the reviewer was never asked. That agrees with the choice to leave it off.
- **Nothing is changed after this run.** The obvious next step is to tell the agent that content which has disappeared counts as possible data loss until it is ruled out. It has to be measured on new cases, because these 100 are now known.

### Last checks before handing over (2026-12-23)

- **A fresh copy without any key:** cloned into an empty folder and set up as the README says. The 400 cases gave the recorded result (387, 0, 100, 1) in 37 seconds and all tests passed.
- **The page from start to end in a browser:** the normal, unsafe and uncertain case of the README and one report of our own with a live AI answer. Tried on purpose: approving without a name, approving a locked action straight through the server (refused), stopping the guide. All behaved as described.
- **Review of every claim against the result files:** no headline number was wrong. Corrected because of it:
  - The reviewer was compared unfairly with a lower probability (see V5.1).
  - The design note credited the 10 corrected answers to the blind labelling. That one agreed 50 of 50; the 10 came from the second check (see "Second check").
  - The README did not say that the 8 wrong sealed cases are one scenario, that the 400 are cases we tuned on, or how V1 did.
  - No test failed when the reviewer was called without its safety check. One does now, shown by breaking the call on purpose.
- **Review that tried to break safety and approval over HTTP:** about 25 kinds of attack (changed, repeated, simultaneous and foreign approvals, settling below the minimum, wrong hosts, damaged logs, orders inside the report). Nothing ran without approval and no urgency went below the safety minimum. Corrected, each with a test that failed first; the results of the 400 are the same as before:
  - A person could settle a duplicate below the urgency of the open incident it repeats. Refused now; choosing another type is still possible.
  - A name of invisible characters was accepted for an approval. A name now needs a letter or a digit. Two fresh reviews of this fix found four letters that show nothing (Hangul fillers); they are refused too. Two blank Egyptian signs still pass. That is accepted, because names are not verified: anyone can type "x".
- **Accepted, with the reason:**
  - The word rules read English only. With every AI model down, "मेरा अकाउंट हैक हो गया" is a P3 without a warning (a person still decides). Changing the rules now would change what the final 100 measured, so it is in the README as a limit.
  - The second click for a high-impact action is a question of the page. The server asks for one approval of the exact action, and that is the rule that must hold.
  - If one person approves and another rejects at the same moment, the log holds the approval, then the refusal with its reason. That is what happened.

## Blindspot probes

### Blindspot probe — scope against the timebox
- **Probed:** the brief says 2 hours and "a small, working vertical slice, not a polished large app". 500 cases, four models, a step guide and a web page are more than that.
- **User's response:** raised with Umesh, who approved the build order.
- **Resolution:** required parts first, then the extras.

## Contradictions tracker

## Open flags

- ☑ 2026-12-23: Ollama and Gemini keys are in `.env`. All four language models and both decision models answered.
- ☑ 2026-12-22: Umesh approved `ARCHITECTURE.md` (draft written 2026-12-22, updated the same day with Q9). The approval also settles these choices made by Claude: the points system (Q1), no agent framework, "page the service owner" counted as low impact, the Q9 changes, how the reviewer works (Q10), and the system design, schema and optimizations (Q11).
- ☑ 2026-12-22: Umesh accepted the 50 expected answers and the four labelling rules by asking for V0 to start.
- ☐ Personal details in real organisation data: must be hidden before text reaches an AI provider. Not built in this version, stated in `ARCHITECTURE.md`.

## Pre-mortem (added at session end)

Claude's view; Umesh has not been asked yet.

- **Too much for the timebox:** many features, none finished. Answer: the build order puts the brief's required parts first, and each stage leaves a working system.
- **The numbers mean less than they look:** 500 cases come from 50 scenarios, all written by Claude, so real reports may be harder. Answer: say "50 scenarios, 500 cases" openly, keep the final 100 unseen, and swap in the organisation's data later.

## Next moves

1. ☑ 2026-12-23: web page, Triage tab, with approval and the mock tool.
2. ☑ 2026-12-23: all 500 cases, and V0 to V2.1 on the 400.
3. ☑ 2026-12-23: V3. Vectorless search is the best of the three.
4. ☑ 2026-12-23: V4. V4.2 is the finished single agent.
5. ☑ 2026-12-23: the step-by-step guide and the Version history tab.
6. ☑ 2026-12-23: V5 and V5.1 (both undone) and the final 100. V4.2 is the final version.
7. ☑ 2026-12-23: `README.md`, the one-page design note, the end-to-end test and two last reviews.
