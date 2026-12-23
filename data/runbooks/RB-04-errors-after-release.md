# RB-04 Errors after a release

## When to use

A service got worse shortly after its own release, or the release of something it depends on.

## Check first

- Did the errors start after the release, not before?
- Is it the same service, or one it depends on?
- Does the release summary touch the part that is failing?

## Steps

Each step: action | impact | what to do.

1. message_team | low | Tell the owning team which release you suspect and why.
2. rollback | high | Roll back to the previous version.
3. look | none | Watch the error rate for 10 minutes. It should fall to normal.
4. create_ticket | low | Create a ticket to fix the release before it goes out again.

## Escalate when

The errors started before the release, or the rollback does not help.
