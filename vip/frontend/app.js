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

let peer;
let eventsChannel;
let microphone;
let sessionId;
let turnNumber = 0;
let activeTurn;
let activeResponse;
let transcriptEvents = [];
let firstAudioLatencies = [];
let isVoiceSession = false;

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
  textInput.disabled = !connected;
  sendTextButton.disabled = !connected;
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
  return content;
}

function recordTranscriptEvent(speaker, text, startMs, endMs, latency = {}) {
  const event = {
    session_id: sessionId,
    turn: turnNumber,
    speaker,
    text,
    t_start_ms: startMs,
    t_end_ms: endMs,
    latency,
  };
  transcriptEvents.push(event);
  downloadButton.disabled = false;
  return event;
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

function appendPatientText(text) {
  if (!activeResponse) {
    activeResponse = {
      text: "",
      startedMs: nowMs(),
      firstAudioMs: undefined,
      element: addMessage("patient", ""),
    };
  }
  activeResponse.text += text;
  activeResponse.element.textContent = activeResponse.text;
}

function finishPatientResponse() {
  if (!activeResponse) {
    return;
  }

  const endedMs = nowMs();
  const latency = {};
  if (activeResponse.firstAudioMs !== undefined) {
    const startMs = activeTurn?.speechStoppedMs ?? activeTurn?.startedMs;
    if (startMs !== undefined) {
      latency.e2e_ms = Math.max(0, activeResponse.firstAudioMs - startMs);
      firstAudioLatencies.push(latency.e2e_ms);
      updateLatencySummary();
    }
  }
  recordTranscriptEvent(
    "patient",
    activeResponse.text,
    activeResponse.startedMs,
    endedMs,
    latency,
  );
  activeResponse = undefined;
  activeTurn = undefined;
}

function handleRealtimeEvent(event) {
  if (event.type === "session.created") {
    setStatus(
      isVoiceSession ? "Connected · voice ready" : "Connected · text ready",
      "connected",
    );
    setSessionControls(true);
    return;
  }

  if (event.type === "error") {
    setStatus(event.error?.message ?? "Realtime session error", "error");
    return;
  }

  if (event.type === "input_audio_buffer.speech_started") {
    turnNumber += 1;
    activeTurn = { startedMs: nowMs() };
    return;
  }

  if (event.type === "input_audio_buffer.speech_stopped" && activeTurn) {
    activeTurn.speechStoppedMs = nowMs();
    return;
  }

  if (event.type === "conversation.item.input_audio_transcription.completed") {
    const text = event.transcript?.trim();
    if (text) {
      const endMs = nowMs();
      const startMs = activeTurn?.startedMs ?? endMs;
      const latency = activeTurn?.speechStoppedMs
        ? { stt_final_ms: Math.max(0, endMs - activeTurn.speechStoppedMs) }
        : {};
      recordTranscriptEvent("student", text, startMs, endMs, latency);
      addMessage("student", text);
    }
    return;
  }

  if (event.type === "response.created") {
    if (!activeTurn) {
      turnNumber += 1;
      activeTurn = { startedMs: nowMs() };
    }
    activeResponse = {
      text: "",
      startedMs: nowMs(),
      firstAudioMs: undefined,
      element: addMessage("patient", ""),
    };
    return;
  }

  if (event.type === "response.output_audio.delta" && activeResponse) {
    activeResponse.firstAudioMs ??= nowMs();
    return;
  }

  if (
    event.type === "response.output_audio_transcript.delta" ||
    event.type === "response.output_text.delta"
  ) {
    appendPatientText(event.delta ?? "");
    return;
  }

  if (
    event.type === "response.output_audio_transcript.done" ||
    event.type === "response.output_text.done"
  ) {
    if (activeResponse && typeof event.transcript === "string") {
      activeResponse.text = event.transcript;
      activeResponse.element.textContent = event.transcript;
    } else if (activeResponse && typeof event.text === "string") {
      activeResponse.text = event.text;
      activeResponse.element.textContent = event.text;
    }
    return;
  }

  if (event.type === "response.done") {
    finishPatientResponse();
  }
}

function waitForIceGathering(connection) {
  if (connection.iceGatheringState === "complete") {
    return Promise.resolve();
  }

  return new Promise((resolve, reject) => {
    const timeout = window.setTimeout(() => {
      connection.removeEventListener("icegatheringstatechange", onStateChange);
      reject(new Error("Timed out gathering connection candidates"));
    }, 10_000);

    function onStateChange() {
      if (connection.iceGatheringState !== "complete") {
        return;
      }
      window.clearTimeout(timeout);
      connection.removeEventListener("icegatheringstatechange", onStateChange);
      resolve();
    }

    connection.addEventListener("icegatheringstatechange", onStateChange);
  });
}

async function startSession(withMicrophone) {
  setStatus("Connecting…");
  startVoiceButton.disabled = true;
  startTextButton.disabled = true;
  resetSessionView();
  isVoiceSession = withMicrophone;
  transcriptEvents = [];
  firstAudioLatencies = [];
  turnNumber = 0;
  sessionId = crypto.randomUUID();

  try {
    peer = new RTCPeerConnection();
    peer.addEventListener("connectionstatechange", () => {
      if (peer?.connectionState === "failed") {
        cleanupSession();
        setStatus("The Realtime connection failed", "error");
      }
    });
    peer.addEventListener("track", (event) => {
      audioElement.srcObject = event.streams[0] ?? new MediaStream([event.track]);
      audioElement.play().catch(() => {
        setStatus("Connected · press play to hear the patient", "connected");
      });
    });

    if (withMicrophone) {
      microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
      for (const track of microphone.getAudioTracks()) {
        peer.addTrack(track, microphone);
      }
    }

    eventsChannel = peer.createDataChannel("oai-events");
    eventsChannel.addEventListener("message", ({ data }) => {
      let event;
      try {
        event = JSON.parse(data);
      } catch (error) {
        setStatus("Received an invalid session event", "error");
        console.error("Could not parse Realtime event", error);
        return;
      }
      handleRealtimeEvent(event);
    });

    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);
    await waitForIceGathering(peer);

    const sdp = peer.localDescription?.sdp;
    if (!sdp) {
      throw new Error("Could not create an SDP offer");
    }

    const response = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/sdp" },
      body: sdp,
    });
    if (!response.ok) {
      const errorText = await response.text();
      let detail = errorText;
      try {
        detail = JSON.parse(errorText).detail ?? errorText;
      } catch {
        // The server may return a plain-text provider error.
      }
      throw new Error(`Could not start session: ${detail}`);
    }

    sessionId = response.headers.get("X-Session-Location") || sessionId;
    const answer = await response.text();
    await peer.setRemoteDescription({ type: "answer", sdp: answer });
    setStatus(withMicrophone ? "Waiting for voice connection…" : "Waiting for text connection…");
  } catch (error) {
    cleanupSession();
    setStatus(error instanceof Error ? error.message : String(error), "error");
  }
}

function sendTextMessage(text) {
  if (!eventsChannel || eventsChannel.readyState !== "open") {
    setStatus("The session is not ready to receive messages", "error");
    return;
  }

  const trimmedText = text.trim();
  if (!trimmedText) {
    return;
  }

  const startMs = nowMs();
  turnNumber += 1;
  activeTurn = { startedMs: startMs };
  recordTranscriptEvent("student", trimmedText, startMs, startMs);
  addMessage("student", trimmedText);
  eventsChannel.send(
    JSON.stringify({
      type: "conversation.item.create",
      item: {
        type: "message",
        role: "user",
        content: [{ type: "input_text", text: trimmedText }],
      },
    }),
  );
  eventsChannel.send(
    JSON.stringify({
      type: "response.create",
      response: { output_modalities: [isVoiceSession ? "audio" : "text"] },
    }),
  );
}

function cleanupSession() {
  microphone?.getTracks().forEach((track) => track.stop());
  microphone = undefined;
  eventsChannel?.close();
  eventsChannel = undefined;
  peer?.close();
  peer = undefined;
  audioElement.srcObject = null;
  activeTurn = undefined;
  activeResponse = undefined;
  setSessionControls(false);
}

startVoiceButton.addEventListener("click", () => startSession(true));
startTextButton.addEventListener("click", () => startSession(false));
endSessionButton.addEventListener("click", () => {
  finishPatientResponse();
  cleanupSession();
  setStatus("Session ended");
  scoreSummary.textContent = "Scoring integration pending";
});

textForm.addEventListener("submit", (event) => {
  event.preventDefault();
  sendTextMessage(textInput.value);
  textInput.value = "";
  textInput.focus();
});

downloadButton.addEventListener("click", () => {
  const file = new Blob([JSON.stringify(transcriptEvents, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = `vip-transcript-${new Date().toISOString().replaceAll(":", "-")}.json`;
  link.click();
  URL.revokeObjectURL(url);
});
