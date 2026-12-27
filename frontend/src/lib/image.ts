/** Resize to <= maxEdge px JPEG (smaller upload, faster OCR) and hash it for the OCR cache. */
export async function prepareImage(file: File, maxEdge = 2000): Promise<{ blob: Blob; sha256: string; url: string }> {
  const bmp = await createImageBitmap(file).catch(() => null);
  let blob: Blob = file;
  if (bmp) {
    const scale = Math.min(1, maxEdge / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * scale); c.height = Math.round(bmp.height * scale);
    c.getContext("2d")!.drawImage(bmp, 0, 0, c.width, c.height);
    blob = await new Promise<Blob>((res) => c.toBlob((b) => res(b || file), "image/jpeg", 0.88));
  }
  const hash = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  const sha256 = Array.from(new Uint8Array(hash)).map((b) => b.toString(16).padStart(2, "0")).join("");
  return { blob, sha256, url: URL.createObjectURL(blob) };
}
