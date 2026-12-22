import { useEffect, useRef, useState } from "react";
import type { Dish, GenieEvent, Order, Preview } from "./api";
import { rupees } from "./api";
import { photoForIdea } from "./photos";
import { DishCard, Icon, Photo, Words } from "./ui";
import { useMicrophone } from "./voice";

export type Message = { role: "user" | "assistant" | "update"; content: string; events: GenieEvent[]; live?: boolean };
type Of<T extends GenieEvent["type"]> = Extract<GenieEvent, { type: T }>;
const first = <T extends GenieEvent["type"]>(events: GenieEvent[], type: T) => events.find((e) => e.type === type) as Of<T> | undefined;

const TOOL_WORDS: Record<string, string> = {
  search_restaurants: "Searched restaurants", get_menu: "Read the menu", add_to_cart: "Changed the cart", view_cart: "Checked the cart",
  preview_order: "Prepared the bill", place_order: "Placed the order", track_order: "Checked the order", cancel_order: "Cancelled the order",
};

function outcome(name: string, ok: boolean, r: any): string {
  if (!ok) return r?.error?.message ?? "Refused";
  switch (name) {
    case "search_restaurants": {
      const held = Object.entries((r.held_back_for_safety ?? {}) as Record<string, number>);
      const found = `${r.total_matching_dishes} dishes at ${r.restaurants.length} places`;
      return held.length ? `${found}. Held back for you: ${held.map(([why, n]) => `${n} (${why})`).join(", ")}` : found;
    }
    case "get_menu": return `${r.dishes.length} dishes at ${r.restaurant.name}`;
    case "add_to_cart": case "view_cart": {
      const count = r.items.reduce((n: number, i: { quantity: number }) => n + i.quantity, 0);
      return count ? `${count} item${count === 1 ? "" : "s"}, ${rupees(r.total)}` : "Cart is empty";
    }
    case "preview_order": return `${rupees(r.cart.total)}, needs your yes`;
    case "place_order": return r.status === "PLACED" ? r.order.order_id : "Unusual order, asking again";
    default: return r.status ? String(r.status).replaceAll("_", " ").toLowerCase() : "";
  }
}

/** The readable tool-call trace. Each line opens to the exact arguments and result. */
function Trace({ events, live }: { events: GenieEvent[]; live?: boolean }) {
  const policy = first(events, "policy"), done = first(events, "done");
  const starts = events.filter((e): e is Of<"tool_start"> => e.type === "tool_start");
  if (!policy && !starts.length) return null;
  return (
    <div className="trace">
      {policy && policy.limits.length > 0 && <p className="limits">Holding to: {policy.limits.join(", ")}</p>}
      {policy?.decision === "ask" && <p className="limits">Asking first: {policy.reason}</p>}
      {starts.map((s) => {
        const end = events.find((e): e is Of<"tool_end"> => e.type === "tool_end" && e.id === s.id);
        return (
          <details key={s.id} className={end ? (end.ok ? "ok" : "no") : "running"}>
            <summary>
              <span className="what">{end?.result?.status === "NEEDS_SECOND_CONFIRMATION" ? "Held the order" : TOOL_WORDS[s.name] ?? s.name}</span>
              <span className="how">{end ? outcome(s.name, end.ok, end.result) : "…"}</span>
              {end && <span className="ms">{end.ms} ms</span>}
            </summary>
            <pre>{`${s.name}(${JSON.stringify(s.arguments, null, 1)})\n\n→ ${end ? JSON.stringify(end.result, null, 1).slice(0, 4000) : "running"}`}</pre>
          </details>
        );
      })}
      {done && !live && (
        <p className="stats">
          {(done.stats.ms / 1000).toFixed(1)} s · {done.stats.llm_calls} model call{done.stats.llm_calls === 1 ? "" : "s"}
          {done.stats.models.length > 0 && ` · ${done.stats.models.map((m) => m.split(/[:/]/).pop()).join(", ")}`}
        </p>
      )}
    </div>
  );
}

/** The bill the user says yes to. Everything on it comes from the server, not from the model. */
function Bill({ preview }: { preview: Preview }) {
  const { cart, deliver_to } = preview;
  return (
    <div className="bill">
      <div className="bill-photos">{cart.items.slice(0, 3).map((i) => <Photo key={i.dish_id + i.added_by} name={i.name} w={200} h={200} eager />)}</div>
      <div className="bill-lines">
        <b>{cart.restaurant}</b>
        <ul>{cart.items.map((i) => <li key={i.dish_id + i.added_by}><span>{i.quantity} × {i.name}</span><span>{rupees(i.line_total)}</span></li>)}</ul>
        <p><span>{deliver_to}, about {cart.eta_minutes} min</span><strong>{rupees(cart.total)}</strong></p>
      </div>
    </div>
  );
}

export function Reply({ message, isLast, busy, send }: { message: Message; isLast: boolean; busy: boolean; send: (m: string) => void }) {
  const options = first(message.events, "options"), chips = first(message.events, "chips");
  const wantsYes = !first(message.events, "order") && Boolean(first(message.events, "preview") ?? first(message.events, "ask_confirm"));
  const active = isLast && !busy, preview = first(message.events, "preview")?.preview;
  return (
    <article className="genie">
      <Trace events={message.events} live={message.live} />
      {message.content ? <Words text={message.content} /> : message.live && <p className="thinking" aria-label="Genie is thinking"><i /><i /><i /></p>}
      {wantsYes && isLast && preview && <Bill preview={preview} />}
      {options && (
        <ul className="dishes">
          {options.dishes.map((d: Dish) => <DishCard key={d.dish_id} dish={d} action="Pick" busy={!active} onAct={() => send(`${d.name} from ${d.restaurant}`)} />)}
        </ul>
      )}
      {active && wantsYes && (
        <div className="confirm">
          <button className="btn" onClick={() => send("yes")}>Yes, place it<Icon name="arrow" /></button>
          <button className="btn quiet" onClick={() => send("no")}>Not now</button>
        </div>
      )}
      {active && chips && <div className="chips">{chips.chips.map((c) => <button key={c} onClick={() => send(c)}>{c}</button>)}</div>}
    </article>
  );
}

export function Chat({ messages, busy, send, ideas, speaking, toggleSpeaking }: {
  messages: Message[]; busy: boolean; send: (m: string, spoken?: boolean) => void;
  ideas: { headline: string; prompts: string[] } | null; speaking: boolean; toggleSpeaking: () => void;
}) {
  const [draft, setDraft] = useState("");
  const [voiceNote, setVoiceNote] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const mic = useMicrophone((text) => { setVoiceNote(""); send(text, true); }, setVoiceNote);
  const lastReply = messages.findLastIndex((m) => m.role === "assistant");
  useEffect(() => { end.current?.scrollIntoView({ block: "end", behavior: "smooth" }); }, [messages]);

  const submit = () => { if (draft.trim() && !busy) { send(draft.trim()); setDraft(""); } };
  return (
    <section className="chat" aria-label="Chat with Genie">
      <div className="scroll" role="log" aria-live="polite">
        {messages.length === 0 && (
          <div className="hello">
            <h1>{ideas ? `${ideas.headline}.` : "Hello."} <em>What shall we get you?</em></h1>
            <div className="ideas">{ideas?.prompts.slice(0, 4).map((p) => (
              <button key={p} onClick={() => send(p)}><Photo name={photoForIdea(p)} w={260} h={260} eager /><span>{p}</span></button>
            ))}</div>
          </div>
        )}
        {messages.map((m, i) => m.role === "user" ? <article key={i} className="you">{m.content}</article>
          : m.role === "update" ? <p key={i} className="update"><Icon name="check" />{m.content}</p>
          : <Reply key={i} message={m} isLast={i === lastReply} busy={busy} send={send} />)}
        <div ref={end} />
      </div>
      {voiceNote && <p className="voice-note" role="status">{voiceNote}</p>}
      <form className="composer" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <button type="button" className={`icon mic ${mic.recording ? "on" : ""}`} disabled={busy} aria-pressed={mic.recording}
          aria-label={mic.recording ? "Stop and send" : "Speak your order"} title={mic.recording ? "Stop and send" : "Speak your order"} onClick={mic.toggle}>
          <Icon name="mic" />
        </button>
        <textarea rows={1} value={draft} maxLength={600} aria-label="Message Genie"
          placeholder={mic.recording ? "Listening… tap the mic to send" : "What are you craving?"}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }} />
        <button type="button" className={`icon ${speaking ? "on" : ""}`} aria-pressed={speaking} aria-label="Read replies aloud" title="Read replies aloud" onClick={toggleSpeaking}>
          <Icon name="sound" />
        </button>
        <button className="btn round" aria-label="Send" disabled={busy || !draft.trim()}><Icon name="arrow" /></button>
      </form>
    </section>
  );
}

export const STATUS_WORDS: Record<string, (o: Order) => string> = {
  ACCEPTED: (o) => `${o.restaurant} accepted your order.`,
  PREPARING: (o) => `${o.restaurant} is cooking your food.`,
  OUT_FOR_DELIVERY: (o) => `Your order is on its way, about ${o.eta_minutes} min to go.`,
  DELIVERED: () => "Delivered. Enjoy your meal!",
  CANCELLED: (o) => `Order ${o.order_id} was cancelled.`,
};
