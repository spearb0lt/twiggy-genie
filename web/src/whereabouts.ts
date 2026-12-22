import { call } from "./api";

/* "Ask me twice if I'm far from the delivery address." Off until switched on in Your rules, and remembered on this
   device only. While on, the page tells the server roughly where it is; the server rounds that to about 1 km. */
const KEY = "twiggy-location-check";
const read = () => { try { return localStorage.getItem(KEY) === "on"; } catch { return false; } };

export const checkingLocation = read;

/** Resolves to false when the browser or the person says no. */
export const reportLocation = () => new Promise<boolean>((done) => {
  if (!navigator.geolocation) return done(false);
  navigator.geolocation.getCurrentPosition(
    ({ coords }) => call("PUT", "/me/location", { lat: coords.latitude, lng: coords.longitude }).then(() => done(true), () => done(false)),
    () => done(false), { maximumAge: 300_000, timeout: 15_000 },
  );
});

export async function setLocationCheck(on: boolean): Promise<boolean> {
  if (on && !(await reportLocation())) return false;
  try { if (on) localStorage.setItem(KEY, "on"); else localStorage.removeItem(KEY); } catch { /* private mode: lasts for this visit's 30 minutes */ }
  if (!on) await call("DELETE", "/me/location").catch(() => {});
  return on;
}
