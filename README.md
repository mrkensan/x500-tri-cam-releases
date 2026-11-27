# GCC X500 Tri-Cam Module - Official Releases

Welcome to the official production release repository for the **GCC X500 Tri-Cam Photogrammetry System**.

This repository hosts pre-compiled production firmware binaries, kernel boot configurations, turnkey card provisioning tools, and host-side image processing pipelines for field operations. No compilation tools or embedded toolchains are required to use these releases.

---

## Distributed artifacts

**Current release: `Release_261127` (2026-11-27): KB2040 r453, RP2W r217 and Image Pipeline r20, together.** Read
**[RELEASE_261127.md](RELEASE_261127.md)** first: installing, what changes for the operator, the texts you may see,
known limits and rolling back.

| Subsystem | Target Hardware | Current Release | Key Capabilities |
|---|---|---|---|
| **[RP2W](rp2w/)** | 3× Raspberry Pi Zero 2W | `r217` | The cameras start once the Tri-Cam has GNSS time; the photo time with its milliseconds; each camera confirms a new exposure; the lens cap check on the pad; the nodes halt by themselves after a flight. Use with KB2040 r453. Rollback: `r99` with KB2040 r201 |
| **[KB2040](kb2040/)** | Adafruit KB2040 (RP2040) | `r453` | GNSS time required before arming (red, green, blue while it waits); the automatic halt after a flight (solid blue: safe to eject); exposure limits 1/500 s and ISO 1000; the lens cap check; Plan Loader build 8. Use with RP2W r217. Rollback: `r201` with RP2W r99 |
| **[Image Pipeline](image_pipeline/)** | Host Workstation (Linux x86_64) | `r20` | Reads this release's image files (RP2W r217): offload by mission and sortie, RAW12/DPCM -> DNG v1.4 & JPEG, one crop for all three cameras, the EXIF ODM needs for its focal ratio; frames missing their sensor metadata are refused and listed in pipeline_run.json. Rollback: `r4` |

**Get each release into a folder of its own**, so that the previous one stays intact as your rollback:

```bash
git clone --branch Release_261127 git@github.com:mrkensan/x500-tri-cam-releases.git Release_261127
```

(over HTTPS: `https://github.com/mrkensan/x500-tri-cam-releases.git`). The previous test release's notes:
[TEST_RELEASE_2026-11-14.md](TEST_RELEASE_2026-11-14.md) (KB2040 r201, RP2W r99, Image Pipeline r4).

**Plans: [`plan_development/`](plan_development/)** is the plan development kit, for plan authors and developers of
plan-generating tools: the [Plan Development Guide](plan_development/PLAN_DEVELOPMENT_GUIDE.md), the validator
`tricam_plan_check.py`, encoder vectors, example plans and test plans.

---

## Quickstart Guide

### 1. Provisioning RP2W Compute Node MicroSD Cards
The RP2W system uses a universal OS image across all three channels (`Nadir`, `ObliqueRt`, `ObliqueFwd`). Channel identities are determined at boot via carrier-board hardware strapping pins.

Insert a MicroSD card into your card reader, identify its device node (e.g. `/dev/sdb`), and run:
```bash
sudo ./rp2w/tools/sd-prep.sh /dev/sdb --release latest
```
*(The tool will automatically download and verify the base Alpine Linux OS archive on first run, partition with 16MB flash alignment, and install the production release).*

For full instructions, see **[MicroSD Card Preparation Guide](docs/sd_card_prep_guide.md)**.

---

### 2. Flashing the KB2040 Airframe Orchestrator
Connect the KB2040 module via USB to your workstation and run the 1200-baud automated updater script:
```bash
sudo python3 ./kb2040/tools/flash_kb2040.py
```
*(The script connects to the active serial interface, issues an automated 1200-baud touch reset to switch the RP2040 into bootloader mode, mounts the drive, copies the production UF2 firmware, and automatically reboots the board).*

For full details, see **[KB2040 Flashing Guide](docs/kb2040_flashing_guide.md)**.

---

### 3. Post-Flight Imagery Ingestion & Processing
Install host dependencies (one-time setup):
```bash
pip install -r image_pipeline/requirements.txt
```

**Step A — De-enroll the 3-card flight triad:**
```bash
python3 image_pipeline/tools/de_enroll_triad.py --wizard --dest /path/to/project_data
```

**Step B — Convert raw Bayer imagery to Adobe DNG and JPEG:**
```bash
python3 image_pipeline/tools/byr_pipeline.py \
  --input /path/to/project_data/261107_1200_c7b8e1a0 \
  --output /path/to/processed_deliverables \
  --auto-ev \
  --workers 8
```

For complete workflow details, see **[Image Pipeline Processing Guide](docs/image_pipeline_guide.md)**.

---

## Detailed Guides & Documentation

- **[MicroSD Card Preparation Guide](docs/sd_card_prep_guide.md)** — Flash alignment, partition layout, and troubleshooting.
- **[KB2040 Flashing Guide](docs/kb2040_flashing_guide.md)** — USB reset methods and bootloader diagnostics.
- **[Image Pipeline Processing Guide](docs/image_pipeline_guide.md)** — Ingest options, DNG raw metadata, and JPEG rendering options.
- **[Plan Development Guide](plan_development/PLAN_DEVELOPMENT_GUIDE.md)** — Tri-Cam plans: structure, encoding, rules, and validating them ([kit](plan_development/README.md)).
- **[Arming Override Guide](docs/arming_override_guide.md)** — When the Tri-Cam blocks arming, and the deliberate override (QGroundControl action).
- **[RP2W Release Notes](rp2w/RELEASE_NOTES.md)** — Revision history and technical changes for compute nodes.
- **[KB2040 Release Notes](kb2040/RELEASE_NOTES.md)** — Revision history and technical changes for the orchestrator.
- **[Image Pipeline Release Notes](image_pipeline/RELEASE_NOTES.md)** — Ingestion and processing tool release details.
