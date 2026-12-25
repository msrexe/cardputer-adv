# Cardputer ADV Firmware Station

A local flasher for the [M5Stack Cardputer-Adv](https://docs.m5stack.com/en/core/Cardputer-Adv). It talks to the device over USB, shows the firmware currently installed, and writes official or third-party images from a browser UI or the command line.

Published by [msrexe](https://github.com/msrexe).

![Device view showing the installed User Demo firmware](docs/screenshots/device.png)

This project is aimed at Cardputer-Adv hardware:

| | |
|---|---|
| SoC | ESP32-S3FN8, 240 MHz |
| Flash | 8 MB, no PSRAM |
| Display | 240 × 135 |
| USB | USB-Serial/JTAG |

## Repository layout

```text
cardputer-adv/
├── setup.sh          Create the venv and install esptool
├── start.sh          Set up if needed, then launch the UI
├── requirements.txt  Python dependencies
├── LICENSE           MIT
├── docs/screenshots/ UI captures
├── flasher/
│   ├── flash.py      Web UI server and CLI
│   ├── start.sh      Start the UI and open the browser
│   └── web/          Firmware Station pages
└── README.md
```

Do not commit `.venv/` or local firmware dumps.

## Requirements

Firmware Station is developed and tested on macOS.

- macOS with a USB-C **data** cable
- Python 3.10 or newer
- [`esptool`](https://github.com/espressif/esptool)
- Cardputer-Adv connected over USB

## Install

Clone the repository and run the setup script. It checks Python, creates `.venv`, installs `esptool`, and lists USB serial ports.

```bash
git clone https://github.com/msrexe/cardputer-adv.git
cd cardputer-adv
chmod +x setup.sh start.sh flasher/start.sh
./setup.sh
```

To install and open the UI in one step:

```bash
./setup.sh --start
```

Reinstall `esptool` with:

```bash
./setup.sh --force
```

The same steps without the helper script:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/esptool version
```

The flasher looks for `.venv/bin/esptool` in the repo root. If `esptool` is already on your `PATH`, the virtual environment is optional.

## Start the web UI

```bash
./start.sh
```

If `esptool` is missing, `./start.sh` runs `./setup.sh` first. The station listens on [http://127.0.0.1:8790](http://127.0.0.1:8790). On macOS the start script opens that page automatically. To use another port:

```bash
FLASH_UI_PORT=8791 ./start.sh
```

You can also start the server without the helper script:

```bash
.venv/bin/python ./flasher/flash.py --ui
```

Then open [http://127.0.0.1:8790](http://127.0.0.1:8790) yourself.

Keep the Cardputer-Adv plugged in while the page is open. The **Device** tab reads chip, flash, and firmware details over USB. The first read can take several seconds.

## Screenshots

### Device

![Firmware Station Device tab](docs/screenshots/device.png)

### Marketplace

![Firmware Station Marketplace tab](docs/screenshots/marketplace.png)

### Custom flash

![Firmware Station Custom flash tab](docs/screenshots/custom-flash.png)

## Connect the device

1. Turn the side switch **OFF**.
2. Hold **G0**.
3. Plug in USB-C.
4. Release **G0**.

The board should appear as `/dev/cu.usbmodem*` on macOS. If Firmware Station says the device is missing or cannot be read, repeat the download-mode steps and click **Refresh**.

Use a cable that carries data. Charge-only cables will power the device and still leave the station disconnected.

## Use the web UI

### Device

Shows the installed firmware name, build, ESP-IDF version, USB port, MAC address, flash size, and security flags. **Refresh** reads the board again.

### Marketplace

Lists public firmware builds that the station can download and install:

| Name | Notes |
|---|---|
| User Demo | Official M5Stack Cardputer-Adv firmware |
| Launcher | On-device image manager |
| Bruce | Multi-tool firmware; 1.17 has reported ADV Wi-Fi and memory issues |
| ESP32 Marauder | Cardputer-Adv research build |
| MicroHydra | MicroPython preview for ADV |
| Evil Cardputer | Full Cardputer image |
| Nemo | Compact Cardputer / ADV firmware |
| GhostESP | ADV zip; the station extracts the merged `.bin` |
| CircuitPython | Original Cardputer target, not a dedicated ADV image |

**Inspect** downloads the image and shows size, write address, and version without flashing. **Install** asks for confirmation, then writes the image. Leave the device connected until the banner says the install is complete.

Marketplace entries are third-party projects. Their licenses, board support, and intended use belong to those authors. Only flash firmware you trust.

### Custom flash

Use this tab for a local file or a direct URL.

1. Paste an `https://` URL, or a local `.bin` / `.zip` path.
2. Click **Inspect** to confirm the image type and offset.
3. Choose the USB port.
4. Click **Install** and confirm.

Merged Cardputer images are written at `0x0`. App-only images are written at `0x10000`. Zip archives are unpacked automatically; if `merged.bin` is present, that file is used.

**Official V0.3** fills in the current M5Stack User Demo image:

```text
https://github.com/m5stack/M5Cardputer-UserDemo/releases/download/ADV-V0.3/K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin
```

## Command line

Flash a URL or local file without the browser:

```bash
.venv/bin/python ./flasher/flash.py \
  https://github.com/m5stack/M5Cardputer-UserDemo/releases/download/ADV-V0.3/K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin
```

Pass a port as the second argument if more than one serial device is attached:

```bash
.venv/bin/python ./flasher/flash.py ./firmware.bin /dev/cu.usbmodem101
```

The CLI prints download and `esptool` output, then exits with a non-zero status if the write fails.

## Restore the official firmware

From the UI, open **Marketplace**, install **User Demo**, or use **Custom flash → Official V0.3**.

From the CLI:

```bash
./setup.sh
.venv/bin/python ./flasher/flash.py \
  https://github.com/m5stack/M5Cardputer-UserDemo/releases/download/ADV-V0.3/K132-Adv-Cardputer-Adv-UserDemo-V0.3_0x0.bin
```

After a successful write, the Device tab should report **User Demo V0.3**. The package label is V0.3 even though the internal app version string still looks like `ADV-V0.2-...`.

## Troubleshooting

**No device found**  
Confirm the cable, enter download mode, and look for `/dev/cu.usbmodem*`. Close Arduino Serial Monitor or any other program that already holds the port.

**Device could not be read**  
Power the board off, hold **G0**, plug USB back in, then click **Refresh**. A previous flash or probe can leave the ESP32-S3 in download mode until it is reset.

**Install failed**  
Read the activity log. Common causes are a busy port, a truncated download, or an image larger than 32 MB. After a failure, re-enter download mode before retrying.

**Marketplace item has no Install button**  
The station could not resolve a GitHub release asset. Wait a minute if GitHub rate-limited the request, or paste the direct `.bin` / `.zip` URL into Custom flash.

**Browser shows an old UI**  
Reload [http://127.0.0.1:8790](http://127.0.0.1:8790) after restarting the server.

**`esptool` not found**  
Run `./setup.sh` from the repo root, or put `esptool` on `PATH`.

## Safety notes

Flashing replaces the firmware currently on the device. Keep a known-good image, such as the official User Demo, if you need to recover the board.

Do not unplug USB while a write is in progress. An interrupted flash can leave the device in download mode until a complete image is written again.

Firmware Station binds to `127.0.0.1` and is meant to run on the machine that is physically connected to the Cardputer.

## Publisher

This project is published by [msrexe](https://github.com/msrexe).

## License

MIT. See [LICENSE](LICENSE).
