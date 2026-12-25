// Draws what the server says about a run. All texts are put on the page as text, never as HTML.
// Loaded as a module, so that no browser extension can replace a name of this file, such as `open`.

const $ = id => document.getElementById(id);
const wait = ms => new Promise(done => setTimeout(done, ms));
const percent = p => `${Math.round(p * 100)}%`;
const day = time => new Date(time).toLocaleString("en-GB",
  { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const clock = time => new Date(time).toLocaleTimeString("en-GB");

let known;               // the issues, samples, services and names from /api/start
let list = "examples";   // the open list of reports: "examples", "build", "final" or "own"
let issue = null;        // the chosen issue, whose system data is used. None is a quiet day
let letter = "";         // which of its wordings. The original has none
let current = null;      // the ID of the run on the page
let shown = null;        // that run, as the server last described it
let sending = false;
let asked = null;        // the button behind the run in progress: "saved" or "live"
let since = 0;           // when that run was asked for
let from = "";           // the address of the page at that moment
let turn = 0;            // counts what was asked for, so that only the last choice is shown
const confirming = new Set();  // high-impact actions that were clicked once
const drawn = new Map();

function el(tag, set, ...inside) {
  const node = Object.assign(document.createElement(tag), set);
  node.append(...inside.flat().filter(part => part !== null && part !== undefined && part !== false));
  return node;
}

// Draws a part again only when its data has changed, so an open detail stays open.
function draw(id, data, make) {
  const key = JSON.stringify(data);
  if (drawn.get(id) === key) return;
  drawn.set(id, key);
  $(id).hidden = data === null;
  $(id).replaceChildren(...(data === null ? [] : [make(data)].flat().filter(Boolean)));
}

function say(problem) {
  $("problem").textContent = problem;
  $("problem").hidden = !problem;
  if (problem) $("problem").scrollIntoView({ block: "nearest" });
}

async function call(path, body) {
  const sent = body && { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify(body) };
  let answer;
  try {
    answer = await fetch(path, sent);
  } catch {
    throw new Error("The page cannot reach its server. Is it still running?");
  }
  const data = await answer.json().catch(() => ({}));
  if (answer.ok) return data;
  const why = Array.isArray(data.detail)
    ? data.detail.map(d => `${d.loc.at(-1)}: ${d.msg}`).join("; ") : data.detail;
  throw Object.assign(new Error(why || `The server answered ${answer.status}`), { refused: answer.status < 500 });
}

// The report form

const LISTS = {
  examples: "Eight quick examples, at least one for every type of incident.",
  build: "40 issues, each written in 10 ways. These cases were used to improve the assistant.",
  final: "10 issues, each written in 10 ways. These cases were kept aside until the final test.",
  own: "The app is a matchmaking service: login, profiles, photos, search, daily matches, chat, payments and "
    + "notifications. Write what fails, since when and for how many people.",
};
const listed = ({ id, set }) => list === "examples" ? known.examples.includes(id) : set === list;
const chosen = () => issue && { text: issue.texts[letter], source: issue.source, service: issue.service };
const written = () => ({ text: $("text").value.trim(), source: $("source").value,
                         service: $("service").value || null });
const unchanged = () => {
  const report = chosen(), now = written();
  return Boolean(report) && Object.keys(now).every(key => now[key] === report[key]);
};

function fill(report) {
  $("text").value = report.text;
  $("source").value = report.source;
  $("service").value = report.service ?? "";
  drawForm();
}

// Puts the report of a run into the form and opens the list that it came from.
function pick(id, report) {
  const before = issue;
  issue = known.issues.find(i => id?.startsWith(i.id)) ?? null;
  letter = id?.slice(issue?.id.length) ?? "";
  fill(report);
  const fits = unchanged() ? list !== "own" && listed(issue)
    : list === "own" || (issue && issue === before && listed(issue));
  if (!fits) list = unchanged() ? issue.set : "own";
  if (issue && match(issue, words()) === undefined) $("search").value = "";  // it would hide the case
  drawList();
  const row = $("issues").querySelector(":checked")?.parentElement;
  if (row) $("issues").scrollTop = row.offsetTop - $("issues").clientHeight / 2;  // the page itself stays
}

// Shows a case and its answer.
function choose(id, wording) {
  issue = known.issues.find(i => i.id === id);
  letter = wording;
  fill(chosen());
  drawWordings();
  go();
}

const words = () => list === "examples" ? [] : $("search").value.toLowerCase().split(/\s+/).filter(Boolean);

// The first wording of an issue that has all the words, or undefined.
function match({ id, title, service, texts }, wanted) {
  return Object.keys(texts).find(key => {
    const all = `${id}${key} ${title} ${service ?? ""} ${texts[key]}`.toLowerCase();
    return wanted.every(word => all.includes(word));
  });
}

function drawList() {
  for (const option of $("lists").querySelectorAll("input")) option.checked = option.value === list;
  $("list-about").textContent = LISTS[list];
  $("pick").hidden = list === "own";
  $("own").hidden = list !== "own";
  $("search").hidden = list === "examples";
  const wanted = words(), same = unchanged();
  const all = known.issues.filter(listed), found = all.filter(i => match(i, wanted) !== undefined);
  if (list === "examples") found.sort((a, b) => known.examples.indexOf(a.id) - known.examples.indexOf(b.id));
  $("issues").replaceChildren(...found.map(i => el("label", { className: "example" },
    el("input", { type: "radio", name: "issue", value: i.id, checked: same && i === issue,
                  onchange: () => choose(i.id, match(i, wanted)) }),
    el("span", {}, i.title), el("code", {}, i.id))));
  $("found").textContent = !wanted.length ? "" : found.length ? `${found.length} of ${all.length} issues`
    : "No report has these words. Try one word, such as login.";
  drawWordings();
}

function drawWordings() {
  $("wordings").hidden = !unchanged() || !listed(issue);
  $("wording").value = letter;
  $("moment").value = issue?.id ?? "";
}

function drawForm() {
  const same = unchanged();
  const busy = sending || shown?.state === "running";
  for (const [id, name, working] of [["saved", "Replay saved answers", "Replaying\u2026"],
                                     ["live", "Ask the AI now", known.keys ? "Asking the AI\u2026" : "Working\u2026"]]) {
    const pressed = busy && asked === id;
    $(id).disabled = busy;
    $(id).textContent = pressed ? working : name;
    $(id).classList.toggle("working", pressed);
  }
  // A changed report is no longer the case that was chosen. Choosing the case again restores it.
  for (const row of $("issues").querySelectorAll("input")) row.checked = same && row.value === issue.id;
  // A report without saved answers has only one button, because the other one could do nothing.
  $("saved").hidden = !same && !(busy && asked === "saved");
  $("live").classList.toggle("main", $("saved").hidden);
  $("hint").textContent = [
    same ? "\u201cReplay\u201d shows the answer the AI gave in the last evaluation, at once and for free. "
        + "\u201cAsk the AI now\u201d sends the same report to the AI again."
      : issue && list !== "own" ? "The report was changed, so it has no saved answers to replay."
      : "Your own report has no saved answers to replay. Write what happened and press \u201cAsk the AI now\u201d.",
    !known.keys && "No AI key is set here, so a live report is answered by the rules alone and a person decides.",
  ].filter(Boolean).join(" ");
  const count = issue?.system.length ?? 0;
  $("records").textContent = count ? `${count} ${count === 1 ? "record" : "records"}` : "a quiet day";
  draw("system", issue?.system ?? [], records => records.length ? records.map(record)
    : el("p", { className: "soft" }, "A quiet day: every service is healthy, no releases, no open incidents."));
}

async function start(answers) {
  if (!written().text) {
    say("Write what happened first.");
    return $("text").focus();
  }
  const mine = ++turn, before = { id: current, run: shown };
  current = shown = null;
  sending = true;
  asked = answers;
  since = Date.now();
  from = location.hash;
  say("");
  clear();
  drawProgress([]);
  reveal();
  const late = setTimeout(() => mine === turn && drawProgress([], true), 5000);
  try {
    const { id } = await call("/api/runs", { example: issue && issue.id + letter, answers, ...written() });
    if (mine !== turn) return;
    if (!$("triage").hidden) return go(id, answers);
    sending = false;  // another tab is open: go on behind it
    $("to-triage").href = `#${id}`;
    watch(id);
  } catch (error) {
    if (mine !== turn) return;
    sending = false;
    if (before.run) {
      current = before.id;
      show(before.run);
    } else drawEmpty();
    say(error.message);
    drawForm();
  } finally {
    clearTimeout(late);
  }
}

// The run

async function watch(id) {
  const stepping = asked !== null;
  let first = true, seen = 0;
  current = id;
  shown = { state: "running" };
  if (!asked) since = Date.now();
  clear();
  drawProgress([]);
  while (current === id) {
    try {
      const run = await call(`/api/runs/${encodeURIComponent(id)}`);
      if (current !== id) return;
      say("");
      const opens = first && run.report;
      if (opens) {
        pick(run.example, run.report);
        first = false;
      }
      // A quick run is over before anyone sees it, so a run started here shows its steps one by one.
      while (stepping && seen < run.steps.length) {
        drawProgress(run.steps.slice(0, ++seen));
        await wait(130);
        if (current !== id) return;
      }
      show(run);
      if (opens) reveal();
      if (run.state !== "running") return;
      await wait(700);
    } catch (error) {
      if (current !== id) return;
      say(error.message);
      if (error.refused) {
        shown = null;
        drawEmpty();
        return drawForm();
      }
      await wait(2000);
    }
  }
}

// So nothing of another run stays on the page.
function clear() {
  confirming.clear();
  $("steps").replaceChildren();
  for (const part of ["decide", "log"]) $(part).hidden = true;
  for (const part of ["settle", "cards", "guide", "opinions", "evidence"]) draw(part, null);
  drawForm();
}

// On a phone the result stands below the form, and on a small window it may be scrolled away.
function reveal() {
  const { top } = $("verdict").getBoundingClientRect();
  if (top < 0 || top > innerHeight / 2) $("verdict").scrollIntoView();
}

// The stages of a run, each with the steps of the log that belong to it. The first one completes it.
const STAGES = {
  "Report": ["report"], "System data": ["lookups"], "Safety rules": ["safety"],
  "AI agent": ["ai_answer", "ai_lookup", "ai_unavailable", "embedding", "embedding_unavailable"],
  "Decision model": ["decision_model", "decision_model_unavailable"],
  "Scoring rules": ["points"],
  "Decision": ["decision", "reviewer_lookup", "reviewer_answer", "reviewer_unavailable"],
};
function drawProgress(steps, slow = false) {
  draw("verdict", { steps, slow, answers: asked }, progress);
  const [title, text] = [...$("verdict").querySelectorAll("h2, p")].map(part => part.textContent);
  const news = slow ? text : title;
  if ($("status").textContent !== news) $("status").textContent = news;  // for a screen reader
}
const elapsed = () => {
  const passed = Math.floor((Date.now() - since) / 1000);
  return `${Math.floor(passed / 60)}:${String(passed % 60).padStart(2, "0")}`;
};
setInterval(() => {
  const plate = $("verdict").querySelector(".busy .plate");
  if (plate) plate.textContent = elapsed();
}, 200);

function progress({ steps, slow, answers }) {
  const stages = Object.entries(STAGES).map(([name, [completes, ...others]]) => {
    const own = steps.filter(({ step }) => step === completes || others.includes(step));
    return { name, last: own.at(-1), complete: own.some(({ step, note }) =>
      step === completes && !note.startsWith("Not usable")) };
  });
  const latest = stages.findLastIndex(stage => stage.last);
  const now = latest + (latest < 0 || stages[latest].complete ? 1 : 0);
  const [title, text] = {
    saved: ["Replaying the saved answers", "The AI gave these answers in the last evaluation. It is not asked again."],
    live: known.keys ? ["Asking the AI", "This usually takes 10 to 30 seconds."]
      : ["Answering by the rules", "No AI key is set here, so the rules answer alone and a person decides."],
  }[answers] ?? ["Triage is running", "Every step is written to the log."];
  return el("div", { className: "tag busy" }, el("div", { className: "plate", ariaHidden: "true" }, elapsed()),
    el("div", { className: "body" }, el("h2", {}, title),
      el("p", {}, slow ? "Still waiting for the server. After a quiet while it needs about a minute to wake up." : text),
      el("ol", { className: "stages" }, stages.map(({ name, last, complete }, i) =>
        el("li", { className: i > now ? "" : i === now ? "now" : complete ? "done" : "none",
                   ariaCurrent: i === now ? "step" : null },
          name, i < now && !complete && el("span", { className: "soft" }, "no answer"),
          i === now && last && el("span", { className: "soft" }, `${last.title}: ${last.note}`))))));
}

const drawEmpty = () => draw("verdict", "nothing yet", () => el("div", { className: "tag empty" },
  el("div", { className: "plate" }, "P?"),
  el("div", { className: "body" }, el("h2", {}, "No answer yet"),
    el("p", {}, "Choose a report and its answer appears here. For a report of your own, write what "
      + "happened and press \u201cAsk the AI now\u201d."))));

function show(run) {
  const { state, error, started, answers, report, result } = run;
  shown = run;
  if (state !== "running") asked = null;
  else asked ??= answers;
  if (state === "running" && !result) drawProgress(run.steps);
  else draw("verdict", {
    state, error, started, answers, report, ai: Boolean(result?.ai),
    refused: run.steps.some(({ step }) => step === "ai_answer") && !result?.ai,
    ended: run.steps.find(({ step }) => step === "decision")?.time, decision: result?.decision,
    reviewed: Boolean(result?.review), person: result?.person, evidence: result?.evidence,
    cards: result?.cards, stopped: Boolean(result?.guide?.stopped),
  }, verdict);
  // Read aloud by a screen reader, without the report and the reasons again.
  const news = [...$("verdict").querySelectorAll(".tag:not(.busy) .plate, h2, .meaning, .next")].map(part => part.textContent).join(". ");
  if ($("status").textContent !== news) $("status").textContent = news;
  $("decide").hidden = !result;
  draw("settle", result && { decision: result.decision, person: result.person }, settling);
  drawCards();
  drawGuide();
  draw("opinions", result && { ai: result.ai, estimate: result.estimate, points: result.points,
                               review: result.review, decision: result.decision }, opinions);
  draw("evidence", result && result.evidence, records =>
    [el("h2", {}, "Evidence for the answer"), ...records.map(record)]);
  drawLog(run);
  drawForm();
}

// What an answer means, for someone who does not know the words of on-call work.
const LEVELS = { P1: "Critical", P2: "High", P3: "Medium", P4: "Low" };
const MEANINGS = {
  security_privacy: "Someone may have seen or used data or an account that is not theirs.",
  data_loss: "Messages, photos, profiles or payments of members may be lost.",
  wide_outage: "A main part of the app seems to be down for most members.",
  duplicate: "This problem is already known.",
  regression: "Something that used to work is now broken or slower.",
  needs_info: "The report does not say enough to act on.",
  low_severity: "A small problem. Members can still do everything.",
};
const EFFECTS = {
  create_ticket: "writes the problem down, so that it is not forgotten",
  message_team: "passes on what was found, or asks for what is missing",
  page_owner: "alerts the team on duty at once",
  rollback: "goes back to the version before the release",
  restart_service: "stops the service and starts it again",
  turn_off_feature: "switches it off until the problem is solved",
  post_status_page: "tells all members about the problem",
};

function verdict(run) {
  const mode = run.answers === "saved" ? "Replay of saved answers" : !run.decision ? "Live run"
    : `Live run, answered by ${run.ai ? "the AI" : "the rules alone"} in ${seconds(new Date(run.ended) - new Date(run.started))}`;
  const about = [run.started && el("p", { className: "mode" }, `${mode}, ${day(run.started)}`),
                 run.report && el("blockquote", {}, run.report.text)];
  const { decision, person, cards } = run;
  if (!decision) {
    const [title, text] = {
      failed: ["Stopped by an error", `Nothing was decided. Handle this report by hand. ${run.error}`],
      interrupted: ["Cut off", "The program was stopped during this run, so nothing was decided. Run it again."],
    }[run.state];
    return el("div", { className: "tag stop" }, el("div", { className: "plate" }, "!"),
              el("div", { className: "body" }, el("h2", {}, title), el("p", {}, text), about));
  }
  const open = decision.route === "person" && !person;
  const answer = person ?? { type: decision.final_type, urgency: decision.final_urgency };
  const waits = open || run.stopped || run.state === "failed" || cards.some(({ state }) => ["waiting", "unclear"].includes(state));
  const found = run.evidence.filter(({ kind }) => kind !== "Runbook").map(fact);
  const row = (name, inside, className = "") => [el("dt", { className }, name), el("dd", { className }, inside)];
  return el("div", { className: `tag ${answer.urgency.toLowerCase()} ${open ? "open" : ""}` },
    el("div", { className: "plate" }, answer.urgency, el("small", {}, ` ${LEVELS[answer.urgency]}`)),
    el("div", { className: "body" },
      el("h2", {}, known.names.types[answer.type]),
      el("p", { className: "meaning" }, meaning(answer, decision)),
      run.state === "failed" && el("p", { className: "next" }, `An error came after the decision: ${run.error}`),
      el("dl", {},
        row("What was found", found.length ? el("ul", {}, found.slice(0, 3).map(text => el("li", {}, text)),
          found.length > 3 && el("li", {}, `and ${found.length - 3} more, under \u201cEvidence\u201d below`))
          : "Nothing in the system data. The answer rests on the report itself."),
        row("What to do", cards.length ? el("ol", {}, cards.map(({ action, state }) => el("li", { className: state },
          el("b", {}, known.names.actions[action.name]), ` (${action.target}): ${EFFECTS[action.name]}`,
          el("span", { className: "mark" }, { done: "done", rejected: "rejected", outdated: "out of date",
            unclear: "check by hand" }[state] ?? (action.impact === "high" ? "high impact" : ""))))) : "No action is proposed."),
        decision.unknowns.length > 0 && row(answer.type === "needs_info" ? "Ask for" : "Not known yet",
          `${decision.unknowns.map(topic => known.names.unknowns[topic]).join(", ")}.`),
        row(waits ? "Your turn" : "Finished", yourTurn(run, open), waits ? "next" : "next over")),
      !open && decision.why.length > 0 && el("details", {}, el("summary", {}, "Reasons"), reasons(decision)),
      about));
}

const reasons = ({ why }) => el("ul", {}, why.map(reason => el("li", {}, reason)));

function fact({ id, kind, title, facts }) {
  if (kind === "Health") return facts.length ? `${title}: ${facts[0]}` : title;
  return kind === "Release" ? `Release ${title}, ${facts[0]}` : `${kind} ${id}: ${title}`;
}

function meaning({ type }, { final_type, duplicate_of, safety_flags, min_urgency }) {
  // The type can look harmless while the urgency is high, so the reason stands next to it.
  const flags = safety_flags.includes(type) ? [] : safety_flags.map(flag => known.names.types[flag].toLowerCase());
  return [MEANINGS[type],
    duplicate_of && type === final_type && `It repeats the open incident ${duplicate_of}.`,
    flags.length > 0 && `But there is a sign of a safety problem (${flags.join(", ")}), so it stays at ${min_urgency}.`,
  ].filter(Boolean).join(" ");
}

function yourTurn({ state: run, decision, reviewed, ai, refused, person, cards, stopped }, open) {
  if (stopped) return "Something new came up in the step-by-step guide, so this answer is out of date. Triage the report again.";
  if (open) return `${ai ? "The assistant is not certain"
      : refused ? "The AI\u2019s answer did not pass the checks and the fixed rules stood in"
      : "No AI answered this report, only the fixed rules"}, so you decide. `
    + "First confirm or correct the answer, then approve or reject each action.";
  const same = person && person.type === decision.final_type && person.urgency === decision.final_urgency;
  const before = person ? `${same ? "Confirmed" : "Corrected"} by ${person.by}, ${day(person.at)}.`
      + (same ? "" : ` The assistant had said: ${known.names.types[decision.final_type]}, ${decision.final_urgency}.`)
    : reviewed ? "The reviewer came to the same answer and is sure of it."
    : `Two separate opinions agree, confidence score ${decision.score.toFixed(2)}.`;
  const has = state => cards.some(card => card.state === state);
  return `${before} ${has("waiting") ? "Approve or reject each action below. An open action runs only if you approve it."
    : run === "failed" ? "Check by hand what has run."
    : has("unclear") ? "An action was cut off, so check by hand whether it ran."
    : cards.length ? "Every action is answered, so nothing is left to do here." : "There is no action to approve."}`;
}

function settling({ decision, person }) {
  if (person) return decision.route === "person" && el("p", { className: "next" },
    `Step 1 is done: ${known.names.types[person.type]}, ${person.urgency}.`);
  const type = el("select", {}, Object.entries(known.names.types).map(([value, name]) =>
    el("option", { value, selected: value === decision.final_type }, name)));
  const urgency = el("select", {}, Object.entries(LEVELS).map(([value, name]) => {
    const low = decision.min_urgency && value > decision.min_urgency;
    return el("option", { value, disabled: low, selected: value === decision.final_urgency },
              low ? `${value}, below the safety minimum` : `${value}, ${name.toLowerCase()}`);
  }));
  const fields = text => el("div", { className: "settle" },
    el("label", {}, "Type", type), el("label", {}, "Urgency", urgency),
    el("button", { type: "button", className: "main", onclick: () => decide("answer",
      { type: type.value, urgency: urgency.value }) }, text));
  return decision.route === "person"
    ? el("div", { className: "first" }, el("h3", {}, "Step 1: is this answer right?"),
         el("p", {}, "These points led to it or are in doubt. If the answer is wrong, change it before you confirm."),
         reasons(decision), fields("Confirm the answer"))
    : el("details", {}, el("summary", {}, "Is the type or urgency wrong? Correct it"), fields("Save the correction"));
}

function drawCards() {
  const { cards, decision, person } = shown.result ?? {};
  const changed = person && (person.type !== decision.final_type || person.urgency !== decision.final_urgency);
  draw("cards", shown.result && { cards, changed, asked: [...confirming] }, () => cards.length
    ? [el("h3", {}, `${decision.route === "person" ? "Step 2: approve" : "Approve"} or reject each action`),
       changed && el("p", { className: "changed" }, "These actions were proposed before the answer was "
         + "corrected. Approve only what still fits."), ...cards.map(card)]
    : el("p", {}, "No action is proposed."));
}

function card({ action, state, by, said }) {
  const name = known.names.actions[action.name];
  const send = approved => decide("actions", { action, approved });
  const approve = () => {
    if (action.impact === "high") ask(true);
    else send(true);
  };
  const ask = on => {
    if (on && !named()) return;
    confirming[on ? "add" : "delete"](action.id);
    drawCards();
    $(action.id).focus();
  };
  const button = (text, onclick, className = "") => el("button", { type: "button", onclick, className }, text);
  const reject = () => button("Reject", () => send(false));
  // "Back" stands where "Approve" stood, so a double click cannot approve by accident.
  const foot = {
    waiting: () => confirming.has(action.id)
      ? el("div", { className: "confirm" },
          el("p", {}, `This runs now, on ${action.target}: ${name.toLowerCase()}.`),
          button("Back", () => ask(false)), button(`Yes, ${name.toLowerCase()}`, () => send(true), "danger"))
      : el("div", { className: "buttons" }, button("Approve", approve, "main"), reject()),
    locked: () => el("div", { className: "buttons" },
      el("p", { className: "soft" }, "Opens after step 1."), reject()),
    rejected: () => el("p", {}, `Rejected by ${by}. It cannot run in this triage any more.`),
    done: () => el("p", { title: said }, `${by ? `Approved by ${by}` : "Freed by the settings"} and done (mock).`),
    outdated: () => el("p", {}, "Out of date: something new came up in the guide. Triage the report again."),
    unclear: () => el("p", {}, "It started, but the log does not show that it finished. Check by hand."),
  }[state]();
  return el("article", { id: action.id, className: `card ${state} ${action.impact}`, tabIndex: -1 },
    el("h3", {}, name, el("span", { className: "target" }, action.target)),
    el("span", { className: "impact" }, `${action.impact} impact`),
    el("p", {}, action.detail), foot);
}

// The step-by-step guide

function drawGuide() {
  const { guide, decision, person } = shown.result ?? {};
  const settled = decision && (decision.route === "approval" || person);
  draw("guide", settled ? guide : null, ({ cited, left, open, now, stopped }) => [
    el("h2", { id: "guide-title", tabIndex: -1 }, "Step-by-step guide"),
    !cited && el("p", {}, "The answer cites no runbook, so there are no steps to follow. Go on by hand."),
    open && el("p", { className: "soft" }, el("code", {}, open.id), ` ${open.title}, ${open.total} steps. `
      + `When to escalate: ${open.escalate}`),
    open && el("ol", { className: "walk" }, open.steps.map(step => step.report ? done(step) : openStep(step, open, now))),
    stopped && el("div", { className: "first" }, el("h3", {}, "The guide has stopped"), el("p", {}, `${stopped}. `
      + "The plan was made without knowing this, so its open actions can no longer be approved."),
      el("p", {}, el("button", { type: "button", className: "main", onclick: triageAgain },
        "Triage again with this finding"))),
    open && !now && !stopped && el("p", { className: "next" }, `Every step of ${open.id} is answered. The incident `
      + "stays open: only a person closes it, and not here."),
    !now && !stopped && left.length > 0 && el("div", {},
      el("p", {}, "Goes through the cited runbook one step at a time. The guide runs nothing by itself."),
      el("div", { className: "buttons" }, left.map(({ id, title }) => el("button",
        { type: "button", onclick: () => decide("guide", { runbook: id }, "guide-title") }, `Follow ${id}: ${title}`)))),
  ]);
}

const done = ({ n, what, report }) => el("li", { value: n, className: report.result }, el("p", {}, what),
  el("p", { className: "soft" }, `${known.names.results[report.result]}, ${report.by}, ${day(report.at)}`
    + `${report.note && `: ${report.note}`}`));

function openStep({ n, what, action, impact }, { total }, { ran, cards }) {
  const waiting = cards.find(card => card.state === "waiting");
  const note = el("textarea", { rows: 2, maxLength: 1000 });
  const send = result => () => {
    if (result !== "as_expected" && !note.value.trim()) {
      say("Write a short note first: what did you see, or why is the step not needed?");
      return note.focus();
    }
    return decide("guide/step", { step: n, result, note: note.value }, "guide-title");
  };
  const button = (result, text, className = "") => el("button",
    { type: "button", className, onclick: send(result), disabled: result === "as_expected" && !ran }, text);
  return el("li", { value: n, className: "now" }, el("p", { className: "says" }, what),
    el("p", { className: "soft" }, `Step ${n} of ${total}`, impact !== "none" && `, ${impact} impact`),
    action !== "look" && el("p", {}, ran ? `${known.names.actions[action]}: done in this triage (mock).`
      : waiting ? ["This step has its own card and counts as done only after that action has run. ", el("button", { type: "button", className: "link",
          onclick: () => $(waiting.id).focus() }, `Go to "${known.names.actions[action]}"`)]
      : cards.length ? "Its action was rejected or did not finish, so the step can only be skipped."
      : "The assistant did not propose this action for this incident, so it can only be skipped here."),
    el("label", {}, "What did you see?", note),
    el("div", { className: "buttons" }, button("as_expected", "Done, as expected", "main"),
      button("skipped", "Skip this step"), button("unexpected", "Something unexpected")));
}

// The same report plus what was found, as a new run with its own log.
function triageAgain() {
  const { report, result, example } = shown;
  const { id, steps } = result.guide.open, last = steps.at(-1);
  pick(example, { ...report, text: `${report.text}\n\nUpdate after step ${last.n} of ${id}: ${last.report.note}` });
  start("live");
}

function named() {
  const name = $("name").value.trim();
  if (name) {
    say("");
    return name;
  }
  say("Type your name first. It is kept in the log with the decision.");
  $("name").focus();
  return null;
}

async function decide(what, choice, back) {
  const by = named(), id = current;
  if (!by) return;
  say("");
  $("decisions").disabled = true;
  try {
    const run = await call(`/api/runs/${encodeURIComponent(id)}/${what}`, { ...choice, by });
    if (current === id) {
      confirming.delete(choice.action?.id);
      show(run);
    }
  } catch (error) {
    // Someone else may have decided, or only the answer was lost: show what the log says now.
    const run = await call(`/api/runs/${encodeURIComponent(id)}`).catch(() => null);
    if (current === id) {
      if (run) show(run);
      const { id: card, name } = choice.action ?? {};
      say(error.message.replace(`${card} ${name}`, known.names.actions[name]));
    }
  }
  $("decisions").disabled = false;
  $(back ?? choice.action?.id ?? "decide-title")?.focus();
}

function opinions({ ai, estimate, points, review, decision }) {
  const type = answer => `${known.names.types[answer.type]}, ${answer.urgency}`;
  const bar = (name, p, chosen) => el("li", { className: chosen ? "chosen" : "" },
    el("span", {}, name), el("progress", { max: 1, value: p, ariaLabel: name }),
    el("span", { className: "number" }, percent(p)));
  const types = estimate && Object.entries(estimate.type_probabilities).sort((a, b) => b[1] - a[1]);
  return [
    el("h2", {}, `${review ? "Three" : "Two"} separate opinions`),
    el("div", { className: "two" },
      el("div", {}, el("h3", {}, "The AI agent"),
        el("p", { className: "says" }, ai ? type(ai) : "No usable answer"),
        el("p", {}, ai ? ai.reasoning : `The scoring rules answered instead: ${type(points)}. So a person decides.`)),
      el("div", {}, el("h3", {}, estimate ? `The decision model (${estimate.model})` : "The scoring rules"),
        el("p", { className: "says" }, type(estimate ?? points)),
        estimate
          ? [el("ul", { className: "bars" }, types.map(([name, p]) =>
              bar(known.names.types[name], p, name === (ai ?? points).type))),
             el("h4", {}, "Asked separately: could it be…"),
             el("ul", { className: "bars" }, Object.entries(estimate.flag_probabilities).map(([name, p]) =>
              bar(known.names.types[name], p)))]
          : el("ul", {}, decision.points.map(point => el("li", {},
              `${known.names.types[point.type]} +${point.points}: ${point.reason}`)))),
      review && el("div", {}, el("h3", {}, `The reviewer (${review.model})`),
        el("p", { className: "says" }, `${type(review.answer)}, ${review.answer.sure ? "sure" : "not sure"}`),
        el("p", {}, review.answer.reasoning))),
  ];
}

function record({ id, kind, title, facts, text }) {
  const long = kind === "Runbook";
  return el(long ? "details" : "article", { className: "record" },
    el(long ? "summary" : "h4", {}, el("code", {}, id), title),
    el("p", { className: "soft" }, [kind, ...facts].join(" · ")),
    text && el("p", { className: "text" }, text));
}

function drawLog(run) {
  const asked = run.steps.filter(step => step.ms !== null);
  const spent = run.steps.reduce((sum, step) => sum + step.cost, 0);
  const seconds = asked.reduce((sum, step) => sum + step.ms, 0) / 1000;
  $("log").hidden = false;
  $("totals").textContent = `${asked.length} AI ${asked.length === 1 ? "call" : "calls"}, $${spent.toFixed(4)}, ${seconds.toFixed(1)} s`
    + `${run.answers === "saved" ? " when they were first asked. This replay was free" : ""}. `
    + "Open a step to see everything it received and returned.";
  // Steps are only ever added.
  run.steps.slice($("steps").children.length).forEach((step, i, added) => {
    const n = run.steps.length - added.length + i;
    const raw = el("pre", {}, "Loading…");
    const load = async event => {
      if (!event.target.open || raw.dataset.loaded) return;
      try {
        const data = await call(`/api/runs/${encodeURIComponent(run.id)}/steps/${n}`);
        raw.textContent = JSON.stringify(data, null, 2);
        raw.dataset.loaded = "yes";
      } catch (error) {
        raw.textContent = error.message;
      }
    };
    $("steps").append(el("li", {}, el("details", { ontoggle: load },
      el("summary", {}, el("time", {}, clock(step.time)), el("b", {}, step.title),
        el("span", { className: "note" }, step.note.replaceAll(`${run.id}-`, "")),
        step.model && el("span", { className: "model" }, step.ms === null ? step.model
          : `${step.model}, ${(step.ms / 1000).toFixed(1)} s, $${step.cost.toFixed(4)}`)),
      raw)));
  });
}

// How it works

const steps = [...document.querySelectorAll("#map .node")];
let told = -1;  // the step that is explained, -1 for none

function tell(n, stay = false) {
  told = n;
  steps.forEach((step, i) => {
    step.ariaExpanded = String(i === n);
    $(`about-${step.dataset.about}`).hidden = i !== n;
  });
  $("about").hidden = n < 0;
  if (n < 0) return;
  if (matchMedia("(max-width: 980px)").matches) {
    return stay || steps[n].scrollIntoView({ block: "start", inline: "center" });
  }
  // Next to the step: on the right if there is room, otherwise on the left.
  const map = $("map").getBoundingClientRect(), step = steps[n].getBoundingClientRect(), about = $("about");
  const right = step.right - map.left + 14, fits = right + about.offsetWidth <= map.width;
  const lowest = Math.max(0, map.height - about.offsetHeight);
  about.style.setProperty("--left", `${fits ? right : step.left - map.left - 14 - about.offsetWidth}px`);
  about.style.setProperty("--top", `${Math.min(Math.max(0, step.top - map.top - 14), lowest)}px`);
  about.scrollIntoView({ block: "nearest" });
}

function closeStep() {
  steps[told]?.focus();
  tell(-1);
}

const walk = by => tell((Math.max(told, by < 0 ? 0 : -1) + by + steps.length) % steps.length);

steps.forEach((step, i) => {
  step.onclick = () => tell(i === told ? -1 : i);
  step.onkeydown = event => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    step.onclick();
  };
});
const paths = [...document.querySelectorAll("#paths button")];
paths.forEach(path => path.onclick = () => {
  $("how").dataset.path = path.value;
  paths.forEach(other => other.ariaPressed = String(other === path));
  tell(Math.max(told, 0), told >= 0);
});
$("about").addEventListener("toggle", () => tell(told, true), true);  // it is taller now, or less tall
$("about-back").onclick = () => walk(-1);
$("about-next").onclick = () => walk(1);
$("about-close").onclick = closeStep;
document.addEventListener("keydown", event => {
  if ($("how").hidden || event.altKey || event.ctrlKey || event.metaKey) return;
  const act = { ArrowRight: () => walk(1), ArrowLeft: () => walk(-1), Escape: closeStep }[event.key];
  if (!act) return;
  event.preventDefault();
  act();
});
window.addEventListener("resize", () => told >= 0 && !$("how").hidden && tell(told));

// Version history

const seconds = ms => ms < 1000 ? "under 1 s" : `${(ms / 1000).toFixed(0)} s`;

async function openHistory() {
  try {
    draw("versions", await call("/api/versions"), sets => sets.length ? sets.map(testSet)
      : el("p", {}, "No version has been saved yet."));
    $("history-problem").hidden = true;
  } catch (error) {
    $("history-problem").textContent = error.message;
    $("history-problem").hidden = false;
  }
}

function testSet({ cases, versions }) {
  const bar = n => el("td", { className: "share" }, el("span", {}, `${n} of ${cases}`),
    el("progress", { max: cases, value: n, ariaHidden: "true" }));
  const number = (text, className = "") => el("td", { className: `number ${className}` }, text);
  const rate = (n, all) => el("td", { className: "number" }, all ? `${Math.round(100 * n / all)}%` : "n/a",
    el("small", {}, `${n} of ${all}`));
  const heads = ["Version", "What changed", "Fully correct", "Sent to a person"];
  const numbers = ["P1 recall", "P1 precision", "Wrong, no person asked", "Safety rules broken",
    "Time per case", "AI cost per case"];
  return el("section", {},
    el("h2", {}, versions[0].setup.cases),
    el("p", { className: "soft" }, "Fully correct: the type, the urgency, the required evidence, the duplicate "
      + "link and the action plan are all right. A version that looks nothing up (V1) cannot cite evidence, so it "
      + "has no fully correct case."),
    el("p", { className: "soft" }, "P1 is the most urgent level. Recall: how many of the real P1 incidents were "
      + "marked P1. Precision: how many of those marked P1 really are."),
    el("div", { className: "wide" }, el("table", { className: "versions" },
      el("thead", {}, el("tr", {}, heads.map(name => el("th", { scope: "col" }, name)),
        numbers.map(name => el("th", { scope: "col", className: "number" }, name)))),
      el("tbody", {}, versions.map(v => el("tr", { className: v.decision },
        el("th", { scope: "row" }, v.version, v.decision !== "kept" && el("small", {}, v.decision)),
        el("td", { className: "change" }, v.change), bar(v.right), bar(v.person),
        rate(v.p1.found, v.p1.real), rate(v.p1.found, v.p1.marked),
        number(v.unnoticed ?? "n/a"), number(v.broken || "none", v.broken ? "bad" : ""),
        number(seconds(v.ms)), number(v.cost ? `$${v.cost.toFixed(4)}` : "free")))))),
    el("h3", {}, "Every number of each version"),
    versions.map(details));
}

function details({ version, problem, change, decision, setup, metrics }) {
  const columns = Object.keys(metrics);
  const longest = columns.map(c => Object.keys(metrics[c])).sort((a, b) => b.length - a.length)[0];
  return el("details", { className: "record" },
    el("summary", {}, el("code", {}, version), problem),
    el("p", {}, el("b", {}, "Change: "), change), el("p", {}, el("b", {}, "Decision: "), decision),
    el("p", { className: "soft" }, Object.entries(setup).map(([name, value]) => `${name} ${value}`).join(" · ")),
    el("div", { className: "wide" }, el("table", {},
      el("thead", {}, el("tr", {}, ["Measure", ...columns].map(name => el("th", { scope: "col" }, name)))),
      el("tbody", {}, longest.map(name => el("tr", {}, el("th", { scope: "row" }, name),
        columns.map(c => el("td", { className: "number" }, metrics[c][name] ?? "n/a"))))))));
}

// The start

// Opens a run, or none. Setting location.hash would report the change late, when something else may be chosen.
function go(id = "", answers = null) {
  window.history[location.hash ? "pushState" : "replaceState"](null, "", `#${id}`);
  open(answers);
}

function showTab() {
  const page = { "#versions": "history", "#how": "how" }[location.hash] ?? "triage";
  for (const name of ["triage", "how", "history"]) {
    $(name).hidden = name !== page;
    $(`to-${name}`).ariaCurrent = name === page ? "page" : null;
  }
  if (page === "how") tell(told);  // the window may have another size now
  return page;
}

function open(answers = null) {
  const id = location.hash.slice(1), page = showTab();
  if (page !== "triage") {
    $("to-triage").href = sending ? from || "#" : `#${current ?? ""}`;  // back to the run that was open
    return page === "history" ? openHistory() : null;
  }
  turn++;  // whoever chooses something else is not pulled back by an answer that comes late
  sending = false;
  drawForm();
  if (id && id === current) return null;
  asked = answers;
  if (id) return watch(id);
  current = shown = null;
  say("");
  clear();
  return unchanged() ? start("saved") : drawEmpty();
}

// Starts a report of one's own, on the day of an issue or on a quiet one.
function own({ example = null, ...report }) {
  issue = known.issues.find(i => i.id === example) ?? null;
  letter = "";
  fill(report);
  drawWordings();
  go();
}

async function begin() {
  window.onhashchange = showTab;
  showTab();  // the diagram needs nothing from the server
  try {
    known = await call("/api/start");
  } catch (error) {
    return say(error.message);
  }
  $("service").append(...known.services.map(s => el("option", { value: s.name, title: s.does }, s.name)));
  $("wording").append(...Object.entries(known.names.wordings).map(([value, name]) => el("option", { value }, name)));
  $("moment").append(el("optgroup", { label: "The day of this issue" },
    known.issues.map(i => el("option", { value: i.id }, i.title))));
  $("samples").append("Start from a sample: ", ...known.samples.flatMap((sample, i) => [i > 0 && ", ",
    el("button", { type: "button", className: "link", onclick: () => own(sample) }, sample.title)]).filter(Boolean));
  drawList();
  $("lists").onchange = event => {
    list = event.target.value;
    $("search").value = "";
    drawList();
    // A report that somebody has written stays when they look at the lists.
    if (list === "own" && (unchanged() || !written().text)) own({ text: "", source: "user", service: null });
    else drawForm();
  };
  $("search").oninput = drawList;
  $("wording").onchange = event => choose(issue.id, event.target.value);
  $("moment").onchange = event => {
    issue = known.issues.find(i => i.id === event.target.value) ?? null;
    letter = "";
    drawForm();
  };
  $("form").oninput = drawForm;
  $("form").onsubmit = event => event.preventDefault();
  $("saved").onclick = () => start("saved");
  $("live").onclick = () => start("live");
  // Coming back from another tab leaves a report that is still being sent alone.
  window.onhashchange = () => sending && location.hash === from ? showTab() : open();
  open();
}

begin();
