import { api } from "./api";

export type PushState = "unsupported" | "blocked" | "off" | "on";

const supported =
  "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

async function subscription() {
  const registration = await navigator.serviceWorker.ready;
  return registration.pushManager.getSubscription();
}

/** Registers the service worker and tells the server about this device if it is already on. */
export async function syncPush(): Promise<PushState> {
  if (!supported) return "unsupported";
  await navigator.serviceWorker.register("/sw.js");
  if (Notification.permission === "denied") return "blocked";
  const current = await subscription();
  if (Notification.permission !== "granted" || !current) return "off";
  await api("/devices", "PUT", current.toJSON());
  return "on";
}

export async function enablePush(): Promise<PushState> {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return permission === "denied" ? "blocked" : "off";
  const { key } = await api<{ key: string }>("/push-key");
  const registration = await navigator.serviceWorker.ready;
  // A subscription made with an older server key would be refused, so start fresh.
  await (await subscription())?.unsubscribe();
  const created = await registration.pushManager
    .subscribe({ userVisibleOnly: true, applicationServerKey: key })
    .catch(() => {
      throw new Error("Browser ini gagal mendaftar notifikasi. Coba lagi, atau pakai Chrome.");
    });
  await api("/devices", "PUT", created.toJSON());
  return "on";
}

export async function testPush() {
  const current = await subscription();
  if (!current) throw new Error("Notifikasi belum aktif di perangkat ini.");
  await api("/devices/test", "POST", { endpoint: current.endpoint });
}

/** After signing out this device must not keep showing the account's tasks. */
export async function disablePush() {
  const current = supported ? await subscription() : null;
  if (!current) return;
  await api("/devices/remove", "POST", { endpoint: current.endpoint });
  await current.unsubscribe();
}

/** Clears notifications for alarms already answered, for example on another device. */
export async function closeNotificationsExcept(ringingIds: number[]) {
  if (!supported) return;
  const registration = await navigator.serviceWorker.getRegistration();
  for (const notification of (await registration?.getNotifications()) ?? []) {
    const id = notification.data?.task_id;
    if (id !== undefined && !ringingIds.includes(id)) notification.close();
  }
}

export function onPush(refresh: () => void) {
  if (!supported) return () => {};
  navigator.serviceWorker.addEventListener("message", refresh);
  return () => navigator.serviceWorker.removeEventListener("message", refresh);
}
