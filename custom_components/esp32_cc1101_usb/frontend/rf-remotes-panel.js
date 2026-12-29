// RF panel: the remotes learned by the ESP32 + CC1101, what it receives, and its radio. Built with Home Assistant's
// own elements (hass-tabs-subpage, ha-card, ha-form). Talks to the integration over the websocket (api.py).

// The shared parts (building elements, dialogs, moving between pages) come from ha-panel-kit, in ./kit/.
import { el, loadHaElements, toast, KIT_STYLE, defineOnce, createDialogs, createRouter, copyText, saveFile } from "./kit/js/index.js?v=0.2.0";

const DOMAIN = "esp32_cc1101_usb";
const MDI = {
  switch: "M7 5H17A7 7 0 0 1 17 19H7A7 7 0 0 1 7 5M17 7A5 5 0 1 0 17 17A5 5 0 1 0 17 7",
  light: "M9 21H15V23H9ZM9 19V17C9 14 5 13 5 8A7 7 0 1 1 19 8C19 13 15 14 15 17V19Z",
  fan: "M12 10C5 5 12 0 17 3Q20 5 14 11C23 7 25 17 19 19Q16 20 13 14C14 23 5 24 4 18Q3 15 10 13C1 15 0 6 6 6Q9 6 12 10",
  cover: "M2 3H22V6H2ZM4 7H20V10H4ZM4 11H20V14H4ZM4 15H20V18H4ZM11 18H13V22H11Z",
  number: "M8 3H10L9 8H15L16 3H18L17 8H22V10H16.6L16 14H21V16H15.6L15 21H13L14 16H8L7 21H5L6 16H2V14H6.4L7 10H3V8H7.4ZM9 10L8 14H14L15 10Z",
  remote: "M12,0C8.96,0 6.21,1.23 4.22,3.22L5.63,4.63C7.26,3 9.5,2 12,2C14.5,2 16.74,3 18.36,4.64L19.77,3.23C17.79,1.23 15.04,0 12,0M7.05,6.05L8.46,7.46C9.37,6.56 10.62,6 12,6C13.38,6 14.63,6.56 15.54,7.46L16.95,6.05C15.68,4.78 13.93,4 12,4C10.07,4 8.32,4.78 7.05,6.05M12,15A2,2 0 0,1 10,13A2,2 0 0,1 12,11A2,2 0 0,1 14,13A2,2 0 0,1 12,15M15,9H9A1,1 0 0,0 8,10V22A1,1 0 0,0 9,23H15A1,1 0 0,0 16,22V10A1,1 0 0,0 15,9Z",
  signals: "M9,3L5,7H8V14H10V7H13M16,17V10H14V17H11L15,21L19,17H16Z",
  tune: "M3,17V19H9V17H3M3,5V7H13V5H3M13,21V19H21V17H13V15H11V21H13M7,9V11H3V13H7V15H9V9H7M21,13V11H11V13H21M15,9H17V7H21V5H17V3H15V9Z",
  received: "M5,20H19V18H5M19,9H15V3H9V9H5L12,16L19,9Z",
  sent: "M9,16V10H5L12,3L19,10H15V16H9M5,20V18H19V20H5Z",
  plus: "M19,13H13V19H11V13H5V11H11V5H13V11H19V13Z",
  save: "M15,9H5V5H15M12,19A3,3 0 0,1 9,16A3,3 0 0,1 12,13A3,3 0 0,1 15,16A3,3 0 0,1 12,19M17,3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V7L17,3Z",
  edit: "M20.71,7.04C21.1,6.65 21.1,6 20.71,5.63L18.37,3.29C18,2.9 17.35,2.9 16.96,3.29L15.12,5.12L18.87,8.87M3,17.25V21H6.75L17.81,9.93L14.06,6.18L3,17.25Z",
  delete: "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z",
  up: "M13,20H11V8L5.5,13.5L4.08,12.08L12,4.16L19.92,12.08L18.5,13.5L13,8V20Z",
  down: "M11,4H13V16L18.5,10.5L19.92,11.92L12,19.84L4.08,11.92L5.5,10.5L11,16V4Z",
  close: "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z",
};
const TABS = [["remotes", "Remotes", MDI.remote], ["virtual", "Virtual devices", MDI.switch], ["signals", "Signals", MDI.signals], ["radio", "Radio", MDI.tune]];
const PRESSES = 5; // asked for while learning
const ENOUGH = 4; // accepted: one may have been missed
// What a remote usually calls the one button of a part, in English and Spanish (without accents).
const BUTTON_NAMES = { direction: /direction|direccion|revers|invers|invert/, oscillation: /oscil|swing/ };

// The panel's texts are written in English where they are used; this is their Spanish.
const ES = {
  "Color temperature": "Temperatura de color", "Warmer": "Más cálida", "Colder": "Más fría", "Cycle": "Ciclo",
  "Cycle presets": "Preajustes del ciclo", "Warmest (K)": "Más cálida (K)", "Coldest (K)": "Más fría (K)",
  "Speed": "Velocidad", "Direction": "Dirección", "Oscillation": "Oscilación", "Preset": "Preajuste",
  "Brightness": "Brillo", "Effect": "Efecto", "Value": "Valor", "Options": "Opciones",
  "Forward": "Normal", "Reverse": "Inversa", "Sync…": "Sincronizar…", "Add": "Añadir",
  "Add {role}": "Añadir {role}", "“{name}” looks like its {role} button, but it is not set up yet.": "«{name}» parece su botón de {role}, pero aún no está configurado.", "Remove {role}": "Quitar {role}", "Ignore while off": "Ignorar cuando está apagado",
  "Add a part": "Añadir una parte",
  "Power switch": "Interruptor de corriente",
  "For a device behind a switch that cuts its power. While that switch is off, the device counts as off and nothing is sent.": "Para un dispositivo detrás de un interruptor que le corta la corriente. Mientras está apagado, el dispositivo cuenta como apagado y no se envía nada.",
  "Switch that cuts its power": "Interruptor que le corta la corriente",
  "When its power returns, it starts": "Cuando vuelve la corriente, arranca",
  "Then put it back as it was before": "Después, dejarlo como estaba antes",
  "Start-up time before sending (ms)": "Tiempo de arranque antes de enviar (ms)",
  "Ignore cuts shorter than (ms)": "Ignorar cortes de menos de (ms)",
  "Controlled by": "Controlado por", "Direct": "Directo", "Separate buttons": "Botones separados",
  "Virtual devices": "Dispositivos virtuales", "Add virtual device": "Añadir dispositivo virtual",
  "State is estimated from what Home Assistant sends and what the ESP32 hears from remotes. If it drifts, use Sync to correct it without sending anything.": "El estado se estima a partir de lo que envía Home Assistant y lo que recibe el ESP32 de los mandos. Si se desvía, usa Sincronizar para corregirlo sin enviar nada.",
  "Add a virtual device using buttons from your remotes.": "Añade un dispositivo virtual con los botones de tus mandos.",
  "Switch": "Interruptor", "Light": "Luz", "Fan": "Ventilador", "Cover": "Persiana", "Number": "Número",
  "On": "Encendido", "Off": "Apagado", "Turn on": "Encender", "Turn off": "Apagar", "Toggle": "Alternar", "Power": "Encendido", "Unknown": "Desconocido",
  "Missing button": "Falta un botón", "Edit": "Editar",
  "Open": "Abrir", "Stop": "Parar", "It's actually…": "El estado real es…", "Sync": "Sincronizar",
  "Type": "Tipo", "Attach to remote": "Asociar al mando", "Full travel (seconds)": "Recorrido completo (segundos)",
  "Minimum": "Mínimo", "Maximum": "Máximo", "Unit": "Unidad",
  "Position": "Posición",
  "Relative steps": "Pasos relativos",
  "Level {i}": "Nivel {i}", "Move up": "Subir", "Move down": "Bajar", "Remove level": "Quitar nivel",
  "Number of levels": "Número de niveles", "Up": "Subir", "Down": "Bajar", "Cycle back to the first level": "Volver al primer nivel al llegar al último",
  "Delay between presses (ms)": "Pausa entre pulsaciones (ms)",
  "Remotes": "Mandos", "Signals": "Señales", "Radio": "Radio",
  "Close": "Cerrar", "Cancel": "Cancelar", "Save": "Guardar", "Delete": "Eliminar", "Done": "Listo", "Send": "Enviar", "Rename": "Renombrar",
  "Sent.": "Enviado.",
  "The ESP32 did not confirm that it sent the signal.": "El ESP32 no confirmó que enviara la señal.",
  "Something went wrong: {error}": "Algo ha fallado: {error}",
  "Home Assistant is restarting. This page comes back by itself.": "Home Assistant se está reiniciando. Esta página vuelve sola.",
  "Home Assistant did not answer.": "Home Assistant no ha respondido.",
  "Transceiver": "Transceptor",
  "The ESP32 is not connected ({port}). Nothing can be sent or received.": "El ESP32 no está conectado ({port}). No se puede enviar ni recibir nada.",
  "Port and settings": "Puerto y ajustes",
  "The ESP32 does not find the CC1101 radio. Check its wiring.": "El ESP32 no encuentra la radio CC1101. Revisa el cableado.",
  "The ESP32 has firmware {old}; {new} is available. It checks every command, so a damaged one is never sent as another code.": "El ESP32 tiene el firmware {old}; está disponible el {new}. Comprueba cada orden, así que una orden dañada nunca se envía como otro código.",
  "Install…": "Instalar…",
  "Learn button": "Aprender botón", "Learn again": "Aprender de nuevo",
  "No remotes yet. Press “Learn button” and then the button of a remote.": "Aún no hay mandos. Pulsa «Aprender botón» y después el botón de un mando.",
  "No buttons yet.": "Aún no hay botones.",
  "Press a button on a remote and it lights up here.": "Pulsa un botón de un mando y se iluminará aquí.",
  "{n} codes": "{n} códigos", "recording": "grabación", "same code": "mismo código", "check": "comprobar",
  "Rename {name}": "Renombrar {name}", "Delete {name}?": "¿Eliminar {name}?", "Name": "Nombre", "Remote": "Mando",
  "Its buttons, their entities and their history are deleted too. Automations that use them stop working.": "También se eliminan sus botones, sus entidades y su historial. Las automatizaciones que los usan dejan de funcionar.",
  "Its entity is deleted too. Automations that use it stop working.": "También se elimina su entidad. Las automatizaciones que la usan dejan de funcionar.",
  "Deleted.": "Eliminado.", "Saved.": "Guardado.",
  "Not saved: {error}": "No se ha guardado: {error}",
  "Choose a remote or type a new name": "Elige un mando o escribe un nombre nuevo",
  "Repeats": "Repeticiones",
  "How many times in a row the signal is sent. Empty: as set under Radio.": "Cuántas veces seguidas se envía la señal. Vacío: lo que esté puesto en Radio.",
  "Send as": "Enviar como", "Code": "Código", "Recording (exactly as received)": "Grabación (tal como se recibió)",
  "It sends the same code as {buttons}. One of them was learned with the wrong button.": "Envía el mismo código que {buttons}. Uno de ellos se aprendió con el botón equivocado.",
  "An earlier version may have changed its code, and that could not be checked. If it does something else, learn it again.": "Una versión anterior pudo cambiar su código, y no se ha podido comprobar. Si hace otra cosa, apréndelo de nuevo.",
  "Codes": "Códigos",
  "This is the only code it ever sends.": "Es el único código que envía.",
  "This remote changes its code on every press. Only these codes, all heard from this button, are sent: each time the next one.": "Este mando cambia de código en cada pulsación. Solo se envían estos códigos, todos recibidos de este botón: cada vez el siguiente.",
  "No code could be read from this remote, so its recording is sent.": "No se pudo leer ningún código de este mando, así que se envía su grabación.",
  "Forget this code": "Olvidar este código",
  "Details": "Detalles", "Entity": "Entidad", "Bits": "Bits", "Protocol": "Protocolo", "Pulse": "Pulso", "Recording": "Grabación", "{n} pulses": "{n} pulsos",
  "Learn a button": "Aprender un botón", "Learn {name}": "Aprender {name}", "Button": "Botón", "Next": "Siguiente",
  "for example Light": "por ejemplo Luz",
  "Fill in the remote and the button.": "Indica el mando y el botón.",
  "Press the button on the remote {n} times, about once a second, close to the receiver.": "Pulsa el botón del mando {n} veces, más o menos una por segundo, cerca del receptor.",
  "Listening…": "Escuchando…",
  "Heard. Press it {n} more times, to see if its code changes.": "Recibido. Púlsalo {n} veces más, para ver si su código cambia.",
  "Heard. Press it once more.": "Recibido. Púlsalo una vez más.",
  "Ready to save: it always sends the same code.": "Listo para guardar: siempre envía el mismo código.",
  "Ready to save: it changes its code, and {n} codes were heard. Press it more times to learn them all.": "Listo para guardar: cambia de código, y se han recibido {n} códigos. Púlsalo más veces para aprenderlos todos.",
  "Ready to save: no code could be read, so it is saved as a recording.": "Listo para guardar: no se pudo leer ningún código, así que se guarda como grabación.",
  "That is the code of {buttons}. Is this the right button?": "Ese es el código de {buttons}. ¿Es el botón correcto?",
  "Nothing is heard? Now only signals stronger than {dbm} dBm count.": "¿No se recibe nada? Ahora solo cuentan las señales de más de {dbm} dBm.",
  "Accept weaker signals": "Aceptar señales más débiles", "Start over": "Empezar de nuevo",
  "It stopped listening.": "Ha dejado de escuchar.", "Listen again": "Volver a escuchar",
  "{name} is saved. Try it: does the right thing happen?": "{name} está guardado. Pruébalo: ¿hace lo que debe?",
  "Try it": "Probar", "Learn another": "Aprender otro",
  "What the radio received and sent, newest first.": "Lo que la radio ha recibido y enviado, lo último primero.",
  "Nothing yet. Press a button on a remote.": "Aún no hay nada. Pulsa un botón de un mando.",
  "sent": "enviada", "unknown": "desconocida", "Unreadable signal": "Señal ilegible", "Unknown signal": "Señal desconocida",
  "Received": "Recibida", "Sent": "Enviada", "Strength": "Intensidad", "Times": "Veces",
  "It looks like another press of {name}, if that remote changes its code. Add it only if that is the button you pressed.": "Parece otra pulsación de {name}, si ese mando cambia de código. Añádela solo si ese es el botón que pulsaste.",
  "Yes, it was {name}": "Sí, era {name}",
  "Save as a button": "Guardar como botón",
  "Learning it is safer: that also checks if the remote changes its code.": "Es más seguro aprenderlo: así también se comprueba si el mando cambia de código.",
  "Send it again": "Enviarla otra vez",
  "Status": "Estado", "Connection": "Conexión", "Connected": "Conectado", "Not connected": "No conectado", "CC1101 radio": "Radio CC1101", "Found": "Encontrada", "Not found": "No encontrada",
  "Firmware": "Firmware", "Up to date": "Al día", "{version} available": "{version} disponible", "Installing… {percent}": "Instalando… {percent}",
  "Install firmware {version}?": "¿Instalar el firmware {version}?",
  "It takes about a minute. Nothing can be sent or received meanwhile. If it does not start, hold the BOOT button of the ESP32 for two seconds just after pressing Install.": "Tarda alrededor de un minuto. Mientras tanto no se puede enviar ni recibir nada. Si no empieza, mantén pulsado el botón BOOT del ESP32 dos segundos justo después de pulsar Instalar.",
  "Install": "Instalar", "The firmware is installed.": "El firmware está instalado.", "Not installed: {error}": "No se ha instalado: {error}",
  "Restart the radio": "Reiniciar la radio", "The radio was restarted.": "La radio se ha reiniciado.",
  "Settings": "Ajustes", "Serial port": "Puerto serie", "Frequency": "Frecuencia", "Modulation": "Modulación", "Transmit power": "Potencia de emisión", "Weakest signal": "Señal más débil",
  "Signals weaker than this are ignored.": "Las señales más débiles que esto se ignoran.",
  "How many times in a row a signal is sent, unless the button has its own number.": "Cuántas veces seguidas se envía una señal, salvo que el botón tenga su propio número.",
  "Times received before it counts": "Veces recibida para que cuente", "Receiver bandwidth": "Ancho de banda del receptor", "What to receive": "Qué recibir",
  "“All” also reports signals no code can be read from; buttons saved as a recording need it.": "«All» también muestra las señales sin código legible; hace falta para los botones guardados como grabación.",
  "Backup": "Copia de seguridad", "Buttons, virtual devices or everything, to keep or to use in another Home Assistant.": "Botones, dispositivos virtuales o todo, para guardarlo o usarlo en otro Home Assistant.", "Export": "Exportar", "Export…": "Exportar…", "Import…": "Importar…",
  "What to export": "Qué exportar", "Buttons": "Botones", "Everything": "Todo", "Save file": "Guardar archivo", "Copy": "Copiar", "Copy log": "Copiar registro",
  "The remotes with their buttons, and the virtual devices.": "Los mandos con sus botones y los dispositivos virtuales.", "The remotes with their buttons.": "Los mandos con sus botones.",
  "Only the virtual devices. To use them elsewhere, the buttons they press must be there too.": "Solo los dispositivos virtuales. Para usarlos en otro sitio, los botones que pulsan también deben estar allí.",
  "Copied.": "Copiado.", "The browser did not allow copying.": "El navegador no permitió copiar.", "Nothing to copy yet.": "Aún no hay nada que copiar.",
  "What has the same name is replaced. Nothing changes until you confirm.": "Lo que tenga el mismo nombre se sustituye. No cambia nada hasta que lo confirmes.",
  "Choose file…": "Elegir archivo…", "Or paste the export here": "O pega la exportación aquí", "Choose a file or paste an export.": "Elige un archivo o pega una exportación.",
  "Delete what is missing from the file": "Eliminar lo que no esté en el archivo",
  "Only of the kinds that are in it: a file with buttons leaves the virtual devices alone.": "Solo de los tipos que contiene: un archivo con botones no toca los dispositivos virtuales.",
  "Import": "Importar", "Import this?": "¿Importar esto?", "Back": "Atrás", "none": "ninguno",
  "{n} new": "{n} nuevos", "{n} replaced": "{n} sustituidos", "{n} deleted": "{n} eliminados",
  "These are deleted: {names}. Automations that use them stop working.": "Se eliminan: {names}. Las automatizaciones que los usen dejarán de funcionar.",
  "These use buttons that are not here, to be chosen again afterwards: {names}.": "Usan botones que no están aquí y habrá que volver a elegir: {names}.",
  "Imported: {buttons} buttons and {virtual} virtual devices.": "Importado: {buttons} botones y {virtual} dispositivos virtuales.",
};
let spanish = false;
const t = (text, values = {}) => ((spanish && ES[text]) || text).replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

const chip = (text, kind = "") => el("span", { class: `chip ${kind}`, text });
const fmtTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

const STYLE = `
.virtual-form,.virtual-controls,.ordered-values{display:grid;grid-template-columns:minmax(0,1fr);gap:16px}
.virtual-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,360px),1fr));gap:16px;align-items:start}
.virtual-list ha-card{margin:0;min-width:0}
.virtual-list ha-alert{margin:0 16px 12px}
.virtual-list .item-end{gap:4px}
.virtual-controls{padding:4px 16px 16px}
.modal .virtual-controls{padding:8px 0}
.feature-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 16px;min-height:40px}
.feature-row>span{flex:none}
.feature-row>ha-form{flex:0 1 220px;min-width:0}
.feature-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));align-items:start;gap:16px}
.feature-grid>*,.virtual-form ha-form{min-width:0}
/* The name and its value above, the slider below over the full width. */
.feature-range{display:contents}
.feature-range>span{order:1}
.feature-range>ha-slider,.feature-range>ha-form{order:2;flex:1 1 100%;min-width:0;width:100%;box-sizing:border-box}
/* Themes can draw a handle of 44px, far outside the box of the slider itself. */
.feature-range>ha-slider{margin:18px 6px 14px}
.feature-range>ha-button{order:3;margin-inline-start:auto}
.feature-actions,.feature-head,.virtual-footer,.feature-choices,.level-row,.feature-add{display:flex;align-items:center;gap:8px}
.feature-choices,.feature-add{flex-wrap:wrap}
.feature-choices span,.feature-add span{flex-basis:100%;color:var(--secondary-text-color);font-size:14px}
.feature-head{justify-content:space-between;font-size:18px}
.virtual-footer{padding:4px 8px;border-top:1px solid var(--divider-color)}
.feature-range span,.feature-actions span{color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
.level-row{gap:0}
.level-row ha-form{min-width:0;flex:1}
.ordered-values{gap:8px}
.ordered-values ha-button{justify-self:start}
.feature-add{margin:0 4px 16px}
:host{display:block;height:100vh;height:100dvh;--c-surface:var(--ha-card-background,var(--card-background-color,#fff));--c-outline:var(--outline-color,var(--divider-color));--c-tint:color-mix(in srgb,var(--primary-text-color) 6%,transparent)}
hass-tabs-subpage{height:100%}
.toolbar-icons{display:flex;align-items:center}
.content{max-width:1040px;margin:0 auto;padding:16px 16px 96px}
ha-card{display:block;margin-bottom:16px}
ha-alert{display:block;margin-bottom:16px}
.alert-action{margin-top:8px}
.card-header{display:flex;align-items:center;gap:8px;padding:12px 16px}
.card-header h2{margin:0;font-size:var(--ha-font-size-xl,20px);font-weight:var(--ha-font-weight-normal,400);flex:1;overflow-wrap:anywhere}
.card-content{padding:16px}
.card-header+.card-content{padding-top:0}
.intro{color:var(--secondary-text-color);padding:0 16px 12px;margin:0}
.page-intro{color:var(--secondary-text-color);margin:0 4px 16px}
.hint{color:var(--secondary-text-color);font-size:14px;margin:8px 0}
.list{padding-bottom:8px}
.item{display:flex;align-items:center;gap:16px;padding:10px 12px 10px 16px;min-height:56px;box-sizing:border-box;cursor:pointer;outline:none;transition:background .6s}
.item:hover,.item:focus-visible{background:var(--c-tint)}
.item.heard{background:color-mix(in srgb,var(--primary-color) 22%,transparent);transition:none}
.item-icon{color:var(--secondary-text-color);flex:none}
.item-text{flex:1;min-width:0}
.item-head{font-size:16px;line-height:24px;color:var(--primary-text-color);overflow-wrap:anywhere}
.item-sub{font-size:14px;line-height:20px;color:var(--secondary-text-color);display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.item-end{flex:none;display:flex;align-items:center}
.chip{display:inline-flex;align-items:center;font-size:12px;font-weight:500;line-height:20px;padding:0 8px;border-radius:10px;background:var(--c-tint);color:var(--secondary-text-color);white-space:nowrap}
.chip.ok{background:color-mix(in srgb,var(--success-color,#43a047) 15%,transparent);color:color-mix(in srgb,var(--success-color,#43a047) 55%,var(--primary-text-color))}
.chip.warn{background:color-mix(in srgb,var(--warning-color,#ffa600) 18%,transparent);color:color-mix(in srgb,var(--warning-color,#ffa600) 55%,var(--primary-text-color))}
.chip.bad{background:color-mix(in srgb,var(--error-color,#db4437) 15%,transparent);color:color-mix(in srgb,var(--error-color,#db4437) 55%,var(--primary-text-color))}
.chip.code{font-family:var(--ha-font-family-code,monospace);font-weight:400}
.chips{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.kv{border-top:1px solid var(--divider-color)}
.kv .row{display:flex;justify-content:space-between;align-items:center;gap:16px;padding:12px 16px;min-height:24px;border-bottom:1px solid var(--divider-color)}
.kv .row:last-child{border-bottom:none}
.kv .value{color:var(--secondary-text-color);text-align:end;overflow-wrap:anywhere;display:flex;align-items:center;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.code{font-family:var(--ha-font-family-code,monospace)}
.actions{display:flex;gap:8px;flex-wrap:wrap;padding:8px 16px 16px}
.kv+.actions{padding-top:12px;border-top:1px solid var(--divider-color)}
.empty{padding:32px 16px;text-align:center;color:var(--secondary-text-color)}
.empty.small{padding:8px 16px 24px}
.modal .box{width:min(560px,100%);box-sizing:border-box}
.modal h2{overflow-wrap:anywhere}
.modal h3{margin:24px 0 4px;font-size:16px;font-weight:500}
.modal .kv{margin:0 -16px}
.modal .buttons{display:flex;justify-content:flex-end;gap:8px;margin-top:24px;flex-wrap:wrap}
.modal .buttons .left{margin-inline-end:auto}
.modal ha-alert{margin:16px 0 0}
.presses{display:flex;gap:12px;justify-content:center;margin:24px 0 16px}
.presses i{width:20px;height:20px;border-radius:50%;box-sizing:border-box;border:2px solid var(--c-outline)}
.presses i.on{background:var(--primary-color);border-color:var(--primary-color)}
.heard-text{text-align:center;margin:0 0 12px;min-height:20px}
.modal .chips{justify-content:center}
`;

class RfRemotesPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._live = new Set(); // elements that need .hass updates
    this._data = null; // what api.py's "get" answers
    this._editing = null; // the button page that is open: {key, draft}
    this._learn = null; // what is being learned: {key, device, name, listening}
    // Dialogs that Back closes, and an address for every page (tabs included), from ha-panel-kit.
    this._dialogs = createDialogs({ root: this.shadowRoot, closeIcon: MDI.close, key: "rf", closeLabel: () => t("Close"), onDismiss: () => this._stopLearning() });
    this._router = createRouter({ route: () => this._route, root: this.shadowRoot, defaultPrefix: "/rf-remotes", tabs: TABS.map(([path]) => path), dialogs: this._dialogs, key: "rf" });
    this._router.captureTabs();
  }

  set hass(hass) {
    const first = !this._hass, updating = this._update();
    this._hass = hass;
    spanish = (hass.language || "").toLowerCase().startsWith("es");
    for (const e of this._live) if (e.isConnected) e.hass = hass; else this._live.delete(e);
    if (first) this._start();
    else if (this._statusBox && updating !== this._update()) this._drawStatus(); // progress of a firmware update
  }
  get hass() { return this._hass; }
  set narrow(n) { const changed = this._narrow !== n; this._narrow = n; if (changed && this._ready) this._render(); }
  set route(r) {
    const changed = this._route?.path !== r?.path || this._route?.prefix !== r?.prefix;
    this._route = r;
    if (changed) {
      this._dialogs.dismiss();
      this._showRoute();
    }
  }
  // Home Assistant may supply the route before the first overview.
  _showRoute() {
    const path = this._route?.path || "";
    const [tab, page, encoded, ...extra] = path.split("/").filter(Boolean);
    this._tab = TABS.some(([x]) => x === tab) ? tab : "remotes";
    if (!this._ready || !this._data) { this._render(); return; }

    let id, editor = null;
    try { if (encoded) id = decodeURIComponent(encoded); } catch { /* malformed link */ }
    if (!extra.length && tab === "remotes" && page === "button" && id) {
      const b = this._button(id);
      if (b) editor = { key: id, draft: { name: b.name, device: this._deviceOf(id), send_mode: b.send_mode, ...(b.repeats ? { repeats: b.repeats } : {}) } };
    } else if (!extra.length && tab === "virtual") {
      if (page === "new" && !encoded) editor = { key: t("Add virtual device"), draft: { name: "", type: "switch", delay_ms: 600 } };
      if (page === "device" && id) {
        const v = this._data.virtual?.find((item) => item.id === id);
        if (v) editor = { key: v.name, id, draft: JSON.parse(JSON.stringify(v.config)) };
      }
    }
    // A data refresh on the same page must not overwrite edits in progress.
    if (!editor || this._editing?.path !== path) this._editing = editor && { ...editor, path };
    if (this._route && !editor && (page || tab !== this._tab)) {
      this._navigate(this._tab, true);
      return;
    }
    this._render();
  }
  _update() { return this._hass?.states?.[this._data?.status.update_entity]; }

  // ---------------------------------------------------------------- connection
  async _start() {
    this.shadowRoot.append(el("style", { text: KIT_STYLE + STYLE }));
    this._root = el("div", { style: "height:100%" });
    this.shadowRoot.append(this._root);
    try { await loadHaElements(); } catch (e) { console.warn("RF: could not preload Home Assistant's controls", e); }
    this._tab ||= "remotes";
    this._ready = true;
    this._hass.connection.addEventListener("ready", () => { if (this.isConnected) this._connect(); });
    await this._connect();
  }
  connectedCallback() {
    this._dialogs.connect();
    if (this._ready && !this._unsub) this._connect();
  }
  disconnectedCallback() {
    clearTimeout(this._retry);
    this._disconnect();
    this._dialogs.disconnect();
  }
  _disconnect() { const unsub = this._unsub; this._unsub = null; unsub?.()?.catch?.(() => {}); }
  // Reads everything and follows the changes. Tries again until the integration answers.
  async _connect() {
    clearTimeout(this._retry);
    this._disconnect();
    this._error = null;
    try {
      this._data = await this.ws("get");
      this._entry = this._data.entry_id;
      this._unsub = await this._hass.connection.subscribeMessage((m) => this._event(m), this._message("subscribe"), { resubscribe: false });
    } catch (e) {
      this._error = e;
      this._data = null;
      this._retry = setTimeout(() => { if (this.isConnected) this._connect(); }, 3000);
    }
    this._showRoute();
  }
  _message(command, values) { return { type: `${DOMAIN}/${command}`, ...(this._entry ? { entry_id: this._entry } : {}), ...values }; }
  // Home Assistant rejects with plain objects, {code, message} or (connection lost) {error: {code, message}}:
  // turned into real errors here, so every message shown has its text.
  async ws(command, values) {
    try { return await this._hass.callWS(this._message(command, values)); } catch (e) {
      const x = e?.error || e;
      throw Object.assign(new Error(x?.message || (typeof x === "string" ? x : t("Home Assistant did not answer."))), { code: x?.code });
    }
  }
  // Does something for a click; what goes wrong is told in a notice. Answers null if it did.
  async _do(work, done, failed = t("Something went wrong: {error}", { error: "{error}" })) {
    try {
      const result = await work();
      if (done) this._toast(done);
      return result ?? true;
    } catch (e) {
      this._toast(failed.replace("{error}", e.message));
      return null;
    }
  }
  get _notSaved() { return t("Not saved: {error}", { error: "{error}" }); }
  _toast(message) { toast(this, message, 5000); }

  // What changed, told by the integration (api.py, _subscribe).
  _event({ what, data }) {
    if (what === "closed") this._connect(); // it is being loaded again
    else if (what === "buttons") this._refresh();
    else if (!this._data) return;
    else if (what === "virtual") {
      this._data.virtual = data;
      if (this._tab === "virtual" && this._editing?.id && !data.some((v) => v.id === this._editing.id)) this._showRoute();
      else if (this._tab === "virtual" && !this._editing && !this._body?.querySelector?.(".virtual-controls :active")) this._render();
    }
    else if (what === "status") { this._data.status = data; this._drawStatus(); this._drawBanners(); }
    else if (what === "learning") { this._data.learning = data; if (this._learn?.listening) this._drawLearn(); }
    else if (what === "signals" && data) {
      const list = this._data.signals;
      if (list[0]?.id === data.id) list[0] = data; else list.unshift(data);
      if (list.length > 100) list.pop();
      if (this._items && data.key && data.direction === "rx") this._lightUp(data.key);
      if (this._signalsBox && !this._drawing) this._drawing = setTimeout(() => { this._drawing = null; this._drawSignals(); }, 300);
    }
  }
  // Buttons changed, here or elsewhere. An open button page stays as it is, with what is being typed in it.
  async _refresh() {
    try { this._data = await this.ws("get"); } catch { return; }
    if (this._tab === "remotes" && this._editing && (this._saving === this._editing || this._button(this._editing.key))) return;
    if (this._tab === "remotes" || this._tab === "virtual") this._showRoute(); else this._drawSignals();
  }
  _lightUp(key) {
    const item = this._items.get(key);
    if (!item) return;
    item.classList.add("heard");
    clearTimeout(item.timer);
    item.timer = setTimeout(() => item.classList.remove("heard"), 1200);
  }
  _button(key) { return this._data.devices.flatMap((d) => d.buttons).find((b) => b.key === key); }
  _deviceOf(key) { return this._data.devices.find((d) => d.buttons.some((b) => b.key === key))?.name; }

  // ---------------------------------------------------------------- page frame (Home Assistant's own tabbed page)
  _render() {
    if (!this._ready) return;
    const prefix = this._route?.prefix || "/rf-remotes";
    const ed = this._editing;
    // The tab bar only needs the list part of a deep link.
    const page = this._follow(el("hass-tabs-subpage", {
      ".hass": this._hass, ".narrow": !!this._narrow, ".route": { prefix, path: "/" + this._tab },
      // A button's page has its name instead of the tabs.
      ".tabs": ed ? [{ path: prefix, name: ed.key }] : TABS.map(([path, name, iconPath]) => ({ path: `${prefix}/${path}`, name: t(name), iconPath })),
      ".mainPage": !ed, ".backCallback": ed ? () => this._backToList() : undefined,
    }));
    const virtual = this._tab === "virtual";
    if (ed && (!virtual || ed.id)) page.append(el("div", { slot: "toolbar-icon", class: "toolbar-icons" },
      this._icon(MDI.delete, t("Delete"), () => virtual ? this._deleteVirtual() : this._deleteButton(ed.key))));
    const body = el("div", { class: "content" });
    page.append(body);
    const fab = !this._data ? null : ed ? [t("Save"), MDI.save, () => virtual ? this._saveVirtual() : this._saveButton()]
      : virtual ? [t("Add virtual device"), MDI.plus, () => this._editVirtual()]
      : this._tab === "remotes" ? [t("Learn button"), MDI.plus, () => this._learnDialog({})] : null;
    if (fab) {
      const [label, path, onclick] = fab, attrs = { slot: "fab", onclick };
      page.append(customElements.get("ha-fab")
        ? el("ha-fab", { ...attrs, class: "ha-fab", extended: true, ".label": label }, el("ha-svg-icon", { slot: "icon", ".path": path }))
        : el("button", { ...attrs, class: "fab" }, el("ha-svg-icon", { ".path": path }), label));
    }

    this._statusBox = this._signalsBox = this._items = null; // set by the page that has them
    this._banners = el("div");
    if (this._data) {
      const view = virtual ? (ed ? this._virtualEditor() : this._virtualPage())
        : ed ? this._buttonPage() : this._tab === "signals" ? this._signalsPage() : this._tab === "radio" ? this._radioPage() : this._remotesPage();
      body.append(this._banners, ...view.filter(Boolean));
      this._drawBanners();
    } else if (this._error) {
      const away = this._error.code === 3 || this._error.code === "unknown_command" || this._hass.connected === false;
      body.append(this._alert(away ? "info" : "error", away ? t("Home Assistant is restarting. This page comes back by itself.") : t("Something went wrong: {error}", { error: this._error.message })));
    }
    this._body = body;
    this._root.replaceChildren(page);
  }
  _drawBanners() {
    if (!this._banners || !this._data) return;
    const s = this._data.status, out = [];
    if (!s.connected) {
      out.push(this._alert("error", t("The ESP32 is not connected ({port}). Nothing can be sent or received.", { port: s.port }),
        this._tab !== "radio" && [t("Port and settings"), () => this._navigate("radio")]));
    } else if (s.firmware && !s.chip) out.push(this._alert("error", t("The ESP32 does not find the CC1101 radio. Check its wiring.")));
    if (s.connected && this._outdated() && !this._update()?.attributes.in_progress) {
      out.push(this._alert("info", t("The ESP32 has firmware {old}; {new} is available. It checks every command, so a damaged one is never sent as another code.", { old: s.firmware, new: s.firmware_latest }), [t("Install…"), () => this._installDialog()]));
    }
    if (this._data.transceivers.length > 1 && !this._editing) {
      out.push(this._form([{ name: "entry", label: t("Transceiver"), required: true, selector: { select: { mode: "dropdown", options: this._data.transceivers.map((x) => ({ value: x.id, label: x.name })) } } }],
        { entry: this._data.entry_id }, (v) => { if (v.entry && v.entry !== this._entry) { this._entry = v.entry; this._connect(); } }));
    }
    this._banners.replaceChildren(...out);
  }
  _outdated() {
    const s = this._data.status, number = (v) => v.split(".").reduce((n, x) => n * 1000 + (parseInt(x, 10) || 0), 0);
    return !!s.firmware && number(s.firmware) < number(s.firmware_latest);
  }
  // Home Assistant puts the page back at the scroll position in the history entry. Back restores the list's own;
  // an editor that is replaced by its list needs the copy it was opened with.
  _navigate(path, replace = false) {
    const now = history.state, editor = path.includes("/"), state = {};
    if (!replace) Object.assign(state, { scrollPosition: 0, rfListScroll: editor ? now?.scrollPosition ?? 0 : null });
    else if (!editor && this._route?.path?.split("/").some(Boolean)) Object.assign(state, { scrollPosition: now?.rfListScroll ?? 0, rfListScroll: null });
    this._router.navigate("/" + path, { replace, state });
  }
  _backToList() {
    if (this._editing && this._router.ownsPage()) history.back();
    else this._navigate(this._tab, true);
  }

  // ---------------------------------------------------------------- building blocks
  _follow(e) { this._live.add(e); return e; }
  _icon(path, label, onclick, disabled = false) { return el("ha-icon-button", { ".path": path, ".label": label, title: label, ".disabled": disabled, onclick }); }
  _alert(type, text, action) {
    return el("ha-alert", { "alert-type": type }, text, action ? el("div", { class: "alert-action" }, el("ha-button", { size: "s", onclick: action[1] }, action[0])) : null);
  }
  _form(schema, data, onChange = () => {}) {
    const f = this._follow(el("ha-form", { ".hass": this._hass, ".data": data, ".schema": schema, ".computeLabel": (s) => s.label ?? s.name, ".computeHelper": (s) => s.helper }));
    f.addEventListener("value-changed", (ev) => { ev.stopPropagation(); f.data = ev.detail.value; onChange(ev.detail.value); });
    return f;
  }
  // A clickable list row in the style of Home Assistant's lists (drawn here: HA renames its list elements).
  _item({ icon, head, sub, end, onclick }) {
    return el("div", { class: "item", role: "button", tabindex: 0, onclick, onkeydown: (e) => { if (e.key === "Enter" && e.target === e.currentTarget) onclick(); } },
      el("ha-svg-icon", { class: "item-icon", ".path": icon }),
      el("div", { class: "item-text" }, el("div", { class: "item-head", text: head }), el("div", { class: "item-sub" }, sub)),
      end ? el("div", { class: "item-end", onclick: (e) => e.stopPropagation() }, end) : null);
  }
  // Rows of [label, ...values]; empty ones are left out.
  _rows(rows) {
    return el("div", { class: "kv" }, rows.filter(Boolean).map(([label, ...value]) => el("div", { class: "row" }, el("span", { text: label }), el("span", { class: "value" }, value))));
  }
  // All steps of one dialog (including learning and its result) share a history entry.
  _modal(title, ...content) { this._dialogs.open(title, ...content); }
  _closeModal(after) { this._dialogs.close(after); }
  get _modalEl() { return this._dialogs.current; }
  _stopLearning() {
    const listening = this._learn?.listening && this._data?.learning;
    this._learn = null;
    if (listening) this.ws("learn/stop").catch(() => {});
  }
  _cancel(label = t("Cancel")) { return el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, label); }
  _confirm(title, text, label, work) {
    this._modal(title, el("p", { text }), el("div", { class: "buttons" }, this._cancel(), el("ha-button", { variant: "danger", onclick: () => this._closeModal(work) }, label)));
  }
  _deviceField() {
    return { name: "device", label: t("Remote"), helper: t("Choose a remote or type a new name"), required: true,
      selector: { select: { mode: "dropdown", custom_value: true, options: this._data.devices.map((d) => ({ value: d.name, label: d.name })) } } };
  }
  _nameField() { return { name: "name", label: t("Button"), helper: t("for example Light"), required: true, selector: { text: {} } }; }
  _named(names) {
    if (names.device?.trim() && names.name?.trim()) return true;
    this._toast(t("Fill in the remote and the button."));
    return false;
  }
  // A button that sends something, and waits until it is sent.
  _sendButton(values, { label = t("Send"), command = "send", ...attrs } = {}) {
    const b = el("ha-button", { size: "s", appearance: "filled", ...attrs, onclick: async () => {
      b.disabled = true;
      const r = await this._do(() => this.ws(command, values));
      b.disabled = false;
      if (r) this._toast(r.confirmed ? t("Sent.") : t("The ESP32 did not confirm that it sent the signal."));
    } }, label);
    return b;
  }

  // ---------------------------------------------------------------- remotes
  _remotesPage() {
    this._items = new Map();
    if (!this._data.devices.length) return [el("ha-card", {}, el("div", { class: "empty", text: t("No remotes yet. Press “Learn button” and then the button of a remote.") }))];
    return [el("p", { class: "page-intro", text: t("Press a button on a remote and it lights up here.") }), ...this._data.devices.map((d) => el("ha-card", {},
      el("div", { class: "card-header" }, el("h2", { text: d.name }),
        this._icon(MDI.plus, t("Learn button"), () => this._learnDialog({ device: d.name })),
        this._icon(MDI.edit, t("Rename"), () => this._renameDevice(d.name)),
        this._icon(MDI.delete, t("Delete"), () => this._deleteDevice(d.name))),
      d.buttons.length ? el("div", { class: "list" }, d.buttons.map((b) => {
        const item = this._item({ icon: MDI.remote, head: b.name, onclick: () => this._open(b.key), end: this._sendButton({ key: b.key }), sub: [
          b.codes.length > 1 ? chip(t("{n} codes", { n: b.codes.length })) : b.codes.length ? chip(b.codes[0], "code") : null,
          b.send_mode === "raw" ? chip(t("recording")) : null,
          b.same.length ? chip(t("same code"), "bad") : null,
          b.unsure ? chip(t("check"), "warn") : null] });
        this._items.set(b.key, item);
        return item;
      })) : el("div", { class: "empty small", text: t("No buttons yet.") })))];
  }
  _renameDevice(device) {
    let name = device;
    const save = async () => {
      if (name?.trim() && await this._do(() => this.ws("device/rename", { device, name }), t("Saved."), this._notSaved)) this._closeModal();
    };
    this._modal(t("Rename {name}", { name: device }), this._form([{ name: "name", label: t("Name"), required: true, selector: { text: {} } }], { name }, (v) => { name = v.name; }),
      el("div", { class: "buttons" }, this._cancel(), el("ha-button", { onclick: save }, t("Save"))));
  }
  _deleteDevice(device) {
    this._confirm(t("Delete {name}?", { name: device }), t("Its buttons, their entities and their history are deleted too. Automations that use them stop working."), t("Delete"),
      () => this._do(() => this.ws("device/delete", { device }), t("Deleted.")));
  }

  // ---------------------------------------------------------------- virtual devices
  _virtualHelp() {
    return el("p", { class: "page-intro", text: t("State is estimated from what Home Assistant sends and what the ESP32 hears from remotes. If it drifts, use Sync to correct it without sending anything.") });
  }
  _virtualTypes() {
    return { switch: t("Switch"), light: t("Light"), fan: t("Fan"), cover: t("Cover"), number: t("Number") };
  }
  _roles(type) {
    return { switch: ["power"], fan: ["power", "speed", "direction", "oscillation", "preset"],
      light: ["power", "brightness", "color_temp", "effect"], cover: ["position"], number: ["value"] }[type];
  }
  _roleLabel(role) {
    return { power: t("Power"), speed: t("Speed"), direction: t("Direction"), oscillation: t("Oscillation"),
      preset: t("Preset"), brightness: t("Brightness"), color_temp: t("Color temperature"),
      effect: t("Effect"), position: t("Position"), value: t("Value") }[role];
  }
  _rangeText(f, value) {
    if (f.role === "position") return Math.round(value) + "%";
    const mapped = f.min + (value - 1) * (f.max - f.min) / Math.max(1, f.levels - 1);
    return Number(mapped.toFixed(f.role === "color_temp" ? 0 : 4)) + (f.unit ? " " + f.unit : "");
  }
  // The button of its remotes that, by its name, belongs to a part this device does not have yet. Only if there is exactly one.
  _buttonFor(config, role) {
    if (!BUTTON_NAMES[role]) return undefined;
    const used = new Set(config.features.flatMap((f) => f.control.flatMap((c) => [...Object.values(c), ...Object.values(c.buttons ?? {})])));
    const found = this._data.devices.filter((d) => d.name === config.device || d.buttons.some((b) => used.has(b.key)))
      .flatMap((d) => d.buttons)
      .filter((b) => !used.has(b.key) && BUTTON_NAMES[role].test(b.name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()));
    return found.length === 1 ? found[0] : undefined;
  }
  _missingParts(v) {
    return this._roles(v.type).filter((role) => !v.config.features.some((f) => f.role === role)).map((role) => {
      const button = this._buttonFor(v.config, role);
      const add = () => this._do(() => this.ws("virtual/save", { replacing_id: v.id,
        config: { ...v.config, features: [...v.config.features, this._newFeature(role, v.config)] } }), t("Saved."), this._notSaved);
      return button && this._alert("info", t("“{name}” looks like its {role} button, but it is not set up yet.", { name: button.name, role: this._roleLabel(role).toLowerCase() }),
        [t("Add {role}", { role: this._roleLabel(role) }), add]);
    });
  }
  _virtualPage() {
    const devices = this._data.virtual || [];
    if (!devices.length) return [this._virtualHelp(), this._alert("info", t("Add a virtual device using buttons from your remotes."))];
    return [this._virtualHelp(), el("div", { class: "virtual-list" }, devices.map((v) => {
      const { power } = v.state, edit = () => this._editVirtual(v);
      const known = v.config.features.some((f) => v.state[f.role] != null);
      // Its power is next to its name; the other parts have a row each.
      const main = !v.broken && v.config.features.find((f) => f.role === "power");
      const rest = v.config.features.filter((f) => f.role !== "power");
      return el("ha-card", {}, this._item({ icon: MDI[v.type], head: v.name, onclick: edit,
        sub: [this._virtualTypes()[v.type], power != null ? chip(power ? t("On") : t("Off")) : !known && chip(t("Unknown")),
          v.broken && chip(t("Missing button"), "warn")],
        end: [main && el("div", { "data-role": "power" }, this._featureInput(main, !!power, (on) => this._sendVirtual(v, "power", on))),
          this._icon(MDI.edit, t("Edit"), edit)] }),
        !v.broken && rest.length > 0 && this._virtualControls(v, null, rest),
        !v.broken && this._missingParts(v),
        !v.broken && el("div", { class: "virtual-footer" },
          el("ha-button", { size: "s", appearance: "plain", onclick: () => this._syncVirtual(v) }, t("Sync…"))));
    }))];
  }
  _sendVirtual(v, role, value) { return this._do(() => this.ws("virtual/send", { virtual_id: v.id, state: { [role]: value } })); }
  _syncVirtual(v) {
    const draft = {};
    const save = async () => {
      if (await this._do(() => this.ws("virtual/set_state", { virtual_id: v.id, state: draft }))) this._closeModal();
    };
    this._modal(t("It's actually…"), el("p", { text: v.name }), this._virtualControls(v, draft),
      el("div", { class: "buttons" }, this._cancel(), el("ha-button", { onclick: save }, t("Sync"))));
  }
  _virtualControls(v, draft, features = v.config.features) {
    const change = (role, value) => {
      if (draft) draft[role] = value;
      else this._sendVirtual(v, role, value);
    };
    return el("div", { class: "virtual-controls" }, features.map((f) => {
      const { role, kind } = f;
      const value = v.state[role] ?? (kind === "mode" ? f.options[0] : role === "direction" ? "forward"
        : kind === "binary" ? false : role === "position" ? 0 : 1);
      if (draft) draft[role] = value;
      const label = this._roleLabel(role);
      return el("div", { class: "feature-row", "data-role": role }, el("span", { text: label }),
        this._featureInput(f, value, (next) => change(role, next), draft ? null : () => change("stop", true), draft || v.state[role] != null));
    }));
  }
  _featureInput(f, value, change, stop, known = true) {
    const { role, kind } = f, label = this._roleLabel(role);
    const fallback = (selector, initial, update) =>
      this._form([{ name: role, label: "", selector }], { [role]: initial }, (data) => {
        if (data[role] != null && data[role] !== initial) { initial = data[role]; update(initial); }
      });
    if (kind === "binary") {
      const direction = role === "direction", checked = direction ? value === "reverse" : value;
      const update = (on) => change(direction ? (on ? "reverse" : "forward") : on);
      const text = direction && el("span", { text: checked ? t("Reverse") : t("Forward") });
      const toggle = (on) => {
        if (direction) text.textContent = on ? t("Reverse") : t("Forward");
        update(on);
      };
      return el("div", { class: "feature-actions" }, text, customElements.get("ha-switch")
        ? el("ha-switch", { "aria-label": label, ".checked": checked, onchange: (e) => toggle(e.currentTarget.checked) })
        : fallback({ boolean: {} }, checked, toggle));
    }
    if (kind === "mode") return fallback({ select: { mode: "dropdown", options: f.options } }, value, change);
    const position = role === "position", timed = position && f.control[0];
    const min = position ? 0 : 1, max = position ? 100 : f.levels;
    const step = position && !(timed.stop && timed.travel_s) ? 100 : 1;
    const output = el("span", { text: known ? this._rangeText(f, value) : t("Unknown") });
    const display = (n) => { output.textContent = this._rangeText(f, n); };
    const slider = customElements.get("ha-slider")
      ? el("ha-slider", { "aria-label": label, ".min": min, ".max": max, ".step": step, ".value": Math.round(value),
        ".labeled": true, oninput: (e) => display(Number(e.currentTarget.value)), onchange: (e) => change(Number(e.currentTarget.value)) })
      : fallback({ number: { mode: "slider", min, max, step } }, Math.round(value), (n) => { display(n); change(n); });
    return el("div", { class: "feature-range" }, slider, output, stop && timed.stop &&
      el("ha-button", { appearance: "plain", onclick: stop }, t("Stop")));
  }
  _editVirtual(v) {
    this._navigate(v ? "virtual/device/" + encodeURIComponent(v.id) : "virtual/new");
  }
  async _saveVirtual() {
    const { id, draft } = this._editing;
    // Deleted optional buttons appear as blank choices. Saving accepts leaving them unmapped.
    const config = JSON.parse(JSON.stringify(draft, (key, value) => value === null ? undefined : value));
    const values = { config, ...(id ? { replacing_id: id } : {}) };
    if (await this._do(() => this.ws("virtual/save", values), t("Saved."), this._notSaved) && this._editing?.draft === draft) this._backToList();
  }
  _deleteVirtual() {
    const { id, key } = this._editing;
    this._confirm(t("Delete {name}?", { name: key }), t("Its entity is deleted too. Automations that use it stop working."), t("Delete"), async () => {
      if (await this._do(() => this.ws("virtual/delete", { virtual_id: id }), t("Deleted.")) && this._editing?.id === id) this._navigate("virtual", true);
    });
  }
  _virtualEditor() {
    const c = this._editing.draft, devices = this._data.devices;
    c.features ??= [];
    const type = c.type;
    const field = (obj, name, label, selector, changed) => {
      const data = obj[name] == null ? {} : { [name]: obj[name] };
      return this._form([{ name, label, selector }], data, (values) => {
        if (values[name] == null || values[name] === "") delete obj[name];
        else obj[name] = values[name];
        changed?.();
      });
    };
    const buttons = devices.flatMap((d) => d.buttons.map((b) => ({ value: b.key, label: d.name + " › " + b.name })));
    const select = (obj, name, label, options = buttons, changed) =>
      field(obj, name, label, { select: { mode: "dropdown", options } }, changed);
    const box = (obj, name, label, limits = {}, changed) =>
      field(obj, name, label, { number: { mode: "box", ...limits } }, changed);
    const card = (...children) => el("ha-card", {}, el("div", { class: "card-content virtual-form" }, children));
    const top = card(field(c, "name", t("Name"), { text: {} }),
      el("div", { class: "feature-grid" },
        select(c, "type", t("Type"), Object.entries(this._virtualTypes()).map(([value, label]) => ({ value, label })), () => {
          if (!c.type) c.type = type; // cleared: there is always one
          else if (c.type !== type) {
            c.features = [];
            if (["cover", "number"].includes(c.type)) delete c.mains;
          }
          this._render();
        }),
        select(c, "device", t("Attach to remote"), devices.map((d) => ({ value: d.name, label: d.name }))),
        box(c, "delay_ms", t("Delay between presses (ms)"), { min: 0, step: 1 })));
    const missing = [];
    const cards = this._roles(type).map((role) => {
      const f = c.features.find((item) => item.role === role), label = this._roleLabel(role);
      if (!f) {
        missing.push(el("ha-button", { size: "s", appearance: "outlined", "data-add": role,
          onclick: () => { c.features.push(this._newFeature(role, c)); this._render(); } }, t("Add {role}", { role: label })));
        return null;
      }
      return card(el("div", { class: "feature-head" }, el("strong", { text: label }),
        this._icon(MDI.delete, t("Remove {role}", { role: label }), () => {
          c.features.splice(c.features.indexOf(f), 1);
          this._render();
        })), ...this._featureEditor(f, { field, select, box }));
    });
    return [top, ...cards, missing.length > 0 && el("div", { class: "feature-add" }, el("span", { text: t("Add a part") }), missing),
      ["switch", "light", "fan"].includes(type) && card(...this._powerEditor(c, { field, select, box }))];
  }
  // The switch in front of a device: without power it is off, and it starts again in a state of its own.
  _powerEditor(c, { field, select, box }) {
    const chosen = { entity: c.mains?.entity };
    const entity = field(chosen, "entity", t("Switch that cuts its power"), { entity: { domain: ["switch", "input_boolean", "light"] } }, () => {
      const shown = !!c.mains;
      if (!chosen.entity) delete c.mains;
      else c.mains = { boots: "off", restore: false, delay_ms: 2000, ignore_ms: 0, ...c.mains, entity: chosen.entity };
      if (shown !== !!c.mains) this._render();
    });
    return [el("div", { class: "feature-head" }, el("strong", { text: t("Power switch") })),
      el("div", { class: "hint", text: t("For a device behind a switch that cuts its power. While that switch is off, the device counts as off and nothing is sent.") }),
      entity, c.mains && el("div", { class: "feature-grid" },
        select(c.mains, "boots", t("When its power returns, it starts"), [{ value: "on", label: t("On") }, { value: "off", label: t("Off") }]),
        box(c.mains, "delay_ms", t("Start-up time before sending (ms)"), { min: 0, max: 600000, step: 100 }),
        box(c.mains, "ignore_ms", t("Ignore cuts shorter than (ms)"), { min: 0, max: 600000, step: 100 })),
      c.mains && field(c.mains, "restore", t("Then put it back as it was before"), { boolean: {} })];
  }
  _newFeature(role, config) {
    const kind = ["power", "direction", "oscillation"].includes(role) ? "binary"
      : ["effect", "preset"].includes(role) ? "mode" : "range";
    const f = { id: role, role, kind, ignore_when_off: ["brightness", "color_temp", "effect"].includes(role), control: [] };
    if (kind === "mode") f.options = [];
    if (kind === "range") {
      f.levels = role === "speed" ? 6 : 10;
      if (role === "color_temp") Object.assign(f, { min: 2700, max: 6500, unit: "K" });
      if (role === "value") Object.assign(f, { min: 0, max: 100 });
    }
    const type = kind === "binary" ? "toggle" : role === "position" ? "timed" : role === "speed" || kind === "mode" ? "direct" : "steps";
    f.control.push(this._newControl(f, type));
    const button = type === "toggle" && this._buttonFor(config, role);
    if (button) f.control[0].button = button.key;
    return f;
  }
  _newControl(f, type) {
    if (type === "direct") return { type, buttons: {} };
    if (type !== "cycle") return { type };
    const n = f.levels;
    return { type, values: f.options ? [...f.options] : n > 2 ? [n, Math.round((n + 1) / 2), 1] : [n, 1] };
  }
  _featureEditor(f, fields) {
    const { field, select, box } = fields, { role, kind } = f;
    const temp = role === "color_temp", rows = [];
    if (role === "position") {
      const c = f.control[0];
      return [el("div", { class: "feature-grid" }, select(c, "open", t("Open")), select(c, "close", t("Close")), select(c, "stop", t("Stop")),
        box(c, "travel_s", t("Full travel (seconds)"), { min: 0.1, step: 0.1 }))];
    }
    if (kind === "range") {
      const size = box(f, "levels", t("Number of levels"), { min: 2, max: 10000, step: 1 });
      // Rebuild dependent rows after typing, without replacing the input between digits.
      size.addEventListener("focusout", () => {
        if (f.levels !== previous && f.levels > 0) {
          if (f.max === previous && f.min === 1) f.max = f.levels;
          this._trimDirect(f);
          this._render();
        }
      });
      const previous = f.levels;
      rows.push(el("div", { class: "feature-grid" }, size,
        box(f, "min", temp ? t("Warmest (K)") : t("Minimum")),
        box(f, "max", temp ? t("Coldest (K)") : t("Maximum")),
        !temp && field(f, "unit", t("Unit"), { text: {} })));
    }
    if (kind === "mode") rows.push(this._orderedValues(f.options, t("Options"), null, fields, () => {
      this._trimDirect(f);
      for (const c of f.control) if (c.type === "cycle") c.values = [...f.options];
    }));
    if (!["power", "value"].includes(role))
      rows.push(field(f, "ignore_when_off", t("Ignore while off"), { boolean: {} }));
    const labels = { toggle: t("Toggle"), set: t("Separate buttons"), direct: t("Direct"),
      steps: t("Relative steps"), cycle: t("Cycle") };
    const choices = kind === "binary" ? ["toggle", "set"] : kind === "mode" ? ["direct", "cycle"] : ["direct", "steps", "cycle"];
    rows.push(el("div", { class: "feature-choices" }, el("span", { text: t("Controlled by") }), choices.map((type) => {
      const existing = f.control.find((c) => c.type === type);
      return el("ha-button", { size: "s", appearance: existing ? "filled" : "outlined", "aria-pressed": String(!!existing),
        onclick: () => {
          if (existing) f.control.splice(f.control.indexOf(existing), 1);
          else f.control.push(this._newControl(f, type));
          this._render();
        } }, labels[type]);
    })));
    const grid = (...pickers) => el("div", { class: "feature-grid" }, pickers);
    for (const c of f.control) {
      if (c.type === "toggle") rows.push(select(c, "button", t("Toggle")));
      if (c.type === "set") rows.push(grid(...(role === "direction"
        ? [select(c, "forward", t("Forward")), select(c, "reverse", t("Reverse"))]
        : [select(c, "on", t("Turn on")), select(c, "off", t("Turn off"))])));
      if (c.type === "steps") rows.push(grid(select(c, "up", temp ? t("Colder") : t("Up")),
        select(c, "down", temp ? t("Warmer") : t("Down"))),
        field(c, "wrap", t("Cycle back to the first level"), { boolean: {} }));
      if (c.type === "direct") {
        const keys = f.options ?? Array.from({ length: Math.min(f.levels, 10000) }, (_, i) => String(i + 1));
        rows.push(grid(...keys.map((key) => select(c.buttons, key, f.options ? key : t("Level {i}", { i: key })))));
      }
      if (c.type === "cycle") {
        rows.push(select(c, "button", t("Cycle")));
        if (!f.options) rows.push(this._orderedValues(c.values, t("Cycle presets"), f.levels, fields));
      }
    }
    return rows;
  }
  _trimDirect(f) {
    for (const c of f.control) if (c.type === "direct") {
      for (const key of Object.keys(c.buttons))
        if (f.options ? !f.options.includes(key) : Number(key) > f.levels) delete c.buttons[key];
    }
  }
  _orderedValues(values, label, max, { field, box }, changed = () => {}) {
    const refresh = () => { changed(); this._render(); };
    const move = (i, offset) => { values.splice(i + offset, 0, values.splice(i, 1)[0]); refresh(); };
    const rows = values.map((value, i) => {
      const data = { value }, update = () => { values[i] = data.value; };
      const input = max ? box(data, "value", String(i + 1), { min: 1, max, step: 1 }, update)
        : field(data, "value", String(i + 1), { text: {} }, update);
      if (!max) input.addEventListener("focusout", () => { if (value !== data.value) refresh(); });
      return el("div", { class: "level-row" }, input,
        // Always three buttons, so all fields have the same width.
        this._icon(MDI.up, t("Move up"), () => move(i, -1), i === 0),
        this._icon(MDI.down, t("Move down"), () => move(i, 1), i + 1 === values.length),
        this._icon(MDI.delete, t("Remove level"), () => { values.splice(i, 1); refresh(); }));
    });
    return el("div", { class: "ordered-values" }, el("strong", { text: label }), rows,
      el("ha-button", { appearance: "plain", onclick: () => { values.push(max ? 1 : ""); refresh(); } }, t("Add")));
  }

  // ---------------------------------------------------------------- one button
  _open(key) {
    this._navigate("remotes/button/" + encodeURIComponent(key));
  }
  _buttonPage() {
    const ed = this._editing, b = this._button(ed.key);
    const again = [t("Learn again"), () => this._learnDialog({ key: b.key })];
    const both = b.codes.length && b.recording;
    const about = !b.codes.length ? t("No code could be read from this remote, so its recording is sent.")
      : b.codes.length > 1 ? t("This remote changes its code on every press. Only these codes, all heard from this button, are sent: each time the next one.") : t("This is the only code it ever sends.");
    const sendModes = [{ value: "code", label: t("Code") }, { value: "raw", label: t("Recording (exactly as received)") }];
    return [
      b.same.length ? this._alert("warning", t("It sends the same code as {buttons}. One of them was learned with the wrong button.", { buttons: b.same.join(", ") }), again) : null,
      b.unsure ? this._alert("warning", t("An earlier version may have changed its code, and that could not be checked. If it does something else, learn it again."), again) : null,
      el("ha-card", {}, el("div", { class: "card-content" }, this._form([
        { name: "name", label: t("Name"), required: true, selector: { text: {} } },
        this._deviceField(),
        { name: "repeats", label: t("Repeats"), helper: t("How many times in a row the signal is sent. Empty: as set under Radio."), selector: { number: { min: 1, max: 100, mode: "box" } } },
        ...(both ? [{ name: "send_mode", label: t("Send as"), required: true, selector: { select: { mode: "dropdown", options: sendModes } } }] : []),
      ], ed.draft, (v) => { ed.draft = v; }))),
      el("ha-card", {},
        el("div", { class: "card-header" }, el("h2", { text: t("Codes") }), el("ha-button", { appearance: "plain", onclick: again[1] }, again[0])),
        el("p", { class: "intro", text: about }),
        this._rows(b.codes.length ? b.codes.map((code) => [code, this._sendButton({ key: b.key, mode: "code", code }),
          b.codes.length > 1 ? this._icon(MDI.delete, t("Forget this code"), () => this._forgetCode(b, code)) : null])
          : [[t("Recording"), this._sendButton({ key: b.key, mode: "raw" })]])),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: t("Details") })), this._rows([
        b.entity_id && [t("Entity"), b.entity_id],
        b.bits && [t("Bits"), String(b.bits)], b.protocol && [t("Protocol"), String(b.protocol)], b.pulse_length && [t("Pulse"), `${b.pulse_length} µs`],
        b.recording ? [t("Recording"), t("{n} pulses", { n: b.recording }), both ? this._sendButton({ key: b.key, mode: "raw" }) : null] : null])),
    ];
  }
  async _forgetCode(b, code) {
    if (await this._do(() => this.ws("button/edit", { key: b.key, codes: b.codes.filter((c) => c !== code) }))) await this._reread();
  }
  // After a change made on the button's own page: draws it again, keeping what is being typed.
  async _reread() {
    this._data = await this.ws("get");
    this._showRoute();
  }
  async _saveButton() {
    const editor = this._editing, { key, draft } = editor;
    if (!this._named(draft)) return;
    const change = { key, name: draft.name, device: draft.device, repeats: draft.repeats || null, send_mode: draft.send_mode };
    // A buttons event can arrive before the edit response tells us the new key.
    this._saving = editor;
    try {
      const result = await this._do(() => this.ws("button/edit", change), t("Saved."), this._notSaved);
      if (!result) return;
      this._data = await this.ws("get");
      if (this._editing !== editor) return;
      if (result.key && result.key !== key) this._navigate("remotes/button/" + encodeURIComponent(result.key), true);
      else this._backToList();
    } finally {
      this._saving = null;
    }
  }
  _deleteButton(key) {
    this._confirm(t("Delete {name}?", { name: key }), t("Its entity is deleted too. Automations that use it stop working."), t("Delete"),
      () => this._do(() => this.ws("button/delete", { key }), t("Deleted.")));
  }

  // ---------------------------------------------------------------- learning
  // key: the button to learn again; without it, asks for the names of the new one first.
  _learnDialog({ key, device = "" }) {
    const names = { device, name: "" };
    const start = () => this._listen({ key, device: names.device, name: key || names.name });
    if (key) { start(); return; }
    this._modal(t("Learn a button"), this._form([this._deviceField(), this._nameField()], { ...names }, (v) => Object.assign(names, { device: v.device || "", name: v.name || "" })),
      el("div", { class: "buttons" }, this._cancel(), el("ha-button", { onclick: () => { if (this._named(names)) start(); } }, t("Next"))));
  }
  async _listen(learn, minRssi) {
    const dialog = this._modalEl, path = this._route?.path;
    const r = await this._do(() => this.ws("learn/start", { ...(learn.key ? { key: learn.key } : {}), ...(minRssi ? { min_rssi: minRssi } : {}) }));
    if (!r) return;
    if (dialog !== this._modalEl || path !== this._route?.path || !this.isConnected) {
      if (!this._learn) this.ws("learn/stop").catch(() => {});
      return;
    }
    this._data.learning = null; // so that opening this dialog over the previous one does not stop what just started
    this._modal(t("Learn {name}", { name: learn.name }), this._learnBox = el("div"));
    this._data.learning = r;
    this._learn = { ...learn, listening: true };
    this._drawLearn();
  }
  _drawLearn() {
    const now = this._data.learning, box = this._learnBox, learn = this._learn;
    if (!now) {
      box.replaceChildren(el("p", { text: t("It stopped listening.") }), el("div", { class: "buttons" }, this._cancel(), el("ha-button", { onclick: () => this._listen(learn) }, t("Listen again"))));
      return;
    }
    const left = ENOUGH - now.presses;
    const text = !now.frames ? t("Listening…")
      : !now.ok ? now.why.charAt(0).toUpperCase() + now.why.slice(1) + "."
      : left > 1 ? t("Heard. Press it {n} more times, to see if its code changes.", { n: left }) : left === 1 ? t("Heard. Press it once more.")
      : now.recording ? t("Ready to save: no code could be read, so it is saved as a recording.")
      : now.rolling ? t("Ready to save: it changes its code, and {n} codes were heard. Press it more times to learn them all.", { n: now.codes.length }) : t("Ready to save: it always sends the same code.");
    const save = el("ha-button", { onclick: () => this._saveLearned(save) }, t("Save"));
    save.disabled = !now.ok || left > 0;
    box.replaceChildren(
      el("p", { text: t("Press the button on the remote {n} times, about once a second, close to the receiver.", { n: PRESSES }) }),
      el("div", { class: "presses" }, Array.from({ length: PRESSES }, (_, i) => el("i", { class: i < now.presses ? "on" : "" }))),
      el("p", { class: "heard-text", role: "status", text }),
      el("div", { class: "chips" }, now.codes.map((c) => chip(c, "code"))),
      now.same.length ? this._alert("warning", t("That is the code of {buttons}. Is this the right button?", { buttons: now.same.join(", ") })) : "",
      now.frames ? "" : el("p", { class: "hint", text: t("Nothing is heard? Now only signals stronger than {dbm} dBm count.", { dbm: now.min_rssi }) }),
      el("div", { class: "buttons" },
        now.frames ? el("ha-button", { class: "left", appearance: "plain", onclick: () => this._listen(learn, now.min_rssi) }, t("Start over"))
          : now.min_rssi > -100 ? el("ha-button", { class: "left", appearance: "plain", onclick: () => this._listen(learn, Math.max(-100, now.min_rssi - 15)) }, t("Accept weaker signals")) : null,
        this._cancel(), save));
  }
  async _saveLearned(button) {
    const learn = this._learn, { key, device, name } = learn;
    button.disabled = true;
    learn.listening = false; // what is heard meanwhile changes nothing here
    const r = await this._do(() => this.ws("learn/save", key ? {} : { device, name }), null, this._notSaved);
    if (this._learn !== learn) {
      if (!r && !this._learn) this.ws("learn/stop").catch(() => {});
      return;
    }
    if (!r) { learn.listening = true; this._drawLearn(); return; }
    this._data.learning = null; // saving also stopped listening
    if (this._editing) await this._reread();
    if (this._learn !== learn) return;
    this._modal(t("Saved."), el("p", { text: t("{name} is saved. Try it: does the right thing happen?", { name: r.key }) }),
      el("div", { class: "buttons" }, this._sendButton({ key: r.key }, { label: t("Try it"), class: "left", size: undefined }),
        el("ha-button", { appearance: "plain", onclick: () => this._learnDialog(key ? { key } : { device }) }, key ? t("Learn again") : t("Learn another")),
        el("ha-button", { onclick: () => this._closeModal() }, t("Done"))));
  }

  // ---------------------------------------------------------------- signals
  _signalName(s) { return s.key || (s.direction === "tx" ? s.code || t("Recording") : s.code ? t("Unknown signal") : t("Unreadable signal")); }
  _signalsPage() {
    this._signalsBox = el("div");
    this._drawSignals();
    return [el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: t("Signals") }), el("ha-button", { size: "s", appearance: "plain", onclick: () => this._copyLog() }, t("Copy log"))), el("p", { class: "intro", text: t("What the radio received and sent, newest first.") }), this._signalsBox)];
  }
  // The list as text, to send to someone or keep: one line each, with the details.
  _copyLog() {
    const { signals, status } = this._data, two = (n) => String(n).padStart(2, "0");
    if (!signals.length) { this._toast(t("Nothing to copy yet.")); return; }
    const line = (s) => {
      const d = new Date(s.time);
      const when = `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`;
      return [when, s.direction === "tx" ? "sent" : "received", s.key || (s.code ? "unknown" : "no code"), s.code, s.bits && `${s.bits} bits`, s.protocol && `protocol ${s.protocol}`,
        s.pulses && `${s.pulses} pulses`, s.rssi && `${s.rssi} dBm`, s.count > 1 && `x${s.count}`].filter(Boolean).join("\t");
    };
    this._copy([`RF signals, newest first. Firmware ${status.firmware || "unknown"}.`, ...signals.map(line)].join("\n") + "\n");
  }
  _drawSignals() {
    if (!this._signalsBox || !this._data) return;
    const list = this._data.signals;
    this._signalsBox.replaceChildren(list.length ? el("div", { class: "list" }, list.map((s) => this._item({
      icon: s.direction === "tx" ? MDI.sent : MDI.received, head: this._signalName(s), onclick: () => this._signalDialog(s),
      sub: [fmtTime(s.time), s.direction === "tx" ? chip(t("sent")) : s.key ? null : chip(t("unknown"), "warn"), s.code ? chip(s.code, "code") : chip(t("{n} pulses", { n: s.pulses })),
        s.count > 1 ? chip(`×${s.count}`) : null, s.rssi ? `${s.rssi} dBm` : null] })))
      : el("div", { class: "empty", text: t("Nothing yet. Press a button on a remote.") }));
  }
  _signalDialog(s) {
    const fresh = !s.key && s.direction === "rx";
    let names = {};
    const save = async () => {
      if (this._named(names) && await this._do(() => this.ws("signal/save", { signal: s.id, device: names.device, name: names.name }), t("Saved."), this._notSaved)) this._closeModal();
    };
    const add = async () => {
      if (await this._do(() => this.ws("signal/add", { signal: s.id, key: s.similar }), t("Saved."), this._notSaved)) this._closeModal();
    };
    this._modal(this._signalName(s),
      this._rows([
        [s.direction === "tx" ? t("Sent") : t("Received"), fmtTime(s.time)], s.code && [t("Code"), el("span", { class: "code", text: s.code })],
        s.bits && [t("Bits"), String(s.bits)], s.protocol && [t("Protocol"), String(s.protocol)], s.pulses ? [t("Recording"), t("{n} pulses", { n: s.pulses })] : null,
        s.rssi && [t("Strength"), `${s.rssi} dBm`], s.count > 1 && [t("Times"), String(s.count)]]),
      s.similar ? this._alert("info", t("It looks like another press of {name}, if that remote changes its code. Add it only if that is the button you pressed.", { name: s.similar }), [t("Yes, it was {name}", { name: s.similar }), add]) : null,
      fresh ? el("h3", { text: t("Save as a button") }) : null,
      fresh ? el("p", { class: "hint", text: t("Learning it is safer: that also checks if the remote changes its code.") }) : null,
      fresh ? this._form([this._deviceField(), this._nameField()], names, (v) => { names = v; }) : null,
      el("div", { class: "buttons" }, this._sendButton({ signal: s.id }, { label: t("Send it again"), command: "signal/send", class: "left", appearance: "plain", size: undefined }),
        this._cancel(t("Close")), fresh ? el("ha-button", { onclick: save }, t("Save")) : null));
  }

  // ---------------------------------------------------------------- radio
  _radioPage() {
    this._statusBox = el("ha-card");
    this._drawStatus();
    const settings = el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: t("Settings") })));
    this._drawSettings(settings);
    return [this._statusBox, settings, el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: t("Backup") })),
      el("p", { class: "intro", text: t("Buttons, virtual devices or everything, to keep or to use in another Home Assistant.") }),
      el("div", { class: "actions" }, el("ha-button", { appearance: "filled", onclick: () => this._exportDialog() }, t("Export…")), el("ha-button", { appearance: "plain", onclick: () => this._importDialog() }, t("Import…"))))];
  }
  _drawStatus() {
    if (!this._statusBox || !this._data) return;
    const s = this._data.status, update = this._update()?.attributes || {}, old = this._outdated();
    const percent = update.update_percentage == null ? "" : `${Math.round(update.update_percentage)} %`;
    this._statusBox.replaceChildren(el("div", { class: "card-header" }, el("h2", { text: t("Status") })),
      this._rows([
        [t("Connection"), s.port, chip(s.connected ? t("Connected") : t("Not connected"), s.connected ? "ok" : "bad")],
        s.connected && s.firmware && [t("CC1101 radio"), chip(s.chip ? t("Found") : t("Not found"), s.chip ? "ok" : "bad")],
        [t("Firmware"), s.firmware || "—", update.in_progress ? chip(t("Installing… {percent}", { percent })) : !s.firmware ? null : old ? chip(t("{version} available", { version: s.firmware_latest }), "warn") : chip(t("Up to date"), "ok")]]),
      el("div", { class: "actions" },
        s.update_entity && !update.in_progress && (old || !s.firmware) ? el("ha-button", { appearance: "filled", onclick: () => this._installDialog() }, t("Install…")) : null,
        s.connected ? el("ha-button", { appearance: "plain", onclick: () => this._do(() => this.ws("radio/reset"), t("The radio was restarted.")) }, t("Restart the radio")) : null));
  }
  async _drawSettings(card) {
    let r;
    try { r = await this.ws("radio/get"); } catch (e) { card.append(el("div", { class: "empty", text: t("Something went wrong: {error}", { error: e.message }) })); return; }
    const texts = {
      port: [t("Serial port")], frequency: [t("Frequency")], modulation: [t("Modulation")], tx_power: [t("Transmit power")],
      repeats: [t("Repeats"), t("How many times in a row a signal is sent, unless the button has its own number.")],
      min_rssi: [t("Weakest signal"), t("Signals weaker than this are ignored.")], min_repeats: [t("Times received before it counts")], bandwidth: [t("Receiver bandwidth")],
      rx_mode: [t("What to receive"), t("“All” also reports signals no code can be read from; buttons saved as a recording need it.")],
    };
    let settings = Object.fromEntries(r.schema.map((f) => [f.name, f.default]));
    const schema = r.schema.map((f) => ({ ...f, label: texts[f.name]?.[0], helper: texts[f.name]?.[1] }));
    card.append(el("div", { class: "card-content" }, this._form(schema, settings, (v) => { settings = v; })),
      el("div", { class: "actions" }, el("ha-button", { onclick: () => this._do(() => this.ws("radio/set", { settings }), t("Saved."), this._notSaved) }, t("Save"))));
  }
  _installDialog() {
    const s = this._data.status;
    const install = () => {
      if (this._tab !== "radio") this._navigate("radio");
      else this._closeModal();
      this._do(() => this._hass.callService("update", "install", { entity_id: s.update_entity }), t("The firmware is installed."), t("Not installed: {error}", { error: "{error}" }));
    };
    this._modal(t("Install firmware {version}?", { version: s.firmware_latest }),
      el("p", { text: t("It takes about a minute. Nothing can be sent or received meanwhile. If it does not start, hold the BOOT button of the ESP32 for two seconds just after pressing Install.") }),
      el("div", { class: "buttons" }, this._cancel(), el("ha-button", { onclick: install }, t("Install"))));
  }
  // What can be exported, also told by an import: [kind, name, what it has].
  get _kinds() {
    return [["complete", t("Everything"), t("The remotes with their buttons, and the virtual devices.")], ["buttons", t("Buttons"), t("The remotes with their buttons.")],
      ["virtual", t("Virtual devices"), t("Only the virtual devices. To use them elsewhere, the buttons they press must be there too.")]];
  }
  _exportDialog() {
    let what = "complete";
    const hint = el("p", { class: "hint", text: this._kinds[0][2] });
    const read = async () => (await this._do(() => this.ws("export", { what })))?.content;
    const copy = async () => {
      const content = await read();
      if (content) this._copy(content);
    };
    const save = async () => {
      const name = what, content = await read();
      if (!content) return;
      saveFile(name === "complete" ? "rf-remotes.json" : `rf-${name}.json`, content);
      this._closeModal();
    };
    this._modal(t("Export"), this._form([{ name: "what", label: t("What to export"), required: true, selector: { select: { mode: "list", options: this._kinds.map(([value, label]) => ({ value, label })) } } }],
      { what }, (v) => { what = v.what || "complete"; hint.textContent = this._kinds.find(([kind]) => kind === what)[2]; }), hint,
    el("div", { class: "buttons" }, this._cancel(), el("ha-button", { appearance: "plain", onclick: copy }, t("Copy")), el("ha-button", { onclick: save }, t("Save file"))));
  }
  async _copy(text) {
    this._toast(await copyText(text, this.shadowRoot) ? t("Copied.") : t("The browser did not allow copying."));
  }
  _importDialog(data = { content: "", replace: false }) {
    const file = el("input", { type: "file", accept: ".json,application/json", style: "display:none" });
    const name = el("div", { class: "hint", style: "overflow-wrap:anywhere" });
    const form = this._form([
      { name: "content", label: t("Or paste the export here"), selector: { text: { multiline: true } } },
      { name: "replace", label: t("Delete what is missing from the file"), helper: t("Only of the kinds that are in it: a file with buttons leaves the virtual devices alone."), selector: { boolean: {} } },
    ], data);
    const next = async () => {
      const { content, replace = false } = form.data;
      if (!content?.trim()) { this._toast(t("Choose a file or paste an export.")); return; }
      const dialog = this._modalEl;
      const preview = await this._do(() => this.ws("import/preview", { content, replace }));
      if (preview && this._modalEl === dialog) this._importPreview({ content, replace }, preview);
    };
    const submit = el("ha-button", { onclick: next }, t("Next"));
    file.addEventListener("change", async () => {
      const selected = file.files?.[0];
      if (!selected) return;
      submit.disabled = true;
      const content = await this._do(() => selected.text());
      if (file.files[0] !== selected) return;
      submit.disabled = false;
      if (content === null) return;
      name.textContent = selected.name;
      form.data = { ...form.data, content };
    });
    this._modal(t("Import"), el("p", { text: t("What has the same name is replaced. Nothing changes until you confirm.") }), file,
      el("ha-button", { appearance: "plain", onclick: () => file.click() },
        el("ha-svg-icon", { slot: "start", ".path": MDI.sent }), t("Choose file…")),
      name, form, el("div", { class: "buttons" }, this._cancel(), submit));
  }
  // What an import would do, before it does it.
  _importPreview(values, preview) {
    const go = async () => {
      button.disabled = true;
      const done = await this._do(() => this.ws("import", values));
      button.disabled = false;
      if (!done) return;
      this._closeModal();
      this._toast(t("Imported: {buttons} buttons and {virtual} virtual devices.", done));
    };
    const button = el("ha-button", { onclick: go }, t("Import"));
    const parts = this._kinds.filter(([kind]) => preview[kind]).map(([kind, label]) => [label, preview[kind]]);
    const deleted = parts.flatMap(([, p]) => p.deleted), missing = preview.virtual?.missing || [];
    this._modal(t("Import this?"),
      this._rows(parts.map(([label, p]) => [label, [p.new.length && t("{n} new", { n: p.new.length }), p.replaced.length && t("{n} replaced", { n: p.replaced.length }),
        p.deleted.length && t("{n} deleted", { n: p.deleted.length })].filter(Boolean).join(" · ") || t("none")])),
      deleted.length ? this._alert("warning", t("These are deleted: {names}. Automations that use them stop working.", { names: deleted.join(", ") })) : null,
      missing.length ? this._alert("warning", t("These use buttons that are not here, to be chosen again afterwards: {names}.", { names: missing.join(", ") })) : null,
      el("div", { class: "buttons" }, el("ha-button", { class: "left", appearance: "plain", onclick: () => this._importDialog(values) }, t("Back")), this._cancel(), button));
  }
}

defineOnce("rf-remotes-panel", RfRemotesPanel, "rf-panel-reload");
