export type User = { email: string; name: string };
export type Checkpoint = { due_at: number; answered: boolean };
/** Times are Unix seconds. The last checkpoint is the time limit. */
export type Task = { id: number; title: string; started_at: number; checkpoints: Checkpoint[] };
export type TaskInput = { title: string; checks: number[]; limit: number };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T = void>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Tidak bisa terhubung ke server. Cek koneksi internet.");
  }
  if (!response.ok) {
    const detail = await response.json().then(
      (data) => data.detail,
      () => null,
    );
    throw new ApiError(
      response.status,
      typeof detail === "string"
        ? detail
        : response.status === 422
          ? "Isian belum valid. Periksa lagi."
          : "Terjadi kesalahan di server. Coba lagi.",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
