import { supabase } from "../supabase";

/**
 * Private bucket `menu-images`, objects under `<user_id>/…` (ARCHITECTURE §12; backend SupabaseImageStore reads
 * /storage/v1/object/menu-images/<path>, 8 MB limit, CONTRACTS §9.4). Override only if your project differs.
 */
export const MENU_BUCKET: string = (import.meta.env.VITE_MENU_BUCKET as string | undefined)?.trim() || "menu-images";
export const MAX_MENU_PAGES = 6;
export const MAX_IMAGE_BYTES = 8 * 1024 * 1024;

const EXT: Record<string, string> = { "image/png": "png", "image/webp": "webp", "image/jpeg": "jpg" };

/** Client-side check before any upload. Returns a message or null. */
export function checkImage(file: File): string | null {
  if (!file.type.startsWith("image/")) return `${file.name || "This file"} isn't a photo.`;
  if (!EXT[file.type]) return `${file.name || "This photo"} must be JPEG, PNG or WebP.`;
  if (file.size > MAX_IMAGE_BYTES) return `${file.name || "This photo"} is over 8 MB.`;
  return null;
}

/** Signed-in user id (needed for the storage path prefix). */
export async function currentUserId(): Promise<string> {
  if (!supabase) throw new Error("Sign in to scan a menu.");
  const { data } = await supabase.auth.getSession();
  const id = data.session?.user?.id;
  if (!id) throw new Error("Sign in to scan a menu.");
  return id;
}

/** Uploads one page to `<uid>/scans/<scanKey>/<name>.<ext>` and returns that storage path. Re-upload overwrites. */
export async function uploadMenuPage(owner: string, scanKey: string, name: string, file: File): Promise<string> {
  const bad = checkImage(file);
  if (bad) throw new Error(bad);
  if (!supabase) throw new Error("Sign in to scan a menu.");
  const path = `${owner}/scans/${scanKey}/${name}.${EXT[file.type]}`;
  const { error } = await supabase.storage.from(MENU_BUCKET).upload(path, file, { upsert: true, contentType: file.type });
  if (error) throw new Error(`Couldn't upload ${file.name || name}: ${error.message}`);
  return path;
}
