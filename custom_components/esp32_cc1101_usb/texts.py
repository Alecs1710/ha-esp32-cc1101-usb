"""What the integration says outside the panel (errors, notifications), in Home Assistant's language."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

TEXTS = {
    "virtual_invalid": ("Check the name, range and button mappings. Use a different saved button for each action.", "Comprueba el nombre, el intervalo y los botones. Usa un botón guardado distinto para cada acción."),
    "virtual_exists": ("That virtual device already exists.", "Ese dispositivo virtual ya existe."),
    "virtual_target": ("Cannot reach that state. Check the buttons or use Sync first.", "No se puede alcanzar ese estado. Comprueba los botones o usa Sincronizar primero."),
    "no_transceiver": ("No ESP32 CC1101 transceiver is set up.", "No hay ningún transceptor ESP32 CC1101 configurado."),
    "no_button": ("There is no saved button called '{name}'.", "No hay ningún botón guardado que se llame '{name}'."),
    "which_button": ("Several devices have a button called '{name}': {buttons}. Add the device.", "Varios dispositivos tienen un botón '{name}': {buttons}. Indica el dispositivo."),
    "no_signal": ("That signal is no longer in the list.", "Esa señal ya no está en la lista."),
    "no_code": ("'{name}' has no code to send.", "'{name}' no tiene ningún código que enviar."),
    "no_raw": ("'{name}' has no recording to send.", "'{name}' no tiene ninguna grabación que enviar."),
    "not_its_code": ("That code was not learned for '{name}'.", "Ese código no se aprendió para '{name}'."),
    "need_names": ("Fill in the device and the button.", "Indica el dispositivo y el botón."),
    "button_exists": ("'{name}' already exists.", "'{name}' ya existe."),
    "device_exists": ("There already is a device called '{name}'.", "Ya hay un dispositivo que se llama '{name}'."),
    "no_device": ("There is no device called '{name}'.", "No hay ningún dispositivo que se llame '{name}'."),
    "not_learning": ("Nothing is being learned.", "No se está aprendiendo ningún botón."),
    "bad_import": ("This is not an export of this integration.", "Esto no es una exportación de esta integración."),
    "different_remote": ("That signal does not have the same kind of code as '{name}'.", "Esa señal no tiene el mismo tipo de código que '{name}'."),
    "nothing": ("no signal was received", "no se recibió ninguna señal"),
    "few": ("too little was received. Hold the button a little longer", "se recibió muy poco. Mantén el botón un poco más"),
    "changing": ("this remote changes its code on every press. Press the button more times", "este mando cambia de código en cada pulsación. Pulsa el botón más veces"),
    "mixed": ("more than one button was received", "se recibió más de un botón"),
    "known": ("its codes only differ from '{other}' in the last part, so more than one button was pressed", "sus códigos solo se diferencian de '{other}' en la última parte, así que se pulsó más de un botón"),
    "unclear": ("the signal was not clear. Hold the remote closer", "la señal no era clara. Acerca el mando"),
    "learn_title": ("Learning {name}", "Aprendiendo {name}"),
    "learn_start": ("Press the button on the remote **5 times**, about a second apart, with the remote near the receiver.", "Pulsa el botón del mando **5 veces**, más o menos una por segundo, con el mando cerca del receptor."),
    "learn_done": ("**{name}** was learned: {codes}.", "**{name}** se ha aprendido: {codes}."),
    "learn_failed": ("{name} was not learned: {reason}.", "{name} no se ha aprendido: {reason}."),
    "same_code": ("It sends the same code as {buttons}: one of them was learned with the wrong button.", "Envía el mismo código que {buttons}: uno de ellos se aprendió con el botón equivocado."),
    "repaired_title": ("RF buttons repaired", "Botones RF reparados"),
    "repaired": (
        "Earlier versions could replace a button's code with another one, so it did something else. These are back to the code they were learned with:\n\n{buttons}",
        "Las versiones anteriores podían cambiar el código de un botón por otro, y entonces hacía otra cosa. Estos vuelven a tener el código con el que se aprendieron:\n\n{buttons}",
    ),
    "relearn": ("Learn these again, their original code is not known: {buttons}", "Vuelve a aprender estos, no se conoce su código original: {buttons}"),
    "flash_title": ("ESP32 firmware", "Firmware del ESP32"),
    "flash_start": ("Installing {file} on {port}…", "Instalando {file} en {port}…"),
    "flash_done": ("The new firmware is installed.", "El nuevo firmware está instalado."),
    "flash_failed": ("The firmware was not installed: {error}", "El firmware no se ha instalado: {error}"),
    "state_idle": ("Idle ({n} saved)", "Inactivo ({n} guardados)"),
    "state_learning": ("Learning {name} ({n} signals)", "Aprendiendo {name} ({n} señales)"),
}


def say(hass: HomeAssistant, key: str, **values) -> str:
    """One of the texts above."""
    spanish = (hass.config.language or "").lower().startswith("es")
    return TEXTS[key][spanish].format(**values)


def error(hass: HomeAssistant, key: str, **values) -> HomeAssistantError:
    """An error to raise, with one of the texts above."""
    return HomeAssistantError(say(hass, key, **values))
