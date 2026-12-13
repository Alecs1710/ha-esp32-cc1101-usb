// ha-panel-kit: defining the panel's element once.

/** Define the panel's custom element. If it is already defined, the integration was updated while this page was
 * open: a browser cannot replace an element it already has, and Home Assistant has taken the old panel off the page,
 * so the page loads again. Never twice within 30 s, whatever happens. Returns whether it was defined now. */
export function defineOnce(name, cls, storageKey = name + "-reloaded") {
  if (!customElements.get(name)) {
    customElements.define(name, cls);
    return true;
  }
  const last = Number(sessionStorage.getItem(storageKey)) || 0;
  if (Date.now() - last > 30000) {
    sessionStorage.setItem(storageKey, String(Date.now()));
    location.reload();
  }
  return false;
}
