# V5 Mod Pack

Use **Motion Studio → More → V5 Mod Pack** or **Build & Test → Plan a modular build**. The planner targets the Luwu V5 audio/video Duck with the **V1.1** expansion board. It runs locally in the browser and sends no commands to the Duck. The [hardware field guide](https://github.com/matthewhand/xgoduck_hardware/blob/master/accessories/v5-mod-pack/PRINT.md) is included in every download.

## Choose a build

| Preset | Parts to try first |
| --- | --- |
| Stock | The vendor V1.1 enclosure and stock covers. Use this configuration for the first powered checks. |
| Everyday | Receiver and removable rails, then torso, then the rounded 5.92 mm guard. |
| Raptor | Low scales and a 167 mm curved tail with three passive joints, claw necklace, feather inlays and co-printed teeth. |
| Duckling | Reusable cap and camera fit frame, then a four-colour mini head, camera deck and long side pin. |
| Masquerade | Magnetic mask, beard and co-printed teeth with a steel-target hatch. Display at neutral pitch. |

Drag to orbit or pinch to zoom. **Lift** moves the rear assembly up its installation path. The printed parts are full resolution. The viewer registers reduced meshes to a simulation body. Art is a material preview. Copy the page address to keep your options. The optional local file is never included in that address.

Choose **Review print plan**. The table lists every stock bed, including omitted pieces. **Save checklist** saves the decisions without print files. **Download selected mods** includes the files, quantities and field guide. The separate [complete library](../assets/sim/v5-mod-pack.zip) contains mutually exclusive alternatives. Never print it all.

## Get stock beds with the right omissions

1. Save [Luwu’s V5 project at 71f294b](https://raw.githubusercontent.com/LuwuDynamics/xgoduck_hardware/71f294bdab26a8165b1837bdd7ae1d5ef75745ba/3DManufacturingFormat/xgoduckV5.3mf) unchanged. The planner reads it on your device. Re-saving it in a slicer changes the file.
2. Choose it under **Optional stock 3MF**, then select **Download build + filtered beds**. Extract the archive and read **PRINT-PLAN.md**. The browser retains the selected meshes and rotations. It omits the vendor machine settings, object presets and toolpaths.
3. Start with **00-Stock/bed-4-90A-TPU.3mf**. Import each bed separately, preserve the independent placements, select the Snapmaker U1 and your 0.4 mm nozzles, assign materials and inspect supports before slicing. Use a calibrated 90A profile for the two foot pads and two mouth pads. Stock rigid parts use PLA. Restore the rigid feet’s 5 walls, 25% infill/wall overlap and inner-outer-inner sequence on bed 3.
4. For a modular back, use the two **01-Fit** projects **in order**. Fit both rail cartridges before printing the torso. The first takes the place of bed 6. The second supplies BODY and BATTERY from bed 7. Only the contact selection includes the unpowered contact shell. Reuse existing parts. Skip bed 5 for V1.1.
5. Try small coupons before printing large replacements. Keep each multipart jaw or inlay registered as one object. Follow the insert and clearance notes in **PRINT.md**. Re-slice every project in your own profile, including earlier fit projects with saved toolpaths.

The four-colour Duckling project in a selected build omits the spare cap and faces the compartment upward. Check the USB-C opening for support material before fitting the plug. The older gallery project still includes one. Legacy attachment studies document their own geometry. Use the planner for the current receiver, wide mask, revised deck and co-printed jaw variants.

## Limits of the checks

The planner checks inventory, mutually exclusive options, project structure and nominal CAD fits. A selectable combination has no implied physical or policy qualification. Remove the beard before motion and Duckling before neck movement or recovery. Both can hit the neck or head at some poses. Remove the collar before rolls. The contact shell is an unpowered dry fit. Printed retention, support removal, mass, sensor sight lines, wiring and impact strength need bench checks.

The viewer animates the tail within nominal travel. The printed links have different sections and restoring forces from the earlier physics experiments. The animated pose and older motion results cannot certify walking or get-up with the new mass layout. See the [mechanical checks and source](https://github.com/matthewhand/xgoduck_hardware/tree/master/accessories/v5-mod-pack) and [hardware licensing notes](https://github.com/matthewhand/xgoduck_hardware/blob/master/LICENSING.md).

## Snapmaker Orca checks

The planner ships unsliced U1 projects. Snapmaker Orca 2.4.2 sliced these four at 0.20 mm with a 0.4 mm nozzle and Generic PLA on textured PEI at 60 °C. The estimates include generated supports and purge material. Your settings can change them.

| Project | Material | Time | Check |
| --- | ---: | ---: | --- |
| [Receiver and two rail cartridges](../assets/sim/v5-receiver-rail-fit-u1-242.3mf) | 27.90 g | 1 h 09 min | No support moves in the four T-slots or the two latch pockets |
| [Torso and battery holder](../assets/sim/v5-torso-only-u1-242.3mf) | 34.28 g | 1 h 23 min | Two objects |
| [Torso, holder and contact shell](../assets/sim/v5-torso-backpack-fit-u1-242.3mf) | 43.60 g | 1 h 44 min | Three objects, alternative to the preceding plate |
| [Duckling head only](../assets/sim/duckling-u1-head-only-242.3mf) | 41.17 g | 2 h 08 min | Four tools, no support moves in the Grove cavity or either cap slot |

**USB-C opening**. The slicer put 581 support moves inside the side opening. Clear the branch from the outside before inserting the Grove and test your cable. The support screen uses a conservative rectangular envelope with half the extrusion width added to move segments. No extraction or fit has been verified on a physical print. The headless CLI skipped output thumbnails. They are unnecessary for re-slicing the supplied input projects.

The [slicing record](../tools/u1/slice-report.json) binds the checked files to their contents, independent of ZIP compression or timestamps. For each of those four project names, create a separate directory under a common output folder. Copy the corresponding 3MF from the mod library there as `input.3mf`. From each directory run the CLI without rearranging or reorienting the objects.

```sh
snapmaker-orca --arrange 0 --orient 0 --slice 1 --export-3mf check.3mf --outputdir . input.3mf
```

From the runtime repository, run `python -B tools/u1/check_slices.py /path/to/output-folder`. Keep generated printer commands out of the repository. The two JSON profiles in `tools/u1` come from Snapmaker Orca 2.4.2 exports of the U1 PLA fit and four-tool Duckling trials. The planner normalizes the build surface for both. Regenerate the record after a geometry, orientation or profile change.

## Rebuild and check

Use the [hardware generator instructions](https://github.com/matthewhand/xgoduck_hardware/tree/master/accessories/v5-mod-pack#reproduce) first if changing CAD or the vendor revision. Keep the hardware and runtime repositories side by side. From the runtime root, use Python 3.11+ and Node 24.

```sh
python -B tools/package-v5-previews.py
python -B tools/package-mod-pack.py
node tools/check-mod-pack.mjs
python -B tools/check-mod-geometry.py
```

The last two checks only need this checkout. To exercise the stock exporter, provide the pinned 3MF and a dedicated output directory. This writes five preset ZIPs and a combined build with skates and magnetic accessories. The geometry check reads each ZIP in that directory.

```sh
node tools/check-mod-pack.mjs /path/to/xgoduckV5.3mf /path/to/new-exports
python -B tools/check-mod-geometry.py /path/to/new-exports
```

The vendor SHA-256 is `978f205377949235f62bcc8dc282aa19d9ecb1b07d98c4c4557652ea00c93116`. On HTTPS and localhost the browser verifies SHA-256. On plain HTTP it checks lengths and CRCs for accidental changes. Load the original from a trusted source. The planner uses a fixed index of 50 placements. A new vendor project needs a new bed audit, part comparisons and a regenerated index.
