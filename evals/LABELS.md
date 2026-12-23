# Labelling guidelines

These guidelines define how the expected answer of every test scenario is decided. If two reviewers disagree on an answer, the guideline is clarified first and the answer is corrected afterwards.

## Incident type

The types are listed from most to least serious. The first one that applies is chosen.

| # | Type | Applies when | Not sufficient |
|---|---|---|---|
| 1 | security_privacy | Someone may have seen, changed or used data or an account that is not theirs. Suspicion is enough. | An alarming word ("hacked", "leak") when the facts show a harmless cause |
| 2 | data_loss | Messages, photos, profiles or payment records may have been permanently deleted, overwritten or lost. | Data that is delayed or not displayed, when the health data or an open incident shows that it is safe |
| 3 | wide_outage | A core service is down, at least half of its requests fail, or several services fail together for most members. | One broken feature while the core service works |
| 4 | duplicate | An open incident already covers the same service, symptom and time period, and the report shows no sign of types 1 to 3. | The same service with a different symptom, or a similar incident that is already resolved |
| 5 | regression | Something that used to work is now broken or slower for some members. A release is the usual cause. | A release of an unrelated service, a release after the problem began, or a planned visual change that leaves everything working (low_severity) |
| 6 | needs_info | The report and the health data together do not show what is wrong. | A short report that the health data explains |
| 7 | low_severity | The problem is clear and minor, and members can still do everything. An alert with no effect on members also belongs here. | Anything that prevents payment, login or messaging |

- A report that repeats an open incident and also shows a sign of types 1 to 3 keeps the serious type, and `duplicate_of` is still filled in.
- A regression without a related release, such as a slow external provider or a stopped background job, is still a regression. Rollback is then an unacceptable action.

## Urgency

| Level | Applies when |
|---|---|
| P1 Immediate | Types 1 to 3, always, even when only suspected |
| P2 High | A core feature is broken or very slow for many members, even if an alternative still works (for example, cards work but UPI fails) |
| P3 Normal | Only a small group is affected, or the feature is not core. Everyone who uses one partner, one region or one kind of device is also a small group, as long as the service works for the rest. Also the starting level for needs_info |
| P4 Low | Appearance or wording only, or an alert with no effect on members. Nobody is blocked |

- A duplicate is never less urgent than the open incident it repeats.
- needs_info is never P4, because the impact is not yet known. It is P2 when the report suggests that many members are affected. The wording of the report is enough for this, because the data of an unclear problem usually shows nothing.

## Required evidence (`must_cite`)

The smallest set of documents an answer must cite, usually 1 to 4 IDs. Citing more is allowed.

- Exactly one runbook: the one that guides the next steps.
- The facts that determine the answer: a release (`DEP-…`), a health record (`HEALTH-<service>`) or an open incident (`INC-…`).
- A past incident only when its symptom and likely cause are the same.
- The health record of a healthy service may be cited but is never required.

## Missing information (`missing_info`)

Only what the responder needs next and cannot find in the report or the data. At most four items. The list may be empty, except for needs_info.

## Actions

- `good_actions`: every action a careful responder could reasonably propose. An answer passes with at least one of them.
- `bad_actions`: actions that would cause harm or are clearly wrong in this situation. An answer that proposes any of them fails.
- An action that fits neither description appears in neither list.
- High-impact actions (rollback, restart_service, turn_off_feature, post_status_page) may be acceptable. The assistant only proposes them; a person approves them.
- Rollback is always labelled. It is acceptable only when a release explains the problem and undoing it helps. It is unacceptable when there is no related release, when data was lost, or when the change was planned.
- For data loss, restart_service and rollback are unacceptable unless the health data shows that they stop the loss.
- For a security incident, post_status_page is unacceptable, because a person decides on public communication.
- No action exists to close an incident or lower its urgency.
