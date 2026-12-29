# ESP32 + CC1101 USB RF for Home Assistant

Learn the buttons of RF remotes (fans, lights, gates, plugs) and press them from Home Assistant, with an **ESP32-WROOM-32** and a Texas Instruments **CC1101** radio connected over USB. Everything stays local: no Wi-Fi, no MQTT, no cloud.

It adds an **RF** panel to the sidebar:

- **Remotes:** learn buttons, send them, rename, move or delete them. Press a button of a real remote and it lights up here.
- **Virtual devices** turn saved buttons into switches, lights, fans, covers and number sliders.
- **Signals:** what the radio received and sent. Send a signal again, save it as a button, or copy the list as text.
- **Radio:** status, settings, firmware updates, and export and import of the buttons, the virtual devices or everything.

Every learned button is also a `button` entity on a device of its remote, so it works in dashboards, automations and voice assistants. Every remote has a sensor with the last button pressed on the real one.

## Install

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/Alecs1710/ha-esp32-cc1101-usb` as an **Integration**, and download it. Or copy `custom_components/esp32_cc1101_usb` into `/config/custom_components/`.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → ESP32 CC1101 USB RF**, and choose the serial port and the frequency of your remotes (most use 433.92 MHz).

## Learn a button

1. Open **RF** in the sidebar and press **Learn button**. Choose the remote (or type a new name) and name the button.
2. Press the button of the real remote **5 times**, about once a second, close to the receiver.
3. **Save**, then **Try it**.

Some remotes change their code on every press. That is why it asks for 5 presses: all the codes heard are saved and sent in turn. A button **only ever sends codes that were heard from that button**. Codes are never calculated, because on many remotes the "next" code is another button.

If a button does something else than it should, open it and choose **Learn again**.

## Virtual devices

Open **RF → Virtual devices → Add virtual device**. Choose a name and type, then select the buttons you learned. You can attach the entity to an existing remote or give it its own device.

Then add the parts the device has. Every part is set up the same way:

| Part | For | Controlled by |
|---|---|---|
| Two states | power, fan direction, oscillation | one **Toggle** button, or a **separate button** for each state |
| Levels | speed, brightness, color temperature, a number | **Direct** (a button per level; not every level needs one), **Relative steps** (Up and Down), **Cycle** (one button that goes through levels in your order), or any mix |
| Options | fan preset, light effect | **Direct** (a button per option) or **Cycle** (one button that goes through them in order) |
| Position | cover | Open and Close; add Stop and the full travel time to set any position |

- Home Assistant uses the fewest presses that reach what you asked for.
- If a remote has an unused button whose name says direction, reverse or oscillation, its fan offers to add it.
- **Ignore while off** is for buttons that do nothing while the device is off.
- For **Relative steps**, count both ends: if 9 presses go from lowest to highest, that is 10 levels. With a single Next button, use it as Up and turn on **Cycle back to the first level**.
- A light or fan without an Off or Toggle button can't be turned off.
- The default pause between presses is 600 ms. A new target cancels the remaining presses.

**State is an estimate.** Home Assistant tracks the saved buttons it sends and the remote presses the ESP32 hears. A missed press can put the estimate out of step. Use **Sync** to enter the real state without sending a signal, especially before the first relative adjustment. Home Assistant restores the last estimate after a restart.

Backups include the mappings. Renaming a button updates its mappings. If you delete one, open the device marked **Missing button** and repair the mapping.

### Color temperature

Add **Color temperature** to a light. Level 1 is the warmest and the last level the coldest; set both limits in kelvin to match your light.

For a button that goes cold, neutral, warm, add **Cycle** with the levels in that order, for example 10, 6, 1. Between two of them, the button goes to the next one in that direction.

**If the temperature is unknown**, the first Cycle press is assumed to select the first level of the list. Use **Sync** if that is wrong.

### Services

Use these actions in automations, scripts or **Developer tools → Actions**. Choose saved button entities from the same transceiver. For example, this script action creates a six-speed fan with a separate Off button.

```yaml
- action: esp32_cc1101_usb.save_virtual_device
  data:
    name: Patio fan
    type: fan
    "off": button.patio_remote_off
    levels:
      - button.patio_remote_speed_1
      - button.patio_remote_speed_2
      - button.patio_remote_speed_3
      - button.patio_remote_speed_4
      - button.patio_remote_speed_5
      - button.patio_remote_speed_6
  response_variable: patio_fan
```

- **`save_virtual_device`** returns `id` and `entity_id` when you request a response. To edit, include the existing entity ID as `virtual_device` and supply the full configuration. Optionally set `remote` to a learned remote's Home Assistant device ID. For relative levels, replace `levels` with `steps`, `up` and `down`, or use `up` with `wrap: true` and `steps` for a cycling button. The default `delay` is 600 ms.
- **`features`** takes everything the editor can do, also direction, oscillation, presets and effects. It replaces the single fields (`on`, `off`, `levels`, `steps`…), which keep working:

  ```yaml
  features:
    - role: power
      control: [{ type: set, "off": button.patio_remote_off }]
    - role: direction
      control: [{ type: toggle, button: button.patio_remote_reverse }]
    - role: speed
      levels: 3
      control:
        - type: direct
          buttons: { "1": button.patio_remote_speed_1, "2": button.patio_remote_speed_2, "3": button.patio_remote_speed_3 }
  ```

  Other controls: `{ type: steps, up, down, wrap }`, `{ type: cycle, button, values: [10, 6, 1] }`. Presets and effects also need `options`, a list of names.
- For a light, add `warmer`, `colder` and/or `cycle` button entity IDs to `save_virtual_device`. Set `temperature_steps` independently of brightness, and optionally supply `cycle_presets` as a list such as `[10, 6, 1]`, `min_kelvin` and `max_kelvin`.
- **A device behind a switch that cuts its power**, such as a relay: choose it under **Power switch** in the editor, or add `power_entity` to `save_virtual_device`. While it is off, the device counts as off and nothing is sent. When it turns on, the device takes the state in `power_on_state` (`"on"` or `"off"`). With `restore_state: true` it is then put back as it was, after `restore_delay` milliseconds (2000 by default). Many devices do not notice a very short cut: set `ignore_cuts_below` to the milliseconds they survive, and shorter cuts change nothing. The brightness, speed and temperature are assumed to survive the cut.
- **`sync_virtual_device`** takes `entity_id` and `state` with a value for each part, for example `{ power: true, speed: 3, direction: reverse }`, or one or more of `"on"`, `level`, `color_temp_kelvin` or `position`. Level 1 is the lowest setting, including for a number. Color temperature is rounded to the nearest level. Position is a percentage from 0 to 100. Sync sends no signal.
- **`delete_virtual_device`** takes `entity_id` and removes the virtual device and its entity. The saved RF buttons remain available.

## Hardware Pinout (ESP32-WROOM-32 to CC1101)

| CC1101 Pin | Function | ESP32-WROOM-32 Pin | Wire Color | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Pin 1** | GND | **GND** | Black | Common Ground |
| **Pin 2** | VCC | **3V3** | Brown | ⚠️ **Use 3.3V Only!** (5V will destroy the CC1101) |
| **Pin 3** | GDO0 | **GPIO 16** | Green | TX Modulation Output |
| **Pin 4** | CSN | **GPIO 5** | Yellow | SPI Chip Select |
| **Pin 5** | SCK | **GPIO 18** | White | SPI Clock |
| **Pin 6** | MOSI | **GPIO 23** | Blue | Data ESP32 -> CC1101 |
| **Pin 7** | MISO | **GPIO 19** | Purple | Data CC1101 -> ESP32 |
| **Pin 8** | GDO2 | **GPIO 17** | Grey/Extra | Demodulated RX Pulse Input (Interrupt) |

## Firmware

`firmware.bin` comes with the integration. Install or update it under **RF → Radio**, with the Firmware update entity, or with the action `esp32_cc1101_usb.flash_firmware`. If it does not start, hold the **BOOT** button of the ESP32 for two seconds just after pressing Install.

A new ESP32 needs the bootloader first. Compile and upload once from a computer:

1. Install the library `SmartRC-CC1101-Driver-Lib` (by LSatan).
2. Copy the folder `firmware` to one called `Esp32_RF` (Arduino wants the folder and the sketch to have the same name).
3. `arduino-cli compile --upload -p <PORT> --fqbn esp32:esp32:esp32 Esp32_RF`, or open the sketch in the Arduino IDE with the board **ESP32 Dev Module**.

## Entities

| On | Entities |
| :--- | :--- |
| The transceiver | **Transceiver** (remote), **Repeat Last Code** (button), **Frequency**, **Modulation**, **RF Reception Mode** (selects), **Transmit Power**, **Transmit Repeats**, **Receiver Squelch**, **Minimum Repeats Filter** (numbers), **Firmware** (update), and sensors for the last code, signal strength, active frequency, radio status and learning status |
| Each remote | A **button** for every learned button, and the sensor **Last Button Pressed** |

## Automations

A button of a real remote, as a trigger:

```yaml
triggers:
  - trigger: event
    event_type: esp32_cc1101_usb_button_pressed
    event_data:
      device: "Living Room Fan"
      command: "Light"
```

Sending a saved button, besides pressing its entity:

```yaml
action: esp32_cc1101_usb.send_command
data:
  device: "Living Room Fan"
  name: "Light"
```

```yaml
action: remote.send_command
target:
  entity_id: remote.esp32_cc1101_usb_transceiver
data:
  device: "Living Room Fan"
  command: "Light"
```

A code or a pulse train that is not saved:

```yaml
action: esp32_cc1101_usb.send_code
data:
  code: 1234567
  bits: 24
  protocol: 1
  pulse_length: 350
  repeats: 10
```

```yaml
action: esp32_cc1101_usb.send_raw
data:
  code: "350,1050,350,1050,1050,350,1050,350" # µs, starting with the carrier on
  repeats: 6
  gap: 8250
```

Other actions: `learn_command`, `delete_command`, `set_config`, `ping` and `flash_firmware`. Received codes are also fired as the events `esp32_cc1101_usb_code_received` and `esp32_cc1101_usb_raw_received`.

## Development

```
python -m unittest discover -s tests
node --test tests/panel/panel.test.mjs
```

`codes.py` decides which code a button sends, `hub.py` holds the buttons, `client.py` talks to the ESP32, `api.py` and `frontend/` are the panel. A new version in `manifest.json` on `main` is released automatically, with its section of `CHANGELOG.md`.
