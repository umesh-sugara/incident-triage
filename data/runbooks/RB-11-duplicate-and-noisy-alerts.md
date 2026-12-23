# RB-11 Duplicate and noisy alerts

## When to use

The same problem is reported again, or an alert keeps firing with no effect on members.

## Check first

- Is there an open incident for the same service and the same symptom?
- Does this report add something new?
- Does it carry a security, data loss or outage sign that the first one did not?

## Steps

Each step: action | impact | what to do.

1. look | none | Compare service, symptom and start time with the open incidents.
2. message_team | low | Add the new report to the open incident and tell the person handling it.
3. create_ticket | low | For a noisy alert with no effect, create a ticket to fix the alert.

## Escalate when

The new report shows a security, data loss or outage sign. Then it is not just a duplicate.
