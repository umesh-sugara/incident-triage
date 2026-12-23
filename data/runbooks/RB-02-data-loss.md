# RB-02 Possible data loss

## When to use

Members' messages, photos, profiles or payments may be missing, overwritten or deleted.

## Check first

- Is data still being lost?
- Is it missing, or only not shown?
- Did a migration, clean-up job or release run recently?

## Steps

Each step: action | impact | what to do.

1. page_owner | low | Page the owner of the service that stores the data.
2. turn_off_feature | high | Stop the job or feature that is deleting or overwriting data.
3. look | none | Compare the row count with the last backup. Do not restore yet.
4. message_team | low | Ask the platform team to keep the latest backup from being replaced.

## Escalate when

Always. Never restart, restore or roll back a data change without the service owner.
