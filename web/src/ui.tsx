import { useEffect, useRef, type ReactNode } from "react";
import type { Dish } from "./api";
import { label, rupees } from "./api";

/** The mark every Indian menu carries: green dot for veg, brown triangle for non-veg. */
export function VegMark({ type }: { type: Dish["veg_type"] }) {
  const name = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" }[type];
  return (
    <svg className={`vegmark ${type}`} viewBox="0 0 16 16" role="img" aria-label={name}>
      <rect x="1" y="1" width="14" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="1.6" />
      {type === "nonveg" ? <path d="M8 4l4.2 7.4H3.8z" fill="currentColor" /> : <circle cx="8" cy="8" r="3.6" fill="currentColor" />}
    </svg>
  );
}

export function Heat({ level }: { level: number }) {
  return (
    <span className="heat" role="img" aria-label={`Spice ${level} of 5`} title={`Spice ${level} of 5`}>
      {[1, 2, 3, 4, 5].map((n) => <i key={n} className={n <= level ? "on" : ""} />)}
    </span>
  );
}

/** Genie's text uses only **bold** and line breaks. */
export function Words({ text }: { text: string }) {
  return (
    <>
      {text.trim().split(/\n+/).map((line, i) => (
        <p key={i}>
          {line.replace(/^[-•]\s+/, "• ").split(/(\*\*[^*]+\*\*)/).map((s, j) => (s.startsWith("**") ? <b key={j}>{s.slice(2, -2)}</b> : s))}
        </p>
      ))}
    </>
  );
}

export function DishRow({ dish, action, onAct, busy }: { dish: Dish; action: string; onAct: () => void; busy?: boolean }) {
  const blocked = dish.unsuitable_because ?? [];
  return (
    <li className={`dish ${blocked.length ? "blocked" : ""}`}>
      <VegMark type={dish.veg_type} />
      <div className="dish-main">
        <strong>{dish.name}</strong>
        <span className="meta">
          {dish.restaurant && <>{dish.restaurant} · </>}{dish.eta_minutes} min · ★ {dish.rating.toFixed(1)} <Heat level={dish.spice_level} />
        </span>
        {blocked.length > 0 ? <span className="warn">Not for you: {blocked.join(", ")}</span>
          : dish.allergens.length > 0 && <span className="meta">Contains {dish.allergens.map(label).join(", ")}</span>}
      </div>
      <span className="price">{rupees(dish.price)}</span>
      {!blocked.length && <button className="btn small" disabled={busy} onClick={onAct}>{action}</button>}
    </li>
  );
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} className="sheet" onClose={onClose} onClick={(e) => e.target === ref.current && ref.current?.close()}>
      <div className="sheet-body">
        <header><h2>{title}</h2><button className="icon" aria-label="Close" onClick={() => ref.current?.close()}>✕</button></header>
        {children}
      </div>
    </dialog>
  );
}

export function Logo() {
  return (
    <span className="logo">
      <svg viewBox="0 0 32 32" aria-hidden="true"><path d="M6 19h20a10 10 0 0 0-20 0zm-1.5 2.4h23v2.4h-23zM16 5.5a1.8 1.8 0 1 1 0 3.6 1.8 1.8 0 0 1 0-3.6z" fill="currentColor" /></svg>
      Twiggy <em>Genie</em>
    </span>
  );
}
