import { API_BASE } from '../config';
import { accessToken, supabase } from '../supabase';
export async function account() {
  const r = await supabase?.auth.getSession();
  const id = r?.data.session?.user.id;
  if (!id) throw new Error('Sign in before using task actions.');
  return id;
}
export class RuntimeError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}
export async function request(path: string, init: RequestInit = {}, owner?: string) {
  const token = await accessToken();
  if (!token || (owner && await account() !== owner)) throw new RuntimeError(401, 'session', 'Session changed. Sign in again.');
  const headers = new Headers(init.headers);
  headers.set('Authorization', `Bearer ${token}`);
  if (init.body) headers.set('Content-Type', 'application/json');
  const r = await fetch(`${API_BASE}/api${path}`, { ...init, headers });
  if (!r.ok) {
    const b = await r.json().catch(() => ({}));
    throw new RuntimeError(r.status, b.error?.code ?? 'error', b.error?.message ?? `Request failed (${r.status})`);
  }
  return r;
}
export async function json<T>(path: string, init?: RequestInit, owner?: string): Promise<T> {
  return (await request(path, init, owner)).json();
}
