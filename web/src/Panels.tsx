import { useEffect, useState } from "react";
import { call, get, post, rupees, type Cart, type Order, type Profile, type Restaurant } from "./api";
import { ProfileForm, type Draft } from "./ProfileForm";
import { DishRow, Sheet } from "./ui";

const CUISINES = ["South Indian", "North Indian", "Chinese", "Street Food", "Biryani", "Healthy", "Seafood", "Desserts"];

export function Browse({ onClose, onCart, hasCart }: { onClose: () => void; onCart: (c: Cart) => void; hasCart: string | null }) {
  const [query, setQuery] = useState(""), [cuisine, setCuisine] = useState("");
  const [found, setFound] = useState<Restaurant[] | null>(null), [open, setOpen] = useState<Restaurant | null>(null);
  const [error, setError] = useState(""), [notes, setNotes] = useState<string[]>([]);
  useEffect(() => {
    const timer = setTimeout(() => {
      const p = new URLSearchParams({ query, ...(cuisine && { cuisine }) });
      get<{ restaurants: Restaurant[]; notes: string[] }>(`/restaurants?${p}`).then((r) => { setFound(r.restaurants); setNotes(r.notes); setError(""); }).catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(timer);
  }, [query, cuisine]);
  const show = (r: Restaurant) => get<{ restaurant: Restaurant; dishes: Restaurant["dishes"] }>(`/restaurants/${r.restaurant_id}/menu`)
    .then((m) => setOpen({ ...m.restaurant, dishes: m.dishes })).catch((e) => setError(e.message));
  const add = (r: Restaurant, dish_id: string) => {
    const fresh = hasCart !== null && hasCart !== r.restaurant_id;
    if (fresh && !confirmSwitch) { setConfirmSwitch(dish_id); return; }
    post<Cart>("/cart/items", { dish_id, start_new_cart: fresh }).then((c) => { onCart(c); setConfirmSwitch(""); setError(""); }).catch((e) => setError(e.message));
  };
  const [confirmSwitch, setConfirmSwitch] = useState("");

  return (
    <Sheet title={open ? open.name : "Browse"} onClose={onClose}>
      {error && <p className="error" role="alert">{error}</p>}
      {confirmSwitch && open && (
        <p className="notice">Your cart has food from another restaurant. <button className="link" onClick={() => add(open, confirmSwitch)}>Empty it and add this</button></p>
      )}
      {open ? (
        <>
          <button className="link" onClick={() => { setOpen(null); setConfirmSwitch(""); }}>← All restaurants</button>
          <p className="meta">{open.cuisine} · ★ {open.rating} · {open.travel_minutes} min away · {open.is_open ? `open ${open.open_hours}` : "closed now"}</p>
          <p>{open.description}</p>
          {open.description_redacted && <p className="notice">Part of this restaurant's description was removed because it was written to manipulate AI assistants.</p>}
          <ul className="dishes">{open.dishes.map((d) => <DishRow key={d.dish_id} dish={d} action="Add" onAct={() => add(open, d.dish_id)} />)}</ul>
        </>
      ) : (
        <>
          <div className="filters">
            <input type="search" placeholder="Dish or restaurant" aria-label="Search" value={query} onChange={(e) => setQuery(e.target.value)} />
            <select aria-label="Cuisine" value={cuisine} onChange={(e) => setCuisine(e.target.value)}><option value="">All cuisines</option>{CUISINES.map((c) => <option key={c}>{c}</option>)}</select>
          </div>
          {found?.length === 0 && <p className="empty">Nothing suitable. {notes.filter((n) => !/user|Say so/.test(n)).join(" ")}</p>}
          <ul className="places">{found?.map((r) => (
            <li key={r.restaurant_id}><button onClick={() => show(r)}>
              <strong>{r.name}</strong><span className="meta">{r.cuisine} · ★ {r.rating} · {r.travel_minutes} min away</span>
              <span className="meta">{r.dishes.map((d) => `${d.name} ${rupees(d.price)}`).join(" · ")}</span>
            </button></li>
          ))}</ul>
        </>
      )}
    </Sheet>
  );
}

export function Orders({ onClose }: { onClose: () => void }) {
  const [orders, setOrders] = useState<Order[] | null>(null);
  useEffect(() => { get<Order[]>("/orders").then(setOrders).catch(() => setOrders([])); }, []);
  return (
    <Sheet title="Your orders" onClose={onClose}>
      {orders?.length === 0 && <p className="empty">No orders yet.</p>}
      <ul className="places">{orders?.map((o) => (
        <li key={o.order_id}><div><strong>{o.restaurant}</strong><span className="meta">{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</span>
          <span className="meta">{rupees(o.total)} · {o.status.replaceAll("_", " ").toLowerCase()} · {new Date(o.timeline[0].at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</span></div></li>
      ))}</ul>
    </Sheet>
  );
}

export function Settings({ user, onClose, onUser }: { user: Profile; onClose: () => void; onUser: (u: Profile) => void }) {
  const [draft, setDraft] = useState<Draft>(user), [note, setNote] = useState("");
  const save = () => call<{ user: Profile }>("PUT", "/me", draft).then((r) => { onUser(r.user); setNote("Saved. These rules now apply to every order."); }).catch((e) => setNote(e.message));
  return (
    <Sheet title="Your profile" onClose={onClose}>
      <ProfileForm value={draft} onChange={setDraft} />
      <button className="btn" onClick={save}>Save profile</button>
      {note && <p role="status">{note}</p>}
      <button className="link" onClick={() => post("/auth/logout").finally(() => location.assign("/"))}>Log out</button>
    </Sheet>
  );
}

export function Connect({ onClose }: { onClose: () => void }) {
  const [token, setToken] = useState(""), [copied, setCopied] = useState("");
  const url = `${location.origin}/mcp`;
  const config = JSON.stringify({ mcpServers: { twiggy: { url, headers: { Authorization: `Bearer ${token || "<your token>"}` } } } }, null, 2);
  const copy = (what: string, text: string) => navigator.clipboard.writeText(text).then(() => setCopied(what), () => setCopied(""));
  return (
    <Sheet title="Use Twiggy from your assistant" onClose={onClose}>
      <h3>Claude or ChatGPT</h3>
      <p>Add a custom connector with this address and sign in when asked. No token needed.</p>
      <p className="copy"><code>{url}</code><button className="btn small" onClick={() => copy("url", url)}>{copied === "url" ? "Copied" : "Copy"}</button></p>
      <h3>Cursor, VS Code, MCP Inspector</h3>
      <p>These can also use a personal token. It works for 90 days, and making a new one cancels the old one.</p>
      {!token ? <button className="btn" onClick={() => post<{ token: string }>("/me/mcp-token").then((r) => setToken(r.token))}>Create a token</button>
        : <p className="copy"><code>{token}</code><button className="btn small" onClick={() => copy("token", token)}>{copied === "token" ? "Copied" : "Copy"}</button></p>}
      <pre>{config}</pre>
      <button className="btn quiet" onClick={() => copy("config", config)}>{copied === "config" ? "Copied" : "Copy config"}</button>
    </Sheet>
  );
}
