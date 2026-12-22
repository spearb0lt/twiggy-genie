export type Profile = {
  name: string; kind: string; diet: Diet; allergens: string[]; city: string; address_line: string;
  lat: number; lng: number; budget: number | null;
};
export type Diet = "veg" | "eggetarian" | "jain" | "nonveg";
export type Dish = {
  dish_id: string; name: string; price: number; eta_minutes: number; spice_level: number;
  veg_type: "veg" | "egg" | "nonveg"; jain_friendly: boolean; allergens: string[]; rating: number;
  restaurant?: string; unsuitable_because?: string[];
};
export type Restaurant = {
  restaurant_id: string; name: string; cuisine: string; rating: number; is_open: boolean; open_hours: string;
  travel_minutes: number; description: string; description_redacted: boolean; dishes: Dish[];
};
export type CartItem = {
  dish_id: string; name: string; quantity: number; unit_price: number; line_total: number;
  spice_level: number; veg_type: Dish["veg_type"]; allergens: string[]; added_by: string;
};
export type Cart = {
  restaurant_id: string | null; restaurant: string | null; items: CartItem[]; total: number; eta_minutes: number | null;
  budget: number | null; over_budget: boolean; avoiding_allergens: string[]; warnings: string[];
};
export type Preview = { confirmation_id: string; expires_at: string; cart: Cart; deliver_to: string; needs_second_confirmation: boolean; second_confirmation_reasons?: string[] };
export type Order = {
  order_id: string; status: string; restaurant: string; items: { dish_id: string; name: string; quantity: number; unit_price: number }[];
  total: number; deliver_to: string; eta_minutes: number; timeline: { status: string; at: string; done: boolean }[];
  cancelled_at: string | null; can_cancel: boolean;
};
export type Stats = { ms: number; llm_calls: number; tool_calls: number; tokens_in: number; tokens_out: number; models: string[] };
export type GenieEvent =
  | { type: "conversation"; id: string }
  | { type: "text"; delta: string }
  | { type: "reset_text" }
  | { type: "policy"; decision: "ask" | "act"; reason: string; limits: string[] }
  | { type: "tool_start"; id: string; name: string; arguments: Record<string, unknown> }
  | { type: "tool_end"; id: string; name: string; ok: boolean; ms: number; result: any }
  | { type: "cart"; cart: Cart }
  | { type: "preview"; preview: Preview }
  | { type: "options"; dishes: Dish[] }
  | { type: "chips"; chips: string[] }
  | { type: "order"; order: Order }
  | { type: "ask_confirm" }
  | { type: "done"; stats: Stats };

export class ApiError extends Error {
  constructor(public code: string, message: string, public status: number) { super(message); }
}

async function fail(r: Response): Promise<never> {
  const body = await r.json().catch(() => null);
  throw new ApiError(body?.error?.code ?? "NETWORK", body?.error?.message ?? "Twiggy could not be reached. Please try again.", r.status);
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api${path}`, {
    method, credentials: "same-origin",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return r.ok ? r.json() : fail(r);
}
export const get = <T,>(path: string) => call<T>("GET", path);
export const post = <T,>(path: string, body: unknown = {}) => call<T>("POST", path, body);

/** Send a message to Genie and hand over events as they stream in. */
export async function chat(message: string, conversationId: string | null, onEvent: (e: GenieEvent) => void): Promise<void> {
  const r = await fetch("/api/chat", {
    method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, conversation_id: conversationId }),
  });
  if (!r.ok || !r.body) return fail(r);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop()!;
    for (const part of parts) if (part.startsWith("data: ")) onEvent(JSON.parse(part.slice(6)));
  }
}

export async function transcribe(audio: Blob): Promise<string> {
  const form = new FormData();
  form.append("audio", audio, audio.type.includes("mp4") ? "speech.mp4" : "speech.webm");
  const r = await fetch("/api/voice/transcribe", { method: "POST", credentials: "same-origin", body: form });
  return r.ok ? (await r.json()).text : fail(r);
}

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;
export const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"];
export const label = (s: string) => s.replaceAll("_", " ").toLowerCase();
