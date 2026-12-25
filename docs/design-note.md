# Design note: AI Incident Triage Assistant

**User and problem.** An on-call engineer gets noisy reports: duplicates, three-word complaints, regressions, and sometimes a real leak or outage. The costly mistakes are a serious incident treated as a small one, and a wrong action taken quickly. So the assistant prepares a decision and a person makes it. **Priorities:** never play down a safety problem, say when it is unsure, show the evidence, and only then save time.

| Task | Done by | Why |
|---|---|---|
| Read a messy report, pick documents, explain, plan | AI agent | Wording varies too much for rules |
| Say how probable each answer is | Decision model, which does not see the agent's answer | "I am sure" from a language model is not a measurement |
| Lowest urgency, checks, permissions, log | Code | Must be the same every time |
| Confirm or correct unsure answers, approve actions | Person | Mistakes are costly |

**Flow.** Safety rules → agent with read-only lookups → checks (every cited document must have been opened) → decision model → code decides: ready for approval, or a person confirms or corrects it first → approval of one exact action → mock tool → log.

**Safety.** Rules, agent and decision model can each raise the alarm, and none can lower it. No tool closes or downgrades an incident. By default a person approves every action; a high-impact action needs a person whatever the settings say. An approval counts once, and only for the unchanged action. Text in a report is data, never an instruction. If every model fails, the rules still run and a person decides.

**Evaluation.** 50 fictional scenarios in 10 wordings each. Each version changed one thing and stayed only if the numbers were better. 100 cases from ten scenarios were set apart and run once per version at the end. They are the fairer test, though the AI that built this had worked on at least four of the ten before.

| Result | Fully correct | Safety rule violations | Sent to a person | Wrong and unseen |
|---|---|---|---|---|
| 100 final cases, rules only | 51 | 23 | 60 | 9 |
| **100 final cases, final version** | **90** | **0** | **52** | **0** |
| 400 build cases, final version (improved on these) | 387 (97%) | 0 | 100 (25%) | 1 |

The 10 final cases that are not fully correct have a wrong type; all went to a person as P1. The price of this caution: half of the final cases need a person (38 of the 52 are real P1 incidents). A case takes 14 to 25 seconds on average.

**Search.** The agent sees a list of all runbooks and past incidents and opens the ones it chooses (vectorless). With the same models and cases, this got 369 of the 400 build cases fully correct, against 359 with keyword search and 348 with vector search.

**Built, measured, not used.** Keyword and vector search, as above. A second agent as reviewer cut the checks by a person from 100 to 64 of 400, but in 26 of the 36 cases it released a safety problem was possible. With that closed it saved only 10.

**Weak AI output that was found and corrected**

- *Test data:* a second AI agreed with all 50 expected answers. Another, told to prove each one wrong, found 10 to correct (none in type or urgency).
- *Two models wrong in the same way:* an unclear rule was the cause. Two sentences fixed 12 cases.
- *A test that proved nothing:* it passed even without the rule it checks. Found by breaking the code on purpose.

**Limits.** AI wrote and labelled the test data, so the scores show agreement with written guidelines, not with a real team. Personal details are not removed before text goes to a provider. There is no login. The work went well beyond the two-hour timebox: the core came first; the 500 cases, the search comparison, the reviewer and a step-by-step guide are extras.

**Next.** Treat content that has disappeared as possible data loss, and measure it on new cases; real, anonymised incidents labelled by the on-call team; removal of personal details; one real ticket system behind the same approval.
