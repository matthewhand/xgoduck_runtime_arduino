# Duck Lab: browser simulation and live view

Open **Duck Lab** from the runtime's navigation, or visit
`http://<board-ip>:9527/simulate.html`. It opens **Motion Studio** and cycles through seven recorded motions.
Use the timeline below the Duck to pause, scrub or change speed. On phones,
expand **Simulation controls** to switch modes. Open **More** for batches,
trial comparison and camera replay. Use `?lab=1` to start in Pose.

Choose **Build & Test** for the
stock V5 print set, board tools, and the recorded stock walk and four get-ups.
The stock replays run without a connected board. **Run live simulation** opens
the interactive walking simulation on the UNO Q.

Tick the stock checklist after checking servo mapping, IMU orientation,
walking and getting back up. The two V1.1 slide-in backpack fit-test plates
and their rail and cable-clearance checks are under **Optional slide-in
backpack fit tests**. Duck Lab saves checked timestamps and the installed
release in this browser. The live servo count and IMU status are available
alongside the stock checklist.

**Bench diagnostics** reports controller feedback, torque, exact detected and
missing servo IDs, voltage feedback, and IMU initialization counters. Sensor
vectors and tilt require fresh feedback and an online IMU. Export a JSON
snapshot before changing the bench setup, then open it with **Compare saved
snapshot** to see its readings beside live telemetry. The comparison stays in
the browser and the page only reads from the controller. Bench diagnostics lists
servos with assigned stock IDs. To find a loose servo with a different ID, use
**Servo setup → Scan all IDs** with only that servo on the bus.

After a live simulation, choose **Export trial** in the simulation or **Export
last trial** on Build & Test. The JSON file includes the run ID and release,
board CPU and GPU samples, simulation misses, the change in the board's Linux
missed-slot counter, and recovery times when there was a fall or a push. It also
includes the browser's current physical checklist. The UNO Q retains the most
recent finished trial, including a trial stopped early. Missing measurements
are `null`.

For the real Duck, open **Physical trial** from Build & Test. The recorder
requires all 15 servos, fresh IMU feedback, and torque off at the start. Select
**Start capture**, then use **Walk / get up** from Control. Use **Torque off**
to release the motors. The capture ends when the armed stock policy ends,
when you save it, or at 60 seconds. The recorder samples telemetry on the UNO Q
while the browser may disconnect. The physical and simulation reports are
retained separately and can be exported from Build & Test. Export the physical
walk before starting the get-up capture, then export the get-up as a second file.

The comparison labels the outcome of each saved stock trial. Stopped or interrupted
trials show the measurements captured before they ended. Trial duration covers
simulation time on the simulation side and wall time from the start of capture
on the physical side. Peak board loads and missed Linux slots appear beside
the time from the first recorded fall to the return to walking. A dash means
that interval was unavailable, even if a later recovery completed.
Verify standing and walking in the physical checklist. The physical report
uses controller phase timestamps and does not measure translation.
Changing **Heading hold** during recovery keeps the capture running. Physical
timing starts at the first torque-enabled observation of the recovery pose.
If that observation is missing, the interval is unavailable.

Use **Experimental** in the footer to reach the full simulation workspace,
attachments, docking, and vision studies. Existing mode links such as
`simulate.html?dock=1`, `simulate.html?mods=1` and `simulate.html?demo=1`
still open their corresponding views. To open the original Pose workspace
directly, use `simulate.html?lab=1`.

On the UNO Q Wi-Fi deployment, `/experiments` serves the working simulator
and its assets. The root simulator and companion page URLs forward to that
same copy, including their query parameters and fragment. The legacy root
`/simulate.html?demo=1` bookmark keeps its older pond demo on boards with that
installation; open the Experimental page for the current Demo circuit.

## Deploy Build & Test over Wi-Fi

The [Duck Lab checks](../.github/workflows/duck-lab.yml) exercise the offline
release. Run `python -B tools/check-release-package.py` to test package
installation and rollback against a local fixture. Physical qualification
requires observing the assembled Duck walk and get up and saving both trials.

Run the following from a checkout with the release committed. The board must
already run the XGO Duck app and have the Duck Lab experiments installed. Use
its saved SSH alias with the host key pinned. Set `--address` to its current Wi-Fi
address when the alias points to an older address.

```sh
python tools/check-build-plates.py assets/sim
node tools/check-browser-sim.mjs
python tools/deploy-duck-lab.py --ref HEAD --host uno-q-duck --address <board-ip>
```

Use `--output build-test-release.zip` to keep the staged bundle. The deployment
checks file hashes and merges the board-tool changes with the installed Python
files using the release's parent as the base. If the backend changes span more
than one commit, pass the commit before those changes as `--base`. A merge
conflict stops the deployment before installation. The installed commit and
hashes are available at `/experiments/build-test-release.json`. The command also
prints the board-side backup directory and identifies any changed Python files.

If Python files changed, confirm torque is already off and no simulation is
running before restarting the XGO Duck app. Check the Build & Test page, both
3MF downloads, the stock replay, and live board status after the restart.

To restore the previous release, use SSH to run the installer saved next to
the reported `backup` directory on the board:

```sh
flock -n "$HOME/.duck-lab-deploy/build-test.lock" python3 -B <release-dir>/install.py --restore <release-dir>/backup
```

Restart the app again if the rollback restored Python files.

For WebGPU, use a browser with WebGPU support and a secure origin. The USB
forward is a convenient localhost origin:

```sh
adb forward tcp:19527 tcp:9527
```

Open `http://127.0.0.1:19527/simulate.html` on that PC. Recreate the forward after
reconnecting USB. Plain HTTP at the board's Wi-Fi address uses the WebGL 2
fallback. The renderer badge reports the backend actually initialized.

## Triple M Manufacturing

Open **Experimental → Triple M Manufacturing** for the published batch and
its failure loop. The three selectors cover physics modifiers, movements,
and modifications. Get-up trials start on each of four sides. Walking and
skating receive either a left or right lateral velocity impulse at 2 s.
Skate jams lock one front wheel at its current angle for the chosen interval.
The optional expression cases run head dance, polite bow, and flamingo.

The **Scenario presets** run multiple phases in one simulation. The wheel-jam
preset compares normal skating, jam and release, and an experimental braking
response for each front wheel and selected build. It waits until the target
wheel is loaded and the Duck is moving. A lane breach still fails
qualification when the Duck later returns to the lane. The braking response
uses the simulator's exact jam onset and position feedback. It needs a
qualified detection signal before it can be used on hardware.

The walking preset applies a fixed 12 N shove for 120 ms after establishing
steps, then records the fall, get-up and resumed walking. It checks recovery
time from the fall, signed forward travel in the resumed heading, and
alternating footfalls. Use **Loop incident** or **Next failure** to review
an event and switch builds to compare the same scenario.

The first batch compares stock with the nominal 30.18 g charging-backpack
estimate. The backpack is a rigid contact envelope at the estimated centre
of mass. The locomotion cases use the shipped policies and flat ground.
Walking and skating check a ±15 cm lane. Get-up checks upright walking
within eight seconds and at least 0.75 m of movement after recovery.
These are simulated screens with simplified actuators.

On a PC with the simulation dependencies installed, run
`python -B tools/triple-m.py --serve --jobs 4`, then use **Open PC runner**.
The runner listens on that PC's loopback address. Run plans can also be
downloaded from the panel and passed to `tools/triple-m.py --options`.
For the Microduck expressions, use the same pinned ONNX files as the Motion
Library and save them in `.cache`. If an optional model is missing, the rest
of the batch can still run. The UNO Q hosts the published report.

The cache stores whole case results, including failures, keyed by the
effective geometry and mass, applicable physics inputs, model and policy
files, simulation code, and engine versions. Workers verify the exact model
bytes they load. Changing jam duration reuses trials that do not use jam
timing, such as walking. A backpack-only mass change reuses the stock cases.

Each run has a batch ID. The PC runner saves cases as they finish under
`.cache/triple-m/batches`, and case replay links keep pointing to that batch
as newer runs finish. **Retry unfinished cases** reruns pending cases or
execution errors with the original plan and inputs. Results from completed
simulation trials are kept, including trials that failed a physics check.

To spread a batch across PCs, export the plan from Duck Lab, then create one
manifest and copy it to each worker PC. The PCs need matching simulation code,
policies, runtime versions, OS, and architecture. In this example the first PC
runs partition 1 and the second PC runs partition 2.

```sh
python -B tools/triple_m_shards.py plan --options plan.json --shards 2 --out batch.json
python -B tools/triple_m_shards.py run batch.json 1 --out part-1.json
python -B tools/triple_m_shards.py run batch.json 2 --out part-2.json
python -B tools/triple_m_shards.py merge batch.json part-1.json part-2.json --out report.json
```

Copy the part files back to the PC doing the merge. The merge requires every
partition exactly once. A simulation failure is recorded in the report. If
a worker records an execution error, rerun its partition with the same cache
and merge again. Cases already completed on that worker can be reused. This
workflow runs the existing CPU simulator on each PC.

Add `--publish` to the merge command to save the result in the local runner's
batch store. Start the runner with `--serve` and open the batch link printed
by the merge. Use the same `--cache` directory for both commands if you
override the default.

## Motion library

Open **Motions** or `simulate.html?motions=1` to loop the forward roll,
sit and stand, ground reach, and both foot kicks from the shipped XGO
policies. The browser plays recorded MuJoCo poses and ball motion. Ground
reach brings the head to the floor in the fixed-jaw model. The sit clip
gives the rise two seconds before returning to the idle policy. Kicks use
a 70 mm, 15 g simulated ball starting 100 mm forward and 42 mm off centre.

The same library includes a polite bow and a brief one-foot balance from
Microduck community policies tested on the simulated XGO body. These
clips use each policy's published command pattern and home angles, then
hand back to the XGO walking policy at idle. They are single simulation
trials with the simplified position actuator model. **More Microduck
projects** links to the original browser simulator, training tasks, Arena,
and other community work.

Run `python tools/record-xgo-motions.py --community-dir PATH --recording assets/sim/motion-recording.json`
with MuJoCo, NumPy and ONNX Runtime. Save the pinned [bow model](https://huggingface.co/GinDuck/microduck-polite-bow/tree/6dd2ad21ef9a105945c0af826f68f9d62b0a6415)
as `microduck-polite-bow.onnx` and the [flamingo model](https://huggingface.co/RemiFabre/microduck-flamingo-cycle/tree/a69e4f6103a70e355983eb5d4e919da76778a40f)
as `microduck-flamingo-cycle.onnx` in `PATH`. The recorder checks their
SHA-256 digests before loading them. Both community models declare
Apache-2.0. The deployed library includes the replays and source links.

## Roller skates and exploded views

Open **Skates** or add `?skates=1` to try the upstream roller MJCF with four
passive wheels. **Flat speed trials** loops the fastest clean run from the
flat-floor sweep. Choose **Previous passive push** to compare the old demo.
**Terrain speed trials** cycles through the winning runs on 450 and 600 mm
tiles, carpet, and 3° grades and cross slopes. Open **Simulation controls**
to choose a surface, switch off **Cycle surfaces**, or download the results.
**Passive roll** holds the skate stance with browser position actuators and
gives the Duck an initial push on the selected surface. **Explode wheels**
pauses the simulation and separates the four wheels along their axles. Drag
to orbit and use **Assemble wheels** or **Play** to put them back.

The Demo circuit replays the roller policy sprint each lap. The sprint uses
the shipped `xgoduck_roller.onnx` from rest and lane steering based on the
simulated position and heading. Its recorded joint and wheel motion plays
in the browser. The separate walking and beacon trials still use the UNO Q
worker.

Run `python tools/check-skate-speed.py --recording assets/sim/skate-speed-recording.json`
with MuJoCo, NumPy and ONNX Runtime to reproduce the sweep. The script tests
six command profiles at seven forward settings up to the controller’s
0.40 m/s command limit. Each profile and speed combination gets nine runs
using three friction coefficients and three starting headings. A clean run
stays upright within 15 cm of the lane centre for six seconds, with wheel
contact only. The fastest candidate is the one with the highest median
average forward speed among settings that pass all nine runs.

Add `--terrain` and record to `assets/sim/skate-terrain-recording.json` to
repeat the sweep on all seven terrain cases. The tiles use 5 mm gaps and
3 mm recesses. Carpet uses compliant ground contact and passive axle drag.
Slope starts align the Duck to the floor with zero velocity and grade
relative height checks. All runs measure forward distance on the same
horizontal lane axis. For each winning setting, the replay uses the clean
run closest to 0.75 friction and a straight starting heading. The report
includes the full sweep and the winner’s reference replay for each surface.

The skate controls include 450 mm and 600 mm tiles with 5 mm recessed grout,
a carpet approximation with added axle drag, and 6 mm and 12 mm thresholds.
**Run tow test** compares a rigid mouth mount with a low chassis hitch.
Both use an elastic simulated line and a 1.5 N breakaway threshold.
That value is a simulation setting. The model has no actuated jaw and
cannot establish the grip strength of an actual print.

This browser view uses the upstream roller model without actuator backlash.
For training, use Luwu's full mjlab model with BAM and use
`Mjlab-Velocity-Swizzle-XgoDuck` for skating and
`Mjlab-RollerStandUp-Flat-XgoDuck` for recovery. The registration and asset
source are pinned in [Luwu's RL repository](https://github.com/LuwuDynamics/xgoduck_rl/blob/a4c78aacd5eaa724cf246fe12d24bfe1e837fa50/src/mjlab_microduck/tasks/__init__.py).
Check wheel and floor friction, rolling resistance, installed mass, and
recovery from falls on both sides when adapting the tasks. Keep the four
wheel joints passive and outside the 14 servo action channels.
For a sideways obstacle step, train against varied threshold heights, approach
angles and friction. Check wheel clearance, stable landing, and resuming a
forward roll on terrain and positions excluded from training.

In **Hardware**, **Explode** separates the shroud, blue expansion board and
UNO Q so you can see the display cut-outs and where the boards mate.

## Optional Wi-Fi reboot page

After installation, bookmark `http://<board-wifi-ip>:9528/`. Open that address
directly over Wi-Fi and click **Confirm reboot**. A successful request schedules
a full UNO Q restart in about five seconds. Stop any active trial and turn motor
torque off first. If the Wi-Fi address changes after reboot, look up the board's
current address before reopening Duck Lab.

This is an unauthenticated development tool. **Any client that can reach port
9528 can trigger a reboot.** Use it only on a trusted network and do not expose
it outside that network. The page requires a same-origin POST, with a short
confirmation body and a cooldown for repeated requests. The host service binds
to `wlan0`, follows DHCP address changes, and runs separately from App Lab and
USB. It requires Python 3 and a systemd version with scheduled reboot support
(`systemctl --help` should list `--when`).

To opt in, run these commands from the checkout on the UNO Q Linux host:

```sh
sudo visudo -f /etc/sudoers.d/xgo-wifi-reboot
```

Add this one rule, with no wildcard arguments:

```sudoers
arduino ALL=(root) NOPASSWD: /usr/bin/systemctl --when=+5s reboot
```

Then install the unprivileged service and its script:

```sh
sudo install -D -o root -g root -m 0644 tools/wifi-reboot.py /usr/local/lib/xgo-duck/wifi-reboot.py
sudo install -o root -g root -m 0644 tools/xgo-wifi-reboot.service /etc/systemd/system/xgo-wifi-reboot.service
sudo systemctl daemon-reload
sudo systemctl enable --now xgo-wifi-reboot.service
```

To check the installation without rebooting, open the confirmation page without
submitting it. From the `arduino` account, run `sudo -n -l` and look for
`NOPASSWD: /usr/bin/systemctl --when\=+5s reboot` in the output. The backslash
is how sudo displays the equals sign. Check
`journalctl -u xgo-wifi-reboot.service` if the page is unavailable.
If USB or App Lab is down but SSH is still reachable, an interactive
`sudo systemctl reboot` over SSH remains an alternative.

To remove the POC, disable and stop `xgo-wifi-reboot.service`, remove the unit,
script, and `/etc/sudoers.d/xgo-wifi-reboot`, then run
`sudo systemctl daemon-reload`.

## Where the work runs

The UNO Q serves the page, CAD assets and telemetry. The viewing device runs
Three.js graphics on its GPU and the Physics playground on its CPU.
**Walking policy** instead runs both ONNX and MuJoCo on the UNO Q CPU and
streams poses to the viewer. Browser graphics do not load the UNO Q Adreno.
The **Board CPU** and **Board GPU** readings describe the UNO Q. The render FPS
and physics clock describe the viewing device. **Missed Linux slots** counts
board scheduling misses since app start, so it can be compared across a trial.

Browser dependencies are vendored locally: Three.js 0.187.0, official MuJoCo 3.12.0
WASM, and the XGO Duck model from LuwuDynamics/xgoduck_rl commit
`fa621fc77ad9a05d69da13270e86118bdd3603fe`. The runtime bundle is approximately
19 MB. The first page load downloads and compiles WASM. Native MuJoCo is an
optional dependency used only by Walking policy.

## Workspaces

| Mode | Behavior |
| --- | --- |
| Pose | Edit 14 joints within CAD limits; select parts in 3D; load upstream Stand/Sit/Fold poses; save and load local JSON poses. |
| Step cycle | A labelled procedural joint animation in Pose mode. It previews articulation without physics or a trained walking policy. |
| Physics → Walking policy | The default controller in Physics runs the shipped `xgoduck_walk.onnx` against the upstream walking scene on the UNO Q. Choose a forward speed and turn rate, then start a trial of up to 20 seconds. The camera follows the simulated Duck. |
| Physics → Playground | A free-body MuJoCo simulation in the browser. Drop, nudge, pause or step by 20 ms. Adjust gravity, floor friction and playback speed. |
| Explore | Pick a passage and start a beacon hunt. The simulated Duck maps nearby obstacles, chooses where to walk, and reveals the beacon when its range scan hits it. |
| Live Duck | Poll `/api/status` and display commanded targets or measured angles. No motor commands are sent. Targets and partial/unavailable measurements use a translucent model. |
| Demo | Automatically cycle through the pose presets, step preview, drop test, walking and get-up, beacon hunt, and live telemetry. |

Drag the canvas to orbit and scroll to zoom. Collision hulls and joint axes can
be overlaid. Space toggles playback when the canvas has focus. Pose JSON files
are processed locally; invalid schemas, non-finite angles, missing joints and
out-of-range targets are rejected before changing the pose.

In Live Duck, missing measured joints show a dash. Feedback older than 250 ms
is not applied. After a lost connection, the last pose freezes and numerical
readings become unavailable; fresh packets resume the view. IMU gravity supplies
roll and pitch only when the IMU is available. Yaw and world translation are not
measured, and the live model remains anchored in this view.

## Demo circuit

For a hands-free loop, select **Demo** or open `simulate.html?demo=1`.
The walk demonstrates Poke, Nudge, and Bash. The beacon hunt alternates
north and south passages on successive laps. The policy views retain the
board load graph and both missed-slot counters. Keep the tab visible to see
every scene and leave the hardware in **Shadow** or **Off**. **Stop demo** or
another workspace ends the loop and asks the UNO Q to stop its current demo
trial. Closing the page also ends the loop. Each rollout has a time limit.

## Running a walking trial

Open **Physics** with **Walking policy** selected. Leave the hardware runtime
in **Shadow** or **Off**, pick a command and select **Run 20 s**. The simulation
worker runs at lower priority in a separate process, with one ONNX CPU thread.
It never calls the motor or MCU APIs.
**Stop** ends the worker and keeps the last pose. A walking trial runs until
the time limit, including any time spent getting up.

Use **Poke**, **Nudge**, or **Bash** during a walking trial to add a sideways
velocity impulse of 0.12, 0.30, or 0.80 m/s to the simulated trunk. Bash can
knock the Duck over. After a sustained fall, the simulation holds the recovery
pose, runs the shipped `xgoduck_getup.onnx`, and resumes the original walking
command once the trunk is upright. The panel reports the phase, peak tilt and
recovery time. Use Bash early enough to watch the Duck resume walking before
the 20-second limit. Outcomes depend on the command and phase of the stride.
Pushes only affect the walking simulation.

The board load graph shows total Linux CPU, the busiest core, and the Adreno
GPU. A dash means that a reading is unavailable. **Missed sim slots** counts
expired 20 ms releases that the simulation skips to keep pace with wall time.
**Missed Duck slots** is the separate change in the hardware runtime's Linux
missed-slot counter during the trial, including worker startup. **Slot work
p95** is the 95th percentile over the latest five seconds of ONNX and physics
work. **ONNX average** covers the inference portion alone. The hardware's own
control loop retains its existing settings.

To enable this mode on a new UNO Q, first start the app normally, then run
this in an UNO Q Linux shell. Replace the container name if the app directory
is named differently.

```sh
docker exec xgo-duck-main-1 uv pip install \
  --target /app/.cache/walk-sim-deps --python /app/.cache/.venv/bin/python \
  --no-deps mujoco==3.12.0 absl-py etils glfw PyOpenGL fsspec \
  importlib-resources typing-extensions zipp
```

The app already includes NumPy and ONNX Runtime. Reload Duck Lab after the
installation. Other Lab modes work without the optional package.

**Explore** uses the same walking worker and timing counters. It builds an
occupancy grid from a short-range 360° simulated rangefinder and uses simulated
position and heading to place those readings. The route planner seeks the
edge of the observed space and uses the shipped ONNX policy to walk there.
The 3D view shows the arena, while the range map shows the cells seen so far,
the route taken, and the beacon once detected. A search stops on detection,
a fall, or after 60 seconds.

## Model fidelity

The MJCF has 14 simulated joints. Runtime motor IDs 10–14 and 20–24 map to the
legs; 30–33 map to neck/head. Mouth motor 34 has no joint in the upstream model.
The runtime motor order differs from the MJCF chain order; mapping is by name
and explicit motor ID, not array position.

The physics playground does not run an ONNX walking or balance policy. Falling
without a controller is expected. **Hold joint targets** enables the upstream
model's companion PD actuators; training uses BAM actuator models, which are
not implemented here. Servo delay, electrical behavior, calibration and
sim-to-real agreement remain unvalidated. This is a physics/inspection sandbox,
not an equivalent of the training environment.

The walking trial uses each exported policy's home pose, raw actions and
action scale, with four 5 ms MuJoCo steps per 20 ms policy slot. It builds on
the pinned upstream `scene_walk.xml` and its approximate position actuators.
Physics walking trials enable floor contact on the CAD links and head-to-trunk
contact for get-up. The walking and get-up models are warmed before the clock
starts. The recovery state machine shares the runtime's fall and stand timers.
Results describe the simulated Duck with approximate servo dynamics.

## Reproduction and checks

```sh
python3 tools/prepare-browser-sim.py
node tools/check-browser-sim.mjs
```

The preparation tool verifies npm archive integrity and pinned Git blob hashes.
`assets/sim/vendor-lock.json` records the dependency/model payload checksums;
`.gitattributes` preserves those exact bytes on Windows and Linux. Licenses and
attribution are in `assets/sim/NOTICE.txt` and the bundled license files.

The Node checks load the actual WASM/MJCF, validate meshes and motor mapping,
exercise zero gravity, free fall and floor contacts, reject invalid pose files,
and check missing/stale feedback and IMU attitude. They require Node.js, but
the deployed browser application does not.

With native MuJoCo installed, run `python -B tools/check-walk-sim.py` using the
app's Python and dependency path. This checks the full 20-second straight-ahead
trial with the shipped ONNX file, forward travel, bilateral foot contacts, and
trunk height throughout the run. It also checks balance after Poke and Nudge,
and verifies that Bash causes a fall, the get-up policy runs, and both feet
resume stepping afterwards.

Browser checks on 7 November 2026 confirmed WebGPU at approximately 60 fps on
localhost, the WebGL 2 path over Wi-Fi HTTP, joint editing, the Sit preset,
procedural stepping, physics drop/pause/single-step, overlays, live missing-motor
indicators, and local pose import/export. UNO Q feedback remained approximately
100 Hz with torque disabled. Rendering speed is a local observation, not a
guarantee for other devices.

A controlled USB transport interruption confirmed that the live model freezes,
joint/GPU readings become unavailable, and fresh telemetry resumes when the
forward is restored. The loaded 3D scene kept rendering during the interruption.

References: [Three.js WebGPURenderer](https://threejs.org/docs/pages/WebGPURenderer.html),
[MuJoCo JavaScript bindings](https://github.com/google-deepmind/mujoco/tree/3.12.0/wasm),
[Luwu XGO Duck model](https://github.com/LuwuDynamics/xgoduck_rl/tree/fa621fc77ad9a05d69da13270e86118bdd3603fe/src/mjlab_microduck/robot/xgoduck).

## Grove camera comparison

Open [Camera replay](../assets/camera-replay.html) in Duck Lab. In desktop Chrome or Edge on HTTPS or localhost, connect the Grove Vision AI V2 to that computer by USB data cable. Choose **Connect Grove**, select the camera's serial port, then choose **Record up to 20 s**. Capture uses the camera's existing SSCMA firmware and stops after 60 frames or at the time limit. Frames are timestamped on receipt. [Seeed SSCMA sensor sampling protocol](https://github.com/Seeed-Studio/SSCMA-Micro/blob/main/docs/protocol/at-protocol-en_US.md#sample-data-from-current-sensor)

You can also open a Duck Lab JSON recording, up to 60 JPEG or PNG stills, or one browser-decodable video. Video analysis samples up to 60 frames from the clip. Footage and labels stay in the browser unless you save the recording or export the results.

Both detectors run on each selected frame. The MLP sees an aspect-preserving 96 × 72 view and verifies the printed ID using camera detail if needed. The CAD fit scans for known markers and projects a dock box using the print geometry. Both use frame detail capped at 768 px on the long edge. In the comparison view, label visible docks and absent docks. Add a box to count a detection as correctly localized when its intersection-over-union is at least 0.50. The totals exclude unlabelled frames. The review filter can jump through disagreements, misses, incorrect boxes and false alarms. **Load synthetic example** exercises the comparison using the lab's generated imagery.

**Loop MLP misses** plays the labelled synthetic frames rejected by the MLP and shows its score, rejection stage and proposed box. The fallback accepts the first verified MLP result and uses the CAD result when the MLP rejects the frame. Accepted MLP boxes can still be inaccurate. The standalone CAD column shows how the geometric fit performed on those frames.

Run `python -B tools/check-dock-marker.py` for the original synthetic sweep and add `--seed 762400` for the repeat sweep. Each has 48 frames per condition. At 50% box overlap, the fallback correctly localized 42/48 and 40/48 fully marked docks, compared with 40/48 and 35/48 for the MLP with camera detail. CAD alone localized 48/48 in both runs. The fallback accepted 0/96 look-alikes across the two runs. The browser loop uses JPEG frames resized from the detail atlas. The sweep uses the generator's native low-resolution RGB view plus the high-resolution sensor frame.

**Loop wrong boxes** plays the paired results for the 14 fully marked cases where MLP-first accepted a box with less than 50% overlap. CAD-first takes the CAD box when a verified fit is available and uses the verified MLP result on a CAD rejection. Across both sweeps, CAD-first localized 96/96 fully marked and 73/96 partly obscured docks. It accepted 0/96 look-alikes. The loop draws the original run's box coordinates over JPEG previews of the same frames. Regenerate the replay with `python -B tools/check-dock-marker.py --also-seed 762400 --export-order-loop assets/sim/dock-order-replay.json`.

**Loop occlusion misses** compares CAD-first with a second marker scan on the 23 partly obscured docks it missed. The second scan runs when both original detectors reject the frame. It tries darker segmentation thresholds and allows seven white-border samples to fail the contrast check. It still checks at least 15 of 16 ink-ring samples, all nine exact payload bits, and the CAD fit. It improved partial-occlusion localization from 73/96 to 76/96 in the two original sweeps and from 41/48 to 42/48 on seed 913100. Both versions accepted 0/144 look-alikes across the three sweeps. Regenerate the loop with `python -B tools/check-dock-marker.py --also-seed 762400 --export-occlusion-loop assets/sim/dock-occlusion-replay.json`.
