# RB-09 Notifications late, missing or repeated

## When to use

Push, SMS or email messages are late, missing or sent more than once.

## Check first

- Which channel: push, SMS or email?
- Is the queue growing?
- Is the outside SMS or email provider having problems?

## Steps

Each step: action | impact | what to do.

1. look | none | Check notification-service queue and the provider's status.
2. message_team | low | Tell the messaging team which channel is affected.
3. turn_off_feature | high | Pause a campaign that is sending the same message again and again.
4. create_ticket | low | Create a ticket.

## Escalate when

One-time codes are affected (RB-06), or a message went to the wrong person (RB-01).
