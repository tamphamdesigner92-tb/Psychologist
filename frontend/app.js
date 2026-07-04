"use strict";

class AudioScheduler {
  constructor(sampleRate = 24000) {
    this.ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate });
    this.nextStartTime = 0;
    this.activeSources = new Set();
    this.noMorePending = true;
    this.onSpeakingChange = null;
  }

  resetForNewTurn() {
    this.nextStartTime = 0;
    this.noMorePending = false;
  }

  markTurnAudioDone() {
    this.noMorePending = true;
    if (this.activeSources.size === 0) this._setSpeaking(false);
  }

  enqueuePCM(float32Array, sampleRate) {
    if (this.ctx.state === "suspended") this.ctx.resume();

    const buffer = this.ctx.createBuffer(1, float32Array.length, sampleRate);
    buffer.copyToChannel(float32Array, 0);

    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.ctx.destination);

    const now = this.ctx.currentTime;
    const startAt = Math.max(this.nextStartTime, now + 0.02);
    source.start(startAt);
    this.nextStartTime = startAt + buffer.duration;

    this.activeSources.add(source);
    this._setSpeaking(true);
    source.onended = () => {
      this.activeSources.delete(source);
      if (this.activeSources.size === 0 && this.noMorePending) this._setSpeaking(false);
    };
  }

  _setSpeaking(v) {
    if (this.onSpeakingChange) this.onSpeakingChange(v);
  }
}

const chatLog = document.getElementById("chat-log");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const statusLine = document.getElementById("status-line");
const avatar = document.getElementById("avatar");
const safetyBanner = document.getElementById("safety-banner");

const scheduler = new AudioScheduler(24000);
scheduler.onSpeakingChange = (speaking) => {
  avatar.classList.toggle("speaking", speaking);
};

let currentBotBubble = null;
let pendingAudioHeader = null;

function addBubble(text, role) {
  const el = document.createElement("div");
  el.className = `bubble ${role}`;
  el.textContent = text;
  chatLog.appendChild(el);
  chatLog.scrollTop = chatLog.scrollHeight;
  return el;
}

function setInputEnabled(enabled) {
  chatInput.disabled = !enabled;
  sendBtn.disabled = !enabled;
  if (enabled) chatInput.focus();
}

function showSafetyBanner(hotlines) {
  const lines = hotlines
    .map((h) => `${h.name}: ${h.phone} (${h.hours}) — ${h.note}`)
    .join("\n");
  safetyBanner.textContent = `Nếu bạn đang gặp khủng hoảng, hãy liên hệ:\n${lines}`;
  safetyBanner.classList.remove("hidden");
}

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/chat`);
  ws.binaryType = "arraybuffer";

  ws.onopen = () => {
    statusLine.textContent = "Sẵn sàng lắng nghe bạn";
    setInputEnabled(true);
  };

  ws.onclose = () => {
    statusLine.textContent = "Mất kết nối — đang thử lại...";
    setInputEnabled(false);
    setTimeout(connect, 2000);
  };

  ws.onerror = () => ws.close();

  ws.onmessage = (evt) => {
    if (typeof evt.data === "string") {
      const msg = JSON.parse(evt.data);
      handleMessage(msg);
    } else {
      if (!pendingAudioHeader) return;
      const floats = new Float32Array(evt.data);
      scheduler.enqueuePCM(floats, pendingAudioHeader.sr);
      pendingAudioHeader = null;
    }
  };

  chatForm.onsubmit = (e) => {
    e.preventDefault();
    const text = chatInput.value.trim();
    if (!text || ws.readyState !== WebSocket.OPEN) return;
    addBubble(text, "user");
    ws.send(JSON.stringify({ type: "user_message", text }));
    chatInput.value = "";
    setInputEnabled(false);
    statusLine.textContent = "Bác sĩ Hoa Súng đang trả lời...";
    currentBotBubble = null;
    scheduler.resetForNewTurn();
  };
}

function handleMessage(msg) {
  switch (msg.type) {
    case "text_delta":
      if (!currentBotBubble) currentBotBubble = addBubble("", "bot");
      currentBotBubble.textContent += msg.delta;
      chatLog.scrollTop = chatLog.scrollHeight;
      break;
    case "audio_chunk_header":
      pendingAudioHeader = msg;
      break;
    case "turn_audio_done":
      scheduler.markTurnAudioDone();
      break;
    case "turn_complete":
      statusLine.textContent = "Sẵn sàng lắng nghe bạn";
      setInputEnabled(true);
      break;
    case "safety_notice":
      showSafetyBanner(msg.hotlines);
      break;
    case "error":
      statusLine.textContent = "Đã có lỗi xảy ra, vui lòng thử lại.";
      break;
    default:
      break;
  }
}

connect();
