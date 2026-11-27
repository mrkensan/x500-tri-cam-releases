# Arming Blocked by the Tri-Cam, and the Arming Override

Arming is blocked while the Tri-Cam is not ready, with or without a plan: a camera channel not ready, no GNSS time
yet, no landed state from the flight controller, or the Tri-Cam retired after a flight (this release: KB2040 r453).

---

## 1. If arming is refused: "Tri-Cam: not ready: ..."

A channel is not ready when its node does not answer (no SD card, halted, offline), its camera is missing or delivers
no images, its card is unusable (SD error or too slow, not mounted, filesystem error), it has not taken the Tri-Cam's
time, or it did not take the exposure. QGroundControl shows `PreArm: Tri-Cam: not ready: OblqRt ...`, and the Tri-Cam
says why every 8 s, for example `Tri-Cam: blocked: OblqRt off,Nadir cam` (`off`: no node; `cam`: no camera or no
images; `SD`: storage; `clk`: the camera has not taken the time; `exp`: the exposure not applied).

The other blocks: `PreArm: Tri-Cam: not ready: no GNSS time` until the Tri-Cam has GNSS time (check the receiver and
its antenna), and `Tri-Cam: blocked: no landed state` while the flight controller reports no landed state. After a
flight the Tri-Cam is retired (solid blue) until it is power-cycled or a plan is uploaded.

Fix it on the ground: insert the cards, reseat the camera or the card, wait for GNSS time.

A plan with a problem is refused differently: `PreArm: Tri-Cam: PLAN ERROR (...) item N`. Check plans before uploading
with the plan development kit ([`plan_development/`](../plan_development/)).

---

## 2. To fly anyway, deliberately: the arming override

Send `TC_ARM_OVERRIDE` (command 31033 to component 100, p1 = 6283) from the ground station. It allows the next arming
only, and the arming is recorded as `Tri-Cam: Arming Override (<cause>)`, the first cause: `no GNSS time`, `no landed
state` or the cameras not ready. The flight will not have all its images; **without GNSS time it takes none**. Retired
after a flight, the override gives a flight with the payload off (`Tri-Cam: armed with payload off (free flight)`).
p1 = 0 cancels a pending override.

With QGroundControl, [`TriCamActions.json`](TriCamActions.json) makes both a Fly View action:

1. Copy `docs/TriCamActions.json` into the `MavlinkActions` folder of QGroundControl's save location (on Linux
   `~/Documents/QGroundControl/MavlinkActions`).
2. Select it under Application Settings (Fly View, custom actions).
3. In the Fly View's Action menu: "Tri-Cam: allow arming without cameras" (with its confirmation slider), or
   "Tri-Cam: cancel the arming override".
