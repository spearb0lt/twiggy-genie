import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Dish } from "./api";
import { label, rupees } from "./api";
import { baseName, photoUrl } from "./photos";

const ICONS = {
  arrow: "M5 12h14M13 6l6 6-6 6", back: "M19 12H5M11 6l-6 6 6 6", search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4", close: "M6 6l12 12M18 6L6 18",
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zM5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3", sound: "M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11",
  bag: "M5.5 8h13l1 12h-15zM9 8V7a3 3 0 0 1 6 0v1", receipt: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9.5 8h5M9.5 12h5", plug: "M9 3v5M15 3v5M6.5 8h11v3a5.5 5.5 0 0 1-11 0zM12 16.5V21",
  users: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M16 4.3a3.5 3.5 0 0 1 0 6.4M18 14.2a6.5 6.5 0 0 1 3.5 5.8", repeat: "M4 12a8 8 0 0 1 14-5.3L20 9M20 4v5h-5M20 12a8 8 0 0 1-14 5.3L4 15M4 20v-5h5",
  speech: "M4 5h16v11h-9l-4.5 4v-4H4z", check: "M5 12.5l4.5 4.5L19 7.5", pin: "M12 21s6.5-6 6.5-11a6.5 6.5 0 0 0-13 0c0 5 6.5 11 6.5 11zM12 12.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4z",
};
export function Icon({ name }: { name: keyof typeof ICONS }) {
  return <svg className="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICONS[name]} /></svg>;
}

/** The mark every Indian menu carries: green dot for veg, brown triangle for non-veg. */
export function VegMark({ type }: { type: Dish["veg_type"] }) {
  const name = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" }[type];
  return (
    <svg className={`vegmark ${type}`} viewBox="0 0 16 16" role="img" aria-label={name}>
      <rect x="1" y="1" width="14" height="14" rx="2" fill="#fff" stroke="currentColor" strokeWidth="1.6" />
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

/** A dish photo. If it cannot load, the tinted tile behind it is all that shows. */
export function Photo({ name, w, h, eager }: { name: string; w: number; h: number; eager?: boolean }) {
  const [gone, setGone] = useState(false);
  const src = photoUrl(name, w, h);
  return (
    <span className="photo">
      {src && !gone && <img src={src} srcSet={`${src} 1x, ${photoUrl(name, w * 2, h * 2)} 2x`} width={w} height={h} alt="" loading={eager ? "eager" : "lazy"} decoding="async" onError={() => setGone(true)} />}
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

export function DishCard({ dish, action, onAct, busy }: { dish: Dish; action: string; onAct: () => void; busy?: boolean }) {
  const blocked = dish.unsuitable_because ?? [], size = dish.name.match(/\((.*)\)$/)?.[1];
  return (
    <li className={`dish ${blocked.length ? "blocked" : ""}`}>
      <Photo name={dish.name} w={280} h={210} />
      <div className="dish-main">
        <strong><VegMark type={dish.veg_type} />{baseName(dish.name)}</strong>
        {(size || dish.restaurant) && <span className="meta">{[size, dish.restaurant].filter(Boolean).join(" · ")}</span>}
        <span className="meta facts">{dish.eta_minutes} min<span>★ {dish.rating.toFixed(1)}</span><Heat level={dish.spice_level} /></span>
        {blocked.length > 0 ? <span className="warn">Not for you: {blocked.join(", ")}</span>
          : dish.allergens.length > 0 && <span className="meta">Contains {dish.allergens.map(label).join(", ")}</span>}
      </div>
      <div className="dish-foot">
        <span className="price">{rupees(dish.price)}</span>
        {!blocked.length && <button className="btn small" disabled={busy} onClick={onAct} aria-label={`${action} ${dish.name}, ${rupees(dish.price)}`}>{action}</button>}
      </div>
    </li>
  );
}

export function Modal({ title, note, wide, onClose, children }: { title: string; note?: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); ref.current?.querySelector<HTMLElement>("[data-first]")?.focus(); }, []);
  return (
    <dialog ref={ref} className={`modal ${wide ? "wide" : ""}`} onClose={onClose} onClick={(e) => e.target === ref.current && ref.current?.close()}>
      <div className="modal-body">
        <header><h2>{title}{note && <em> {note}</em>}</h2><button className="icon" aria-label="Close" onClick={() => ref.current?.close()}><Icon name="close" /></button></header>
        {children}
      </div>
    </dialog>
  );
}

/** A curry-leaf sprig: the twig in Twiggy. */
export function Logo() {
  return (
    <span className="logo">
      <svg viewBox="0 0 32 32" aria-hidden="true">
        <rect width="32" height="32" rx="9" fill="var(--chilli)" />
        <path d="M9 26C12 19 16 13 24 6.5" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" fill="none" />
        <path d="M12.6 19.4C7.6 19 5.8 15.6 5.6 12.2c4 .2 7 2.6 7 7.2zM16.3 14c-4.2-1.2-5.2-4.6-4.6-7.8 3.6 1 5.6 3.8 4.6 7.8zM13.3 20.2c2.2-3.8 6-4.2 9-2.8-1.8 3.4-5.4 4.8-9 2.8zM17.3 14.3c1.8-3.6 5.4-4.2 8.5-3-1.5 3.4-4.9 4.8-8.5 3z" fill="#fff" />
      </svg>
      Twiggy <em>Genie</em>
    </span>
  );
}

/** A rubber postmark with its words set around the ring. */
export function Postmark({ ring, children }: { ring: string; children: ReactNode }) {
  const id = `ring-${ring.length}-${ring.charCodeAt(0)}`;
  return (
    <svg className="postmark" viewBox="0 0 120 120" aria-hidden="true">
      <defs><path id={id} d="M60 60m-43 0a43 43 0 1 1 86 0a43 43 0 1 1-86 0" /></defs>
      <circle cx="60" cy="60" r="56" /><circle cx="60" cy="60" r="34" />
      <text><textPath href={`#${id}`} textLength="262">{ring}</textPath></text>
      <text className="mid" x="60" y="66" textAnchor="middle">{children}</text>
    </svg>
  );
}

export function Scooter() {
  return (
    <g className="scooter">
      <rect x="-19" y="-21" width="13" height="12" rx="2" fill="var(--chilli)" /><path d="M-16-15h7" stroke="#fff" strokeWidth="1.4" />
      <path d="M-18-7h14c2 0 3 3 5 3h6c1-5 0-9-2-14" fill="none" stroke="#14131a" strokeWidth="3.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M2-19h6" stroke="#14131a" strokeWidth="2.4" strokeLinecap="round" />
      {[-12, 10].map((x) => <g key={x}><circle cx={x} cy="-1" r="5" fill="#14131a" /><circle cx={x} cy="-1" r="1.8" fill="#fff" /></g>)}
    </g>
  );
}
