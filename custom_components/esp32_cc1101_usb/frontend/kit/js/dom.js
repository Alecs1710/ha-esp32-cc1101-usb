// ha-panel-kit: building pages from Home Assistant's own elements.

/** Make an element: el("ha-button", { onclick, ".hass": hass, class: "x", text: "Save" }, ...children).
 * ".name" sets a property, "onX" adds a listener, "class" and "text" set those, anything else is an attribute
 * (true = empty attribute; null, undefined and false are left out). Children that are null/undefined/false are skipped. */
export const el = (tag, attrs, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith(".")) { if (v !== undefined) e[k.slice(1)] = v; continue; }
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));
  return e;
};

/** Home Assistant loads its editor controls (ha-form, ha-service-control, hass-tabs-subpage...) lazily: loading
 * its automation editor once makes them available to a custom panel. */
export async function loadHaElements() {
  if (customElements.get("ha-form") && customElements.get("ha-service-control") && customElements.get("hass-tabs-subpage")) return;
  await customElements.whenDefined("partial-panel-resolver");
  const ppr = document.createElement("partial-panel-resolver");
  ppr.hass = { panels: [{ url_path: "tmp", component_name: "config" }] };
  ppr._updateRoutes();
  await ppr.routerOptions.routes.tmp.load();
  await customElements.whenDefined("ha-panel-config");
  const cpr = document.createElement("ha-panel-config");
  await cpr.routerOptions.routes.automation.load();
}

/** Home Assistant's own toast at the bottom of the screen, from any element of the panel. */
export function toast(host, message, duration = 6000) {
  host.dispatchEvent(new CustomEvent("hass-notification", { detail: { message, duration }, bubbles: true, composed: true }));
}

/** The floating action button for hass-tabs-subpage's "fab" slot (styled by KIT_STYLE). */
export function fab(label, iconPath, onclick) {
  return el("button", { slot: "fab", class: "fab", onclick }, el("ha-svg-icon", { ".path": iconPath }), label);
}
