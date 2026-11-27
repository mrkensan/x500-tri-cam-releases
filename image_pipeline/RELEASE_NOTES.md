# Image Pipeline Tools - Release Notes

## Release r20 (`Release_261127`, 2026-11-27)

- **Release Tag:** `r20` (release `Release_261127`)
- **Git Commit:** `0526f48`
- **Build Timestamp:** `2026-11-27T09:32:46Z`
- **Target Systems:** Host Processing Workstations (Linux x86_64: `lib/libdpcm.so` is a Linux x86-64 build)
- **Primary Modules:** Ingestion, Triad De-Enrollment, and Bayer RAW12 Processing
- **DPCM Accelerator SHA-256:** `24002972fce706dcab41f403c260cc403b133b8aec2e3af5223e9285bcba4395`
- **Works with:** the image files of RP2W r217 (with KB2040 r453)
- **Tester notes:** [`../RELEASE_261127.md`](../RELEASE_261127.md)

### Summary of Changes (since r4)
- Images from this release: the photo time with its milliseconds; GPS tags only on frames with a GNSS fix (frames
  without one carry none and are counted at the end of the run).
- One crop for the whole run, all three cameras: every image has the same size (4056 x 3028 at 1/1000 s, 4056 x 2956
  when a frame was exposed at 1/500 s); the run prints the crop and the frame that set it.
- ODM reads the right focal ratio (0.827; before: its 0.85 fallback).
- A frame without the sensor data the crop and the photo time need is refused, not guessed at; the run then ends with
  exit status 1 and `pipeline_run.json` lists the frame and the reason. `tricam_ingest.py` keeps sorties apart.
- The offload wizard's "run the pipeline now" works from any directory.
- The offload says so, and ends with exit status 1, when it leaves anything on a card (for example two missions in one
  sortie folder): do not wipe that card; `de_enroll_triad.py --mission <full UUID>` offloads the one left behind.
- Images of the previous firmware (RP2W r99 and earlier) carry a photo time that can be wrong by up to 1 s and a wrong
  GPS week; they are not corrected.
- Linux x86-64 only.

## Release r4 (Current Production)

- **Release Tag:** `r4`
- **Git Commit:** `fa96577`
- **Build Timestamp:** `2026-11-15T00:28:19Z`
- **Target Systems:** Host Processing Workstations (Linux x86_64, macOS, Windows)
- **Primary Modules:** Ingestion, Triad De-Enrollment, and Bayer RAW12 Processing
- **DPCM Accelerator SHA-256:** `24002972fce706dcab41f403c260cc403b133b8aec2e3af5223e9285bcba4395`

### Summary of Changes
- feat: read the Tri-Cam test release's image files (RP2W r86, header v2)
- feat: triad manifest gate, schema-2 offload receipts, data-protection spec (pending work)
- feat: add automated release enrollment pipeline
- feat: initialize GCC X500 Tri-Cam Image Pipeline repository

## Release r2 (Current Production)

- **Release Tag:** `r2`
- **Git Commit:** `81ed2ea`
- **Build Timestamp:** `2026-11-03T23:30:19Z`
- **Target Systems:** Host Processing Workstations (Linux x86_64, macOS, Windows)
- **Primary Modules:** Ingestion, Triad De-Enrollment, and Bayer RAW12 Processing
- **DPCM Accelerator SHA-256:** `24002972fce706dcab41f403c260cc403b133b8aec2e3af5223e9285bcba4395`

### Summary of Changes
- feat: add automated release enrollment pipeline
- feat: initialize GCC X500 Tri-Cam Image Pipeline repository

## Release r1 (Current Production)

- **Release Tag:** `r1`
- **Git Commit:** `d880488`
- **Build Timestamp:** `2026-11-03T23:28:41Z`
- **Target Systems:** Host Processing Workstations (Linux x86_64, macOS, Windows)
- **Primary Modules:** Ingestion, Triad De-Enrollment, and Bayer RAW12 Processing
- **Binary Components:** Pre-compiled `libdpcm.so` (Linux x86_64 C accelerator)
- **DPCM Accelerator SHA-256:** `24002972fce706dcab41f403c260cc403b133b8aec2e3af5223e9285bcba4395`

---

### Key Operational Capabilities

#### 1. Multi-SD Card Triad De-Enrollment (`de_enroll_triad.py`)
- Purpose-built for the "Bin of Cards" operational model where three MicroSD cards (`Nadir`, `ObliqueRt`, `ObliqueFwd`) are offloaded one by one on the workstation.
- Features:
  - Automatically identifies camera role (`Nadir`, `ObliqueRt`, `ObliqueFwd`) and card CID from `.byr` file headers.
  - Copies and validates raw imagery into a unified, sortie-indexed project folder (`SORTIE_YYYYMMDD_HHMMSS/`).
  - Maintains `triad_manifest.json` tracking ingested cards, total files, and any missing channels.
  - Interactive wizard mode (`--wizard`) guides operators through card swaps with automatic partition detection and safe unmounting.

#### 2. Synchronized Ingestion & Harmonization (`tricam_ingest.py`)
- Traverses multi-node raw directories and groups captures into synchronized triplets by master sequence index (`seq`).
- Detects orphaned frames or timing skew across channels.
- Provides unified one-step pipeline invocation to batch-convert full airframe datasets.

#### 3. Master Bayer RAW12 Pipeline (`byr_pipeline.py`)
- Converts raw `.byr` containers (4 KB hardware metadata header + 18.5 MB packed RAW12) into standard, photogrammetry-ready deliverables:
  - **Adobe DNG RAW v1.4:** Standard 16-bit DNG files with full EXIF, camera geometry, GPS coordinates, shutter speeds, and ISO metadata embedded directly. Compatible with Pix4D, Agisoft Metashape, RealityCapture, and OpenDroneMap.
  - **High-Resolution JPEGs:** Converted with tunable quality, camera or auto white balance, contrast lifting, and optional wavelet denoising.
- Multi-process parallel worker pool scales linearly across all workstation CPU cores.

#### 4. Hardware-Accelerated DPCM Decompression (`libdpcm.so`)
- Bundles a high-speed C shared library (`lib/libdpcm.so`) for Rice-encoded DPCM decompression, eliminating Python runtime overhead during large survey dataset conversions.

---

### Host Setup & Requirements

1. Install Python package dependencies:
   ```bash
   pip install -r image_pipeline/requirements.txt
   ```

2. Verify pipeline execution:
   ```bash
   python3 image_pipeline/tools/de_enroll_triad.py --help
   python3 image_pipeline/tools/byr_pipeline.py --help
   ```
