# Tri-Cam release 2026-11-27 (`Release_261127`): tester notes

Published 2026-11-27 in the releases repository; `latest` points to it. It replaces the test release of 2026-11-14
(KB2040 r201 + RP2W r99, [its notes](TEST_RELEASE_2026-11-14.md)). Read this page before installing: much has changed
for the operator.

## What is in it

| Part | Version | Notes |
|---|---|---|
| KB2040 firmware | r453 (`de506c1`; UF2 SHA-256 `0b921894e1c6e42a...`) | `kb2040/releases/r453/` |
| RP2W node overlay | r217 (`5f72dbe`; overlay SHA-256 `7819f88914746c4c...`) | `rp2w/releases/r217/`; one card per camera |
| Plan Loader (flight-controller script) | build 8, CRC `07348524`, 36,480 bytes | carried by the KB2040, which installs it itself |
| Plan tools | [`plan_development/`](plan_development/) | the validator and guide for Plan Loader build 8 |
| Image Pipeline | r20 (`0526f48`) | reads this release's image files; Linux x86-64 only |

The KB2040 and the three cards go together: this KB2040 does not work with older cards, nor older KB2040 firmware
with these cards. Process this release's images with this release's Image Pipeline.

## Installing

**Clone this release into a folder of its own** and keep your previous folder as it is: it is your rollback.

    git clone --branch Release_261127 git@github.com:mrkensan/x500-tri-cam-releases.git Release_261127
    cd Release_261127

(Over HTTPS: `https://github.com/mrkensan/x500-tri-cam-releases.git`.) To skip the base OS download on the first card,
copy the `downloads/` folder of your previous folder into the new one.

1. **Offload the cards first**, with your previous folder's Image Pipeline: preparing a card wipes it.
2. **KB2040:** `sudo python3 kb2040/tools/flash_kb2040.py` (it flashes `kb2040/releases/latest/tri_cam_kb2040.uf2`).
3. **Cards:** for each of the three cards, `sudo ./rp2w/tools/sd-prep.sh /dev/sdX --release latest` (check the device
   with `lsblk` first).
4. **GNSS:** the Tri-Cam needs its GNSS receiver on the carrier's GNSS input (J4), with the antenna's view of the sky
   (see "GNSS time is required" below).
5. **Plan Loader:** nothing to do by hand. With the vehicle disarmed and the autopilot connected, the Tri-Cam checks
   the script on the flight controller and, if it is missing or not build 8, writes it and restarts the flight
   controller once: `Tri-Cam: installing Plan Loader build 8`, `Tri-Cam: Plan Loader installed; restarting FC`, then
   `Tri-Cam: Plan Loader build 8 installed`. It never does this while armed.
6. **Flight controller (ArduPilot 4.7):** do not skip the auxiliary-authorization arming check (`ARMING_SKIPCHK`
   bit 17): it is how the Plan Loader allows or blocks arming.
7. **QGroundControl:** the arming override action is [`docs/TriCamActions.json`](docs/TriCamActions.json), as before
   ([Arming Override Guide](docs/arming_override_guide.md)).

## What changes for you (since KB2040 r201 + RP2W r99)

### GNSS time is required

* The cameras start only once the Tri-Cam has GNSS time. While it waits, the airframe LED steps **red, green, blue**
  (500 ms each) and QGroundControl shows `Tri-Cam: Awaiting GNSS time` (every 30 s); then `Tri-Cam: GNSS time
  acquired`, the LED breathes **amber** while the cameras start, then green (ready). `Tri-Cam: Nodes time locked`
  says that every camera has the time.
* With a receiver that already has its fix this takes seconds; after a cold start of the receiver, a minute or more.
* **Arming is blocked until then:** `PreArm: Tri-Cam: not ready: no GNSS time`. The arming override still allows it
  (`Tri-Cam: Arming Override (no GNSS time)`), but such a flight takes **no images**.
* **A problem with the receiver's data:** `Tri-Cam: No GNSS data` (nothing from the receiver for 3 s) or `Tri-Cam: GNSS
  UART Data Error` (data that cannot be read, for example a wrong baud rate), every 30 s while it lasts, in flight
  too; `Tri-Cam: GNSS data restored` when it ends. Check the receiver, its cable on J4 and its output settings. It
  blocks arming. Once the Tri-Cam has had GNSS time it keeps its time until it restarts: in flight the cameras go on,
  and images taken without a GNSS fix carry no GPS position.

### After the flight the Tri-Cam halts by itself

* **A disarm after a flight** (the aircraft was airborne since arming) starts the halt after a short pause:
  `Tri-Cam: Flight over; halting nodes`, the LED strobes blue; the cameras finish writing, unmount their cards and power
  off; then `Tri-Cam: All Pis Halted - Safe to Eject SD` and **solid blue**: safe to remove power and cards. A disarm on
  the pad without a flight changes nothing.
* **`Tri-Cam: Halt unconfirmed: <cameras>`** (the LED alternates blue and amber): those cameras did not confirm that
  their card was unmounted. Removing power is your decision; such a card may report `card unclean` at its next start.
* **Then the Tri-Cam is retired** until it is power-cycled or a plan is uploaded (an upload restarts it: `Tri-Cam:
  Restarting; waking the nodes`, and the cameras start again). Arming while retired is refused; with the override it
  is a flight with the payload off (`Tri-Cam: armed with payload off (free flight)`).
* **A lost flight-controller link while armed** ends the survey (`Tri-Cam: FC link lost; survey ended`) and starts the
  same halt; the LED alternates red and blue until the halt, then shows solid blue with a short red blink.
* **QGroundControl's Shutdown and Wake commands are gone** (31031 and 31032 are refused): halting and waking are
  automatic. Powering off without the halt leaves the cards marked unclean (below).
* **End before landing:** a plan that starts a survey must End it before its final navigation item (`PreArm: Tri-Cam:
  PLAN ERROR (NO_END)`), so that the cards are synced while still flying: `Tri-Cam: Imagery synced`.
* **Landed state:** the flight controller must report its landed state; without it arming is refused (`Tri-Cam:
  blocked: no landed state`).

### Exposure

* **The limits are 1/500 s and ISO 1000**, in plans and in the ground station's commands (`TC_SET_FIXED_EXPOSURE` and
  `TC_SET_AEC_LIMITS`: shutter 1/500 to 1/36000 s, ISO 100 to 1000). **These limits may still change** with further
  characterization of the sensor.
* **Every camera confirms a new exposure before the next photo:** after a change, a survey Start, a single photo or a
  series waits until each camera shows the new exposure (at most 5 s), so the first image carries it. The previous
  caveat (a single photo within a second of a change could show the old setting) is gone. A survey that has to start
  without every confirmation says `Tri-Cam: Started before settings confirmed`.
* **`Tri-Cam: <camera> exposure not applied`:** that camera did not take the exposure after three tries. On the ground
  it is a warning and the camera is not ready to arm (`blocked: <camera> exp`): power-cycle; after arming it is
  critical: its images may not have the intended exposure.
* **With a plan loaded, the plan's settings fly:** until arming, the ground station's settings commands are refused
  (`Tri-Cam: <Command> refused (PLAN_LOADED)`); after arming, while no survey runs, a setting applies and the Tri-Cam
  warns once (`Tri-Cam: Plan config overridden by GCS`). Without a plan, settings made before arming apply as before.

### Lens cap check

* On the pad (disarmed, cameras running) the Tri-Cam checks every camera for a lens cap at each automatic pad check
  (every 2 s): `Tri-Cam: Check Lens Cap (<camera>)`, the airframe LED strobes **amber**, and that camera's own ACT LED
  **winks three times**; `Tri-Cam: Lens Cap removed (<camera>)` once it is off. A lens cap does not block arming. The
  last check before arming counts: nothing is checked after arming.

### Photos and image files

* **The photo time now has its milliseconds** and the right GPS week; a GPS position is written only for images taken
  with a GNSS fix. Sortie and file names always come from GNSS time.
* **Images from the previous release (r99 and earlier)** carry a photo time that can be wrong by up to 1 s and a wrong
  GPS week. The Image Pipeline cannot tell such files apart and does not correct them: they need a correction before
  photogrammetry.
* **At most 9999 photos per sortie:** after that `Tri-Cam: Max photo count, <n> dropped`; photos are never renumbered.
* **`Tri-Cam: <camera> Missed <n> shots (last #<seq>)`:** that camera missed photos in this sortie (n is the running
  total). Please report it with the sortie.

### Image Pipeline r20

* Images from this release: the photo time with its milliseconds; GPS tags only on frames with a GNSS fix (frames
  without one carry none and are counted at the end of the run).
* One crop for the whole run, all three cameras: every image has the same size (4056 x 3028 at 1/1000 s, 4056 x 2956
  when a frame was exposed at 1/500 s); the run prints the crop and the frame that set it.
* ODM reads the right focal ratio (0.827; before: its 0.85 fallback).
* A frame without the sensor data the crop and the photo time need is refused, not guessed at; the run then ends with
  exit status 1 and `pipeline_run.json` lists the frame and the reason. `tricam_ingest.py` keeps sorties apart.
* The offload wizard's "run the pipeline now" works from any directory.
* The offload says so, and ends with exit status 1, when it leaves anything on a card (for example two missions in one
  sortie folder): do not wipe that card; `de_enroll_triad.py --mission <full UUID>` offloads the one left behind.
* Linux x86-64 only (`libdpcm.so`).

### Plans

* Plan Loader build 8 checks the same rules as the plan tools in [`plan_development/`](plan_development/): validate
  with `python3 plan_development/tricam_plan_check.py validate my.plan` before uploading. Plans need exposures within
  the limits above.
* **For plan generator developers:** what changed since the previous kit (Plan Loader build 5) is listed at the top of
  [`plan_development/README.md`](plan_development/README.md): the exposure and ISO limits (exposure 1 to 72 sensor
  lines, ISO 100 to 1000; they may still change), exposure mode 2 (below), and nothing else in the rules.

### Texts you may see

`<camera>` is OblqRt, Nadir or OblqFw (ObliqueRt, Nadir, ObliqueFwd in some texts).

| Text | What it means | What to do |
|---|---|---|
| `Tri-Cam: <camera> card unclean: refresh w/ sd-prep` | The card was not cleanly unmounted (power removed before the halt) | Offload it, then re-prepare it with `sd-prep.sh` |
| `Tri-Cam: Imagery not mounted (<camera>)` | That camera cannot store images (red LED; not ready to arm) | Power-cycle; if it stays, offload and re-prepare the card |
| `Tri-Cam: SD unusable (<camera>)` | Write errors, or the card writes below 15 MB/s (not ready to arm) | Re-prepare or replace the card |
| `Tri-Cam: SD low capacity (<camera>)` | Fewer than 100 images left on the card | Offload |
| `Tri-Cam: <camera> camera not streaming` | The camera's computer runs but its camera delivers no images (not ready to arm) | Power-cycle; check the camera cable |
| `Tri-Cam: <camera> boot stalled` | The camera's computer started but did not become ready within 2 minutes | Power-cycle; report it if it repeats |
| `Tri-Cam: Mailbox errors (<camera>)`, then `Tri-Cam: Mailbox recovered (<camera>)` | Communication errors with that camera's computer; it keeps working and arming is not affected | Report it if it repeats |
| `Tri-Cam: Firmware differs (<camera>)`, `Tri-Cam: No firmware consensus`, `Tri-Cam: Protocol mismatch (<camera>)` | A card from another release | Re-prepare all three cards from this release |
| `Tri-Cam: <camera> <text>` | That camera's computer reports an error of its own | Report it with the text |

## Known limits of this release

* **A plan's "AEC during the survey"** (exposure mode 2 in a Series word) does not yet switch the cameras to automatic
  exposure: the survey flies the exposure in force. For an exposure learned in flight, use AEC_Cal.
* **Two armings within the same minute** reuse image file names, and the second sortie's images replace the first's.
  Wait a minute between armings when the images matter.
* **Plan Loader install:** if the check fails while the flight controller is still starting, it is retried only after
  the flight controller's next restart.
* **The exposure and ISO limits** may still change with further characterization of the sensor.

## Rolling back

Offload the cards with this release's Image Pipeline first. Then use your previous folder (do not pull it): flash its
KB2040 firmware (`sudo python3 kb2040/tools/flash_kb2040.py` there: r201) and re-prepare all three cards with its
`sd-prep.sh --release latest` (r99); process the images of that release with its Image Pipeline (r4). The KB2040 and
the cards always go back together.
