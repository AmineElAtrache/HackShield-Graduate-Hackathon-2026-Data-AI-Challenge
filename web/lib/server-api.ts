const apiOrigin = (process.env.VERICLAIM_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export class BackendError extends Error {
  constructor(readonly status: number) {
    super("Case service unavailable");
  }
}

export async function readApi<T>(path: string): Promise<T> {
  const response = await fetch(apiOrigin + path, { cache: "no-store" });
  if (!response.ok) {
    throw new BackendError(response.status);
  }
  return response.json() as Promise<T>;
}
