# RB-06 Login and one-time code problems

## When to use

Members cannot log in or do not get their one-time code.

## Check first

- Do codes fail for SMS, email or both?
- Is notification-service healthy?
- Is it one phone network or all?

## Steps

Each step: action | impact | what to do.

1. look | none | Check auth-service and notification-service together.
2. message_team | low | Tell the messaging team if codes are late.
3. page_owner | low | Page the identity team if most logins fail.
4. restart_service | high | Restart auth-service only if its health is bad and the identity team agrees.

## Escalate when

Someone logged in to an account that is not theirs. Use RB-01.
