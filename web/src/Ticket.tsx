import { useEffect, useState } from "react";
import { label, post, rupees, type Cart, type CartItem, type Order } from "./api";
import { Icon, Photo, Scooter, VegMark } from "./ui";

/** The live cart, printed like a kitchen order ticket. */
export function Ticket({ cart, orders, busy, onChange, onReview, onCancel, demo }: {
  cart: Cart | null; orders: Order[]; busy: boolean; onChange: (i: CartItem, quantity: number) => void; onReview: () => void; onCancel: (o: Order) => void;
  demo?: boolean; // in the landing page replay: same look, nothing to press
}) {
  const [link, setLink] = useState("");
  const [error, setError] = useState("");
  const share = async () => {
    setError("");
    try {
      const { url } = await post<{ url: string }>("/group");
      setLink(url);
      if (navigator.share && matchMedia("(pointer: coarse)").matches) await navigator.share({ title: "Add your food to our Twiggy order", url }).catch(() => {});
      else await navigator.clipboard?.writeText(url).catch(() => {});
    } catch (e) { setError((e as Error).message); }
  };
  const items = cart?.items ?? [];
  return (
    <aside className="side" aria-label="Your order">
      {orders.map((o) => <Tracker key={o.order_id} order={o} onCancel={demo ? undefined : () => onCancel(o)} />)}
      <section className="ticket">
        <header><span>Your cart</span>{cart?.restaurant && <b>{cart.restaurant}</b>}</header>
        {items.length === 0 ? <p className="empty">Nothing here yet.<br />Ask Genie, or browse the menus.</p> : (
          <>
            <ul>
              {items.map((i) => (
                <li key={i.dish_id + i.added_by}>
                  <Photo name={i.name} w={44} h={44} />
                  <span className="name"><span><VegMark type={i.veg_type} /> {i.name}</span>{i.added_by && <small>for {i.added_by}</small>}</span>
                  {i.added_by || demo ? <span className="qty">{i.quantity}</span> : (
                    <span className="qty">
                      <button aria-label={`One less ${i.name}`} disabled={busy} onClick={() => onChange(i, i.quantity - 1)}>−</button>{i.quantity}
                      <button aria-label={`One more ${i.name}`} disabled={busy || i.quantity >= 50} onClick={() => onChange(i, i.quantity + 1)}>+</button>
                    </span>
                  )}
                  <span className="amount">{rupees(i.line_total)}</span>
                </li>
              ))}
            </ul>
            <dl>
              <div><dt>Delivery and taxes</dt><dd>included</dd></div>
              <div><dt>Arrives in about</dt><dd>{cart!.eta_minutes} min</dd></div>
              <div className="total"><dt>Total</dt><dd>{rupees(cart!.total)}</dd></div>
            </dl>
            {cart!.budget && <Budget total={cart!.total} budget={cart!.budget} />}
            {cart!.avoiding_allergens.length > 0 && <p className="safe">Checked for {cart!.avoiding_allergens.map(label).join(", ")}</p>}
            {!demo && <div className="actions">
              <button className="btn" disabled={busy} onClick={onReview}>Review and order<Icon name="arrow" /></button>
              <button className="btn quiet" onClick={share}><Icon name="users" />Order with friends</button>
            </div>}
            {link && <p className="share">Link ready (copied where allowed): <a href={link} target="_blank" rel="noreferrer">{link.replace(/^https?:\/\//, "")}</a></p>}
            {error && <p className="error">{error}</p>}
          </>
        )}
      </section>
    </aside>
  );
}

function Budget({ total, budget }: { total: number; budget: number }) {
  const over = total > budget;
  return (
    <div className={`budget ${over ? "over" : ""}`}>
      <div><i style={{ width: `${Math.min(100, (total / budget) * 100)}%` }} /></div>
      <span>{over ? `${rupees(total - budget)} over your usual ${rupees(budget)}` : `${rupees(budget - total)} left of your usual ${rupees(budget)}`}</span>
    </div>
  );
}

const STEPS = [["PLACED", "Placed"], ["ACCEPTED", "Accepted"], ["PREPARING", "Cooking"], ["OUT_FOR_DELIVERY", "On the way"], ["DELIVERED", "Delivered"]];

/** How far the rider has got, from 0 to 1. The schedule is known, so the scooter can move between updates. */
function useRide(order: Order): number {
  const at = (n: number) => new Date(order.timeline[n].at).getTime();
  const progress = () => order.status === "DELIVERED" ? 1 : order.status !== "OUT_FOR_DELIVERY" ? 0 : Math.min(0.97, Math.max(0, (Date.now() - at(3)) / (at(4) - at(3))));
  const [ride, setRide] = useState(progress);
  useEffect(() => {
    setRide(progress());
    if (order.status !== "OUT_FOR_DELIVERY") return;
    const timer = setInterval(() => setRide(progress()), 1000);
    return () => clearInterval(timer);
  }, [order]);
  return ride;
}

/** Kitchen to door, drawn as a sketch: we know the timing, not the actual streets. */
function Route({ order }: { order: Order }) {
  const ride = useRide(order), t = ride, u = 1 - t;
  const p = [[34, 62], [110, 8], [170, 112], [262, 44]]; // one cubic curve
  const xy = [0, 1].map((k) => u ** 3 * p[0][k] + 3 * u * u * t * p[1][k] + 3 * u * t * t * p[2][k] + t ** 3 * p[3][k]);
  const curve = `M${p[0]} C${p[1]} ${p[2]} ${p[3]}`;
  return (
    <svg className="route" viewBox="0 0 296 104" aria-hidden="true">
      <path d="M0 30H296M0 80H296M60 0V104M140 0V104M214 0V104M0 104L90 0M296 96L180 0" className="streets" />
      <path d={curve} className="way" pathLength={1} /><path d={curve} className="ridden" pathLength={1} style={{ strokeDasharray: `${ride} 1` }} />
      <circle cx={p[0][0]} cy={p[0][1]} r="7" className="from" />{["ACCEPTED", "PREPARING"].includes(order.status) && <circle cx={p[0][0]} cy={p[0][1]} r="7" className="ping" />}
      <path d={`M${p[3]}m0 6s9-8 9-15a9 9 0 0 0-18 0c0 7 9 15 9 15z`} className="to" /><circle cx={p[3][0]} cy={p[3][1] - 9} r="3" fill="#fff" />
      {order.status !== "CANCELLED" && <g className="rider" style={{ transform: `translate(${xy[0]}px, ${xy[1] - 6}px)` }}><Scooter /></g>}
    </svg>
  );
}

export function Tracker({ order, onCancel }: { order: Order; onCancel?: () => void }) {
  const at = STEPS.findIndex(([s]) => s === order.status);
  const over = order.status === "CANCELLED" || order.status === "DELIVERED";
  return (
    <section className={`ticket tracker ${order.status.toLowerCase()}`}>
      <header><span>{order.order_id}</span><b>{order.restaurant}</b></header>
      <p className="stamp" aria-live="polite">{order.status === "CANCELLED" ? "Cancelled" : STEPS[at]?.[1]}{!over && <small>{order.eta_minutes} min to go</small>}</p>
      <Route order={order} />
      {order.status !== "CANCELLED" && <ol>{STEPS.map(([s, name], i) => <li key={s} className={i < at || order.status === "DELIVERED" ? "past" : i === at ? "now" : ""}>{name}</li>)}</ol>}
      <p className="meta">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")} · {rupees(order.total)}</p>
      {order.can_cancel && onCancel && <button className="link" onClick={onCancel}>Cancel order</button>}
    </section>
  );
}
