"""ha-panel-kit: registering a sidebar panel and its scripts.

Vendored copy: change it in ha-panel-kit and sync, not here (the integration's tests check it is unchanged)."""

from __future__ import annotations

import hashlib
import pathlib

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant


def file_digest(path: pathlib.Path | str) -> str:
    """A short hash of a file, for ?v= so browsers load a new version instead of a cached one."""
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()[:10]


async def async_register_panel(
    hass: HomeAssistant,
    *,
    folder: pathlib.Path,
    static_url: str,
    module: str,
    url_path: str,
    element: str,
    title: str,
    icon: str,
    require_admin: bool = True,
    config: dict | None = None,
    handle_safe_area: bool = False,
) -> str:
    """Serve `folder` at `static_url` (kit/ included) and add the panel `module` to the sidebar. Returns its digest.

    Can be called again after the panel was removed (an integration that was reloaded): a path is served only once.
    handle_safe_area: the page leaves room for a phone's notch itself. Versions that do not know this never add any."""
    digest = await hass.async_add_executor_job(file_digest, pathlib.Path(folder) / module)
    served = hass.data.setdefault("panel_kit_static", set())
    if static_url not in served:
        served.add(static_url)  # before waiting: two can ask at once
        try:
            await hass.http.async_register_static_paths([StaticPathConfig(static_url, str(folder), cache_headers=False)])
        except BaseException:
            served.discard(static_url)  # so that the next try serves it
            raise
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=url_path,
        webcomponent_name=element,
        sidebar_title=title,
        sidebar_icon=icon,
        module_url=f"{static_url}/{module}?v={digest}",
        require_admin=require_admin,
        config=config or {},
        **({"handle_safe_area": True} if handle_safe_area and hasattr(panel_custom, "CONF_HANDLE_SAFE_AREA") else {}),
    )
    return digest


async def async_add_extra_module(hass: HomeAssistant, *, folder: pathlib.Path, static_url: str, name: str) -> str:
    """Load a script on every page (a card feature, say), served from the panel's folder. Returns its digest."""
    digest = await hass.async_add_executor_job(file_digest, pathlib.Path(folder) / name)
    frontend.add_extra_js_url(hass, f"{static_url}/{name}?v={digest}")
    return digest


def register_ws_commands(hass: HomeAssistant, *commands) -> None:
    """Register websocket commands (functions decorated with websocket_api.websocket_command)."""
    for command in commands:
        websocket_api.async_register_command(hass, command)
