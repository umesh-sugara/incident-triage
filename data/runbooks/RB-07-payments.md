# RB-07 Payment and subscription problems

## When to use

Payments fail, members are charged twice, or a paid plan does not start.

## Check first

- Was money taken?
- Is the bank partner reporting a problem?
- How many members in the last hour?

## Steps

Each step: action | impact | what to do.

1. look | none | Check payment-service errors and the partner's status.
2. message_team | low | Send the payments team the payment IDs, never card numbers.
3. turn_off_feature | high | Turn off the failing payment method if members are being charged twice.
4. create_ticket | low | Create a ticket for refunds.

## Escalate when

Payment records are missing (RB-02) or card details are visible (RB-01).
