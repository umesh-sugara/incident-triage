# RB-14 Turn off a feature safely

## When to use

A feature does harm and a rollback is slow or not possible.

## Check first

- Which other features need this one?
- What will members see when it is off?

## Steps

Each step: action | impact | what to do.

1. message_team | low | Tell the owning team before turning it off.
2. turn_off_feature | high | Turn the feature off for everyone.
3. look | none | Check that the harm has stopped and nothing else broke.
4. create_ticket | low | Create a ticket to fix it and turn it on again.

## Escalate when

The feature is login, payments or chat as a whole.
