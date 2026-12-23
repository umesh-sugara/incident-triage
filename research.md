# Prior-art research (2026-12-22)

Goal: learn from similar systems before deciding our design. We reuse ideas and credit them; we write our own code.

Limits of this research: READMEs, two design records and one policy file were read, plus excerpts of the blog posts. No third-party code was run, so every number below is the author's own claim. No copy of this exact assessment was found in the searches tried; that does not prove none exists.

## Closest open-source projects

| Project | License | Why it matters to us |
|---|---|---|
| [zxclop/AI-Developer-Test-Assignment](https://github.com/zxclop/AI-Developer-Test-Assignment) | none stated | A test assignment with nearly the same shape: evidence, policy check, human approval, audit trail. A report that cites evidence that does not exist is rejected, gets one repair, then the run fails. |
| [brigghouse/alert-triage-llm](https://github.com/brigghouse/alert-triage-llm) | MIT | Rules set a minimum severity; the model can raise it, never lower it. Any bad model output falls back to the rules. Keyword retrieval chosen over embeddings for a small knowledge base. |
| [ameshram/agentic-alert-triage](https://github.com/ameshram/agentic-alert-triage) | MIT | "The model reasons, a policy decides." The policy is one small pure function that can be unit-tested. States openly that mock-model scores are near-perfect by construction. |
| [JumpMasters/Sentinel](https://github.com/JumpMasters/Sentinel) | Apache-2.0 | One model call over pre-gathered context, no tool loop. Citations are checked in code; invented ones are stripped and confidence is capped. Each case is run three times to measure stability. |
| [Dhayalramesh/kubesentinel-ai-ops](https://github.com/Dhayalramesh/kubesentinel-ai-ops) | none stated | Actions come from a fixed list. Missing facts fail closed. Measures results with the defences removed, which shows what the guardrails are worth. |
| [Rakesh120205/Incident-Triage-Agent](https://github.com/Rakesh120205/Incident-Triage-Agent) | MIT | Reports 12/12 on its own scenarios but 1/4 on held-out ones for the offline rules. Good warning about testing only on cases you wrote the rules for. |
| [pmok29/errand-agent](https://github.com/pmok29/errand-agent) | none stated | "The LLM proposes, code disposes." Approval applies to one exact action card; typing "yes" is not approval. |
| [aranimondal/incident-triage-agent](https://github.com/aranimondal/incident-triage-agent) | none stated | A course assignment. Severity floor, limited retries, then hand-off to manual routing. |

No stated license means we must not copy its code.

Used in our version history: KubeSentinel's idea of measuring with the defences removed. We save the AI's own answer next to the final decision, so the difference shows what the code caught.

How they handle our two trickiest cases:

- **Duplicates:** Sentinel fingerprints service + title + severity and treats a match within one hour as the same incident. None of the READMEs describes a "duplicate" that carries a new security or data-loss signal. We need to design that ourselves: link it to the old incident, but never let the duplicate label lower its urgency.
- **Missing information:** [On-Call Copilot](https://github.com/leestott/On-Call-Copilot-Multi-Agent) (MIT) has a separate missing-information field and marks unknowns as "UNKNOWN" instead of guessing.

## Lessons from companies running this for real

| Source | Lesson |
|---|---|
| [PagerDuty](https://www.pagerduty.com/eng/context-over-cleverness-building-pagerdutys-sre-agent) | Letting the model fetch data step by step was slow and its answers changed with data order. Gathering context first cut first response from over 60 s to about 10 s and steadied accuracy. |
| [Redpanda](https://www.redpanda.com/blog/read-only-on-call-ai-agent-lessons) | Model confidence is a hint, not a fact. Treat the model's draft as untrusted. Put every real side effect behind a pipeline and a person. In a 100-message CI sample, about 40 were the same nightly alert. |
| [GetStream](https://getstream.io/blog/ai-agent-production-investigation) | Every claim cites evidence. Limits live in the environment, not in the prompt. An honest "not verified" beats a confident mistake. Tests also list claims that only a wrong answer would make. |
| [Ramp](https://engineering.ramp.com/post/how-we-built-oca-our-ai-on-call-assistant) | Early versions stopped at the first plausible explanation. The top priority became avoiding confident but wrong answers. |
| [Meta](https://engineering.fb.com/2024/06/24/data-infrastructure/leveraging-ai-for-efficient-incident-response) | In backtests the real cause was in the top five suggestions 42% of the time. So we say "likely cause", never "confirmed". |
| [OWASP](https://genai.owasp.org/llm2026/llm032026-excessive-agency) | Enforce permission in code instead of asking the model whether an action is allowed. Easily reversed actions may run automatically; irreversible ones go to a human. |
| [Anthropic on evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | Combine code-based, model-based and human graders, choosing the right one for each check. |

## Decisions (to be made together)

| # | Decision | Recommendation | Status |
|---|---|---|---|
| 1 | Overall shape | Fixed workflow with one AI step was recommended | DECIDED 2026-12-22: single AI agent (see below), plus a reviewer agent only when confidence is low (grill notes, Q10) |
| 2 | Who has the final say on safety | Rules in code set the minimum; AI can only raise it | DECIDED 2026-12-22: code has the final say, control is configurable (see below) |
| 3 | Evidence search | Keyword search, no vector database | DECIDED 2026-12-22: keyword, vectorless and vector, one chosen in settings and compared on the same cases (grill notes, Q7) |
| 4 | Human approval | Approve one exact action, checked in code | DECIDED 2026-12-22: one exact action at a time, then a step-by-step guide (grill notes, Q5) |
| 5 | AI provider and offline mode | One real provider plus a clearly labelled offline mode | DECIDED 2026-12-22: DeepSeek V4.1 Flash, its earlier build, GLM 5.3 Flash (Ollama cloud), then Gemini 3.5 Flash-Lite; labelled offline mode (grill notes, Q3) |
| 6 | Evaluation | 8+ cases, some held out, safety checks must be 100% | DECIDED 2026-12-22: own data, 500 cases from 50 scenarios, 80-20 split, version-by-version history instead of fixed targets, safety rules 100% in every version (grill notes, Q2, Q4, Q8). PROPOSED: five questions and a no-AI baseline V0 (Q9) |
| 7 | Interface | Command line first, small web page only if time remains | DECIDED 2026-12-22: one small local web page; evaluation on the command line (grill notes, Q6) |

## Decision log

### Decision 1: a single AI agent (2026-12-22, chosen by Umesh)

- **Choice:** one AI agent that picks its own read-only lookups (service health, deployments, past incidents, runbooks) and then submits a structured triage report.
- **Why it fits:** different incidents need different evidence. A duplicate needs incident history, a regression needs deployment data, a security report needs the runbook. The agent follows the lead it finds.
- **Rejected:** a fixed workflow with one AI step (simpler to test, but looks at the same data every time) and a full multi-agent system (too complex for a 2-hour slice). Later the same day Umesh added one reviewer agent, used only when confidence is low. It is added after the single agent is finished and measured, and stays only if the numbers support it.
- **Known cost:** runs can take different paths, so they are slower and harder to test (PagerDuty's lesson).
- **How we contain that cost:**
  - Lookup tools are read-only. The agent can propose an action but cannot run it.
  - There is a limit on the number of steps. If it is reached, the incident goes to a human.
  - Code checks that the required sources were looked at before a report is accepted.
  - Tests check the outcome and the safety rules, not the exact path, and repeat each case.

### Decision 2: code has the final say, and control is configurable (2026-12-22, direction set by Umesh)

- **Choice:** human approval by default. A developer can switch low-risk actions (create ticket, message a team) to automatic in settings, with a minimum confidence.
- **Locked in code, not in settings:** high-impact actions always need human approval. Security/privacy, data loss and wide outage can never be auto-closed or downgraded.
- **Why:** the brief says "must never" for those cases. A setting that can switch it off, or a prompt the model can ignore, cannot guarantee that.
- **Known cost:** some false alarms, and the code only catches patterns we wrote rules for. So the agent checks for security separately, and either one raising it sends the incident to a human.

Detailed design questions and answers: `brainstorms/2026-12-22-incident-triage-design.md`
