import { useEffect, useState } from "react";
import { ALLERGENS, get, label, post, rupees, type Diet, type Dish, type Profile } from "./api";
import { DishCard, Logo } from "./ui";

/** Where an MCP client's OAuth flow lands: who is asking, and do you agree? */
export function Consent({ user, request }: { user: Profile; request: string }) {
  const [ask, setAsk] = useState<{ client_name: string; redirect_uri: string } | null>(null), [error, setError] = useState("");
  useEffect(() => { get<typeof ask>(`/oauth/requests/${encodeURIComponent(request)}`).then(setAsk).catch((e) => setError(e.message)); }, [request]);
  const answer = (approve: boolean) => post<{ redirect_to: string }>(`/oauth/requests/${encodeURIComponent(request)}`, { approve })
    .then((r) => location.assign(r.redirect_to)).catch((e) => setError(e.message));
  return (
    <main className="solo"><Logo />
      <div className="card">
        {error ? <p className="error">{error}</p> : ask && (
          <>
            <h2>Let {ask.client_name} order for you?</h2>
            <p>It will act as <b>{user.name}</b>: search, change your cart, and place, track or cancel orders. Your diet and allergy rules still apply, and every order needs a confirmation.</p>
            <p className="meta">You will return to {new URL(ask.redirect_uri).host || ask.redirect_uri}. Only continue if you started this.</p>
            <div className="confirm"><button className="btn" onClick={() => answer(true)}>Allow</button><button className="btn quiet" onClick={() => answer(false)}>Don't allow</button></div>
          </>
        )}
      </div>
    </main>
  );
}

type Group = { host: string; restaurant: string | null; items: { dish_id: string; name: string; quantity: number; added_by: string; unit_price: number }[]; total: number; dishes: Dish[] };

/** A friend's view of a shared cart. No account needed. */
export function GroupPage({ code }: { code: string }) {
  const [group, setGroup] = useState<Group | null>(null), [error, setError] = useState("");
  const [name, setName] = useState(localStorage.getItem("twiggy-friend") ?? ""), [diet, setDiet] = useState<Diet>("nonveg"), [allergens, setAllergens] = useState<string[]>([]);
  useEffect(() => {
    const load = () => get<Group>(`/group/${code}`).then(setGroup).catch((e) => setError(e.message));
    load();
    const timer = setInterval(() => document.visibilityState === "visible" && load(), 6000);
    return () => clearInterval(timer);
  }, [code]);
  const change = (dish_id: string, quantity: number) => {
    if (!name.trim()) { setError("Tell us your name first, so the bill is clear."); return; }
    localStorage.setItem("twiggy-friend", name);
    post<Group>(`/group/${code}/items`, { guest_name: name.trim(), dish_id, quantity, diet, allergens }).then((g) => { setGroup(g); setError(""); }).catch((e) => setError(e.message));
  };
  const mine = (id: string) => !name.trim() ? 0 : group?.items.find((i) => i.dish_id === id && i.added_by === name.trim())?.quantity ?? 0;
  return (
    <main className="solo wide"><Logo />
      {group && (
        <div className="card">
          <h2>{group.host} is ordering. <em>{group.restaurant ?? ""}</em></h2>
          <p>Add what you'd like. {group.host} places the order when everyone is done.</p>
          <div className="pair">
            <label>Your name<input value={name} maxLength={30} onChange={(e) => setName(e.target.value)} /></label>
            <label>I eat<select value={diet} onChange={(e) => setDiet(e.target.value as Diet)}><option value="nonveg">Everything</option><option value="eggetarian">Veg + egg</option><option value="veg">Veg</option><option value="jain">Jain</option></select></label>
          </div>
          <div className="toggles">{ALLERGENS.map((a) => (
            <label key={a} className={allergens.includes(a) ? "on" : ""}><input type="checkbox" checked={allergens.includes(a)} onChange={(e) => setAllergens(e.target.checked ? [...allergens, a] : allergens.filter((x) => x !== a))} />{label(a)}</label>
          ))}</div>
          {error && <p className="error" role="alert">{error}</p>}
          <h3>In the cart, {rupees(group.total)}</h3>
          <ul className="plain">{group.items.map((i) => (
            <li key={i.dish_id + i.added_by}>{i.quantity} × {i.name} <span className="meta">{i.added_by || group.host}</span>{i.added_by === name.trim() && name.trim() && <button className="link" onClick={() => change(i.dish_id, 0)}>Remove</button>}</li>
          ))}</ul>
          <h3>Menu</h3>
          <ul className="dishes many">{group.dishes.map((d) => <DishCard key={d.dish_id} dish={d} action={mine(d.dish_id) ? `Add (${mine(d.dish_id)})` : "Add"} onAct={() => change(d.dish_id, mine(d.dish_id) + 1)} />)}</ul>
        </div>
      )}
      {!group && error && <div className="card"><p className="error">{error}</p></div>}
    </main>
  );
}
