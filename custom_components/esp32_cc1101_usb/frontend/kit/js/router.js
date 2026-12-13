// ha-panel-kit: every page of a panel has its own address, so Back and Forward move between them.

/** A router for a panel's pages. The panel keeps deciding what each path shows (in its `set route`); this moves
 * between paths the way the browser expects.
 *   route:         () => Home Assistant's route object for the panel ({prefix, path}), as last given to it
 *   root:          the panel's shadow root (for captureTabs)
 *   defaultPrefix: the panel's URL path ("/companion") until Home Assistant has given a route
 *   tabs:          the tab paths without slashes (["automations", "pools"]), for captureTabs
 *   dialogs:       createDialogs(...) result, if the panel has dialogs: moving to a page reuses a dialog's entry
 *   key:           prefix of the history-state key (`${key}Page`), one per panel */
export function createRouter({ route, root, defaultPrefix, tabs = [], dialogs = null, key = "kit" }) {
  const owner = Math.random().toString(36);
  const P = key + "Page";
  /** Whether the current history entry is one this panel pushed (so Back stays inside the panel). */
  const ownsPage = () => history.state?.[P] === owner + route()?.path;
  /** Go to a path under the panel ("/pools/pool/desk"). `state` is merged into the history state. */
  function navigate(path, { replace = false, state = {} } = {}) {
    const url = (route()?.prefix || defaultPrefix) + path;
    const pushed = !replace || ownsPage();
    const next = { ...history.state, [P]: pushed ? owner + path : null, ...state };
    for (const k of dialogs?.stateKeys || []) delete next[k];
    // Reuse a dialog's entry, so Back goes straight to the page underneath.
    if (dialogs?.owns()) { dialogs.dismiss(); replace = true; }
    if (replace) history.replaceState(next, "", url);
    else history.pushState(next, "", url);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace } }));
  }
  /** Leave a page: Back if this panel pushed it, otherwise replace it with `parent` (a deep link has no page before). */
  function back(parent) {
    if (ownsPage()) history.back();
    else navigate(parent, { replace: true });
  }
  /** Home Assistant's tab bar (hass-tabs-subpage) replaces the history entry, so Back would skip tabs: switch tabs
   * as a new page instead. Ctrl-, Shift-, Alt-, Meta- and middle-clicks still open a browser tab as usual. */
  function captureTabs() {
    root.addEventListener("click", (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const prefix = route()?.prefix || defaultPrefix;
      const link = e.composedPath().find((n) => n?.tagName === "A" && n.getAttribute("href"));
      const href = link?.getAttribute("href") || "";
      const tab = href.startsWith(prefix + "/") ? href.slice(prefix.length + 1) : null;
      if (!tab || !(typeof tabs === "function" ? tabs() : tabs).includes(tab)) return;
      e.preventDefault();
      e.stopPropagation();
      if (route()?.path !== "/" + tab) navigate("/" + tab);
    }, true);
  }
  return { navigate, back, ownsPage, captureTabs };
}
