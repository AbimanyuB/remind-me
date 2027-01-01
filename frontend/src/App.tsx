import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BellRing, Check, LogOut, Plus, TriangleAlert } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { setRinging, soundBlocked } from "./alarm";
import { api, ApiError, type Task, type TaskInput, type User } from "./api";
import { Login } from "./Login";
import {
  closeNotificationsExcept, disablePush, enablePush, onPush, syncPush, testPush, type PushState,
} from "./push";

// After this long the sound stops; the task stays marked until it is answered.
const SOUND_SECONDS = 10 * 60;
const MAX_MINUTES = 5 * 24 * 60;
const MAX_CHECKS = 10;

const clock = new Intl.DateTimeFormat("id-ID", { hour: "2-digit", minute: "2-digit" });
const clockWithDay = new Intl.DateTimeFormat("id-ID", {
  weekday: "short",
  hour: "2-digit",
  minute: "2-digit",
});

function timeOf(seconds: number): string {
  const date = new Date(seconds * 1000);
  const today = date.toDateString() === new Date().toDateString();
  return (today ? clock : clockWithDay).format(date);
}

function duration(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return [hours && `${hours} jam`, (rest || !hours) && `${rest} menit`].filter(Boolean).join(" ");
}

function countdown(seconds: number): string {
  const two = (value: number) => String(value).padStart(2, "0");
  const hours = Math.floor(seconds / 3600);
  const rest = `${two(Math.floor(seconds / 60) % 60)}:${two(seconds % 60)}`;
  return hours ? `${hours}:${rest}` : rest;
}

const ringingSince = (task: Task, now: number) =>
  task.checkpoints.findLast((c) => c.due_at <= now && !c.answered)?.due_at;
const upcoming = (task: Task, now: number) => task.checkpoints.find((c) => c.due_at > now)?.due_at;
const isLoud = (task: Task, now: number) => now - (ringingSince(task, now) ?? 0) < SOUND_SECONDS;

const localNow = () => Math.floor(Date.now() / 1000);

export function Brand() {
  return (
    <span className="brand">
      <img src="/favicon.svg" alt="" width={32} height={32} />
      Remind Me
    </span>
  );
}

export function ErrorText({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <p className="error" role="alert">
      <TriangleAlert size={16} aria-hidden="true" />
      {error.message}
    </p>
  );
}

export function App() {
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () =>
      api<User>("/auth/me").catch((error: ApiError) => {
        if (error.status === 401) return null;
        throw error;
      }),
    staleTime: Infinity,
  });
  const client = useQueryClient();
  const signedOut = me.data === null;
  useEffect(() => {
    if (signedOut) client.removeQueries({ queryKey: ["tasks"] });
  }, [signedOut, client]);

  if (me.data) return <Home />;
  if (signedOut) return <Login />;
  return (
    <main className="login">
      <Brand />
      {me.error ? (
        <>
          <ErrorText error={me.error} />
          <button type="button" className="button" onClick={() => me.refetch()}>
            Coba lagi
          </button>
        </>
      ) : (
        <p role="status">Memuat…</p>
      )}
    </main>
  );
}

function useTasks() {
  const client = useQueryClient();
  const [local, setLocal] = useState(localNow);
  useEffect(() => {
    const timer = setInterval(() => setLocal(localNow()), 1000);
    return () => clearInterval(timer);
  }, []);
  const query = useQuery({
    queryKey: ["tasks"],
    queryFn: async () => {
      const { now, tasks } = await api<{ now: number; tasks: Task[] }>("/tasks");
      return { tasks, offset: now - localNow() };
    },
    // While ringing, notice an answer given on another device. Otherwise stay quiet, because
    // constant polling would keep the free database awake.
    refetchInterval: ({ state: { data } }) =>
      data?.tasks.some((task) => isLoud(task, localNow() + data.offset)) ? 15_000 : false,
    refetchIntervalInBackground: true,
  });
  const offset = query.data?.offset ?? 0;
  const now = local + offset;
  const tasks = query.data?.tasks ?? [];
  const loud = tasks.some((task) => isLoud(task, now));

  useEffect(() => onPush(() => client.invalidateQueries({ queryKey: ["tasks"] })), [client]);
  // The interval above is only reconsidered after a fetch, so fetch when the ringing starts.
  useEffect(() => {
    if (loud) void client.invalidateQueries({ queryKey: ["tasks"] });
  }, [loud, client]);
  useEffect(() => {
    setRinging(loud);
    return () => setRinging(false);
  }, [loud]);
  useEffect(() => {
    if (!query.data) return;
    const at = localNow() + query.data.offset;
    void closeNotificationsExcept(
      query.data.tasks.filter((task) => ringingSince(task, at)).map((task) => task.id),
    );
  }, [query.data]);

  const ringing = tasks.filter((task) => ringingSince(task, now));
  useEffect(() => {
    document.title = ringing[0] ? `🔔 ${ringing[0].title}` : "Remind Me";
  }, [ringing[0]?.title]);

  const waiting = tasks
    .filter((task) => !ringingSince(task, now))
    .sort((a, b) => (upcoming(a, now) ?? 0) - (upcoming(b, now) ?? 0));
  return { query, now, loud, tasks: [...ringing, ...waiting] };
}

function Home() {
  const client = useQueryClient();
  const { query, now, loud, tasks } = useTasks();
  const signOut = useMutation({
    mutationFn: async () => {
      await disablePush();
      await api("/auth/logout", "POST");
    },
    onSuccess: () => client.setQueryData(["me"], null),
  });

  return (
    <>
      <header className="topbar">
        <Brand />
        <button
          type="button"
          className="button add"
          onClick={() => document.getElementById("task-title")?.focus()}
        >
          <Plus size={20} aria-hidden="true" />
          Tambah
        </button>
        <button
          type="button"
          className="icon-button"
          onClick={() => signOut.mutate()}
          disabled={signOut.isPending}
          aria-label="Keluar"
          title="Keluar"
        >
          <LogOut size={20} aria-hidden="true" />
        </button>
      </header>
      <main className="page">
        <ErrorText error={signOut.error} />
        <Notifications />
        {loud && soundBlocked() && (
          <p className="notice" role="status">
            <BellRing size={20} aria-hidden="true" />
            Ketuk di mana saja untuk menyalakan suara alarm.
          </p>
        )}
        <section aria-labelledby="open-tasks">
          <h1 id="open-tasks">Sedang berjalan</h1>
          <ErrorText error={query.error} />
          {query.isPending && <p role="status">Memuat…</p>}
          {query.data && tasks.length === 0 && (
            <p className="empty">Belum ada. Catat yang lagi kamu kerjakan atau tunggu, nanti diingatkan.</p>
          )}
          <ul className="tasks">
            {tasks.map((task) => (
              <TaskCard key={task.id} task={task} now={now} />
            ))}
          </ul>
        </section>
        <NewTask now={now} />
      </main>
    </>
  );
}

function TaskCard({ task, now }: { task: Task; now: number }) {
  const client = useQueryClient();
  const answer = useMutation({
    mutationFn: ({ action, minutes }: { action: string; minutes?: number }) =>
      api(`/tasks/${task.id}/${action}`, "POST", minutes && { minutes }),
    onSettled: () => client.invalidateQueries({ queryKey: ["tasks"] }),
  });
  const next = upcoming(task, now);
  const last = task.checkpoints.at(-1)!.due_at;
  const isRinging = ringingSince(task, now) !== undefined;
  const elapsed = Math.max(0, now - task.started_at);
  const position = (at: number) =>
    `${Math.min(100, (100 * (at - task.started_at)) / (last - task.started_at))}%`;

  return (
    <li className="task" data-ringing={isRinging || undefined}>
      <div className="task-head">
        <h2>{task.title}</h2>
        {!isRinging && next && (
          <p className="countdown">
            <span>{next === last ? "Batas dalam" : "Cek dalam"}</span>
            <strong role="timer">{countdown(next - now)}</strong>
          </p>
        )}
      </div>
      {isRinging && (
        <p className="ring" role="alert">
          <BellRing size={20} aria-hidden="true" />
          {next ? "Waktunya dicek" : "Batas waktu habis"}
        </p>
      )}
      <div className="track" aria-hidden="true">
        <span style={{ width: position(now) }} />
        {task.checkpoints.map(({ due_at, answered }) => (
          <i
            key={due_at}
            style={{ left: position(due_at) }}
            data-state={answered ? "answered" : due_at <= now ? "due" : undefined}
          />
        ))}
      </div>
      <p className="meta">
        Mulai {timeOf(task.started_at)}, sudah {duration(Math.floor(elapsed / 60))}. Batas{" "}
        {timeOf(last)}.
      </p>
      <div className="actions">
        <button
          type="button"
          className="button primary"
          disabled={answer.isPending}
          onClick={() => answer.mutate({ action: "done" })}
        >
          <Check size={20} aria-hidden="true" />
          Selesai
        </button>
        {isRinging && next && (
          <button
            type="button"
            className="button"
            disabled={answer.isPending}
            onClick={() => answer.mutate({ action: "waiting" })}
          >
            Belum selesai
          </button>
        )}
        {isRinging &&
          !next &&
          [30, 60].map((minutes) => (
            <button
              key={minutes}
              type="button"
              className="button"
              disabled={answer.isPending}
              onClick={() => answer.mutate({ action: "extend", minutes })}
            >
              +{duration(minutes)}
            </button>
          ))}
      </div>
      <ErrorText error={answer.error} />
    </li>
  );
}

function MinutePicker(props: {
  legend: string;
  options: number[];
  selected: number[];
  disabled?: (minutes: number) => boolean;
  onPick: (minutes: number) => void;
}) {
  const [custom, setCustom] = useState("");
  const value = Number(custom);
  const valid = Number.isInteger(value) && value >= 1 && value <= MAX_MINUTES;
  const inputId = useId();
  const pickCustom = () => {
    if (!valid) return;
    if (!props.selected.includes(value)) props.onPick(value);
    setCustom("");
  };
  const all = [...new Set([...props.options, ...props.selected])].sort((a, b) => a - b);
  return (
    <fieldset>
      <legend>{props.legend}</legend>
      <div className="chips">
        {all.map((minutes) => (
          <button
            key={minutes}
            type="button"
            className="chip"
            aria-pressed={props.selected.includes(minutes)}
            disabled={props.disabled?.(minutes)}
            onClick={() => props.onPick(minutes)}
          >
            {duration(minutes)}
          </button>
        ))}
        <span className="custom">
          <label htmlFor={inputId} className="visually-hidden">
            {props.legend}, menit lain
          </label>
          <input
            id={inputId}
            inputMode="numeric"
            placeholder="Menit lain"
            value={custom}
            onChange={(event) => setCustom(event.target.value.replace(/\D/g, "").slice(0, 4))}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || !custom) return;
              event.preventDefault();
              pickCustom();
            }}
          />
          <button type="button" className="button" disabled={!valid} onClick={pickCustom}>
            Pakai
          </button>
        </span>
      </div>
    </fieldset>
  );
}

const DEFAULT_TIMES = { checks: [5, 30], limit: 120 };

function savedTimes(): typeof DEFAULT_TIMES {
  try {
    return { ...DEFAULT_TIMES, ...JSON.parse(localStorage.getItem("times") ?? "{}") };
  } catch {
    return DEFAULT_TIMES;
  }
}

function NewTask({ now }: { now: number }) {
  const client = useQueryClient();
  const [title, setTitle] = useState("");
  const [times, setTimes] = useState(savedTimes);
  const checks = times.checks.filter((check) => check < times.limit).sort((a, b) => a - b);
  const create = useMutation({
    mutationFn: (input: TaskInput) => api("/tasks", "POST", input),
    onSuccess: () => {
      localStorage.setItem("times", JSON.stringify(times));
      setTitle("");
      return client.invalidateQueries({ queryKey: ["tasks"] });
    },
  });
  const toggleCheck = (minutes: number) =>
    setTimes(({ checks: old, limit }) => ({
      limit,
      checks: old.includes(minutes) ? old.filter((c) => c !== minutes) : [...old, minutes],
    }));
  const at = (minutes: number) => timeOf(now + minutes * 60);

  return (
    <form
      className="new-task"
      aria-labelledby="new-task"
      onSubmit={(event) => {
        event.preventDefault();
        create.mutate({ title, checks, limit: times.limit });
      }}
    >
      <h1 id="new-task">Tambah tugas</h1>
      <label className="field">
        Lagi ngerjain atau nunggu apa?
        <input
          id="task-title"
          required
          pattern=".*\S.*"
          maxLength={120}
          autoComplete="off"
          placeholder="Misalnya: review PR, nunggu DevOps"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
        />
      </label>
      <MinutePicker
        legend="Ingatkan cek setelah"
        options={[5, 10, 15, 30, 60]}
        selected={times.checks}
        disabled={(minutes) =>
          minutes >= times.limit || (checks.length >= MAX_CHECKS && !checks.includes(minutes))
        }
        onPick={toggleCheck}
      />
      <MinutePicker
        legend="Batas maksimal"
        options={[30, 60, 120, 240]}
        selected={[times.limit]}
        onPick={(limit) => setTimes((old) => ({ ...old, limit }))}
      />
      <p className="preview">
        {checks.length > 0 && <>Alarm cek jam {checks.map(at).join(", ")}. </>}
        Batas akhir jam {at(times.limit)}.
      </p>
      <ErrorText error={create.error} />
      <button
        type="submit"
        className="button primary"
        disabled={create.isPending || checks.length > MAX_CHECKS}
      >
        <Bell size={20} aria-hidden="true" />
        Pasang alarm
      </button>
    </form>
  );
}

function Notifications() {
  const [state, setState] = useState<PushState>();
  const sync = useMutation({ mutationFn: syncPush, onSuccess: setState });
  const enable = useMutation({ mutationFn: enablePush, onSuccess: setState });
  const test = useMutation({ mutationFn: testPush });
  useEffect(() => sync.mutate(), []);

  if (state === "on")
    return (
      <div className="push-on">
        <p>Notifikasi aktif di perangkat ini.</p>
        <button
          type="button"
          className="link"
          disabled={test.isPending}
          onClick={() => test.mutate()}
        >
          Kirim tes
        </button>
        <ErrorText error={test.error} />
      </div>
    );
  if (!state && !sync.error) return null;
  return (
    <div className="notice">
      <Bell size={20} aria-hidden="true" />
      <div>
        {state === "unsupported" && (
          <p>
            Browser ini tidak mendukung notifikasi. Di iPhone, pasang dulu lewat Bagikan, lalu
            Tambah ke Layar Utama.
          </p>
        )}
        {state === "blocked" && (
          <p>
            Notifikasi diblokir. Izinkan lewat ikon di sebelah kiri alamat web, lalu muat ulang
            halaman.
          </p>
        )}
        {(state === "off" || !state) && (
          <>
            <p>Tanpa notifikasi, alarm hanya bunyi selama halaman ini terbuka.</p>
            <button
              type="button"
              className="button primary"
              disabled={enable.isPending}
              onClick={() => enable.mutate()}
            >
              {enable.isPending ? "Menyalakan, bisa sampai 1 menit…" : "Nyalakan notifikasi"}
            </button>
          </>
        )}
        <ErrorText error={enable.error ?? sync.error} />
      </div>
    </div>
  );
}
