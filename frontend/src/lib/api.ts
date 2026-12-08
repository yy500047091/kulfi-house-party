export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
export const WS_URL = (process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000").replace(/\/$/, "");

export async function api<T>(path: string, options: RequestInit = {}, token?: string): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API_URL}/api/v1${path}`, { ...options, headers, cache: "no-store" });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch { /* Keep the HTTP status message when the response is not JSON. */ }
    throw new Error(detail);
  }
  return response.status === 204 ? (undefined as T) : (await response.json()) as T;
}

export function roomSocketUrl(roomCode: string, reconnectToken: string): string {
  const query = new URLSearchParams({ reconnect_token: reconnectToken });
  return `${WS_URL}/api/v1/ws/rooms/${encodeURIComponent(roomCode)}?${query.toString()}`;
}

export function roomStorageKey(roomCode: string, kind: "host" | "guest"): string {
  return `kulfi:${kind}:${roomCode.toUpperCase()}`;
}
