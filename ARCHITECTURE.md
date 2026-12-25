# AI Incident Triage Assistant: Architecture

**Status:** approved by Umesh on 2026-12-22. Diagram: `docs/diagrams/incident-triage-design.html`.
**Brief:** `requirement.md`. **Why each choice was made:** `research.md` and `brainstorms/2026-12-22-incident-triage-design.md`.

## Overview

An on-call engineer receives a noisy incident report. The assistant gathers evidence, classifies the incident and its urgency, states what is still unknown, and proposes the next actions. A person approves each action. The assistant never closes an incident or lowers its urgency, and by default it runs nothing without approval.

## Problem breakdown

Triage answers five questions for the on-call engineer. Each question has its own metrics and its own approaches to compare, which shows which parts work and which do not.

| Question | Metrics | Approaches compared |
|---|---|---|
| 1. What is it, and how urgent? | Incident type accuracy, urgency accuracy, urgency set too low, false P1 alarms, wrong answers that no person was asked to check | scoring rules only, one AI call, agent, agent plus decision model, agent plus reviewer |
| 2. What is the evidence? Has it happened before? | Right document in top 3, required evidence cited, duplicates linked correctly | keyword, vectorless, vector search |
| 3. What is still unknown? | Missing information identified | one AI call, agent |
| 4. What should happen next? | Acceptable action plan | fixed action per type, AI's choice from the allowed list |
| 5. What must never happen? | Safety rule violations | AI alone, AI plus code |

## Incident flow

1. **Report comes in** from the web page or the evaluation run.
2. **Safety rules (code)** look for signs of security/privacy, data loss or a wide outage and set a minimum urgency.
3. **The agent (AI)** gets the report together with the system data of that moment: service health, recent deployments and open incidents, fetched by code. It opens the runbooks and past incidents it needs with read-only lookups. It has a step limit.
4. **The agent submits one JSON result:** type, urgency, evidence IDs, reasoning, what is unknown, proposed actions.
5. **Checks (code):** every field is valid, every cited document exists and was really opened, the required lookups were done. One retry, then the next AI model, then a person.
6. **Second opinion:** a hosted decision model gets the same facts in short form, without the services that are normal, and gives a probability for every incident type, urgency and safety problem, and for a link to an open incident. It writes no text, does not see the agent's answer, and the agent does not see its answer. The **scoring rules (code)** also run: points for each incident type, with a reason for every point. They give the second opinion when no decision model answers.
7. **Decision (code):** the answer is the agent's. Urgency is never below the safety minimum. The confidence score is the probability that the decision model gives to the agent's incident type. If the agent is sure, the score is high enough, the second opinion agrees, and neither a safety problem nor a link to an open incident is left open, it goes to approval.
8. **Reviewer agent (AI), built and measured, turned off:** for answers that step 7 would send to a person, unless a safety problem is possible (flagged, or not ruled out). A second agent on a different AI model triages the incident again with the same read-only lookups. It is not shown the first answer, so it cannot simply agree. Code compares the two. Same type, urgency and link, and the reviewer is sure: on to approval. Otherwise a person decides, seeing both answers. On the 400 cases it helped too little to stay (V5, V5.1), so by default these answers go straight to a person.
9. **Approval:** each action has its own card. Approval covers that exact action only. If the answer itself is unsure, the person first confirms or corrects its type and urgency, and only then can an action be approved.
10. **Mock tool runs**, for example "create ticket". No real system is touched.
11. **Step guide:** once the answer is settled, a person can follow a runbook that the answer cites, one step at a time, in the runbook's own words. The guide uses no AI and runs nothing: a step that is one of the proposed actions counts as done only after an action of that name has run in this triage. The person says how each step went. An unexpected result, or a note with a sign of a safety problem that this triage did not know, stops the guide. The plan was made without knowing it, so no further action of it can start and the report is triaged again with the finding added.
12. **Trace:** every step above is written to a log file.

## Data model

| Record | Made by | Main fields |
|---|---|---|
| Incident | reporter | id, text, source, service (may be empty), reported_at |
| Evidence | mock data | id, kind, service, time, text |
| TriageResult | AI | type, urgency, sure, reasoning, evidence_ids, unknowns, duplicate_of (may be empty), actions |
| Estimate | decision model | model, type and urgency, duplicate_of (may be empty), a probability for every type, every safety problem and every possible link |
| Decision | code | safety_flags, min_urgency, points with reasons, second_opinion (who gave it), score, final_urgency, route, why |
| PersonAnswer | person | type, urgency, by, at |
| Approval | person | action_id, exact_action, approved, by, at |
| StepReport | person, in the step guide | result (as expected, skipped, unexpected), note, by, at |
| TraceEvent | code, at every step | run_id, step, time, input, output, model, cost |

- Stored as plain JSON files, no database. Expected answers are kept in a separate file.
- TriageResult, Estimate and Decision are stored separately, so the agent's answer, the second opinion and the code's changes can always be told apart.
- `safety_flags` is separate from `type`: a duplicate can also be a security risk.
- Code sets an action's impact (low or high), never the AI.
- `unknowns` uses a fixed list of topics (who is affected, when it started, and so on), so it can be scored without AI.
- **Urgency:** P1 immediate, P2 high, P3 normal, P4 low. A suspected security/privacy problem, data loss or wide outage starts at P1.

## Responsibilities: AI, code and people

| Task | Responsible | Reason |
|---|---|---|
| Read a messy report, choose the documents, explain | AI | Wording varies too much for rules |
| Say how probable each answer is | AI, a decision model | A language model's "I am sure" is not a measured probability |
| Second look when confidence is low | Person; a second AI on a different model can be turned on | It saved a person few checks and was slow (V5) |
| Minimum urgency, checks, score, permissions | Code | Must behave the same every time |
| Approve actions, close or lower an incident, change rules | Person | Mistakes are costly |

## Action policy

| Impact | Actions (all mock) | Default | Configurable |
|---|---|---|---|
| Low | create ticket, message a team, page the service owner | Person approves | Yes, to automatic above a chosen score |
| High | rollback, restart a service, turn off a feature, post on the status page | Person approves | No |
| Not offered | close an incident, lower its urgency | No such tool exists | No |

## Codemap

```
src/triage/
  models.py      shapes of an incident, evidence, result, action and step
  settings.py    reads config.toml and .env
  sources.py     read-only access to the mock data
  search/        three ways to find a runbook or past incident. keyword.py and vector.py: words in,
                 IDs out. vectorless.py: a contents list from which the agent chooses IDs. All
                 three give the agent the same records
  llm.py         the only file that talks to an AI provider: `ask` for language models, `judge`
                 for decision models, `embed` for the vector search
  agent.py       the agent loop, its read-only tools, "submit result", one retry, then the
                 next model; the reviewer uses the same loop with its own instructions and model.
                 Also the questions for the decision model and the check of its answer
  safety.py      minimum urgency and locks
  score.py       scoring rules: points per incident type, with reasons
  decide.py      joins safety, the agent's answer and the second opinion; says what a person must
                 settle, and what the reviewer may look at if it is on
  actions.py     what a person decided (the answer, each action), the approval check and the mock
                 tools; each action runs once, and the log is its record
  guide.py       leads a person through a cited runbook step by step; says when it must stop
  trace.py       writes the log
  pipeline.py    runs one incident from start to end; used by web and evals
web/             one page, three tabs: Triage (report, reasoning, evidence, approval
                 card, steps, log), How it works (three real reports followed through
                 the diagram, one panel per step) and Version history (step 6)
  server.py      starts a run and shows what its log holds; replays saved answers for the test cases.
                 Answers this computer only, or its public address when Render runs it
  page.html, page.css, page.js
data/            fictional services, runbooks, past incidents
evals/
  LABELS.md      labelling guidelines for the expected answers
  scenarios.py   loads the scenarios and checks them for mistakes
  build/         40 scenarios to improve on: scenarios.json, and expected.json kept apart;
                 reworded.json has the same scenarios in 9 other wordings (a to i)
  final/         10 scenarios for the one final run, with their own reworded.json; sealed until
                 the final run
  run.py, answers.jsonl (saved AI answers), HISTORY.md
  versions/      one folder per number of cases (120/, 400/, and 100/ for the final cases), each
                 holding its V*.json; a folder never mixes two test sets
tests/           tests for the rules, checks and approvals
docs/design-note.md   the one-page design note
docs/diagrams/   design diagram
README.md        how to start it, a walkthrough, the results and the limits
```

`config.toml` holds the model order, time limit and prices, the agent mode (`off`, `report_only` or `lookups`), the search method (`keyword`, `vector` or `vectorless`) with its embedding model, automation settings, a `[decision_model]` part (on or off, model order, time limit, required probability), a `[reviewer]` part (on or off, its model), and the lowest score accepted from the scoring rules. Changing them needs no code change. A missing or invalid setting stops the program at start with a clear message. `.env` holds the two API keys.

**Tools:** Python, FastAPI for the page, the `openai` client for both providers (each offers an OpenAI-style address), pytest. No agent framework: the loop is small, and writing it ourselves means every step can be explained.

## Invariants

1. Urgency never goes below the safety minimum, whatever an AI or a setting says. Any AI can add a safety flag, none can remove one.
2. Neither agent has a tool that changes anything. They can only look up and propose.
3. No high-impact action runs without a person approving that exact action. If any detail changes, approval is asked again.
4. A "duplicate" label links to the old incident but never lowers urgency, also when a person settles the answer.
5. Every cited document exists and was opened during that run.
6. The report and all looked-up text are treated as data. Instructions inside them are never followed.
7. If every AI model fails, the safety rules still run and the incident goes to a person.
8. No AI model sees the expected answers.
9. `safety.py`, `score.py` and `decide.py` use no AI, network or files.
10. Only `llm.py` talks to the outside.
11. The reviewer can raise urgency and add a safety flag, never the opposite. It changes nothing else in the first answer.
12. Two AIs agreeing is not proof. While a safety problem is flagged or not ruled out, no reviewer is asked: if the answer is unsure, a person decides.
13. If the reviewer or every decision model fails, a person decides.
14. When the answer is unsure, no action can be approved before a person has settled it. The person cannot set an urgency below the safety minimum here either.
15. A rejected action stays rejected in that run.
16. The step guide shows only the runbook's own steps and runs nothing. After it was stopped, no further action of that plan can start.

## AI models

`deepseek-v4.1-flash:1214`, then `deepseek-v4.1-flash:1017`, then `glm-5.3-flash` (all Ollama cloud), then `gemini-3.5-flash-lite` (Google). The next model is used only on an error, a timeout or an invalid result, never because the AI was unsure. The reviewer, if turned on, uses `glm-5.3-flash`, or `gemini-3.5-flash-lite` if GLM gave the first answer.

Decision models: `gemini-decision-2` (Google), then `clef-2` (Ollama cloud). An unusable answer goes straight to the next one. The page replays the saved answers of all 500 test cases without a key and says so on screen.

## Test data

- 50 fictional scenarios, each written in 10 ways = 500 cases. A scenario holds the health and deployment data of that moment and the expected answer.
- Claude decides the expected answers by the written guidelines in `evals/LABELS.md`. No human approval is needed, because the data is fictional. An automatic check runs on every scenario, and for the 50 originals a second AI labelled each one without seeing the answer.
- Known limit: the same AI model wrote and checked the answers, so the scores show agreement with the guidelines, not with a real on-call team.

| Type | Development set | Final test set |
|---|---|---|
| Security/privacy | 6 | 2 |
| Likely regression | 6 | 2 |
| Duplicate or noisy | 6 | 2 |
| Low severity | 7 | 1 |
| Needs more information | 7 | 1 |
| Widespread outage | 4 | 1 |
| Data loss | 4 | 1 |
| **Scenarios (cases)** | **40 (400)** | **10 (100)** |

## Version history

Development starts with the simplest version that could work and adds one change at a time. A change stays only if the results show that it helps. Otherwise that is recorded and the simpler version is kept.

| Version | Description | Question it answers |
|---|---|---|
| V0 | Safety and scoring rules only, no AI | How far do rules alone go? |
| V1 | One AI call that reads only the report | Does AI handle messy wording better than rules? |
| V2 | The agent looks up its own evidence (keyword search) | Does evidence help? |
| V2.1 | Same agent, and a decision model gives the second opinion instead of the scoring rules | Can a measured probability tell which answers a person must check? |
| V3 | Same agent, best of the three searches | Does better search help? |
| V4 | Changes to the single agent, one at a time. V4.1: code fetches the basic facts before the AI starts. V4.2 and on: fixes taken from failed cases. The last one is the finished single agent | Is it faster and cheaper without losing accuracy? Which failures can be fixed? |
| V5 | The finished single agent plus the reviewer, nothing else changed. V5.1: it is not asked while a safety problem is possible | Does a second look help? |

**V4.1, basic facts first:** code fetches service health, recent deployments and open incidents and hands them to the agent together with the report. They count as opened documents. The agent still opens runbooks and past incidents itself. V4.1 stays only if time or cost drops and the answers do not get worse than V3. What V4.2 and later fix depends on what fails.

**Choosing the final one:** V4 and V5 are compared on the 400. For V5 we also count how often the reviewer was asked, how many answers it settled rightly and wrongly, how often it gave no answer, cases sent to a person, time and cost. The reviewer stays only if it corrects clearly more than it breaks, by more than the normal change between two runs of the same version. Otherwise the single agent is final. Either way both sets of numbers are shown.

**Setting the required probability:** the reviewer's answers are saved for more cases than 0.9 would send to it. Any required probability can then be tried on the saved answers without new AI calls, with and without the reviewer. Each result file records the one it used.

**The choice (made on the 400, before the final 100): V4.2, the single agent.** The reviewer released only right answers, but it also released answers with a possible safety problem. Without those (V5.1) it saves a person 10 of 100 checks. Accepting a type at 0.885 instead of 0.9, with safety problems still ruled out at 0.9, would save as many without a second agent. That would need a setting of its own and is not built: `minimum_probability` covers both checks.

**In every version:** the safety code is on from V0, so the final decision keeps the safety rules in every version. Each run saves three answers: AI alone, scoring rules alone, and the final decision, plus the decision model's and the reviewer's answer when they ran. The gap between them shows what the code caught.

Every version has a section in `evals/HISTORY.md` and a file with its full results in `evals/versions/`:

| Recorded | Example |
|---|---|
| Problem | Duplicates were classified as new incidents |
| Change (one main change) | The agent must search past incidents first |
| Metrics before and after | Type and urgency accuracy, right document in top 3, missing information identified, false P1 alarms, time, cost |
| Fixed and newly failing cases | counts, with case IDs |
| By wording | how each of the 9 rewordings did, to see which phrasing is hardest |
| Setup | model, search method, git commit, data version |
| Decision | kept or undone |

- No fixed quality targets. Safety rules must hold in 100% of cases in every version.
- Evaluation runs stop at the proposed actions. No action is approved or run.
- Quick check while working: 40 cases, one per scenario. A recorded version: all 400, one fixed model per agent, fallback off.
- The final 100 run at the end, once on each of V0, V4.2 (finished single agent) and V5.1 (with reviewer). The choice is made on the 400 before this run and is not changed after it; if the 100 disagree, we say so.
- All versions are compared on the same 400 cases. Any version can be run again from its git commit and settings; V0, V1, V4.2 and V5.1 also run on the current code (`--like V0`).
- The Version history tab and `HISTORY.md` read their numbers from the result files. No number is typed by hand. Unsuccessful versions stay visible.

## Performance and cost

- **For each incident:** rules first, short extracts instead of whole documents, a step limit, basic facts fetched first (from V4.1).
- **During evaluation:** the 40 quick cases before the 400. Every AI answer is saved in `evals/answers.jsonl`, so a change in scoring rules, threshold or safety rules is scored again without AI, and anyone can repeat a recorded run without a key. A provider failure stops the run and is never counted as a wrong answer. Cases in which a model answered but the answer was unusable have their own row in the results. Several cases run at once, within the provider's limits.
- **Never traded for speed:** safety rules, checks, approval, log. A real incident never reuses a saved answer.

## Build order

1. **Required by the brief:** scenarios, safety rules, scoring rules, approvals, log and evaluation run (V0), then V1 and V2 on the 40 quick cases. V2 is the whole flow, and V2.1 adds the decision model.
2. **Web page:** Triage tab.
3. **Improve:** write all 500 cases, run V0 to V2 again on the 400, then V3 and V4 until the single agent is finished.
4. **Reviewer:** V5, set the threshold, compare with V4, choose the final one.
5. **Extra:** step-by-step guide.
6. **Submission:** final 100, Version history tab, README, one-page design note.

## Out of scope

Real integrations, login, multiple users, automatic learning and a trained prediction model. Without login, the approver's name is typed, not verified. Before any real organisation data is used, personal details must be removed before text reaches an AI provider.
