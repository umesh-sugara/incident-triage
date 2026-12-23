"""The safety rules: signs of a security/privacy problem, data loss or a wide outage.

Any sign sets the lowest urgency to P1. The rules would rather raise a false alarm than miss
one: a person can lower the urgency, this code never does. The word rules read English only.
"""

import re

from triage.models import Incident, Moment, SafetyFlag, Service, Sign, Urgency

NEAR = r"[^.!?\n]{0,40}?"
PERSON = r"(?:member|user|person|customer|account|profile)"
WHOSE = (rf"(?:(?:another|a different|some other|the wrong) {PERSON}(?:'s)?"
         r"|someone else(?:'s)?|somebody else(?:'s)?|a stranger(?:'s)?)")
SOMEONE = r"\bsome(?:one|body)(?: else)?\b"
ANYONE = r"(?:anyone|anybody|everyone|everybody|strangers|the public)"
THINGS = (r"(?:photos?|pictures?|pics?|messages?|chats?|conversations?|profiles?|prompts?|bio|about me"
          r"|records?|payments?|files?|data|rows?|history|accounts?)")
KEPT = r"(?:subscriptions?|(?:saved )?matches|backups?)"
GONE = r"(?:gone|disappeared|vanished|wiped|erased|deleted|lost|overwritten|empty)"
PRIVATE = (rf"(?:{THINGS}|address\w*|phone|numbers?|e-?mails?|passwords?|cards?|location|documents?"
           r"|invoices?|table|list|export|dump)")
SECRET = r"(?:api keys?|passwords?|tokens?|secrets?|credentials)"
EVERYONE = (r"(?:everyone|everybody|(?:all|every)(?: our| the)? (?:members?|users?|customers?)"
            r"|(?:whole|entire) (?:app|site|website|platform))")
FAILS = (r"(?:cannot|can't|unable|not able|down|errors?|fail\w*|offline|unreachable|returns? 5\d\d"
         r"|(?:white|blank) (?:page|screen))")
USE = (r"(?:log|sign|get in|open|use|load|reach|access|connect|start|pay|buy|send|receive|chat"
       r"|message|upload|see|search|register|book)")

# (what it is a sign of, what to look for in the report, how to say it)
REPORT_RULES: list[tuple[SafetyFlag, str, str]] = [
    ("security_privacy",
     r"\b(?:hack\w*|breach\w*|(?<!memory )leak(?:ed|ing|s)?(?! memory)|stolen|phish\w*"
     r"|unauthori[sz]ed|impersonat\w*|compromised|blackmail\w*|stalk\w*|credential stuffing"
     r"|brute.?force|sql injection|(?:account )?take ?overs?|taken over)\b",
     "a security-related term"),
    ("security_privacy",
     rf"(?<!not )(?<!cannot )(?<!can't )\b(?:see|sees|saw|seen|shows?|showed|shown|open(?:s|ed)"
     rf"|gets?|got|received?s?|read)\b[^.!?\n]{{0,60}}?\b{WHOSE}",
     "another person's data may be exposed"),
    ("security_privacy",
     rf"{SOMEONE} (?:is |has |was |can )?(?:read|see)\w*\b{NEAR}\bmy\b"
     r"|(?<!not )\b(?:see|read|open)\w* other (?:members|users|people|customers)(?:'s|'|s')? "
     r"(?:private )?(?:messages|chats|conversations|payments|invoices|phone|e-?mail|address)",
     "private content may be exposed"),
    ("security_privacy", r"\b(?:never|not) matched with\b(?! any)|\bunmatched\b",
     "contact from someone who is not a match"),
    ("security_privacy", rf"\bblocked\b{NEAR}\bstill\b{NEAR}\b(?:see|message|contact|view|call)",
     "a blocked person may still have access"),
    ("security_privacy",
     r"\b(?:password|e-?mail|phone number) (?:was|has been|got) (?:changed|reset)\b"
     r"|\b(?:i|he|she|they|we) (?:never|did not|didn't) (?:sen[dt]|wr[io]te|request|authori[sz]e"
     r"|do (?:it|this|that))"
     r"|\bwithout (?:my|our|his|her|their|any)? ?(?:consent|permission|knowledge)\b",
     "a possible action without the person's consent"),
    ("security_privacy",
     rf"{SOMEONE} (?:is |has |was )?(?:using|used|logg(?:ed|ing) in\w*|got in\w*|access\w*)\b"
     rf"{NEAR}\baccount\b",
     "possible unauthorised use of an account"),
    ("security_privacy",
     rf"\b(?:who (?:has )?left|former|ex-?)\b{NEAR}\b(?:still|login|access|logged in)\b",
     "a former user may still have access"),
    ("security_privacy",
     r"\bwithout (?:a |any )?(?:password|log(?:ging)? ?in|sign(?:ing)? ?in|authentication)\b"
     r"|\bno (?:password|log ?in|sign ?in) (?:page|screen|prompt|check)\b"
     r"|\bexposed\b|\bpublicly\b|\bpublic (?:page|link|url|bucket|folder|repo\w*)\b"
     rf"|\b(?:card|phone|account|passport) numbers?\b{NEAR}(?<!not )\bvisible\b"
     rf"|\b{PRIVATE}\b{NEAR}(?<!not )\b(?:visible|available|open|shown|shows|showing)\b{NEAR}"
     rf"\b(?:to|for|by) {ANYONE}\b"
     rf"|\b{ANYONE} can (?:see|read|open|view|download|access|edit)\b{NEAR}\b{PRIVATE}\b",
     "data may be publicly accessible"),
    ("security_privacy",
     rf"\b{SECRET}\b{NEAR}\b(?:committed|plain ?text|in (?:the |a |our )?(?:repo\w*|logs?|code))\b",
     "a secret may be exposed"),
    ("security_privacy",
     r"\bto (?:the|a) wrong (?:\w+ )?(?:person|people|partner|company|address\w*|numbers?|e-?mails?)\b"
     rf"|\b(?:customer|member|user) (?:list|data|table|records?)\b{NEAR}"
     r"\b(?:personal|private) (?:address|e-?mail|account|drive|laptop)\b",
     "data may have reached the wrong recipient"),
    ("security_privacy", r"\bdistinct_accounts\b|\b(?:failed[ _]logins?|login_failed)\b",
     "unusual login activity"),
    ("data_loss",
     rf"\b{THINGS}\b{NEAR}\b{GONE}\b|\b{THINGS}\b{NEAR}\b(?:is|are|went|gone) missing\b"
     rf"|\b{KEPT}\b{NEAR}\b(?:gone|disappeared|vanished|wiped|erased|deleted|lost)\b"
     rf"|(?<!i )\b(?:lost|deleted|wiped|removed|erased)\b{NEAR}\b(?:{THINGS}|{KEPT})\b"
     rf"|\bi (?:lost|(?:deleted|wiped|removed|erased) (?!my\b)){NEAR}\b(?:{THINGS}|{KEPT})\b"
     rf"|\bno (?:{THINGS}|{KEPT}) left\b",
     "data may be lost"),
    ("data_loss",
     r"\bno (?:record|trace) of\b"
     rf"|\b(?:cannot|can not|can't|could not|couldn't|unable to) (?:find|recover|restore)\b(?! (?:how|out)\b| where (?!my\b))"
     rf"{NEAR}\b{THINGS}\b"
     rf"|\b(?:backup|restore)\b{NEAR}\b(?:failed|empty|corrupt\w*)\b",
     "data may not be recoverable"),
    ("data_loss", r"\b(?:rows?_)?deleted ?[=:]", "an alert about deleted records"),
    ("wide_outage",
     rf"\b(?:nobody|no one) (?:can|could|is able to) {USE}\b"
     rf"|\b(?:members|users|customers|people) (?:cannot|can't|are unable to) {USE} the (?:app|site)\b"
     rf"|\b{EVERYONE}\b{NEAR}\b{FAILS}\b|\b{FAILS}\b{NEAR}\bfor {EVERYONE}\b",
     "all users may be affected"),
]
NOTE_RULES: list[tuple[SafetyFlag, str]] = [
    ("security_privacy", r"\bfailed logins?\b"),
    ("data_loss", r"\bdelete rate\b|\bdeleted\b|\bnot found\b|\blost\b|\brows missing\b"),
]
ALERT_RATE = re.compile(r"error rate (\d+(?:\.\d+)?)%|(\d+(?:\.\d+)?)% of requests")
WIDE_PCT = 50


def _percent(rate: re.Match) -> float:
    return float(rate[1] or rate[2])


def _is_core(name: str | None, services: dict[str, Service]) -> bool:
    service = services.get(name)
    return service is None or service.core  # not knowing the service must not hide an outage


def find_signs(incident: Incident, moment: Moment, services: dict[str, Service]) -> list[Sign]:
    """Looks at the report and at every health record, not only the reported service: a report
    can be filed under the wrong one."""
    text = incident.text.lower().replace("\u2019", "'")
    signs = []
    for flag, pattern, meaning in REPORT_RULES:
        if match := re.search(pattern, text):
            signs.append(Sign(flag=flag, evidence_ids=[],
                              reason=f"The report says '{match.group().strip()}': {meaning}"))
    rate = max(ALERT_RATE.finditer(text), key=_percent, default=None)
    if rate and _percent(rate) >= WIDE_PCT and _is_core(incident.service, services):
        signs.append(Sign(flag="wide_outage", evidence_ids=[],
                          reason=f"The alert says '{rate.group()}'"))

    for h in moment.health:
        for flag, pattern in NOTE_RULES:
            if re.search(pattern, h.note.lower()):
                signs.append(Sign(flag=flag, evidence_ids=[h.id],
                                  reason=f"Health data for {h.service}: {h.note}"))
    failing = [h for h in moment.health if h.status == "down" or h.error_rate_pct >= WIDE_PCT]
    if len(failing) >= 2 or any(_is_core(h.service, services) for h in failing):
        for h in failing:
            state = "is down" if h.status == "down" else "is failing"
            signs.append(Sign(flag="wide_outage", evidence_ids=[h.id],
                              reason=f"{h.service} {state} ({h.error_rate_pct:g}% errors)"))
    return signs


def minimum_urgency(flags: list[SafetyFlag]) -> Urgency | None:
    return "P1" if flags else None
