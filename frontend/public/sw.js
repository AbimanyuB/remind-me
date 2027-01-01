// Shows alarm notifications and handles their buttons, even when the app is closed.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

const openWindows = () => self.clients.matchAll({ type: "window", includeUncontrolled: true });

async function refreshApp() {
  for (const client of await openWindows()) client.postMessage("refresh");
}

async function openApp() {
  const [client] = await openWindows();
  return client ? client.focus() : self.clients.openWindow("/");
}

function duration(minutes) {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return [hours && `${hours} jam`, (rest || !hours) && `${rest} menit`].filter(Boolean).join(" ");
}

self.addEventListener("push", (event) => {
  const data = event.data.json();
  const look = {
    icon: "/icon-192.png",
    badge: "/badge.png",
    vibrate: [500, 200, 500, 200, 500],
    renotify: true,
  };
  const shown = data.test
    ? self.registration.showNotification("Notifikasi aktif", {
        ...look,
        tag: "test",
        body: "Alarm Remind Me akan muncul seperti ini.",
      })
    : self.registration.showNotification(
        data.final ? `Waktu habis: ${data.title}` : `Cek lagi: ${data.title}`,
        {
          ...look,
          tag: `task-${data.task_id}`,
          body: `Sudah ${duration(data.minutes)}. ${data.final ? "Selesai atau perlu tambah waktu?" : "Sudah beres?"}`,
          requireInteraction: true,
          data: { task_id: data.task_id },
          actions: [
            { action: "done", title: "Selesai" },
            data.final
              ? { action: "extend", title: "+30 menit" }
              : { action: "waiting", title: "Belum selesai" },
          ],
        },
      );
  event.waitUntil(Promise.all([shown, refreshApp()]));
});

async function answer(taskId, action) {
  const response = await fetch(`/api/tasks/${taskId}/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: action === "extend" ? JSON.stringify({ minutes: 30 }) : undefined,
  }).catch(() => null);
  // 404 means it was already finished elsewhere. Any other failure needs the user.
  if (!response || (!response.ok && response.status !== 404)) await openApp();
  await refreshApp();
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const taskId = event.notification.data?.task_id;
  event.waitUntil(event.action && taskId ? answer(taskId, event.action) : openApp());
});
