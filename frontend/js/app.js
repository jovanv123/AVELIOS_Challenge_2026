const startVoiceButton = document.querySelector("#start-voice");
const startTextButton = document.querySelector("#start-text");
const endSessionButton = document.querySelector("#end-session");
const streakDisplay = document.querySelector("#streak-display");
const dailyStatusElement = document.querySelector("#daily-status");
const textForm = document.querySelector("#text-form");
const textInput = document.querySelector("#text-input");
const sendTextButton = document.querySelector("#send-text");
const transcriptList = document.querySelector("#transcript");
const emptyState = document.querySelector("#empty-state");
const statusElement = document.querySelector("#connection-status");
const audioElement = document.querySelector("#remote-audio");
const latencySummary = document.querySelector("#latency-summary");
const scoreSummary = document.querySelector("#score-summary");
const startScreen = document.querySelector("#start-screen");
const consultView = document.querySelector("#consult");
const patientCard = document.querySelector("#patient-card");
const actionsElement = document.querySelector("#actions");
const costElement = document.querySelector("#cost");
const overlay = document.querySelector("#overlay");
const modal = document.querySelector("#modal");
const cluesList = document.querySelector("#clues");
const cluesEmpty = document.querySelector("#clues-empty");
const openCluesButton = document.querySelector("#open-clues");
const settingsButton = document.querySelector("#open-settings");
// Settings opens from the top bar on the start screen and from the foot of the conversation during an interview.
const settingsButtons = document.querySelectorAll("#open-settings, #open-settings-side");
const darkModeToggle = document.querySelector("#dark-mode-toggle");
const automaticVoiceToggle = document.querySelector("#automatic-voice-toggle");
let voiceInputMode = localStorage.getItem("vip-voice-input-mode") === "automatic" ? "automatic" : "push-to-talk";
automaticVoiceToggle.checked = voiceInputMode === "automatic";
document.body.dataset.voiceInput = voiceInputMode;

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  darkModeToggle.checked = theme === "dark";
  document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#151d1a" : "#f3f7f4";
}

applyTheme(localStorage.getItem("vip-theme") === "dark" ? "dark" : "light");
darkModeToggle.addEventListener("change", () => {
  const theme = darkModeToggle.checked ? "dark" : "light";
  applyTheme(theme);
  localStorage.setItem("vip-theme", theme);
});

let microphone;
let audioContext;
let audioProcessor;
let sessionId;
let turnNumber = 0;
let activeTurn;
let speechChunks = [];
let isVoiceSession = false;
let isPatientSpeaking = false;
let isTurnInProgress = false;
let transcriptEvents = [];
let firstAudioLatencies = [];
let patientAudioUrl;
let patient;            // what the student may see about the patient (from /api/game/start)
let pointsSpent = 0;
const FACES = { calm: "calm", uneasy: "uneasy", worried: "worried", annoyed: "impatient", angry: "irritated" };
let micPaused = false;
let cluesFound = 0;
let dailyStatus;
// Push-to-talk sends on release; automatic mode sends after a detected pause.
// The short tail catches the last word when push-to-talk is released.
const RELEASE_TAIL_MS = 120;
// Shorter holds are treated as an accidental tap, not a question.
const MIN_HOLD_MS = 250;
const READY_STATUS = "Hold Talk or Space to speak";
const AUTOMATIC_READY_STATUS = "Speak naturally to start a turn";
const VAD_START_THRESHOLD = 0.015;
const VAD_START_MS = 120;
const VAD_END_SILENCE_MS = 800;
const VAD_PREROLL_BLOCKS = 4;
let isHolding = false;
// While Space or the talk button is held, the orb's cross stays turned (see .core-cross in styles.css).
function setHolding(value) {
  isHolding = value;
  document.body.dataset.holding = value ? "on" : "off";
}
let releasePending = false;
let vadNoiseFloor = 0.002;
let vadSpeechMs = 0;
let vadSilenceMs = 0;
let vadPreRoll = [];
let turnFlushTimer;
let turnFlushFallbackTimer;
// Barge-in: the reply now playing (so the student can cut it off) and a promise that settles
// once the current turn has fully wound down.
let playback = null;
let turnSettled = Promise.resolve();
// Speech recognition needs no more than 16 kHz; uploading at the mic's 44.1/48 kHz only adds bytes.
const UPLOAD_SAMPLE_RATE = 16000;

function setStatus(message, state = "idle") {
  statusElement.textContent = message;
  statusElement.dataset.state = state;
  const phase = /listening/i.test(message) ? "listening"
    : /speaking/i.test(message) ? "speaking"
    : /analyzing|preparing|transcribing|thinking/i.test(message) ? "thinking"
    : "idle";
  document.body.dataset.phase = phase;
  const label = document.querySelector("#phase-label");
  if (label) {
    label.textContent = { listening: "Listening…", speaking: "Speaking", thinking: "Thinking…" }[phase]
      ?? (state === "error" ? message : micPaused ? "Microphone paused" : "");  // idle: the button below says it
  }
}

function nowMs() {
  return Math.round(performance.timeOrigin + performance.now());
}

function setSessionControls(connected) {
  const canStart = dailyStatus !== undefined;  // after today's game you can still practise
  startVoiceButton.disabled = connected || !canStart;
  startTextButton.disabled = connected || !canStart;
  endSessionButton.disabled = !connected;
  const busy = isTurnInProgress && !isPatientSpeaking; // typing over the patient interrupts them
  textInput.disabled = !connected || busy;
  sendTextButton.disabled = !connected || busy;
}

function addMessage(speaker, text) {
  if (emptyState.isConnected) {
    emptyState.remove();
  }

  const item = document.createElement("li");
  item.className = `message message-${speaker}`;
  const label = document.createElement("span");
  label.className = "message-label";
  label.textContent = speaker === "student" ? "You" : patient?.name.split(" ")[0] ?? "Patient";
  const content = document.createElement("span");
  content.className = "message-content";
  content.textContent = text;
  item.append(label, content);
  transcriptList.append(item);
  transcriptList.scrollTop = transcriptList.scrollHeight;
  return { item, content };
}

function recordTranscriptEvent(speaker, text, turn, startMs, endMs, latency = {}) {
  const event = {
    session_id: sessionId,
    turn,
    speaker,
    text,
    t_start_ms: startMs,
    t_end_ms: endMs,
    latency,
  };
  transcriptEvents.push(event);
  return event;
}

function updateLatencySummary() {
  if (firstAudioLatencies.length === 0) {
    latencySummary.textContent = "";
    return;
  }
  const sorted = [...firstAudioLatencies].sort((a, b) => a - b);
  const p50 = sorted[Math.floor((sorted.length - 1) * 0.5)];
  const p95 = sorted[Math.ceil(sorted.length * 0.95) - 1];
  latencySummary.textContent = `response ${(p50 / 1000).toFixed(1)} s (p95 ${(p95 / 1000).toFixed(1)} s)`;
}

function resetSessionView() {
  transcriptList.replaceChildren(emptyState);
  emptyState.textContent = "Start a session to begin.";
  latencySummary.textContent = "";
  scoreSummary.textContent = "";
}

/* ---------- game: patient card, examinations, finish ---------- */

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

async function postJson(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Device-ID": getDeviceId() },
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail ?? "Request failed");
  }
  return data;
}

function getDeviceId() {
  const key = "vip-device-id";
  let deviceId = localStorage.getItem(key);
  if (!deviceId) {
    deviceId = crypto.randomUUID();
    localStorage.setItem(key, deviceId);
  }
  return deviceId;
}

function renderDailyStatus(status) {
  dailyStatus = status;
  const streak = Number(status.streak) || 0;
  // Duolingo-style: a flame and the number; the flame is lit once there's a streak going.
  streakDisplay.innerHTML = `<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2c.6 3.2-1 5.1-2.6 7C7.8 10.9 6 12.9 6 15.6A6 6 0 0 0 12 22a6 6 0 0 0 6-6.2c0-2.3-1.1-4-2.3-5.4-.2 1.4-.9 2.5-2 3 .6-3.6-.4-7.3-1.7-11.4z" fill="currentColor"/><path d="M12 22a3 3 0 0 1-3-3.1c0-1.6 1.2-2.6 2.1-3.6.2 1 .8 1.6 1.6 1.9.6-.9.8-1.9.6-3 1 1.1 1.7 2.4 1.7 3.8A3 3 0 0 1 12 22z" fill="#ffd36b"/></svg><b>${streak}</b>`;
  streakDisplay.classList.toggle("lit", streak > 0);
  streakDisplay.setAttribute("aria-label", `${streak} day streak`);
  dailyStatusElement.textContent = status.played_today
    ? "Today’s game is done. You can keep practising: extra patients don’t change your streak."
    : "";
  setSessionControls(false);
}

async function refreshDailyStatus() {
  startVoiceButton.disabled = true;
  startTextButton.disabled = true;
  dailyStatusElement.textContent = "Checking today’s game…";
  try {
    renderDailyStatus(await postJson("/api/game/status", {}));
  } catch (error) {
    dailyStatusElement.textContent = "Daily game status is unavailable. Please refresh to try again.";
    setStatus(error instanceof Error ? error.message : String(error), "error");
  }
}

async function startGame() {
  const game = await postJson("/api/game/start", { practice: Boolean(dailyStatus?.played_today) });
  patient = game;
  pointsSpent = 0;
  renderPatient();
  renderHood(game.showcase);
  return game.session_id;
}

function sentenceCase(text) {
  const value = String(text ?? "").trim();
  return value ? value[0].toUpperCase() + value.slice(1).toLowerCase() : "";
}

// One photo per sex and age band (files in avatars/, cropped square around the face).
// The server picks the photo (game.avatar) so it can keep back-to-back patients from looking alike.
function avatarFor(patient) {
  return `/static/assets/avatars/${patient.avatar ?? (patient.sex === "F" ? "f50" : "m50")}.jpg`;
}

function renderPatient() {
  patientCard.innerHTML = `
    <img class="patient-photo" src="${avatarFor(patient)}" alt="" width="72" height="72" />
    <span class="patient-info">
      <span class="patient-name">${escapeHtml(patient.name)}<span class="face" id="face">${FACES.calm}</span></span>
    </span>`;
  document.querySelector("#conversation-title").textContent = `Conversation with ${patient.name.split(" ")[0]}`;
  emptyState.textContent = "Nothing said yet.";
  costElement.textContent = "0 points used";
  costElement.hidden = false;
  document.querySelector("#open-transcript").hidden = false;
  resetClues();
  renderStack();
  applyDock();
  const groups = [...new Set(patient.actions.map((action) => action.group))];
  actionsElement.innerHTML = groups.length
    ? `<p class="exam-intro">Each check costs points. Results stay here once you've done it.</p>${groups.map((group) => {
      const items = patient.actions.filter((action) => action.group === group);
      return `<section class="exam-group"><h3 class="tgroup">${escapeHtml(group)}<span>${items.length}</span></h3><div class="tiles">${
        items.map((action) => `<button class="tile" data-id="${escapeHtml(action.id)}">
          <span class="tile-row"><span class="tile-label">${escapeHtml(action.label)}</span><span class="pts">${action.cost === 0 ? "free" : `-${action.cost} ${pointWord(action.cost)}`}</span></span>
        </button>`).join("")
      }</div></section>`;
    }).join("")}`
    : '<p class="summary-note">No examinations for this patient.</p>';
  actionsElement.querySelectorAll(".tile").forEach((tile) => tile.addEventListener("click", () => void examine(tile)));
}

function pointWord(count) {
  return count === 1 ? "pt" : "pts";
}

function setFace(face) {
  const element = document.querySelector("#face");
  if (!element || !face) {
    return;
  }
  element.textContent = FACES[face] ?? FACES.calm;
  element.classList.add("pop");
  setTimeout(() => element.classList.remove("pop"), 250);
}

async function examine(tile) {
  if (tile.classList.contains("done") || tile.dataset.busy || !sessionId) {
    return;
  }
  tile.dataset.busy = "1";
  try {
    const result = await postJson("/api/game/exam", { session_id: sessionId, action: tile.dataset.id });
    tile.classList.add("done");
    tile.setAttribute("aria-disabled", "true");
    const pts = tile.querySelector(".pts");
    if (pts) pts.textContent = "done";
    tile.insertAdjacentHTML("beforeend", `<ul class="res">${result.result.map((line) => `<li>${escapeHtml(line)}</li>`).join("")}</ul>`);
    pointsSpent = result.spent;
    costElement.textContent = `${pointsSpent} ${pointsSpent === 1 ? "point" : "points"} used`;
  } catch (error) {
    setStatus(error instanceof Error ? error.message : String(error), "error");
  } finally {
    delete tile.dataset.busy;
  }
}

function openFinish() {
  muteAudioCapture(true);
  modal.classList.remove("wide");
  overlay.hidden = false;
  modal.innerHTML = `
    <h2>What's your diagnosis?</h2>
    <p>You can't ask ${escapeHtml(patient?.name.split(" ")[0] ?? "the patient")} anything else after this.</p>
    <textarea id="diagnosis-input" placeholder="The most likely diagnosis"></textarea>
    <div class="modal-actions">
      <button class="pill-button" id="keep-going">Keep going</button>
      <button class="primary-button" id="submit-diagnosis">Submit</button>
    </div>`;
  document.querySelector("#diagnosis-input").focus();
  document.querySelector("#keep-going").addEventListener("click", () => {
    overlay.hidden = true;
    muteAudioCapture(false);
  });
  document.querySelector("#submit-diagnosis").addEventListener("click", () => void submitDiagnosis());
}

async function submitDiagnosis() {
  const input = document.querySelector("#diagnosis-input");
  const answer = input.value.trim();
  if (!answer) {
    input.focus();
    return;
  }
  document.querySelector("#submit-diagnosis").disabled = true;
  const finishedSession = sessionId;
  const patientName = patient?.name.split(" ")[0] ?? "The patient";
  cleanupSession();
  modal.innerHTML = `<div class="loading"><div class="spinner" aria-hidden="true"></div><h2>Reviewing your consultation…</h2>
    <p>Checking your history, your diagnosis and how you communicated.</p></div>`;
  try {
    const result = await postJson("/api/game/finish", { session_id: finishedSession, diagnosis: answer });
    // a showcase (practice) run doesn't use up today's game
    // a practice/showcase run leaves today's status as it was; the daily game marks today as played
    renderDailyStatus({ ...dailyStatus, played_today: result.practice ? dailyStatus.played_today : true,
      streak: result.streak });
    scoreSummary.textContent = result.correct ? "diagnosis correct" : "diagnosis missed";
    setStatus("Session finished");
    renderResultScreen(result, answer, patientName, finishedSession);
  } catch (error) {
    modal.innerHTML = `<h2>Something went wrong</h2><p>${escapeHtml(error instanceof Error ? error.message : String(error))}</p>
      <button class="primary-button" id="close-modal">Close</button>`;
    document.querySelector("#close-modal").addEventListener("click", () => { overlay.hidden = true; showStartScreen(); });
  }
}

function renderResultScreen(result, answer, patientName, finishedSession) {
  modal.classList.add("wide");
  modal.innerHTML = `
    <div class="verdict" aria-hidden="true">${result.correct ? "✓" : "?"}</div>
    <h2>${result.correct ? "Correct diagnosis!" : "Not quite"}</h2>
    <p class="result-sub">${result.correct ? "Well done." : `You said: “${escapeHtml(answer)}”`}</p>
    <div class="answer">${escapeHtml(result.diagnosis)}</div>
    ${scoreBreakdown(result, patientName)}
    ${communicationFeedback(result.communication, patientName)}
    <div class="modal-actions">
      <button class="pill-button" id="review">Review conversation</button>
      <button class="pill-button" id="daily-statistics">Daily statistics</button>
      <button class="primary-button" id="next-patient">Next patient</button>
    </div>
    <div class="share-result">
      <label for="share-result-text">📋 Share your result</label>
      <textarea id="share-result-text" rows="7" readonly aria-describedby="share-result-hint"></textarea>
      <p id="share-result-hint">Click to select all, then press Ctrl+C to copy.</p>
    </div>`;
  const shareText = document.querySelector("#share-result-text");
  shareText.value = resultShareText(result);
  shareText.addEventListener("click", () => shareText.select());
  shareText.addEventListener("focus", () => shareText.select());
  document.querySelector("#review").addEventListener("click", () => { overlay.hidden = true; openPanel("transcript-panel"); });
  document.querySelector("#daily-statistics").addEventListener(
    "click",
    () => void showDailyStatistics(result, answer, patientName, finishedSession),
  );
  document.querySelector("#next-patient").addEventListener("click", () => {
    overlay.hidden = true;
    modal.classList.remove("wide");
    showStartScreen();
  });
}

function scoreEmojiRow(value) {
  const score = Math.max(0, Math.min(100, Math.round(value)));
  const fullBlocks = Math.floor(score / 20);
  const partialBlock = score % 20 > 0;
  return `${"🟩".repeat(fullBlocks)}${partialBlock ? "🟨" : ""}${
    "⬜".repeat(5 - fullBlocks - Number(partialBlock))}`;
}

function resultShareText(result) {
  const date = dailyStatus?.challenge_date;
  const points = scorePoints(result);
  return [
    "🏥 VIP · Daily",
    date ? `📅 ${date}` : null,
    `🎯 ${result.correct ? "✅ Diagnosis correct" : "❌ Diagnosis missed"}`,
    `🏆 Score ${result.score}/100 ${scoreEmojiRow(result.score)}`,
    `🩺 History ${points.history} · 🎯 Diagnosis ${points.diagnosis} · 💬 Talk ${points.communication}${points.exams ? ` · 🧪 Tests ${points.exams}` : ""}`,
  ].filter(Boolean).join("\n");
}

async function showDailyStatistics(result, answer, patientName, finishedSession) {
  modal.innerHTML = `<div class="loading"><div class="spinner" aria-hidden="true"></div><h2>Loading daily statistics…</h2></div>`;
  try {
    const statistics = await postJson("/api/game/statistics", { session_id: finishedSession });
    renderStatisticsScreen(statistics, result, answer, patientName, finishedSession);
  } catch (error) {
    modal.innerHTML = `<h2>Statistics unavailable</h2>
      <p>${escapeHtml(error instanceof Error ? error.message : String(error))}</p>
      <div class="modal-actions"><button class="pill-button" id="back-to-results">Back to results</button></div>`;
    document.querySelector("#back-to-results").addEventListener(
      "click",
      () => renderResultScreen(result, answer, patientName, finishedSession),
    );
  }
}

function renderStatisticsScreen(statistics, result, answer, patientName, finishedSession) {
  const { your_result: yours, other_players: others, peer_count: peerCount } = statistics;
  const correctRate = others.diagnosis_correct_percentage === null
    ? "Not enough data"
    : `${others.diagnosis_correct_percentage}% (${others.diagnosis_correct_count}/${peerCount})`;
  const averageTurns = others.average_turns === null ? "Not enough data" : `${others.average_turns} turns`;
  const topPercentage = statistics.top_percentage === null ? "Not enough data" : `Top ${statistics.top_percentage}%`;
  const diagnosisComparison = peerCount
    ? `${correctRate} of other players got it right.`
    : "No peer results for this patient yet.";
  const turnsComparison = others.average_turns === null
    ? "No peer turn data yet."
    : `Other players averaged ${averageTurns}.`;
  const moods = others.patient_moods.length
    ? others.patient_moods.map(({ mood, count }) => `${escapeHtml(mood)}: ${count}`).join(" · ")
    : "No other results yet";
  const feedbackList = (items, threshold) => items.length
    ? `<ul>${items.map((item) => `<li>${escapeHtml(item.label)} — ${item.score}/5; ${
      item.other_players} of ${peerCount} other players ${threshold}</li>`).join("")}</ul>`
    : "<p>Not enough communication feedback to compare.</p>";

  modal.innerHTML = `
    <h2>Daily statistics</h2>
    <p class="statistics-intro">Compared with ${peerCount} other completed game${peerCount === 1 ? "" : "s"}
      for this case on ${escapeHtml(statistics.challenge_date)}.</p>
    <div class="statistics-grid">
      <article class="statistics-card"><span>Your diagnosis</span>
        <strong>${yours.diagnosis_correct ? "Correct" : "Missed"}</strong>
        <p>${diagnosisComparison}</p></article>
      <article class="statistics-card"><span>Turns taken</span>
        <strong>${yours.turns ?? "–"}</strong><p>${turnsComparison}</p></article>
      <article class="statistics-card"><span>Overall score rank</span>
        <strong>${topPercentage}</strong>
        <p>Your score: ${yours.score ?? "–"}/100. Lower top % means a higher rank.</p></article>
      <article class="statistics-card"><span>Exams used</span>
        <strong>${yours.exams ?? 0}</strong><p>${others.used_exams_count} of ${peerCount} other players used exams.</p></article>
      <article class="statistics-card"><span>Missed diagnoses</span>
        <strong>${others.missed_diagnosis_count}</strong><p>Other players who missed the diagnosis.</p></article>
      <article class="statistics-card"><span>Patient mood</span>
        <strong>${escapeHtml(yours.patient_mood ?? "Unknown")}</strong><p>Others: ${moods}</p></article>
    </div>
    <div class="statistics-feedback">
      <section><h3>What went well</h3>${feedbackList(yours.went_well, "also scored this highly")}</section>
      <section><h3>What could improve</h3>${feedbackList(yours.needs_work, "also had room to improve here")}</section>
    </div>
    <div class="modal-actions">
      <button class="pill-button" id="back-to-results">Back to results</button>
      <button class="primary-button" id="stats-next-patient">Next patient</button>
    </div>`;
  document.querySelector("#back-to-results").addEventListener(
    "click",
    () => renderResultScreen(result, answer, patientName, finishedSession),
  );
  document.querySelector("#stats-next-patient").addEventListener("click", () => {
    overlay.hidden = true;
    modal.classList.remove("wide");
    showStartScreen();
  });
}

// How each part of the consultation added to (or took from) the clinical score out of 100.
// One total out of 100 and the parts that make it up (they add up exactly, see game.finish()).
function scorePoints(result) {
  return result.points ?? {  // results from before the parts were sent
    history: result.history_points ?? 0, diagnosis: result.correct ? 30 : 0, communication: 0, exams: -(result.spent ?? 0),
  };
}

function scoreBreakdown(result, patientName) {
  const points = scorePoints(result);
  const max = result.points_max ?? { history: 45, diagnosis: 30, communication: 25 };
  const rows = [
    { key: "history", label: "History taking", value: points.history, max: max.history,
      detail: `${result.clues_found} of ${result.clues_total} key clues · ${result.questions} ${result.questions === 1 ? "question" : "questions"}` },
    { key: "diagnosis", label: "Diagnosis", value: points.diagnosis, max: max.diagnosis, detail: result.correct ? "correct" : "missed" },
    { key: "communication", label: "Communication", value: points.communication, max: max.communication,
      detail: result.communication ? `how you talked with ${patientName}` : (result.communication_error ?? "nothing to assess") },
    { key: "exams", label: "Exams & tests", value: points.exams,
      detail: `${result.exams} done${result.spent ? `, ${result.spent} ${result.spent === 1 ? "point" : "points"}` : ""}` },
  ];
  const sign = (value) => (value < 0 ? `−${-value}` : `+${value}`);
  const gained = rows.filter((r) => r.value > 0);
  return `
    <section class="total-score" aria-label="Total score ${result.score} out of 100">
      <p class="total-label">Total score</p>
      <p class="total-value"><b>${result.score}</b><small>/ 100</small></p>
      <div class="total-bar" aria-hidden="true">${gained.map((r) => `<i class="tb-${r.key}" style="width:${r.value}%"></i>`).join("")}${
        // the exam cost is taken off the end of what was earned, so the solid part ends at the total
        points.exams < 0 ? `<i class="tb-cost" style="left:${result.score}%;width:${Math.min(-points.exams, gained.reduce((a, r) => a + r.value, 0) - result.score)}%"></i>` : ""}</div>
      <div class="breakdown">
        ${rows.map((row) => `
          <div class="bd-row${row.value < 0 ? " bd-minus" : ""}">
            <i class="bd-dot tb-${row.key}" aria-hidden="true"></i>
            <div class="bd-label"><span>${row.label}</span><small>${escapeHtml(row.detail)}</small></div>
            <b>${sign(row.value)}${row.max ? `<small> / ${row.max}</small>` : ""}</b>
          </div>`).join("")}
        <div class="bd-row bd-total"><span>Total</span><b>${result.score}<small> / 100</small></b></div>
      </div>
    </section>`;
}

function communicationFeedback(feedback, patientName) {
  if (!feedback) return "";
  const dims = feedback.dimensions.map((dim) => `
    <div class="dim">
      <div class="dim-head"><span>${escapeHtml(dim.label)}</span><span>${dim.score}/5</span></div>
      <div class="dim-bar" role="img" aria-label="${dim.score} out of 5"><i style="width:${dim.score * 20}%"></i></div>
      ${dim.comment ? `<p>${escapeHtml(dim.comment)}</p>` : ""}
    </div>`).join("");
  const list = (items) => items.length ? `<ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>` : "<p>–</p>";
  return `
    <p class="fb-section">How you communicated</p>
    <div class="dims">${dims}</div>
    <div class="fb-lists">
      <div class="fb-card fb-good"><p class="fb-card-title"><span aria-hidden="true">✓</span>What went well</p>${list(feedback.strengths)}</div>
      <div class="fb-card fb-next"><p class="fb-card-title"><span aria-hidden="true">→</span>Try next time</p>${list(feedback.improvements)}</div>
    </div>
    ${feedback.patient_perspective ? `<figure class="patient-felt">
      <figcaption>How ${escapeHtml(patientName)} felt</figcaption>
      <blockquote>${escapeHtml(feedback.patient_perspective)}</blockquote>
      <p>— ${escapeHtml(patientName)}</p>
    </figure>` : ""}
`;
}

function showStartScreen() {
  closePanels();
  document.body.classList.remove("docked");
  consultView.hidden = true;
  startScreen.hidden = false;
  costElement.hidden = true;
  document.querySelector("#open-transcript").hidden = true;
  openCluesButton.hidden = true;
  patient = undefined;
  setStatus("Not connected");
}

/* ---------- showcase mode: the patient's hidden side, for demos (server runs with VIP_SHOWCASE=1) ---------- */

const hoodBody = document.querySelector("#hood-body");
const ARCHETYPE_LABELS = {
  anxious: "The worrier", chatty: "The talker", downplayer: "The downplayer", stoic: "The stoic",
  irritable: "The irritable one", embarrassed: "The embarrassed one", researcher: "The self-researcher",
};
// Only the traits that stand out are worth a word.
const TRAIT_WORDS = {
  openness: ["guarded", "opens up easily"], verbosity: ["few words", "talkative"],
  anxiety: ["calm", "anxious"], health_literacy: ["no medical vocabulary", "medically savvy"],
};
let hoodHiding = new Map(); // fact id -> what they're playing down
let hoodSecretIds = new Set();
let hoodUncovered = new Set();

function traitWords(traits) {
  return Object.entries(TRAIT_WORDS)
    .map(([key, [low, high]]) => (traits[key] <= 0.35 ? low : traits[key] >= 0.65 ? high : null))
    .filter(Boolean);
}

function renderHood(hood) {
  const on = Boolean(hood);
  document.body.classList.toggle("showcase", on);
  document.querySelector("#open-hood").hidden = !on;
  hoodHiding = new Map();
  hoodUncovered = new Set();
  hoodSecretIds = new Set((hood?.secrets ?? []).map((secret) => secret.id));
  if (!on) return;
  const p = hood.persona;
  hoodBody.innerHTML = `
    <section class="ghost-block">
      <p class="ghost-label">Character</p>
      <p class="ghost-title">${escapeHtml(ARCHETYPE_LABELS[p.archetype] ?? p.archetype)}</p>
      <p class="ghost-line">${escapeHtml([p.occupation, ...traitWords(p.traits)].join(" · "))}</p>
      <p class="ghost-line ghost-soft">Worried: ${escapeHtml(p.worry)}</p>
    </section>
    <section class="ghost-block">
      <p class="ghost-label">Mood</p>
      <p class="ghost-line" id="hood-mood">${escapeHtml(hood.mood.text)}</p>
    </section>
    <section class="ghost-block" id="hood-thought-block" hidden>
      <p class="ghost-label">Thinking, not saying</p>
      <p class="ghost-thought" id="hood-thought"></p>
    </section>
    <section class="ghost-block">
      <p class="ghost-label">Hiding</p>
      <ul class="ghost-hiding" id="hood-hiding"><li class="ghost-soft">Nothing yet.</li></ul>
    </section>
    <section class="ghost-block">
      <p class="ghost-label">Secrets <span id="hood-uncovered">0 / ${hoodSecretIds.size}</span></p>
      <i class="ghost-progress"><b id="hood-progress"></b></i>
      <ul class="ghost-secrets">${hood.secrets.map((secret) => `
        <li class="ghost-secret" data-id="${escapeHtml(secret.id)}">
          <span class="ghost-clamp"><span class="ghost-topic">${escapeHtml(secret.topic)}</span>${escapeHtml(secret.truth)}</span></li>`).join("")}</ul>
    </section>`;
}

function updateHood(turn) {
  if (!document.body.classList.contains("showcase")) return;
  const reasons = turn.mood.reasons.length ? ` · because of ${turn.mood.reasons.join(", ")}` : "";
  document.querySelector("#hood-mood").textContent = turn.mood.text + reasons;
  const thoughtBlock = document.querySelector("#hood-thought-block");
  thoughtBlock.hidden = !turn.thought;
  document.querySelector("#hood-thought").textContent = turn.thought ? `“${turn.thought}”` : "";

  for (const fact of turn.revealed) {
    hoodHiding.delete(fact.id);
    if (hoodSecretIds.has(fact.id)) hoodUncovered.add(fact.id);
  }
  for (const fact of turn.held_back) hoodHiding.set(fact.id, fact);
  hoodBody.querySelectorAll(".ghost-secret").forEach((item) => {
    const found = hoodUncovered.has(item.dataset.id);
    if (found && !item.classList.contains("found")) {
      item.classList.add("found", "just-found");
      setTimeout(() => item.classList.remove("just-found"), 1800);
    }
    item.classList.toggle("hiding", !found && hoodHiding.has(item.dataset.id));
  });
  const list = document.querySelector("#hood-hiding");
  list.innerHTML = hoodHiding.size
    ? [...hoodHiding.values()].map((fact) => `<li>
        <span class="ghost-topic">${escapeHtml(fact.topic)}</span>
        ${fact.said ? `says “${escapeHtml(fact.said)}”` : "dodged the question"}
        <small>really: ${escapeHtml(fact.truth)}</small></li>`).join("")
    : '<li class="ghost-soft">Nothing right now.</li>';
  const total = hoodSecretIds.size || 1;
  document.querySelector("#hood-uncovered").textContent = `${hoodUncovered.size} / ${hoodSecretIds.size}`;
  document.querySelector("#hood-progress").style.width = `${(hoodUncovered.size / total) * 100}%`;
}

/* ---------- showcase: run diagnostics (the five "hard parts" from the challenge brief) ---------- */

const STAGES = [
  ["transcription", "Speech to text"], ["patient_llm", "Patient model"], ["tts", "Patient voice"],
];

function percentile(values, q) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * q) - 1))];
}

const seconds = (ms) => (ms == null ? "–" : `${(ms / 1000).toFixed(1)} s`);

// Per patient reply: time from the student's release (or Send) to the first audio, split into stages.
function latencyRows() {
  return transcriptEvents.filter((e) => e.speaker === "patient" && e.latency).map((e) => {
    const l = e.latency;
    const stages = STAGES.map(([key]) => Math.max(0, l[key] ?? 0));
    const known = stages.reduce((a, b) => a + b, 0);
    const total = l.e2e_ms ?? l.server_total ?? known;
    return { turn: e.turn, stages, other: Math.max(0, total - known), total };
  });
}

function latencyCard() {
  const rows = latencyRows();
  const totals = rows.map((r) => r.total);
  const p50 = percentile(totals, 0.5);
  const p95 = percentile(totals, 0.95);
  const avg = (i) => (rows.length ? rows.reduce((sum, r) => sum + (i < 0 ? r.other : r.stages[i]), 0) / rows.length : 0);
  // stages that didn't happen (typed questions have no speech-to-text) are left out, not shown as 0 s
  const parts = [...STAGES.map(([, label], i) => [label, avg(i), `s${i}`]), ["Network & playback", avg(-1), "s3"]]
    .filter(([, v]) => v >= 5);
  const typed = rows.filter((r) => !r.stages[0]).length;
  const sum = parts.reduce((a, [, v]) => a + v, 0) || 1;
  const max = Math.max(1, ...totals);
  return `
    <section class="diag-card">
      <p class="diag-kicker">1 · Latency</p>
      <div class="diag-big"><b>${seconds(p50)}</b><span>median, end of question → first word</span></div>
      <p class="diag-sub">p95 ${seconds(p95)} · ${rows.length} ${rows.length === 1 ? "reply" : "replies"} measured${
        typed ? ` · ${typed === rows.length ? "all" : typed} typed, so no speech-to-text` : ""}</p>
      ${rows.length ? `
      <div class="diag-stack" role="img" aria-label="Average time per stage">${parts.map(([label, v, cls]) =>
        `<i class="${cls}" style="width:${(v / sum) * 100}%" title="${label}: ${seconds(v)}"></i>`).join("")}</div>
      <ul class="diag-legend">${parts.map(([label, v, cls]) => `<li><i class="${cls}"></i>${label}<b>${seconds(v)}</b></li>`).join("")}</ul>
      <div class="diag-turns">${rows.map((r) => `
        <div class="diag-turn" title="Turn ${r.turn}: ${seconds(r.total)}"><span style="height:${(r.total / max) * 100}%">${
          [...r.stages, r.other].map((v, i) => `<i class="s${i}" style="flex:${v}"></i>`).join("")}</span><small>${r.turn}</small></div>`).join("")}
      </div>` : '<p class="diag-empty">Talk to the patient first.</p>'}
    </section>`;
}

function check(ok, label, detail = "") {
  return `<li class="${ok ? "ok" : "bad"}"><span aria-hidden="true">${ok ? "✓" : "!"}</span><div>${label}${detail ? `<small>${detail}</small>` : ""}</div></li>`;
}

function stat(value, total, label) {
  return `<div class="diag-stat"><b>${value}${total != null ? `<small>/${total}</small>` : ""}</b><span>${label}</span></div>`;
}

function moodChart(mood) {
  if (mood.length < 2) return '<p class="diag-empty">The mood line appears after two replies.</p>';
  const line = (key) => mood.map((m, i) => `${(i / (mood.length - 1)) * 100},${30 - m[key] * 28 - 1}`).join(" ");
  return `<svg class="diag-mood" viewBox="0 0 100 30" preserveAspectRatio="none" role="img" aria-label="Mood over the consultation">
      <polyline class="anx" points="${line("anxiety")}" /><polyline class="irr" points="${line("irritation")}" /></svg>
    <ul class="diag-legend diag-legend-inline"><li><i class="anx"></i>Anxiety</li><li><i class="irr"></i>Irritation</li></ul>`;
}

function renderDiagnostics(d) {
  const dis = d.disclosure, con = d.consistency, tt = d.turn_taking, per = d.personality;
  const list = (items) => items.map((x) => `turn ${x.turn}: “${escapeHtml(x.term ?? x.word ?? x.text)}”`).join(", ");
  modal.innerHTML = `
    <div class="diag-head">
      <div><h2>Run diagnostics</h2>
        <p>${escapeHtml(d.patient.name)}, ${d.patient.age} · ${escapeHtml(ARCHETYPE_LABELS[d.patient.archetype] ?? d.patient.archetype)} · ${d.turns} ${d.turns === 1 ? "turn" : "turns"}</p></div>
      <div class="diag-actions"><button class="pill-button" id="diag-refresh">Refresh</button><button class="primary-button" id="diag-close">Close</button></div>
    </div>
    <div class="diag-grid">
      ${latencyCard()}
      <section class="diag-card">
        <p class="diag-kicker">2 · Selective disclosure</p>
        <div class="diag-stats">
          ${stat(dis.facts_revealed, dis.facts_total, "case facts revealed")}
          ${stat(dis.probe_revealed, dis.probe_total, "only on a specific question")}
          ${stat(dis.secrets_uncovered, dis.secrets_total, "secrets uncovered")}
          ${stat(dis.golden_found, dis.golden_total, "key clues found")}
        </div>
        <p class="diag-sub">${dis.brush_offs} brushed off at first · ${dis.volunteered} volunteered unprompted · ${dis.negatives_confirmed} things ruled out</p>
      </section>
      <section class="diag-card">
        <p class="diag-kicker">3 · Consistency</p>
        <ul class="diag-checks">
          ${check(!con.diagnosis_in_prompt, "Diagnosis never given to the patient model", "it isn't in the patient's prompt at all")}
          ${check(!con.diagnosis_leaks.length, "Patient never named a diagnosis", con.diagnosis_leaks.length ? list(con.diagnosis_leaks) : "")}
          ${check(!con.character_breaks.length, "Stayed in character", con.character_breaks.length ? list(con.character_breaks) : "no AI / prompt talk")}
          ${check(!con.jargon_first.length, "No medical jargon before the student used it", con.jargon_first.length ? list(con.jargon_first) : "")}
          ${check(true, `${con.answers_pinned} answers pinned`, "repeated in the patient's own words if asked again")}
        </ul>
      </section>
      <section class="diag-card">
        <p class="diag-kicker">4 · Turn-taking</p>
        <div class="diag-stats">
          ${stat(tt.interruptions, null, "interruptions handled")}
          ${stat(tt.reply_words_avg, null, "words per reply")}
          ${stat(tt.reply_sentences_max, null, "longest reply, sentences")}
          ${stat(tt.replies_over_3_sentences, null, "replies over 3 sentences")}
        </div>
      </section>
      <section class="diag-card diag-wide">
        <p class="diag-kicker">5 · Personality</p>
        <div class="diag-person">
          <div>${moodChart(per.mood)}</div>
          <div>
            <p class="diag-sub">Emotions in the voice</p>
            <div class="diag-chips">${Object.entries(per.emotions).map(([e, n]) => `<span>${escapeHtml(e)} ×${n}</span>`).join("") || "–"}</div>
            <p class="diag-sub">${per.thoughts} private thoughts · mood moved by ${[...new Set(per.mood.flatMap((m) => m.reasons))].map(escapeHtml).join(", ") || "nothing yet"}</p>
          </div>
        </div>
      </section>
    </div>`;
  document.querySelector("#diag-close").addEventListener("click", closeDiagnostics);
  document.querySelector("#diag-refresh").addEventListener("click", () => void openDiagnostics());
}

let diagnosticsOpen = false;
function closeDiagnostics() {
  diagnosticsOpen = false;
  overlay.hidden = true;
  modal.classList.remove("wide", "diag");
}

async function openDiagnostics() {
  if (!sessionId) return;
  diagnosticsOpen = true;
  modal.classList.add("wide", "diag");
  overlay.hidden = false;
  try {
    renderDiagnostics(await postJson("/api/showcase/diagnostics", { session_id: sessionId }));
  } catch (error) {
    modal.innerHTML = `<h2>Diagnostics unavailable</h2><p>${escapeHtml(error instanceof Error ? error.message : String(error))}</p>
      <button class="primary-button" id="diag-close">Close</button>`;
    document.querySelector("#diag-close").addEventListener("click", closeDiagnostics);
  }
}
document.querySelector("#open-diagnostics").addEventListener("click", () => void openDiagnostics());
document.addEventListener("keydown", (event) => { if (event.key === "Escape" && diagnosticsOpen) closeDiagnostics(); });

/* ---------- calm layout: latest exchange, panels, mic pause, text toggle ---------- */

// The stage shows the last few messages as a stack: the newest is big at the bottom, and each new
// message pushes the older ones up, smaller and fainter (last in, first shown).
const stackElement = document.querySelector("#stack");
const STACK_SIZE = 4;
const stackItems = new Map(); // transcript <li> -> stack <li>

function renderStack() {
  const messages = [...transcriptList.querySelectorAll(".message")].slice(-STACK_SIZE);
  for (const [source, item] of stackItems) {
    if (!messages.includes(source)) {
      item.remove();
      stackItems.delete(source);
    }
  }
  stackElement.querySelector(".stack-hint")?.remove();
  if (messages.length === 0) {
    if (patient) {
      stackElement.insertAdjacentHTML("beforeend", `<li class="stack-hint">Say hello to ${escapeHtml(patient.name.split(" ")[0])}.</li>`);
    }
    return;
  }
  messages.forEach((source, index) => {
    let item = stackItems.get(source);
    const isNew = !item;
    if (isNew) {
      item = document.createElement("li");
      stackItems.set(source, item);
    }
    const speaker = source.classList.contains("message-student") ? "student" : "patient";
    const label = document.createElement("span");
    label.className = "stack-label";
    label.textContent = speaker === "student" ? "You" : patient?.name.split(" ")[0] ?? "Patient";
    const text = document.createElement("span");
    text.className = "stack-text";
    // Clone the nodes so the clue highlights in patient messages show here too.
    const content = source.querySelector(".message-content");
    text.append(...[...(content?.childNodes ?? [])].map((node) => node.cloneNode(true)));
    item.replaceChildren(label, text);
    item.className = `stack-item stack-${speaker} age-${messages.length - 1 - index}${isNew ? " entering" : ""}`;
    stackElement.append(item);
    if (isNew) requestAnimationFrame(() => requestAnimationFrame(() => item.classList.remove("entering")));
  });
}
new MutationObserver(renderStack).observe(transcriptList, { childList: true, subtree: true, characterData: true });

const scrim = document.querySelector("#scrim");
const wideScreen = window.matchMedia("(min-width: 1200px)");
function applyDock() {
  // Dock the exam panel and conversation beside the orb on wide screens, during a consultation only.
  document.body.classList.toggle("docked", wideScreen.matches && !consultView.hidden);
}
wideScreen.addEventListener("change", applyDock);
function closePanels() {
  document.querySelectorAll(".panel").forEach((panel) => { panel.hidden = true; });
  scrim.hidden = true;
  settingsButtons.forEach((button) => button.setAttribute("aria-expanded", "false"));
}
function openPanel(id) {
  closePanels();
  document.querySelector(`#${id}`).hidden = false;
  scrim.hidden = false;
  settingsButtons.forEach((button) => button.setAttribute("aria-expanded", String(id === "settings-panel")));
}
settingsButtons.forEach((button) => button.addEventListener("click", () => openPanel("settings-panel")));
document.querySelector("#open-exam").addEventListener("click", () => openPanel("exam-panel"));
document.querySelector("#open-transcript").addEventListener("click", () => openPanel("transcript-panel"));
openCluesButton.addEventListener("click", () => openPanel("clues-panel"));
document.querySelector("#open-hood").addEventListener("click", () => openPanel("hood-panel"));
document.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", closePanels));
scrim.addEventListener("click", closePanels);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !scrim.hidden) closePanels();
});

/* ---------- Talk / Type: the chosen mode is the big button in the middle ---------- */

const micToggle = document.querySelector("#mic-toggle");
const typeToggle = document.querySelector("#toggle-text");
const micControl = micToggle.closest(".control");
const typeControl = typeToggle.closest(".control");
const controlsNav = document.querySelector(".controls");
let inputMode = "talk";

function setMode(mode) {
  inputMode = mode;
  document.body.dataset.mode = mode;
  const [main, other] = mode === "talk" ? [micControl, typeControl] : [typeControl, micControl];
  main.classList.add("is-main");
  other.classList.remove("is-main");
  controlsNav.append(main, other); // Examine stays first, then the main mode, then the other one
  textForm.hidden = mode !== "type";
  micToggle.setAttribute("aria-label", mode === "talk" ? "Hold to talk" : "Switch to talking");
  typeToggle.setAttribute("aria-label", mode === "type" ? "Focus the text box" : "Switch to typing");
  updateMicLabel();
}

async function switchToTalk() {
  if (!microphone) {
    try {
      microphone = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      await startAudioCapture(microphone);
      connectVisualizerInput(microphone);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error), "error");
      return;
    }
  }
  isVoiceSession = true;
  micPaused = false;
  setMode("talk");
  audioProcessor?.port.postMessage({ type: "set_vad_enabled", enabled: voiceInputMode === "automatic" });
  muteAudioCapture(voiceInputMode !== "automatic");
  setStatus(readyStatus(), "connected");
}

function switchToType() {
  cancelHold();
  if (microphone) {
    micPaused = true; // stop listening while typing
    muteAudioCapture(true);
  }
  setMode("type");
  setStatus("Type your question", "connected");
  textInput.focus();
}

function updateMicLabel() {
  micToggle.classList.toggle("holding", isHolding);
  const label = inputMode !== "talk" ? "Talk"
    : isHolding ? "Release to send"
    : releasePending ? "Sending…"
    : isPatientSpeaking ? "Hold to interrupt"
    : voiceInputMode === "automatic" ? "Speak naturally" : "Hold to talk";
  document.querySelector("#mic-label").textContent = label;
  micToggle.setAttribute("aria-label", inputMode !== "talk" ? "Switch to talking" : label);
}

function readyStatus() {
  return voiceInputMode === "automatic" ? AUTOMATIC_READY_STATUS : READY_STATUS;
}

function resetAutomaticVad() {
  vadNoiseFloor = 0.002;
  vadSpeechMs = 0;
  vadSilenceMs = 0;
  vadPreRoll = [];
}

function cancelCurrentAudioTurn() {
  clearTimeout(turnFlushTimer);
  clearTimeout(turnFlushFallbackTimer);
  turnFlushTimer = undefined;
  turnFlushFallbackTimer = undefined;
  if (activeTurn) turnNumber = Math.max(0, turnNumber - 1);
  activeTurn = undefined;
  speechChunks = [];
  releasePending = false;
  setHolding(false);
  resetAutomaticVad();
  muteAudioCapture(true);
  updateMicLabel();
}

automaticVoiceToggle.addEventListener("change", () => {
  cancelCurrentAudioTurn();
  voiceInputMode = automaticVoiceToggle.checked ? "automatic" : "push-to-talk";
  localStorage.setItem("vip-voice-input-mode", voiceInputMode);
  document.body.dataset.voiceInput = voiceInputMode;
  audioProcessor?.port.postMessage({ type: "set_vad_enabled", enabled: voiceInputMode === "automatic" });
  updateMicLabel();
  if (isVoiceSession && inputMode === "talk") {
    muteAudioCapture(voiceInputMode !== "automatic");
    if (!isTurnInProgress) setStatus(readyStatus(), "connected");
  }
});

function canHold() {
  return inputMode === "talk" && isVoiceSession && audioProcessor && !consultView.hidden && overlay.hidden
    && (isPatientSpeaking || !isTurnInProgress) && !activeTurn && !releasePending;
}

function startAutomaticTurn() {
  const preRoll = vadPreRoll.slice();
  vadPreRoll = [];
  beginStudentTurn("automatic");
  if (activeTurn) {
    speechChunks = preRoll;
    vadSilenceMs = 0;
  }
}

function finishAutomaticTurn() {
  if (activeTurn?.source !== "automatic" || releasePending || isHolding) return;
  scheduleTurnFlush();
}

function scheduleTurnFlush() {
  if (releasePending) return;
  releasePending = true;
  updateMicLabel();
  turnFlushTimer = setTimeout(() => {
    audioProcessor?.port.postMessage({ type: "flush" });
    turnFlushFallbackTimer = setTimeout(endReleasedTurn, 400);
  }, RELEASE_TAIL_MS);
}

function handleAutomaticVad({ rms, durationMs }) {
  if (voiceInputMode !== "automatic" || inputMode !== "talk" || !isVoiceSession
    || micPaused || isHolding || isPatientSpeaking || isTurnInProgress || releasePending
    || consultView.hidden || !overlay.hidden) {
    return;
  }
  const threshold = Math.max(VAD_START_THRESHOLD, vadNoiseFloor * 3);
  const voiced = rms >= threshold;
  const frameMs = durationMs || 40;
  if (activeTurn) {
    vadSilenceMs = voiced ? 0 : vadSilenceMs + frameMs;
    if (vadSilenceMs >= VAD_END_SILENCE_MS) finishAutomaticTurn();
    return;
  }
  if (voiced) {
    vadSpeechMs += frameMs;
    if (vadSpeechMs >= VAD_START_MS) {
      vadSpeechMs = 0;
      startAutomaticTurn();
    }
  } else {
    vadSpeechMs = 0;
    vadNoiseFloor = Math.min(0.01, vadNoiseFloor * 0.96 + rms * 0.04);
  }
}

function pressToTalk() {
  if (isHolding || !canHold()) {
    return;
  }
  interruptPatient(); // talking over the patient cuts them off where they are
  setHolding(true);
  updateMicLabel();
  muteAudioCapture(false);
  beginStudentTurn();
}

function releaseToTalk() {
  if (!isHolding) {
    return;
  }
  setHolding(false);
  updateMicLabel();
  if (!activeTurn) {
    muteAudioCapture(true);
    return;
  }
  if (nowMs() - activeTurn.startMs < MIN_HOLD_MS) {
    cancelHold();
    setStatus(readyStatus(), "connected");
    return;
  }
  // A short tail, then ask the recorder for its last partial block; the turn ends when it arrives,
  // or after a moment anyway, so a recorder that never answers cannot leave the turn hanging.
  scheduleTurnFlush();
}

function endReleasedTurn() {
  if (!releasePending) return;
  clearTimeout(turnFlushTimer);
  clearTimeout(turnFlushFallbackTimer);
  turnFlushTimer = undefined;
  turnFlushFallbackTimer = undefined;
  releasePending = false;
  updateMicLabel();
  void finishStudentTurn();
}

// Drop a hold without sending it (tap too short, switched to typing, session ended).
function cancelHold() {
  cancelCurrentAudioTurn();
}

micToggle.addEventListener("click", () => {
  if (inputMode !== "talk") void switchToTalk();
});
micToggle.addEventListener("pointerdown", (event) => {
  if (inputMode !== "talk") return;
  event.preventDefault();
  micToggle.setPointerCapture(event.pointerId); // a release outside the button still ends the turn
  pressToTalk();
});
for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
  micToggle.addEventListener(type, () => releaseToTalk());
}
micToggle.addEventListener("contextmenu", (event) => event.preventDefault()); // long press on mobile
function isSpaceForTalk(event) {
  return event.code === "Space" && !/^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) && inputMode === "talk";
}
window.addEventListener("keydown", (event) => {
  if (!isSpaceForTalk(event)) return;
  event.preventDefault(); // no page scroll, no click on a focused button
  if (!event.repeat) pressToTalk();
});
window.addEventListener("keyup", (event) => {
  if (!isSpaceForTalk(event)) return;
  event.preventDefault();
  releaseToTalk();
});
window.addEventListener("blur", () => releaseToTalk()); // Space released in another window
typeToggle.addEventListener("click", () => {
  if (inputMode !== "type") switchToType();
  else textInput.focus();
});

/* ---------- live orb: follows the real audio of the microphone and the patient's voice ---------- */

let vizContext;
let outputAnalyser;
let inputAnalyser;
let inputSource;
let smoothedLevel = 0;
const orbElement = document.querySelector("#consult .orb");
const barElements = [...document.querySelectorAll("#bars i")];
const frequencyData = new Uint8Array(128);

function ensureVisualizer() {
  // Called from a click, so the audio context is allowed to start. Patient audio is routed through
  // it only once it is running, so a blocked context can never silence the patient.
  try {
    if (!vizContext) {
      vizContext = new AudioContext();
    }
    void vizContext.resume().then(() => {
      if (!outputAnalyser && vizContext.state === "running") {
        const source = vizContext.createMediaElementSource(audioElement);
        outputAnalyser = vizContext.createAnalyser();
        outputAnalyser.fftSize = 256;
        source.connect(outputAnalyser);
        outputAnalyser.connect(vizContext.destination);
      }
    });
  } catch {
    vizContext = undefined;
  }
}

function connectVisualizerInput(stream) {
  if (!vizContext) return;
  inputSource?.disconnect();
  inputSource = vizContext.createMediaStreamSource(stream);
  inputAnalyser = vizContext.createAnalyser();
  inputAnalyser.fftSize = 256;
  inputSource.connect(inputAnalyser); // analysis only, never to the speakers
}

function audioBands(analyser) {
  analyser.getByteFrequencyData(frequencyData);
  const bands = barElements.map((_, index) => {
    const from = 2 + index * 6;
    let sum = 0;
    for (let bin = from; bin < from + 6; bin += 1) sum += frequencyData[bin];
    return sum / 6 / 255;
  });
  return { bands, level: bands.reduce((a, b) => a + b, 0) / bands.length };
}

function drawVisualizer() {
  requestAnimationFrame(drawVisualizer);
  if (consultView.hidden) return;
  let analyser;
  if (isPatientSpeaking) analyser = outputAnalyser;
  else if (inputMode === "talk" && (isHolding || voiceInputMode === "automatic") && !micPaused) analyser = inputAnalyser;
  const { bands, level } = analyser ? audioBands(analyser) : { bands: barElements.map(() => 0), level: 0 };
  smoothedLevel = smoothedLevel * 0.7 + level * 0.3;
  orbElement.style.setProperty("--lvl", Math.min(1, smoothedLevel * 2.2).toFixed(3));
  document.body.dataset.audio = smoothedLevel > 0.045 ? "on" : "off";
  bands.forEach((band, index) => {
    barElements[index].style.transform = `scaleY(${(0.15 + Math.min(1, band * 1.6) * 0.85).toFixed(3)})`;
  });
}
requestAnimationFrame(drawVisualizer);

/* ---------- clues: what the patient gave away, highlighted as it is said ---------- */

// The starting point every student gets for free: age and why the patient came. Not a found clue.
function visitClue() {
  const item = document.createElement("li");
  item.className = "clue clue-visit";
  item.innerHTML = `<span class="clue-topic">Reason for visit</span>
    <span class="clue-phrase">${escapeHtml(sentenceCase(patient.complaint))}</span>
    <span class="clue-meta">${escapeHtml(String(patient.age))} years old</span>`;
  return item;
}

function resetClues() {
  cluesFound = 0;
  cluesList.replaceChildren(cluesEmpty, ...(patient ? [visitClue()] : []));
  document.querySelector("#clues-total").textContent = "0";
  document.querySelector("#clue-count-number").textContent = "0";
  openCluesButton.hidden = false;
}

const foldQuotes = (text) => text.toLowerCase().replace(/[’‘]/g, "'");

function highlightPhrase(container, phrase, animate = true) {
  const needle = foldQuotes(phrase);
  for (const node of [...container.childNodes]) {
    if (node.nodeType !== Node.TEXT_NODE) continue;
    const index = foldQuotes(node.data).indexOf(needle);
    if (index < 0) continue;
    const match = node.splitText(index);
    match.splitText(needle.length);
    const mark = document.createElement("mark");
    mark.className = animate ? "clue-mark fresh" : "clue-mark";
    match.replaceWith(mark);
    mark.append(match);
    if (animate) setTimeout(() => mark.classList.remove("fresh"), 2000);
    return true;
  }
  return false;
}

function addClue(clue) {
  cluesEmpty.remove();
  cluesFound += 1;
  const item = document.createElement("li");
  item.className = `clue fresh${clue.negative ? " clue-negative" : ""}`;
  item.dataset.id = clue.id;
  item.innerHTML = `<span class="clue-topic">${escapeHtml(clue.topic)}</span><span class="clue-phrase">“${escapeHtml(clue.phrase)}”</span>`;
  cluesList.prepend(item);
  cluesList.scrollTop = 0;
  setTimeout(() => item.classList.remove("fresh"), 2000);
  document.querySelector("#clues-total").textContent = String(cluesFound);
  document.querySelector("#clue-count-number").textContent = String(cluesFound);
  openCluesButton.classList.remove("bump");
  void openCluesButton.offsetWidth; // restart the bump animation
  openCluesButton.classList.add("bump");
}

// A clue the patient was cut off before saying (the server took it back).
function removeClue(id) {
  const item = cluesList.querySelector(`[data-id="${CSS.escape(id)}"]`);
  if (!item) return;
  item.remove();
  cluesFound -= 1;
  if (cluesFound === 0) cluesList.prepend(cluesEmpty);
  document.querySelector("#clues-total").textContent = String(cluesFound);
  document.querySelector("#clue-count-number").textContent = String(cluesFound);
}

// Reveal each clue roughly when its words are spoken: its position in the text, scaled to the audio.
function revealClues(content, text, clues, durationSeconds, reply) {
  const owner = sessionId;
  const spokenMs = Number.isFinite(durationSeconds) && durationSeconds > 0 ? durationSeconds * 1000 : 0;
  for (const clue of clues) {
    const index = clue.highlight ? foldQuotes(text).indexOf(foldQuotes(clue.phrase)) : -1;
    const delay = index > 0 ? Math.max(0, (index / text.length) * spokenMs - 150) : 0;
    const timer = setTimeout(() => {
      if (sessionId !== owner) return;
      if (clue.highlight) highlightPhrase(content, clue.phrase);
      addClue(clue);
      reply?.revealed.push(clue);
    }, delay);
    reply?.timers.push(timer);
  }
}

// Cut the patient off: stop the audio at the last whole word heard, trim the reply to that,
// drop clues not yet spoken, and tell the server. Returns false if nobody was speaking.
function interruptPatient() {
  const reply = playback;
  if (!isPatientSpeaking || !reply?.stop) {
    return false;
  }
  const { duration, currentTime } = audioElement;
  const heard = Number.isFinite(duration) && duration > 0 ? Math.min(1, currentTime / duration) : 0;
  const text = reply.text;
  let cut = Math.round(heard * text.length);
  if (cut < text.length) {
    const space = text.lastIndexOf(" ", cut);
    cut = space > 0 ? space : 0; // only words that were fully said
  }
  reply.timers.forEach(clearTimeout);
  reply.interrupted = true;
  audioElement.pause();
  isPatientSpeaking = false;
  isTurnInProgress = false; // the old turn is over; its own clean-up follows right after
  reply.stop();

  const spoken = text.slice(0, cut).trimEnd();
  reply.event.text = spoken ? `${spoken} —` : "—";
  reply.event.interrupted = true;
  reply.message.content.textContent = reply.event.text;
  for (const clue of reply.revealed) {
    if (clue.highlight) highlightPhrase(reply.message.content, clue.phrase, false);
  }
  postJson("/api/game/interrupt", { session_id: sessionId, turn: reply.turn, spoken_chars: cut })
    .then((result) => result.removed.forEach(removeClue))
    .catch(() => {}); // the patient still stops; the server copy just stays complete
  return true;
}

// Box-filter downsampling: each output sample averages its source window, which also
// low-passes enough to keep aliasing out of speech.
function downsample(chunks, fromRate, toRate) {
  const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const input = new Float32Array(total);
  let position = 0;
  for (const chunk of chunks) {
    input.set(chunk, position);
    position += chunk.length;
  }
  if (fromRate <= toRate) {
    return { samples: input, sampleRate: fromRate };
  }
  const ratio = fromRate / toRate;
  const output = new Float32Array(Math.floor(total / ratio));
  for (let index = 0; index < output.length; index += 1) {
    const start = Math.floor(index * ratio);
    const end = Math.min(total, Math.floor((index + 1) * ratio));
    let sum = 0;
    for (let source = start; source < end; source += 1) {
      sum += input[source];
    }
    output[index] = end > start ? sum / (end - start) : 0;
  }
  return { samples: output, sampleRate: toRate };
}

function encodeWav(chunks, captureRate) {
  const { samples, sampleRate } = downsample(chunks, captureRate, UPLOAD_SAMPLE_RATE);
  const sampleCount = samples.length;
  const dataBytes = sampleCount * 2;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);
  const writeText = (offset, text) => {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  };

  writeText(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (const sample of samples) {
    const clamped = Math.max(-1, Math.min(1, sample));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  return new Blob([buffer], { type: "audio/wav" });
}

async function startAudioCapture(stream) {
  audioContext = new AudioContext();
  await audioContext.audioWorklet.addModule("/static/js/audio-capture-processor.js?v=14");
  await audioContext.resume();
  const source = audioContext.createMediaStreamSource(stream);
  audioProcessor = new AudioWorkletNode(audioContext, "vip-audio-capture", {
    numberOfInputs: 1,
    numberOfOutputs: 1,
    outputChannelCount: [1],
  });
  const silentGain = audioContext.createGain();
  silentGain.gain.value = 0;

  audioProcessor.port.addEventListener("message", ({ data }) => {
    if (data.type === "audio") {
      const chunk = new Float32Array(data.samples);
      if (activeTurn) {
        speechChunks.push(chunk);
      } else if (voiceInputMode === "automatic" && inputMode === "talk" && !micPaused) {
        vadPreRoll.push(chunk);
        if (vadPreRoll.length > VAD_PREROLL_BLOCKS) vadPreRoll.shift();
      }
    } else if (data.type === "level") {
      handleAutomaticVad(data);
    } else if (data.type === "flushed") {
      endReleasedTurn();
    }
  });
  audioProcessor.port.start();
  audioProcessor.port.postMessage({ type: "set_vad_enabled", enabled: voiceInputMode === "automatic" });
  source.connect(audioProcessor);
  audioProcessor.connect(silentGain);
  silentGain.connect(audioContext.destination);
}

// Automatic mode records locally while idle; only completed turns are uploaded.
function muteAudioCapture(muted) {
  const automaticListening = voiceInputMode === "automatic" && inputMode === "talk" && isVoiceSession
    && !micPaused && !isPatientSpeaking && !isTurnInProgress && !consultView.hidden && overlay.hidden;
  const recording = !muted && (isHolding || releasePending || automaticListening);
  audioProcessor?.port.postMessage({ type: "set_muted", muted: !recording || micPaused });
}

function beginStudentTurn(source = "push-to-talk") {
  if (!isVoiceSession || isPatientSpeaking || isTurnInProgress || activeTurn) {
    return;
  }
  turnNumber += 1;
  activeTurn = { number: turnNumber, startMs: nowMs(), source };
  speechChunks = [];
  setStatus("Listening…", "connected");
}

async function finishStudentTurn() {
  if (!activeTurn || isTurnInProgress) {
    return;
  }
  const turn = activeTurn;
  activeTurn = undefined;
  const endMs = nowMs();
  const audioBlob = encodeWav(speechChunks, audioContext.sampleRate);
  speechChunks = [];
  if (audioBlob.size <= 44) {
    return;
  }

  const event = recordTranscriptEvent(
    "student",
    "Transcribing speech…",
    turn.number,
    turn.startMs,
    endMs,
    { vad_end_ms: voiceInputMode === "automatic" ? VAD_END_SILENCE_MS + RELEASE_TAIL_MS : RELEASE_TAIL_MS },
  );
  const message = addMessage("student", event.text);
  isTurnInProgress = true;
  muteAudioCapture(true);
  setSessionControls(true);
  setStatus("Analyzing speech and preparing the patient reply…", "connected");
  let settle;
  turnSettled = new Promise((resolve) => { settle = resolve; });

  const task = processVoiceTurn(event, message, audioBlob);
  try {
    await task;
  } finally {
    isTurnInProgress = false;
    muteAudioCapture(false);
    setSessionControls(true);
    settle();
  }
}

// The server only accepts recent history; facts said earlier are remembered server-side.
const MAX_HISTORY_MESSAGES = 30;

function getConversationHistory(currentTurn) {
  return transcriptEvents
    .filter((event) => event.turn < currentTurn && (event.speaker === "student" || event.speaker === "patient"))
    .slice(-MAX_HISTORY_MESSAGES)
    .map((event) => ({
      speaker: event.speaker,
      text: event.text,
      speech_analysis: event.speech_analysis ?? null,
      response_metadata: event.response_metadata ?? null,
    }));
}

async function* readJsonLines(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffered = "";
  for (;;) {
    const { value, done } = await reader.read();
    buffered += decoder.decode(value ?? new Uint8Array(), { stream: !done });
    let newline;
    while ((newline = buffered.indexOf("\n")) >= 0) {
      const line = buffered.slice(0, newline).trim();
      buffered = buffered.slice(newline + 1);
      if (line) yield JSON.parse(line);
    }
    if (done) {
      if (buffered.trim()) yield JSON.parse(buffered);
      return;
    }
  }
}

async function processVoiceTurn(event, message, audioBlob) {
  const requestSessionId = sessionId;
  const form = new FormData();
  form.append("audio", audioBlob, "student-turn.wav");
  form.append("session_id", requestSessionId);
  form.append("turn", String(event.turn));
  form.append("t_start_ms", String(event.t_start_ms));
  form.append("t_end_ms", String(event.t_end_ms));
  form.append("history_json", JSON.stringify(getConversationHistory(event.turn)));

  try {
    const response = await fetch("/api/voice-turn", { method: "POST", body: form });
    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail ?? "Voice turn failed");
    }
    // NDJSON: the transcript arrives first, then the patient's full reply.
    let result;
    for await (const line of readJsonLines(response)) {
      if (sessionId !== requestSessionId) {
        return;
      }
      if (line.type === "transcript") {
        event.text = line.text;
        event.latency = { ...event.latency, ...line.latency_ms };
        message.content.textContent = event.text;
        setStatus("Patient is thinking…", "connected");
      } else if (line.type === "error") {
        throw new Error(line.detail ?? "Voice turn failed");
      } else if (line.type === "result") {
        result = line.result;
      }
    }
    if (!result) {
      throw new Error("The voice turn ended without a reply");
    }
    event.text = result.student.text;
    event.speech_analysis = result.student.speech_analysis;
    event.latency = { ...event.latency, ...result.latency_ms };
    message.content.textContent = event.text;
    await addPatientResponse(result);
  } catch (error) {
    event.turn_error = error instanceof Error ? error.message : String(error);
    message.content.textContent = "Speech processing failed";
    setStatus(`Could not complete the voice turn: ${event.turn_error}`, "error");
  }
}

async function processTextTurn(text, startMs) {
  turnNumber += 1;
  const turn = turnNumber;
  const requestSessionId = sessionId;
  const event = recordTranscriptEvent("student", text, turn, startMs, startMs);
  addMessage("student", text);
  isTurnInProgress = true;
  setSessionControls(true);
  setStatus("Preparing the patient reply…", "connected");
  let settle;
  turnSettled = new Promise((resolve) => { settle = resolve; });

  const task = (async () => {
    const response = await fetch("/api/text-turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: requestSessionId,
        turn,
        text,
        t_start_ms: startMs,
        t_end_ms: startMs,
        history: getConversationHistory(turn),
      }),
    });
    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail ?? "Text turn failed");
    }
    const result = await response.json();
    if (sessionId === requestSessionId) {
      event.latency = { ...event.latency, ...result.latency_ms };
      await addPatientResponse(result);
    }
  })();
  try {
    await task;
  } catch (error) {
    event.turn_error = error instanceof Error ? error.message : String(error);
    setStatus(`Could not complete the text turn: ${event.turn_error}`, "error");
  } finally {
    isTurnInProgress = false;
    setSessionControls(true);
    settle();
  }
}

async function addPatientResponse(result) {
  const patient = result.patient;
  const responseStartMs = nowMs();
  const studentEvent = transcriptEvents.find(
    (event) => event.speaker === "student" && event.turn === result.turn,
  );
  const latency = { ...(result.latency_ms ?? {}) };
  const event = recordTranscriptEvent(
    "patient",
    patient.text,
    result.turn,
    responseStartMs,
    null,
    latency,
  );
  event.response_metadata = {
    emotion: patient.emotion,
    voice_style: patient.voice_style,
    voice: patient.voice,
  };
  event.clues = patient.clues ?? [];
  const message = addMessage("patient", patient.text);
  setFace(patient.face);
  if (result.showcase) updateHood(result.showcase);
  const reply = { turn: result.turn, text: patient.text, event, message, timers: [], revealed: [] };
  const firstAudioMs = await playPatientAudio(patient, reply, (duration) =>
    revealClues(message.content, patient.text, event.clues, duration, reply));
  if (studentEvent && firstAudioMs !== undefined) {
    latency.e2e_ms = Math.max(0, firstAudioMs - studentEvent.t_end_ms);
    event.t_start_ms = firstAudioMs;
    firstAudioLatencies.push(latency.e2e_ms);
    updateLatencySummary();
  }
  event.t_end_ms = nowMs();
}

async function playPatientAudio(patient, reply, onStart) {
  const audioBytes = Uint8Array.from(atob(patient.audio_base64), (char) =>
    char.charCodeAt(0),
  );
  const audioBlob = new Blob([audioBytes], { type: patient.audio_format });
  if (patientAudioUrl) {
    URL.revokeObjectURL(patientAudioUrl);
  }
  patientAudioUrl = URL.createObjectURL(audioBlob);
  audioElement.src = patientAudioUrl;
  isPatientSpeaking = true;
  updateMicLabel();
  muteAudioCapture(true);
  setSessionControls(true);
  document.querySelector("#avatar")?.classList.add("speaking");
  setStatus("Patient speaking… · talk or type to interrupt", "connected");

  let playbackFailed = false;
  let playbackStartedMs;
  const playbackEnded = new Promise((resolve) => {
    reply.stop = resolve; // interruptPatient() ends playback early
    playback = reply;
    audioElement.addEventListener("ended", resolve, { once: true });
    audioElement.addEventListener(
      "error",
      () => {
        playbackFailed = true;
        resolve();
      },
      { once: true },
    );
  });
  try {
    await vizContext?.resume();
    await audioElement.play();
    playbackStartedMs = nowMs();
    onStart?.(audioElement.duration);
    await playbackEnded;
  } catch (error) {
    playbackFailed = true;
    if (playbackStartedMs === undefined) onStart?.(0);
  } finally {
    if (playback === reply) playback = null;
    isPatientSpeaking = false;
    updateMicLabel();
    document.querySelector("#avatar")?.classList.remove("speaking");
    muteAudioCapture(false);
    setSessionControls(true);
    if (reply.interrupted) {
      // the student's new turn owns the status line now
    } else if (playbackFailed) {
      setStatus("Patient reply ready · press play to hear it", "error");
    } else {
      audioElement.controls = false;
      setStatus(inputMode === "talk" && isVoiceSession ? readyStatus() : "Ready for your next question", "connected");
    }
  }
  return playbackStartedMs;
}

async function startSession(withMicrophone) {
  setStatus("Starting session…");
  startVoiceButton.disabled = true;
  startTextButton.disabled = true;
  resetSessionView();
  isVoiceSession = withMicrophone;
  isPatientSpeaking = false;
  isTurnInProgress = false;
  transcriptEvents = [];
  firstAudioLatencies = [];
  turnNumber = 0;
  resetAutomaticVad();

  ensureVisualizer();
  try {
    sessionId = await startGame();
    startScreen.hidden = true;
    consultView.hidden = false;
    applyDock();
    if (withMicrophone) {
      microphone = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      await startAudioCapture(microphone);
      connectVisualizerInput(microphone);
    }
    setSessionControls(true);
    micPaused = false;
    setMode(withMicrophone ? "talk" : "type");
    if (withMicrophone) {
      muteAudioCapture(voiceInputMode !== "automatic");
    }
    setStatus(withMicrophone ? readyStatus() : "Text ready", "connected");
    if (!withMicrophone) textInput.focus();
  } catch (error) {
    cleanupSession();
    showStartScreen();
    setStatus(error instanceof Error ? error.message : String(error), "error");
  }
}

function cleanupSession() {
  clearTimeout(turnFlushTimer);
  clearTimeout(turnFlushFallbackTimer);
  turnFlushTimer = undefined;
  turnFlushFallbackTimer = undefined;
  audioProcessor?.port.close();
  audioProcessor?.disconnect();
  if (audioContext && audioContext.state !== "closed") {
    void audioContext.close();
  }
  audioContext = undefined;
  audioProcessor = undefined;
  microphone?.getTracks().forEach((track) => track.stop());
  microphone = undefined;
  setHolding(false);
  releasePending = false;
  playback?.timers.forEach(clearTimeout);
  playback = null;
  activeTurn = undefined;
  speechChunks = [];
  resetAutomaticVad();
  isPatientSpeaking = false;
  isTurnInProgress = false;
  audioElement.pause();
  audioElement.removeAttribute("src");
  if (patientAudioUrl) {
    URL.revokeObjectURL(patientAudioUrl);
    patientAudioUrl = undefined;
  }
  setSessionControls(false);
}

startVoiceButton.addEventListener("click", () => void startSession(true));
startTextButton.addEventListener("click", () => void startSession(false));
endSessionButton.addEventListener("click", () => openFinish());
void refreshDailyStatus();

textForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = textInput.value.trim();
  if (!text || (isTurnInProgress && !isPatientSpeaking)) {
    return;
  }
  const startMs = nowMs();
  textInput.value = "";
  // Typing over the patient cuts them off; the new turn starts once the old one has wound down.
  void (interruptPatient() ? turnSettled : Promise.resolve()).then(() => processTextTurn(text, startMs));
});

