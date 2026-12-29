# Changelog

## 4.5.1

- **Ignore short power cuts.** Set how long a virtual device survives without power (`ignore_cuts_below` in `save_virtual_device`). After a shorter cut it is taken to be as it was, and nothing is sent.
- Fixed: with themes that have a tall slider handle, such as Material You, the handle covered the names and values of a virtual device.

## 4.5.0

- **Virtual devices behind a switch that cuts their power.** Choose that switch in the editor and how the device starts when its power returns. Home Assistant then follows the cuts without sending anything, and can put the device back as it was, also after a restart. `save_virtual_device` takes `power_entity`, `power_on_state`, `restore_state` and `restore_delay`; exports include them.
- **Clearer virtual devices page.** Cards side by side on wide screens, the power switch next to the name, and each slider under its name over the full width. A value that is not known says so.
- **Clearer editor.** Buttons in columns, all fields of a cycle with the same width, and the parts you can add together.

## 4.4.1

- **Direction and oscillation are offered where they are missing.** When a remote has a button whose name says it changes the direction (or the oscillation) and its fan does not use it yet, the fan shows it under **Virtual devices**, with a button that adds it. Adding the part in the editor also fills in that button.

## 4.4.0

- **Copy log** on the Signals tab copies the list as text, with the time, button, code and strength of each signal.
- **Export** asks what to export: everything, the remotes with their buttons, or the virtual devices. Save it as a file or copy it.
- **Import** first shows what would be new, replaced and deleted, and changes nothing until you confirm. Deleting what is missing only touches the kinds that are in the file, so importing buttons leaves the virtual devices alone.
- New actions for automations: `export` and `get_signals`.
- The panel is built on the same shared parts as the Companion integration. Dialogs also close with a click outside them.

## 4.3.0

- **Virtual devices are set up the same way for every type.** Add the parts a device has (power, speed, direction, brightness, color temperature, effect…) and choose how the remote controls each one: a toggle, separate buttons, one button per level, up and down, a cycle in your own order, or a mix. Home Assistant uses the fewest presses.
- **New:** fan direction, oscillation and presets, light effects, and the order of a cycle button (for example cold, neutral, warm) in the panel.
- **New layout** for the virtual devices, their editor and Sync: one row for each control.
- Devices made with 4.1 and 4.2, their backups and the fields of the actions keep working. `save_virtual_device` also takes `features`, and `sync_virtual_device` takes `state`.
- Fixed: the RF page did not open after an update until it was refreshed. It now loads again by itself.

## 4.2.0

Checked in the oldest (2025.2) and newest (2026.12) Home Assistant, with a simulated ESP32 and in a real browser.

- Virtual lights can now estimate and set color temperature using Warmer, Colder and Cycle buttons. Control and sync the temperature in kelvin, and combine it with brightness in one Home Assistant action.
- Physical temperature and relative brightness presses are ignored while the light is off.
- Browser Back and Forward now visit each RF panel tab in order.
- Virtual devices use Home Assistant's own button pickers, switches, sliders and editor fields. The panel also uses Home Assistant's floating action button when available.
- Automations and scripts can now create, edit, sync and delete virtual devices with `save_virtual_device`, `sync_virtual_device` and `delete_virtual_device`.

## 4.1.0

Checked in the oldest (2025.2) and newest (2026.12) Home Assistant, with a simulated ESP32 and in a real browser.

- Added virtual switches, lights, fans, covers and number sliders built from saved RF buttons. The new **Virtual devices** tab shows estimated state from Home Assistant and physical remotes, with **Sync** to correct it without transmitting.
- Backups include virtual devices. Button renames update their mappings and deletions flag missing buttons.
- **Back and Forward** in the browser move between the panel's pages (a button, a virtual device, the lists) and close an open dialog. A page can be bookmarked or reloaded.
- Importing a backup uses Home Assistant's own button and text field: choose a file, or paste the backup.
- A remote's device page no longer has a **Remove device** button, so it can't be deleted by accident. Delete remotes in the RF panel, which asks first.

## 4.0.2

Checked in a real browser, in the oldest (2025.2) and newest (2026.12) Home Assistant, on a computer and a phone.

- The panel marks the open tab when it is opened from the sidebar.
- The tabs stay in view while scrolling, and the panel fits phones with a notch.
- A button's page opens at the top, and going back returns to the same place in the list.
- Status labels are readable in the light theme, and the import dialog's file chooser is laid out properly.
- Escape closes a dialog, or only the list open in it. In Home Assistant before 2026, after closing a list with Escape, close the dialog with ✕.
- Added the MIT license.

## 4.0.1

- **Fixed: 4.0.0 did not load in Home Assistant 2026.9 and later** ("not loaded", "Invalid config"). It needed a library that Home Assistant no longer includes.
- Import with **Replace** keeps the entities of the buttons that are in the file, so dashboards and automations keep working. It used to delete and create them again.
- No longer uses the device functions that Home Assistant removes in 2027.8.

## 4.0.0

- **Fixed: a button could send another button's code** (the fan turned on instead of the light). Two things caused it:
  - For many remotes, Home Assistant *calculated* the code to send from the learned one, and every press sent the next calculated code. On remotes where those codes are other buttons, those other buttons were pressed.
  - Receiving a code that looked like a saved button's replaced the code saved for that button.

  A button now only sends codes that were heard from that button while learning it, and receiving never changes what a button sends.
- **Saved buttons are repaired.** The first start reads each button's original code back from its recording. A notification lists what was repaired, and the buttons that could not be checked and should be learned again. The old file is kept in `.storage`, with a name that ends in `_before_4`.
- **New: the RF panel in the sidebar**, in English and Spanish:
  - **Remotes:** every remote and its buttons, with Send, rename, move, repeats and delete. Press a button of a real remote and it lights up in the list.
  - **Learning** shows every press as it is received. Press the button 5 times: that shows whether the remote changes its code, and all the codes heard are saved. It warns when another button was pressed, or when the code already belongs to a saved button.
  - **Signals:** what was received and sent, to send again or save as a button.
  - **Radio:** status, settings, firmware, export and import.
- Remotes and buttons are managed in the panel now. **Configure** in Devices & services keeps the radio settings.
- `send_command` and `delete_command` no longer guess when several remotes have a button with the same name: they say which ones, and take the new field `device`. `learn_command` also takes `device`, `repeats` and `min_rssi`.
- Fixed: sending recordings (they were sent upside down, or not at all), `remote.send_command` with a saved button, the Reception mode select while learning, a firmware update reported as failed when it had worked, deleting a button also deleting the button with the same name of another remote, and reconnecting after changing the port.
- The panel tells when the ESP32 did not confirm that it sent a signal.
- **Firmware 4.0.0** (install it under RF → Radio; everything above also works with 3.8.7):
  - Every command is checked when it arrives. One that lost or changed a character over USB is refused and sent again, instead of being sent as another code.
  - It waits until the radio is ready before sending, so the first repeat is not cut off.
  - A received code can no longer be mixed with the next one while it is being read, and messages of its two cores no longer get mixed.
  - Codes of other protocols are sent the way that protocol needs. Protocol 1 (most remotes) is sent as before.
