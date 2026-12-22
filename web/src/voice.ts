import { useRef, useState } from "react";
import { ApiError, transcribe } from "./api";

/** Tap to talk, tap to send. Whisper on the server does the listening because it copes with Hinglish;
 *  if it is unavailable we fall back to the browser's own recogniser where there is one. */
export function useMicrophone(onText: (text: string) => void, onNote: (note: string) => void) {
  const [recording, setRecording] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const useBrowser = useRef(false);

  function browserRecognition(): boolean {
    const Recognition = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition;
    if (!Recognition) return false;
    const r = new Recognition();
    r.lang = "en-IN";
    r.onresult = (e: any) => onText(e.results[0][0].transcript);
    r.onend = () => setRecording(false);
    r.onerror = () => onNote("I could not hear that. Please try again or type it.");
    r.start();
    setRecording(true);
    onNote("Listening…");
    return true;
  }

  async function toggle() {
    if (recording) { recorder.current?.stop(); return; }
    if (useBrowser.current && browserRecognition()) return;
    let stream: MediaStream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch { onNote("Microphone access is blocked. Allow it in your browser, or type instead."); return; }
    const parts: Blob[] = [];
    const rec = new MediaRecorder(stream);
    const limit = setTimeout(() => rec.state === "recording" && rec.stop(), 45_000);
    rec.ondataavailable = (e) => parts.push(e.data);
    rec.onstop = async () => {
      clearTimeout(limit);
      stream.getTracks().forEach((t) => t.stop());
      setRecording(false);
      onNote("Got it, one second…");
      try {
        const text = await transcribe(new Blob(parts, { type: rec.mimeType }));
        text ? onText(text) : onNote("I could not hear anything. Please try again.");
      } catch (e) {
        if (e instanceof ApiError && e.code === "VOICE_UNAVAILABLE") useBrowser.current = true;
        onNote((e as Error).message);
      }
    };
    recorder.current = rec;
    rec.start();
    setRecording(true);
    onNote("Listening… tap the mic again to send.");
  }
  return { recording, toggle };
}

export function speak(text: string) {
  if (!("speechSynthesis" in window)) return;
  const plain = text.replace(/\*\*/g, "").replace(/₹\s?([\d,]+)/g, "$1 rupees").replace(/×/g, "").replace(/\(.*?\)/g, "");
  const say = new SpeechSynthesisUtterance(plain);
  const voices = speechSynthesis.getVoices();
  say.voice = voices.find((v) => v.lang === "en-IN") ?? voices.find((v) => v.lang.startsWith("hi")) ?? null;
  say.lang = say.voice?.lang ?? "en-IN";
  speechSynthesis.cancel();
  speechSynthesis.speak(say);
}
