// ha-panel-kit: getting text out of a panel, to the clipboard or a file.
import { el } from "./dom.js?v=0.2.0";

/** Copy text. Browsers offer navigator.clipboard only over https, and Home Assistant is often opened over plain http:
 * then a selected text field and the old copy command do it. `root` is where that field is put for a moment (the
 * panel's shadow root). Answers whether it worked. */
export async function copyText(text, root = document.body) {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* not allowed: try the old way */ }
  const field = el("textarea", { readonly: true, "aria-hidden": "true", style: "position:fixed;top:0;opacity:0", ".value": text });
  root.append(field);
  try {
    field.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    field.remove();
  }
}

/** Let the browser save text as a file. */
export function saveFile(name, text, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  el("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
