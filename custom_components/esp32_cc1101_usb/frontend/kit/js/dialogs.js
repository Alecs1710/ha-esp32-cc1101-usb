// ha-panel-kit: dialogs that the browser's Back button closes.
import { el } from "./dom.js?v=0.2.0";

/** Dialogs drawn in the panel's shadow root (styled by KIT_STYLE). Opening one adds a history entry, so Back,
 * Escape, the close button and a click outside all close it; edits underneath are kept.
 *   root:      the shadow root to draw in
 *   closeIcon: the mdi path for the close button
 *   key:       prefix of the history-state keys (`${key}Dialog`, `${key}DialogId`), one per panel
 *   closeLabel: the close button's label, or a function that answers it (for a panel with translations)
 *   onDismiss: called each time an open dialog goes away. When another one takes its place it runs inside open(), so
 *              set what the new dialog needs after open(), not before. To open another dialog when one has been closed,
 *              use close(after): the Back that close() takes would close one opened here
 * Call connect() in connectedCallback and disconnect() in disconnectedCallback. */
export function createDialogs({ root, closeIcon, key = "kit", closeLabel = "Close", onDismiss = () => {} }) {
  const D = key + "Dialog", DI = key + "DialogId";
  let current = null, id = null;
  const owns = () => !!id && history.state?.[DI] === id;
  const drop = () => {
    if (!current) return;
    current.remove();
    current = null;
    onDismiss();
  };
  const dismiss = () => {
    id = null; // first: a dialog that onDismiss opens has its own entry
    drop();
  };
  /** Close the open dialog; `after` runs once it is gone (after Back has been taken, if it added an entry). */
  const close = (after) => {
    const back = owns();
    dismiss();
    if (back) {
      if (after) window.addEventListener("popstate", after, { once: true });
      history.back();
    } else after?.();
  };
  /** Open a dialog (replacing one that is open, in the same history entry). Returns its element. */
  const open = (title, ...content) => {
    if (!owns()) {
      id = Math.random().toString(36);
      history.pushState({ ...history.state, [D]: true, [DI]: id }, "");
    }
    drop();
    current = el("div", { class: "modal", onclick: (e) => { if (e.target === current) close(); } },
      el("div", { class: "box", role: "dialog" },
        el("div", { class: "top" }, el("h2", { text: title }), el("ha-icon-button", { ".path": closeIcon, ".label": typeof closeLabel === "function" ? closeLabel() : closeLabel, onclick: () => close() })),
        ...content.filter(Boolean)));
    root.append(current);
    return current;
  };
  // A list that is open in a dialog's form takes Escape for itself (defaultPrevented).
  const onKey = (e) => { if (e.key === "Escape" && !e.defaultPrevented && current) close(); };
  const onPop = () => dismiss();
  return {
    open, close, dismiss, owns,
    get current() { return current; },
    /** History-state keys of the dialog entry (the router drops them when it moves to another page). */
    stateKeys: [D, DI],
    connect() { window.addEventListener("keydown", onKey); window.addEventListener("popstate", onPop); },
    disconnect() { window.removeEventListener("keydown", onKey); window.removeEventListener("popstate", onPop); dismiss(); },
  };
}
