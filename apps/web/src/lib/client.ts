/** Browser-side writes to the API. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly fields: Record<string, string> = {},
    readonly code = "",
  ) {
    super(message);
  }
}

export async function send<T = void>(
  method: "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const isForm = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      headers: body && !isForm ? { "Content-Type": "application/json" } : undefined,
      body: isForm ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "The server could not be reached. Check your connection and try again.");
  }
  if (response.ok) return response.status === 204 ? (undefined as T) : response.json();

  const error = await response
    .json()
    .then((payload) => payload?.error)
    .catch(() => null);
  if (error?.message) throw new ApiError(response.status, error.message, error.fields, error.code);
  throw new ApiError(response.status, "Something went wrong on our side. Try again.");
}
