# RB-08 Photo upload and display problems

## When to use

Photos do not upload, load slowly or show a grey box.

## Check first

- Upload, display or both?
- One file type or all?
- Is storage nearly full?

## Steps

Each step: action | impact | what to do.

1. look | none | Check photo-service health and storage space.
2. message_team | low | Tell the member team the file type and app version.
3. restart_service | high | Restart the image workers if they are stuck.
4. create_ticket | low | Create a ticket with an example photo ID.

## Escalate when

A private photo is visible to others (RB-01) or photos are gone (RB-02).
