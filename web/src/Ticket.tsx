import { useState } from "react";
import { label, post, rupees, type Cart, type CartItem, type Order } from "./api";
import { VegMark } from "./ui";

/** The live cart, printed like a kitchen order ticket. */
export function Ticket({ cart, orders, busy, onChange, onReview, onCancel }: {
  cart: Cart | null; orders: Order[]; busy: boolean; onChange: (i: CartItem, quantity: number) => void; onReview: () => void; onCancel: (o: Order) => void;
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
      {orders.map((o) => <Tracker key={o.order_id} order={o} onCancel={() => onCancel(o)} />)}
      <section className="ticket">
        <header><span>Your cart</span>{cart?.restaurant && <b>{cart.restaurant}</b>}</header>
        {items.length === 0 ? <p className="empty">Nothing here yet. Ask Genie, or browse the menus.</p> : (
          <>
            <ul>
              {items.map((i) => (
                <li key={i.dish_id + i.added_by}>
                  <VegMark type={i.veg_type} />
                  <span className="name">{i.name}{i.added_by && <small>for {i.added_by}</small>}</span>
                  {i.added_by ? <span className="qty">{i.quantity}</span> : (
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
            <div className="actions">
              <button className="btn" disabled={busy} onClick={onReview}>Review and order</button>
              <button className="btn quiet" onClick={share}>Order with friends</button>
            </div>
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

function Tracker({ order, onCancel }: { order: Order; onCancel: () => void }) {
  const at = STEPS.findIndex(([s]) => s === order.status);
  const over = order.status === "CANCELLED" || order.status === "DELIVERED";
  return (
    <section className={`ticket tracker ${order.status.toLowerCase()}`}>
      <header><span>{order.order_id}</span><b>{order.restaurant}</b></header>
      <p className="stamp" aria-live="polite">{order.status === "CANCELLED" ? "Cancelled" : STEPS[at]?.[1]}{!over && <small>{order.eta_minutes} min to go</small>}</p>
      {order.status !== "CANCELLED" && <ol>{STEPS.map(([s, name], i) => <li key={s} className={i < at || order.status === "DELIVERED" ? "past" : i === at ? "now" : ""}>{name}</li>)}</ol>}
      <p className="meta">{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")} · {rupees(order.total)}</p>
      {order.can_cancel && <button className="link" onClick={onCancel}>Cancel order</button>}
    </section>
  );
}
