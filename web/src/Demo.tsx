import { useEffect, useRef, useState } from "react";
import type { GenieEvent, Order, Preview } from "./api";
import recording from "./recording.json";
import { Reply, STATUS_WORDS } from "./Chat";
import { Ticket } from "./Ticket";
import { Icon } from "./ui";

/** A real reply, recorded from /api/chat for a vegetarian with a peanut allergy, played back with the app's own components. */
const ASK = "kuch teekha khilao, 300 ke andar, aadhe ghante mein";
const RUN = recording as unknown as GenieEvent[];
const PREVIEW = (RUN.find((e) => e.type === "preview") as { preview: Preview }).preview, CART = PREVIEW.cart;
const TEXT = (RUN.find((e) => e.type === "text") as { delta: string }).delta;
/** How much of the recording is visible at each step: thinking, search, cart, bill, everything. */
const SHOWN = [0, 2, 3, 5, 7, RUN.length];
const STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const YES = 5, LAST = 9; // step at which it waits for the visitor, and the final one
const WAIT = [700, 1300, 900, 800, 900, 6000, 1400, 1500, 1700];

export function Demo() {
  const [step, setStep] = useState(0), [begun, setBegun] = useState(false);
  const box = useRef<HTMLDivElement>(null), started = useRef(0);
  useEffect(() => {
    const seen = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setBegun(true); seen.disconnect(); } }, { threshold: 0.25 });
    seen.observe(box.current!);
    return () => seen.disconnect();
  }, []);
  useEffect(() => {
    if (!begun || step >= LAST) return;
    if (step === 0 && matchMedia("(prefers-reduced-motion: reduce)").matches) { setStep(YES); return; }
    const timer = setTimeout(() => setStep(step + 1), WAIT[step]);
    return () => clearTimeout(timer);
  }, [begun, step]);
  if (step > YES && !started.current) started.current = Date.now();
  if (step <= YES) started.current = 0;

  const status = STATUSES[Math.min(3, step - YES - 1)] ?? "PLACED", t0 = started.current;
  const order: Order | null = step > YES ? {
    order_id: "TWG-C25634A0", status, restaurant: CART.restaurant!, items: CART.items, total: CART.total, deliver_to: PREVIEW.deliver_to, eta_minutes: status === "OUT_FOR_DELIVERY" ? 11 : CART.eta_minutes!, can_cancel: false, cancelled_at: null,
    timeline: STATUSES.map((s, i) => ({ status: s, at: new Date(t0 + [0, 1400, 2900, 4600, 16000][i]).toISOString(), done: i <= STATUSES.indexOf(status) })),
  } : null;
  const events = RUN.slice(0, SHOWN[Math.min(step, YES)]), text = step >= YES ? TEXT : "";

  return (
    <div className="demo" ref={box} aria-label="A recorded conversation with Genie">
      <div className="demo-window">
        <div className="demo-chat"><div className="demo-log">
          <article className="you">{ASK}</article>
          {step >= 1 && <Reply message={{ role: "assistant", content: text, events, live: step < YES }} isLast={step <= YES} busy={step !== YES} send={(m) => setStep(m === "yes" ? YES + 1 : LAST)} />}
          {order && <><article className="you">yes</article>{STATUSES.slice(1, STATUSES.indexOf(status) + 1).map((s) => <p key={s} className="update"><Icon name="check" />{STATUS_WORDS[s](order)}</p>)}</>}
        </div></div>
        <Ticket demo cart={step >= 3 && !order ? CART : null} orders={order ? [order] : []} busy onChange={() => {}} onReview={() => {}} onCancel={() => {}} />
      </div>
      <p className="demo-note">A real conversation from our tests, replayed. {step === YES ? "It is waiting for a yes, so go ahead." : <button className="link" onClick={() => { setStep(0); setBegun(true); }}>Play again</button>}</p>
    </div>
  );
}
