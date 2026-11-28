const startVoiceButton = document.querySelector("#start-voice");
const startTextButton = document.querySelector("#start-text");
const endSessionButton = document.querySelector("#end-session");
const downloadButton = document.querySelector("#download-transcript");
const textForm = document.querySelector("#text-form");
const textInput = document.querySelector("#text-input");
const sendTextButton = document.querySelector("#send-text");
const transcriptList = document.querySelector("#transcript");
const emptyState = document.querySelector("#empty-state");
const statusElement = document.querySelector("#connection-status");
const audioElement = document.querySelector("#remote-audio");
const latencySummary = document.querySelector("#latency-summary");
const scoreSummary = document.querySelector("#score-summary");

let microphone;
let audioContext;
let audioProcessor;
let sessionId;
let turnNumber = 0;
let activeTurn;
let speechChunks = [];
let audioRingBuffer = [];
let isVoiceSession = false;
let isPatientSpeaking = false;
let isTurnInProgress = false;
let transcriptEvents = [];
let firstAudioLatencies = [];
let patientAudioUrl;
const pendingTurns = new Set();
const AUDIO_BLOCK_SAMPLES = 2048;
const VAD_SILENCE_MS = 650;

function setStatus(message, state = "idle") {
  statusElement.textContent = message;
  statusElement.dataset.state = state;
}

function nowMs() {
  return Math.round(performance.timeOrigin + performance.now());
}

function setSessionControls(connected) {
  startVoiceButton.disabled = connected;
  startTextButton.disabled = connected;
  endSessionButton.disabled = !connected;
  textInput.disabled = !connected || isTurnInProgress;
  sendTextButton.disabled = !connected || isTurnInProgress;
}

function updateDownloadButton() {
  downloadButton.disabled =
    transcriptEvents.length === 0 || activeTurn !== undefined || isTurnInProgress;
}

function addMessage(speaker, text) {
  if (emptyState.isConnected) {
    emptyState.remove();
  }

  const item = document.createElement("li");
  item.className = `message message-${speaker}`;
  const label = document.createElement("span");
  label.className = "message-label";
  label.textContent = speaker === "student" ? "You" : "Patient";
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
  updateDownloadButton();
  return event;
}

function renderSpeechAnalysis(event, message) {
  const analysis = event.speech_analysis;
  if (!analysis) {
    return;
  }
  const label = document.createElement("span");
  label.className = "message-analysis";
  const language = analysis.language_observations;
  const audio = analysis.audio_observations;
  label.textContent =
    `Question: ${language.question_style} · ` +
    `Pace: ${audio.pace} · Warmth: ${audio.perceived_warmth}`;
  message.item.append(label);
}

function updateLatencySummary() {
  if (firstAudioLatencies.length === 0) {
    latencySummary.textContent = "No measurements yet";
    return;
  }
  const sorted = [...firstAudioLatencies].sort((a, b) => a - b);
  const p50 = sorted[Math.floor((sorted.length - 1) * 0.5)];
  const p95 = sorted[Math.ceil(sorted.length * 0.95) - 1];
  latencySummary.textContent = `p50 ${p50} ms · p95 ${p95} ms`;
}

function resetSessionView() {
  transcriptList.replaceChildren(emptyState);
  emptyState.textContent = "Start a session to begin. Your transcript will appear here.";
  downloadButton.disabled = true;
  latencySummary.textContent = "No measurements yet";
  scoreSummary.textContent = "Not scored";
}

function encodeWav(chunks, sampleRate) {
  const sampleCount = chunks.reduce((total, chunk) => total + chunk.length, 0);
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
  for (const chunk of chunks) {
    for (const sample of chunk) {
      const clamped = Math.max(-1, Math.min(1, sample));
      view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
      offset += 2;
    }
  }
  return new Blob([buffer], { type: "audio/wav" });
}

async function startAudioCapture(stream) {
  audioContext = new AudioContext();
  await audioContext.audioWorklet.addModule("/static/audio-capture-processor.js");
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
      audioRingBuffer.push(chunk);
      const maxChunks = Math.ceil((audioContext.sampleRate * 0.6) / AUDIO_BLOCK_SAMPLES);
      if (audioRingBuffer.length > maxChunks) {
        audioRingBuffer.splice(0, audioRingBuffer.length - maxChunks);
      }
      if (activeTurn) {
        speechChunks.push(chunk);
      }
    } else if (data.type === "speech_started") {
      beginStudentTurn();
    } else if (data.type === "speech_stopped") {
      void finishStudentTurn();
    }
  });
  audioProcessor.port.start();
  source.connect(audioProcessor);
  audioProcessor.connect(silentGain);
  silentGain.connect(audioContext.destination);
}

function muteAudioCapture(muted) {
  audioProcessor?.port.postMessage({ type: "set_muted", muted });
  audioRingBuffer = [];
}

function beginStudentTurn() {
  if (!isVoiceSession || isPatientSpeaking || isTurnInProgress || activeTurn) {
    return;
  }
  turnNumber += 1;
  activeTurn = { number: turnNumber, startMs: nowMs() };
  speechChunks = [...audioRingBuffer];
  setStatus("Listening…", "connected");
  updateDownloadButton();
}

async function finishStudentTurn() {
  if (!activeTurn || isTurnInProgress) {
    return;
  }
  const turn = activeTurn;
  activeTurn = undefined;
  const endMs = nowMs() - VAD_SILENCE_MS;
  const audioBlob = encodeWav(speechChunks, audioContext.sampleRate);
  speechChunks = [];
  audioRingBuffer = [];
  if (audioBlob.size <= 44) {
    updateDownloadButton();
    return;
  }

  const event = recordTranscriptEvent(
    "student",
    "Transcribing speech…",
    turn.number,
    turn.startMs,
    endMs,
    { vad_end_ms: VAD_SILENCE_MS },
  );
  const message = addMessage("student", event.text);
  muteAudioCapture(true);
  isTurnInProgress = true;
  setSessionControls(true);
  setStatus("Analyzing speech and preparing the patient reply…", "connected");
  updateDownloadButton();

  const task = processVoiceTurn(event, message, audioBlob);
  pendingTurns.add(task);
  try {
    await task;
  } finally {
    pendingTurns.delete(task);
    isTurnInProgress = false;
    muteAudioCapture(false);
    setSessionControls(true);
    updateDownloadButton();
  }
}

function getConversationHistory(currentTurn) {
  return transcriptEvents
    .filter((event) => event.turn < currentTurn && (event.speaker === "student" || event.speaker === "patient"))
    .map((event) => ({
      speaker: event.speaker,
      text: event.text,
      speech_analysis: event.speech_analysis ?? null,
      response_metadata: event.response_metadata ?? null,
    }));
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
    const result = await response.json();
    if (sessionId !== requestSessionId) {
      return;
    }
    event.text = result.student.text;
    event.speech_analysis = result.student.speech_analysis;
    event.latency = { ...event.latency, ...result.latency_ms };
    message.content.textContent = event.text;
    renderSpeechAnalysis(event, message);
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
  updateDownloadButton();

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
  pendingTurns.add(task);
  try {
    await task;
  } catch (error) {
    event.turn_error = error instanceof Error ? error.message : String(error);
    setStatus(`Could not complete the text turn: ${event.turn_error}`, "error");
  } finally {
    pendingTurns.delete(task);
    isTurnInProgress = false;
    setSessionControls(true);
    updateDownloadButton();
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
  const message = addMessage("patient", patient.text);
  const label = document.createElement("span");
  label.className = "message-analysis";
  label.textContent = `Patient delivery: ${patient.emotion} · ${patient.voice_style}`;
  message.item.append(label);
  const firstAudioMs = await playPatientAudio(patient);
  if (studentEvent && firstAudioMs !== undefined) {
    latency.e2e_ms = Math.max(0, firstAudioMs - studentEvent.t_end_ms);
    event.t_start_ms = firstAudioMs;
    firstAudioLatencies.push(latency.e2e_ms);
    updateLatencySummary();
  }
  event.t_end_ms = nowMs();
}

async function playPatientAudio(patient) {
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
  muteAudioCapture(true);
  setStatus("Patient speaking…", "connected");

  let playbackFailed = false;
  let playbackStartedMs;
  const playbackEnded = new Promise((resolve) => {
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
    await audioElement.play();
    playbackStartedMs = nowMs();
    await playbackEnded;
  } catch (error) {
    playbackFailed = true;
  } finally {
    isPatientSpeaking = false;
    muteAudioCapture(false);
    if (playbackFailed) {
      setStatus("Patient reply ready · press play to hear it", "error");
    } else {
      audioElement.controls = false;
      setStatus("Ready for your next question", "connected");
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
  audioRingBuffer = [];
  turnNumber = 0;
  sessionId = crypto.randomUUID();

  try {
    if (withMicrophone) {
      microphone = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      await startAudioCapture(microphone);
    }
    setSessionControls(true);
    setStatus(withMicrophone ? "Voice ready · speak when ready" : "Text ready", "connected");
  } catch (error) {
    cleanupSession();
    setStatus(error instanceof Error ? error.message : String(error), "error");
  }
}

function cleanupSession() {
  audioProcessor?.port.close();
  audioProcessor?.disconnect();
  if (audioContext && audioContext.state !== "closed") {
    void audioContext.close();
  }
  audioContext = undefined;
  audioProcessor = undefined;
  microphone?.getTracks().forEach((track) => track.stop());
  microphone = undefined;
  activeTurn = undefined;
  speechChunks = [];
  audioRingBuffer = [];
  isPatientSpeaking = false;
  isTurnInProgress = false;
  audioElement.pause();
  audioElement.removeAttribute("src");
  if (patientAudioUrl) {
    URL.revokeObjectURL(patientAudioUrl);
    patientAudioUrl = undefined;
  }
  setSessionControls(false);
  updateDownloadButton();
}

function downloadDialogue() {
  const dialogue = {
    schema_version: "vip.dialogue.v1",
    session_id: sessionId,
    events: transcriptEvents,
  };
  const file = new Blob([JSON.stringify(dialogue, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = `vip-dialogue-${new Date().toISOString().replaceAll(":", "-")}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

startVoiceButton.addEventListener("click", () => void startSession(true));
startTextButton.addEventListener("click", () => void startSession(false));
endSessionButton.addEventListener("click", () => {
  cleanupSession();
  setStatus("Session ended");
  scoreSummary.textContent = "Scoring integration pending";
});

textForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = textInput.value.trim();
  if (!text || isTurnInProgress) {
    return;
  }
  const startMs = nowMs();
  textInput.value = "";
  void processTextTurn(text, startMs);
});

downloadButton.addEventListener("click", async () => {
  if (pendingTurns.size > 0) {
    downloadButton.disabled = true;
    downloadButton.textContent = "Finishing turn…";
    await Promise.all([...pendingTurns]);
    downloadButton.textContent = "Download dialogue JSON";
  }
  downloadDialogue();
  updateDownloadButton();
});
