# KB2040 Orchestrator Flashing Guide

This guide describes how to update the firmware on the **Adafruit KB2040** orchestrator module responsible for hardware shutter synchronization, MAVLink telemetry, and fleet version consensus.

---

## 1. Overview & Firmware Artifact

- **Target Architecture:** Raspberry Pi RP2040 (Dual ARM Cortex-M0+ @ 125 MHz)
- **Current Production Binary:** `kb2040/releases/latest/tri_cam_kb2040.uf2`
- **Firmware Format:** UF2 (USB Flashing Format)

---

## 2. Flashing Procedure (1200-Baud Updater)

The primary and standard method for flashing the KB2040 is using the automated **1200-baud updater script** (`flash_kb2040.py`). 

This utility connects to the KB2040's active USB CDC serial interface and issues a standard 1200-baud "touch reset". This causes the RP2040 firmware to immediately reboot into its internal ROM bootloader without requiring any physical buttons to be pressed or holding down the boot switch. The script then detects the resulting `RPI-RP2` mass-storage drive, mounts it, deploys the UF2 binary, and reboots the board into operation.

### Prerequisites
Ensure `pyserial` is installed on your workstation:
```bash
pip install pyserial
```

### Execution
Connect the KB2040 to your workstation via USB and run:
```bash
sudo python3 ./kb2040/tools/flash_kb2040.py
```

### Output Walkthrough
```text
[FLASH] Triggering 1200-baud reset on /dev/serial/by-id/usb-Raspberry_Pi_Pico_...
[FLASH] Waiting for RPI-RP2 bootloader drive...
[FLASH] Bootloader detected at /dev/disk/by-label/RPI-RP2
[FLASH] Copying /path/to/kb2040/releases/latest/tri_cam_kb2040.uf2 to /mnt/pico/...
[FLASH] Firmware copied! Board is flashing and rebooting...
[FLASH] SUCCESS! KB2040 is running the new firmware.
```

### Flashing a Specific Release
By default, the updater script flashes the current production release (`kb2040/releases/latest/tri_cam_kb2040.uf2`). To flash a specific binary or release version, pass the path directly:
```bash
sudo python3 ./kb2040/tools/flash_kb2040.py kb2040/releases/r453/tri_cam_kb2040.uf2
```

---

## 3. Post-Flash Status Indication

The airframe LED in this release (`Release_261127`, KB2040 r453):

| LED Color & Pattern | System State | Meaning |
|---|---|---|
| **Red, green, blue (500 ms each, repeating)** | Awaiting GNSS time | The cameras start only once the Tri-Cam has GNSS time; arming is blocked until then. |
| **Amber breathing (2 s)** | Starting | GNSS time acquired; waiting for the cameras to start. |
| **Green breathing (2 s)** | Ground ready | Preflight checks nominal; automatic pad checks every 2 seconds. |
| **Amber flashing (2.5 Hz)** | Ground caution | Lens cap, degraded storage rate, or low remaining capacity. |
| **Red flashing (2.5 Hz)** | Ground critical | A camera, its storage or its images unusable (not ready to arm). |
| **Solid green / amber / red** | Armed on the ground | Nominal / accepted caution / critical override respectively. |
| **Solid cyan** | Flight-ready / capturing | Operational; not safe to remove power. |
| **White flash (150 ms)** | Photo trigger issued | Confirms the trigger, not that all three images reached storage. |
| **Blue strobe (2 Hz)** | Ending the survey and halting | From the survey's end through the cameras' halt. Wait. |
| **Solid blue** | Retired, halt confirmed | Safe to remove power and cards; retired until a power cycle or a plan upload. |
| **Red / blue alternating (2 Hz)** | A fault in flight (the KB2040 restarted while armed, or the flight-controller link lost) | Until the halt; not safe. |
| **Solid blue with a short red blink (every 2 s)** | Retired after such a fault | Safe to remove power and cards; a fault occurred. |
| **Blue / amber alternating** | Retired, the halt not confirmed | A camera did not confirm its card was unmounted; removing power is your decision. |

Node ACT LEDs: one wink for firmware divergence, two for storage caution, three for a lens cap (from the Tri-Cam's
lens check on the pad). They are dark while airborne.
