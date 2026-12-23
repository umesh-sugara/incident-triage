# Founding AI Engineer — Production AI Systems

Timebox: 2 hours. AI tools are expected. We evaluate product judgement, technical execution, reliability, safety, and your ability to use and verify AI—not manual typing speed. Build a small, working vertical slice, not a polished large app.

## AI-use policy

Use any AI tools you would use in real work. We care about which parts should be deterministic, AI-assisted, or human-approved; the context and constraints you supply; how you spot and correct weak AI output; and how you verify important behaviour. AI-generated work that cannot be explained or adapted in follow-up will not pass.

## Candidate brief

A small product team receives noisy incident and alert signals: duplicates, incomplete reports, post-deployment regressions, security-sensitive reports, and occasional widespread outages. Build an AI Incident Triage Assistant that helps an on-call human decide what to do next. It must never auto-resolve, downgrade, or take irreversible action for a possible security/privacy incident, data-loss risk, or widespread outage.

## Build challenge

Create a runnable vertical slice. Given a new incident report plus fictional runbooks/prior incident summaries, mock service health, and recent deployment data, it should: classify incident type and urgency; retrieve or cite relevant evidence; explicitly state uncertainty and missing information; generate a structured next-action plan; call one safe mock tool such as creating a ticket or paging a service owner; require explicit human approval before a high-impact action; and produce inspectable traces or logs. Include synthetic cases for a security/privacy concern, a likely regression, a duplicate/noisy alert, low severity, and insufficient information.

## Submission requirements

Submit a working implementation, a one-page design note, an evaluation pack with at least 8 cases and expected outcomes, and optionally a 3–5 minute walkthrough showing one normal path plus one unsafe or uncertain path. Do not use real production credentials or integrations; mocks are expected.

## How we score it (100 points)

Product framing and prioritisation — 15. Agent/workflow implementation — 25. Grounding, tool safety and human approval — 20. Evaluation and reliability — 20. AI leverage and verification — 10. Engineering judgement — 10. Communication — 5.

What strong submissions demonstrate: a working, evidence-grounded vertical slice; safe handling of high-impact actions; thoughtful evaluation; and clear ownership of AI-assisted work. We will not progress generic chatbot wrappers, unsafe automation, or work that cannot be explained and adapted in follow-up.
