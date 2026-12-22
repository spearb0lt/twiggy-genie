import { useEffect, useState } from "react";
import { ALLERGENS, get, label, type Diet, type Profile } from "./api";

type Places = Record<string, Record<string, [number, number]>>;
export type Draft = Pick<Profile, "diet" | "allergens" | "city" | "budget"> & { address_line?: string; lat?: number; lng?: number };
export const EMPTY: Draft = { diet: "veg", allergens: [], city: "Bengaluru", budget: 500 };
const DIETS: [Diet, string][] = [["veg", "Veg"], ["eggetarian", "Veg + egg"], ["jain", "Jain"], ["nonveg", "Non-veg"]];

/** Diet, allergies, address and budget. Used at sign-up, for guests and in settings. */
export function ProfileForm({ value, onChange }: { value: Draft; onChange: (d: Draft) => void }) {
  const [places, setPlaces] = useState<Places>({});
  const [note, setNote] = useState("");
  useEffect(() => { get<Places>("/places").then(setPlaces).catch(() => {}); }, []);
  const set = (patch: Partial<Draft>) => onChange({ ...value, ...patch });
  const areas = places[value.city] ?? {};
  const area = Object.keys(areas).find((a) => areas[a][0] === value.lat && areas[a][1] === value.lng);

  const locate = () => navigator.geolocation?.getCurrentPosition(
    ({ coords }) => {
      const near = Object.entries(places).flatMap(([city, a]) => Object.values(a).map(([lat, lng]) => ({ city, d: Math.hypot(lat - coords.latitude, lng - coords.longitude) })))
        .sort((a, b) => a.d - b.d)[0];
      if (!near || near.d > 0.4) return setNote("You seem to be outside the six cities Twiggy serves. Pick an area instead.");
      setNote("");
      set({ city: near.city, address_line: `My location, ${near.city}`, lat: coords.latitude, lng: coords.longitude });
    },
    () => setNote("Location is not available. Pick an area instead."),
  );

  return (
    <div className="profile-form">
      <fieldset>
        <legend>I eat</legend>
        <div className="segments">
          {DIETS.map(([key, name]) => (
            <label key={key} className={value.diet === key ? "on" : ""}>
              <input type="radio" name="diet" checked={value.diet === key} onChange={() => set({ diet: key })} />{name}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Allergies</legend>
        <div className="toggles">
          {ALLERGENS.map((a) => (
            <label key={a} className={value.allergens.includes(a) ? "on" : ""}>
              <input type="checkbox" checked={value.allergens.includes(a)}
                onChange={(e) => set({ allergens: e.target.checked ? [...value.allergens, a] : value.allergens.filter((x) => x !== a) })} />
              {label(a)}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="pair">
        <label>City
          <select value={value.city} onChange={(e) => set({ city: e.target.value, address_line: undefined, lat: undefined, lng: undefined })}>
            {(Object.keys(places).length ? Object.keys(places) : [value.city]).map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
        <label>Area
          <select value={area ?? ""} onChange={(e) => { const [lat, lng] = areas[e.target.value]; set({ address_line: `${e.target.value}, ${value.city}`, lat, lng }); }}>
            {!area && <option value="">{value.address_line?.startsWith("My location") ? "My location" : Object.keys(areas)[0] ?? "Centre"}</option>}
            {Object.keys(areas).map((a) => <option key={a}>{a}</option>)}
          </select>
        </label>
      </div>
      <button type="button" className="link" onClick={locate}>Use my exact location</button>
      {note && <p className="warn">{note}</p>}
      <label>Usual budget per order, ₹
        <input type="number" min={1} max={100000} value={value.budget ?? ""} placeholder="No budget"
          onChange={(e) => set({ budget: e.target.value ? Number(e.target.value) : null })} />
      </label>
    </div>
  );
}
