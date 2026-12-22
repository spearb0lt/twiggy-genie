import { useEffect, useState } from "react";
import { call, get, post, rupees, type Cart, type Order, type Profile, type Restaurant } from "./api";
import { ProfileForm, type Draft } from "./ProfileForm";
import { DishCard, Icon, Modal, Photo } from "./ui";
import { checkingLocation, setLocationCheck } from "./whereabouts";

export const CUISINES: [string, string][] = [
  ["South Indian", "Idli Sambar"], ["North Indian", "Paneer Butter Masala"], ["Biryani", "Veg Dum Biryani"], ["Street Food", "Pani Puri"],
  ["Chinese", "Veg Hakka Noodles"], ["Healthy", "Quinoa Salad"], ["Seafood", "Veg Thali"], ["Desserts", "Gulab Jamun"],
];

export function Browse({ onClose, onCart, hasCart }: { onClose: () => void; onCart: (c: Cart) => void; hasCart: string | null }) {
  const [query, setQuery] = useState(""), [cuisine, setCuisine] = useState("");
  const [found, setFound] = useState<Restaurant[] | null>(null), [open, setOpen] = useState<Restaurant | null>(null);
  const [error, setError] = useState(""), [notes, setNotes] = useState<string[]>([]), [added, setAdded] = useState("");
  const [confirmSwitch, setConfirmSwitch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => {
      const p = new URLSearchParams({ query, ...(cuisine && { cuisine }) });
      get<{ restaurants: Restaurant[]; notes: string[] }>(`/restaurants?${p}`).then((r) => { setFound(r.restaurants); setNotes(r.notes); setError(""); }).catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(timer);
  }, [query, cuisine]);
  const show = (r: Restaurant) => get<{ restaurant: Restaurant; dishes: Restaurant["dishes"] }>(`/restaurants/${r.restaurant_id}/menu`)
    .then((m) => setOpen({ ...m.restaurant, dishes: m.dishes })).catch((e) => setError(e.message));
  const add = (r: Restaurant, dish_id: string, name = "") => {
    const fresh = hasCart !== null && hasCart !== r.restaurant_id;
    if (fresh && !confirmSwitch) { setConfirmSwitch(dish_id); return; }
    post<Cart>("/cart/items", { dish_id, start_new_cart: fresh }).then((c) => { onCart(c); setConfirmSwitch(""); setError(""); setAdded(`${name || "Added"}${name ? " is in your cart" : ""}`); }).catch((e) => setError(e.message));
  };

  return (
    <Modal wide title={open ? open.name : "Browse"} note={open ? open.cuisine : "the kitchens near you"} onClose={onClose}>
      {error && <p className="error" role="alert">{error}</p>}
      {confirmSwitch && open && (
        <p className="notice">Your cart has food from another restaurant. <button className="link" onClick={() => add(open, confirmSwitch)}>Empty it and add this</button></p>
      )}
      {open ? (
        <>
          <p className="crumbs"><button className="btn quiet small" onClick={() => { setOpen(null); setConfirmSwitch(""); setAdded(""); }}><Icon name="back" />All kitchens</button>
            <span className="meta">★ {open.rating} · {open.travel_minutes} min away · {open.is_open ? `open ${open.open_hours}` : "closed now"}</span>
            {added && <span className="added" role="status"><Icon name="check" />{added}</span>}</p>
          <p>{open.description}</p>
          {open.description_redacted && <p className="notice">We removed part of this kitchen's description. It was written to manipulate AI assistants.</p>}
          <ul className="dishes many">{open.dishes.map((d) => <DishCard key={d.dish_id} dish={d} action="Add" onAct={() => add(open, d.dish_id, d.name)} />)}</ul>
        </>
      ) : (
        <>
          <label className="search"><Icon name="search" /><input data-first type="search" placeholder="Dish or restaurant" aria-label="Search" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
          <div className="cuisines">{CUISINES.map(([c, dish]) => (
            <button key={c} aria-pressed={cuisine === c} onClick={() => setCuisine(cuisine === c ? "" : c)}><Photo name={dish} w={72} h={72} eager />{c}</button>
          ))}</div>
          {found?.length === 0 && <p className="empty">Nothing suitable. {notes.filter((n) => !/user|Say so/.test(n)).join(" ")}</p>}
          <ul className="places">{found?.map((r) => (
            <li key={r.restaurant_id}><button onClick={() => show(r)}>
              <span className="strip">{[...new Map(r.dishes.map((d) => [d.name.replace(/ \(.*/, ""), d])).values()].slice(0, 3).map((d) => <Photo key={d.dish_id} name={d.name} w={170} h={150} />)}</span>
              <strong>{r.name}</strong><span className="meta">{r.cuisine} · ★ {r.rating} · {r.travel_minutes} min away</span>
              <span className="meta">From {rupees(Math.min(...r.dishes.map((d) => d.price)))}</span>
            </button></li>
          ))}</ul>
        </>
      )}
    </Modal>
  );
}

export function Orders({ onClose }: { onClose: () => void }) {
  const [orders, setOrders] = useState<Order[] | null>(null);
  useEffect(() => { get<Order[]>("/orders").then(setOrders).catch(() => setOrders([])); }, []);
  return (
    <Modal title="Your orders" onClose={onClose}>
      {orders?.length === 0 && <p className="empty">No orders yet. Your first one will show up here.</p>}
      <ul className="past-orders">{orders?.map((o) => (
        <li key={o.order_id}>
          <Photo name={o.items[0]?.name ?? ""} w={72} h={72} />
          <div><strong>{o.restaurant}</strong><span className="meta">{o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</span>
            <span className="meta">{new Date(o.timeline[0].at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</span></div>
          <div className="right"><b className="price">{rupees(o.total)}</b><span className={`tag ${o.status.toLowerCase()}`}>{o.status.replaceAll("_", " ").toLowerCase()}</span></div>
        </li>
      ))}</ul>
    </Modal>
  );
}

export function Settings({ user, onClose, onUser }: { user: Profile; onClose: () => void; onUser: (u: Profile) => void }) {
  const [draft, setDraft] = useState<Draft>(user), [note, setNote] = useState("");
  const [nearby, setNearby] = useState(checkingLocation), [locating, setLocating] = useState(false);
  const toggleNearby = async (on: boolean) => {
    setLocating(true);
    const now = await setLocationCheck(on);
    setLocating(false); setNearby(now);
    setNote(on && !now ? "Your browser did not share a location, so this stays off." : "");
  };
  const logOut = async () => { if (nearby) await setLocationCheck(false); await post("/auth/logout").catch(() => {}); location.assign("/"); };
  const save = () => call<{ user: Profile }>("PUT", "/me", draft).then((r) => { onUser(r.user); setNote("Saved. These rules now apply to every order."); }).catch((e) => setNote(e.message));
  return (
    <Modal title="Your rules" note="checked on every order" onClose={onClose}>
      <ProfileForm value={draft} onChange={setDraft} />
      <label className="switch">
        <input type="checkbox" checked={nearby} disabled={locating} onChange={(e) => toggleNearby(e.target.checked)} />
        <span><b>Ask twice if I'm far from the delivery address</b>
          <small>{locating ? "Asking your browser…" : "Uses this device's location, rounded to about 1 km, while Twiggy is open. It also covers orders from your connected assistants."}</small></span>
      </label>
      <div className="confirm"><button className="btn" onClick={save}>Save</button><button className="btn quiet" onClick={logOut}>Log out</button></div>
      {note && <p role="status">{note}</p>}
    </Modal>
  );
}

export function useCopy() {
  const [copied, setCopied] = useState("");
  const copy = (what: string, text: string) => navigator.clipboard.writeText(text).then(() => { setCopied(what); setTimeout(() => setCopied(""), 2000); }, () => {});
  return { copied, copy };
}

export function Connect({ onClose }: { onClose: () => void }) {
  const [token, setToken] = useState(""), { copied, copy } = useCopy();
  const url = `${location.origin}/mcp`;
  const config = JSON.stringify({ mcpServers: { twiggy: { url, headers: { Authorization: `Bearer ${token || "<your token>"}` } } } }, null, 2);
  return (
    <Modal title="Connect" note="order from your own assistant" onClose={onClose}>
      <h3>Claude or ChatGPT</h3>
      <p>Add a custom connector with this address and sign in when asked. No token needed.</p>
      <p className="copy"><code>{url}</code><button className="btn small" onClick={() => copy("url", url)}>{copied === "url" ? "Copied" : "Copy"}</button></p>
      <h3>Cursor, VS Code, MCP Inspector</h3>
      <p>These can also use a personal token. It works for 90 days, and making a new one cancels the old one.</p>
      {!token ? <button className="btn" onClick={() => post<{ token: string }>("/me/mcp-token").then((r) => setToken(r.token))}>Create a token</button>
        : <p className="copy"><code>{token}</code><button className="btn small" onClick={() => copy("token", token)}>{copied === "token" ? "Copied" : "Copy"}</button></p>}
      <pre className="code">{config}</pre>
      <button className="btn quiet" onClick={() => copy("config", config)}>{copied === "config" ? "Copied" : "Copy config"}</button>
    </Modal>
  );
}
