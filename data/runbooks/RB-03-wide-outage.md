# RB-03 Widespread outage

## When to use

A core service is down, or several services fail together, for most members.

## Check first

- Which service failed first?
- What do the failing services share?
- Was there a release or a settings change just before?

## Steps

Each step: action | impact | what to do.

1. page_owner | low | Page the platform team and the owner of the service that failed first.
2. rollback | high | Roll back the last change if it matches the start time.
3. post_status_page | high | Post a short message on the status page.
4. look | none | Check that error rates return to normal in every affected service.

## Escalate when

Always. One person leads until every service is back to normal.
