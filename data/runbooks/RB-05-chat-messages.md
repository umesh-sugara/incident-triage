# RB-05 Chat messages late or missing

## When to use

Messages are slow, show as unsent or arrive in the wrong order.

## Check first

- Is the message queue growing?
- Are messages late, or gone? If gone, use RB-02.
- Is it one app version or all?

## Steps

Each step: action | impact | what to do.

1. look | none | Check chat-service errors and queue length.
2. restart_service | high | Restart the queue workers if the queue is stuck.
3. look | none | Send a test message between two test members.
4. create_ticket | low | Create a ticket with the queue length and times.

## Escalate when

Any message is really gone, or shown to the wrong person.
