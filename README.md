# ESP32 + CC1101 USB RF for Home Assistant

Learn the buttons of RF remotes (fans, lights, gates, plugs) and press them from Home Assistant, with an **ESP32-WROOM-32** and a Texas Instruments **CC1101** radio connected over USB. Everything stays local: no Wi-Fi, no MQTT, no cloud.

It adds an **RF** panel to the sidebar:

- **Remotes:** learn buttons, send them, rename, move or delete them. Press a button of a real remote and it lights up here.
- **Signals:** what the radio received and sent. Send a signal again, or save it as a button.
- **Radio:** status, settings, firmware updates, export and import.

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
