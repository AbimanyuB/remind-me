import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, type User } from "./api";
import { Brand, ErrorText } from "./App";

type GoogleId = {
  initialize(options: {
    client_id: string;
    callback: (response: { credential: string }) => void;
  }): void;
  renderButton(parent: HTMLElement, options: Record<string, string | number>): void;
};
declare global {
  interface Window {
    google?: { accounts: { id: GoogleId } };
  }
}

function loadGoogle(): Promise<GoogleId> {
  if (window.google) return Promise.resolve(window.google.accounts.id);
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.onload = () => resolve(window.google!.accounts.id);
    script.onerror = () => {
      script.remove();
      reject(new Error("Tombol Google gagal dimuat. Cek koneksi lalu muat ulang halaman."));
    };
    document.head.append(script);
  });
}

export function Login() {
  const client = useQueryClient();
  const button = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<Error | null>(null);
  const setup = useQuery({
    queryKey: ["google"],
    queryFn: async () => {
      const [google, config] = await Promise.all([
        loadGoogle(),
        api<{ google_client_id: string }>("/config"),
      ]);
      google.initialize({
        client_id: config.google_client_id,
        callback: ({ credential }) => {
          setError(null);
          api<User>("/auth/google", "POST", { credential }).then(
            (user) => client.setQueryData(["me"], user),
            setError,
          );
        },
      });
      return google;
    },
    staleTime: Infinity,
  });

  useEffect(() => {
    if (!setup.data || !button.current) return;
    button.current.replaceChildren();
    setup.data.renderButton(button.current, {
      theme: matchMedia("(prefers-color-scheme: dark)").matches ? "filled_black" : "outline",
      size: "large",
      text: "signin_with",
      locale: "id",
      width: 280,
    });
  }, [setup.data]);

  return (
    <main className="login">
      <Brand />
      <h1>Kerjaan tetap jalan, walau sempat ke-distract.</h1>
      <p>Catat yang lagi dikerjakan atau ditunggu, lalu atur waktu cek dan batas maksimalnya.</p>
      <div className="google" ref={button} />
      <ErrorText error={error ?? setup.error} />
      <small>Hanya akun Google yang terdaftar yang bisa masuk.</small>
    </main>
  );
}
