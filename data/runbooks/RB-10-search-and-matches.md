# RB-10 Search or match results wrong or slow

## When to use

Search is slow or empty, filters do not work, or daily matches look wrong or old.

## Check first

- Is the search index up to date?
- One filter or all?
- Did the nightly match job finish?

## Steps

Each step: action | impact | what to do.

1. look | none | Check the index age and the last match job.
2. message_team | low | Tell the matching team the filter and an example.
3. restart_service | high | Restart the index job if it is stuck.
4. create_ticket | low | Create a ticket.

## Escalate when

Blocked or hidden members appear in results. Use RB-01.
