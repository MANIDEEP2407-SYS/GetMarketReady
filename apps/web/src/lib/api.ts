import "server-only";

import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import type { Capability, Me } from "./types";

const API_ORIGIN = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

async function request(path: string): Promise<Response> {
  return fetch(`${API_ORIGIN}/api/v1${path}`, {
    headers: { cookie: (await cookies()).toString() },
    cache: "no-store",
  });
}

/** Read from the API as the signed-in user. Signed-out visitors go to the sign-in page. */
export async function apiGet<T>(path: string): Promise<T> {
  const response = await request(path);
  if (response.status === 401) redirect("/sign-in");
  // 422 here means a malformed ID in the address bar.
  if (response.status === 404 || response.status === 422) notFound();
  if (!response.ok) throw new Error(`GET ${path} failed with ${response.status}`);
  return response.json();
}

export const getMe = cache(() => apiGet<Me>("/auth/me"));

/** For public pages. Null means signed out, or that the API could not be reached. */
export async function getOptionalMe(): Promise<Me | null> {
  try {
    const response = await request("/auth/me");
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

/** Null when the API cannot be reached, so that pages can say so instead of guessing. */
export async function getCapabilities(): Promise<Capability[] | null> {
  try {
    const response = await request("/capabilities");
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}
