import "@fontsource-variable/anek-latin/standard.css";
import "@fontsource-variable/anek-devanagari";
import "@fontsource-variable/anek-kannada";
import "@fontsource-variable/anek-tamil";
import "@fontsource-variable/anek-telugu";
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "@fontsource/kalam/latin-400.css";
import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, chat, get, label, post, type Cart, type CartItem, type GenieEvent, type Order, type Profile } from "./api";
import { Chat, STATUS_WORDS, type Message } from "./Chat";
import { Landing } from "./Landing";
import { Consent, GroupPage } from "./Pages";
import { Browse, Connect, Orders, Settings } from "./Panels";
import { Sky, useSky } from "./Sky";
import "./style.css";
import { Ticket } from "./Ticket";
import { Icon, Logo } from "./ui";
import { speak } from "./voice";
import { checkingLocation, reportLocation } from "./whereabouts";

type Panel = "browse" | "orders" | "settings" | "connect" | null;

function Home({ user, onUser, opening }: { user: Profile; onUser: (u: Profile) => void; opening?: string }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [ideas, setIdeas] = useState<{ headline: string; prompts: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [panel, setPanel] = useState<Panel>(null);
  const [side, setSide] = useState(false);
  const conversation = useRef<string | null>(null);
  const streams = useRef(new Map<string, EventSource>());

  const refreshCart = useCallback(() => get<Cart>("/cart").then(setCart).catch(() => {}), []);

  /** Order updates are pushed over SSE and dropped into the chat as they happen. */
  const follow = useCallback((order: Order) => {
    setOrders((all) => [order, ...all.filter((o) => o.order_id !== order.order_id)].slice(0, 2));
    if (streams.current.has(order.order_id) || ["DELIVERED", "CANCELLED"].includes(order.status)) return;
    let last = order.status;
    const source = new EventSource(`/api/orders/${order.order_id}/live`);
    streams.current.set(order.order_id, source);
    source.addEventListener("order", (e) => {
      const now: Order = JSON.parse((e as MessageEvent).data);
      setOrders((all) => all.map((o) => (o.order_id === now.order_id ? now : o)));
      if (now.status !== last && STATUS_WORDS[now.status]) setMessages((m) => [...m, { role: "update", content: STATUS_WORDS[now.status](now), events: [] }]);
      last = now.status;
    });
    source.addEventListener("end", () => { source.close(); streams.current.delete(order.order_id); });
  }, []);

  useEffect(() => {
    refreshCart();
    get<typeof ideas>("/suggestions").then(setIdeas).catch(() => {});
    get<{ conversation_id: string | null; messages: Message[] }>("/chat/latest").then((r) => { conversation.current = r.conversation_id; setMessages((m) => (m.length ? m : r.messages)); }).catch(() => {});
    get<Order[]>("/orders").then((all) => all.filter((o) => !["DELIVERED", "CANCELLED"].includes(o.status)).slice(0, 2).forEach(follow)).catch(() => {});
    const locate = () => { if (document.visibilityState === "visible" && checkingLocation()) reportLocation(); };
    locate();
    const whereabouts = setInterval(locate, 10 * 60_000);
    document.addEventListener("visibilitychange", locate);
    // Friends on a group order change the cart from outside.
    const timer = setInterval(() => document.visibilityState === "visible" && refreshCart(), 15_000);
    const open = streams.current;
    return () => { clearInterval(timer); clearInterval(whereabouts); document.removeEventListener("visibilitychange", locate); open.forEach((s) => s.close()); open.clear(); };
  }, [refreshCart, follow]);

  const send = useCallback(async (text: string, spoken = false) => {
    setBusy(true);
    if (spoken) setSpeaking(true);
    setMessages((m) => [...m, { role: "user", content: text, events: [] }, { role: "assistant", content: "", events: [], live: true }]);
    let words = "";
    const patch = (change: (m: Message) => Message) => setMessages((all) => { const i = all.findLastIndex((m) => m.role === "assistant"); return all.map((m, n) => (n === i ? change(m) : m)); });
    const onEvent = (e: GenieEvent) => {
      if (e.type === "conversation") conversation.current = e.id;
      else if (e.type === "text") { words += e.delta; patch((m) => ({ ...m, content: m.content + e.delta })); }
      else if (e.type === "reset_text") { words = ""; patch((m) => ({ ...m, content: "" })); }
      else {
        if (e.type === "cart") setCart(e.cart);
        if (e.type === "order") follow(e.order);
        patch((m) => ({ ...m, events: [...m.events, e] }));
      }
    };
    try { await chat(text, conversation.current, onEvent); }
    catch (e) {
      if (e instanceof ApiError && e.status === 401) return location.reload();
      words = (e as Error).message;
      patch((m) => ({ ...m, content: words }));
    }
    patch((m) => ({ ...m, live: false }));
    setBusy(false);
    if (speaking || spoken) speak(words);
  }, [follow, speaking]);

  // A craving typed on the landing page becomes the first message.
  const opened = useRef(false);
  useEffect(() => { if (opening && !opened.current) { opened.current = true; send(opening); } }, [opening, send]);

  const change = (item: CartItem, quantity: number) =>
    post<Cart>("/cart/items", { dish_id: item.dish_id, quantity, mode: "set" }).then(setCart).catch((e) => setMessages((m) => [...m, { role: "update", content: e.message, events: [] }]));
  const count = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0;

  return (
    <div className={`app ${side ? "show-side" : ""}`}>
      <header className="bar">
        <Logo />
        <button className="who" onClick={() => setPanel("settings")} title="Change your profile">
          <b>{{ veg: "Veg", eggetarian: "Veg + egg", jain: "Jain", nonveg: "Non-veg" }[user.diet]}</b>
          {user.allergens.length > 0 && <span>no {user.allergens.map(label).join(", ")}</span>}
          <span>{user.address_line}</span>
        </button>
        <nav>
          <button onClick={() => setPanel("browse")}><Icon name="search" />Browse</button>
          <button onClick={() => setPanel("orders")}><Icon name="receipt" />Orders</button>
          <button onClick={() => setPanel("connect")}><Icon name="plug" />Connect</button>
          <button className="cart-toggle" aria-pressed={side} onClick={() => setSide(!side)}><Icon name={side ? "speech" : "bag"} />{side ? "Chat" : `Cart${count ? ` (${count})` : ""}`}</button>
        </nav>
      </header>
      <main className="window">
      <Chat messages={messages} busy={busy} send={send} ideas={ideas} speaking={speaking} toggleSpeaking={() => { if (speaking) window.speechSynthesis?.cancel(); setSpeaking(!speaking); }} />
      <Ticket cart={cart} orders={orders} busy={busy} onChange={change} onReview={() => { setSide(false); send("show my cart"); }}
        onCancel={(o) => post<Order>(`/orders/${o.order_id}/cancel`).then((x) => setOrders((all) => all.map((y) => (y.order_id === x.order_id ? x : y)))).catch((e) => setMessages((m) => [...m, { role: "update", content: e.message, events: [] }]))} />
      </main>
      {panel === "browse" && <Browse onClose={() => setPanel(null)} onCart={setCart} hasCart={cart?.restaurant_id ?? null} />}
      {panel === "orders" && <Orders onClose={() => setPanel(null)} />}
      {panel === "settings" && <Settings user={user} onClose={() => setPanel(null)} onUser={(u) => { onUser(u); refreshCart(); }} />}
      {panel === "connect" && <Connect onClose={() => setPanel(null)} />}
    </div>
  );
}

function App() {
  const [user, setUser] = useState<Profile | null | undefined>(undefined), [opening, setOpening] = useState<string>();
  const sky = useSky();
  const group = location.pathname.match(/^\/g\/([\w-]+)$/)?.[1];
  const request = location.pathname === "/connect" ? new URLSearchParams(location.search).get("request") : null;
  useEffect(() => { if (!group) get<{ user: Profile }>("/me").then((r) => setUser(r.user)).catch(() => setUser(null)); }, [group]);
  const enter = (u: Profile, craving?: string) => { setOpening(craving); setUser(u); scrollTo(0, 0); };
  if (user === null && !group) return <Landing sky={sky} onUser={enter} reason={request ? "Sign in to connect your assistant to Twiggy." : undefined} />;
  return (
    <>
      <Sky sky={sky} />
      {group ? <GroupPage code={group} /> : !user ? <div className="loading"><Logo /></div>
        : request ? <Consent user={user} request={request} /> : <Home user={user} onUser={setUser} opening={opening} />}
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
