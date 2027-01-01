# SMI Browser Finch

Single-user SMI workstation for searching Tiled, inspecting frames, reducing
scans across techniques and exporting results. The analysis pages are React
views. Finch provides the header; Plotly renders locally. FastAPI serves the
application and calls the existing Python data and reduction libraries. No
Panel server, embedded classic view, Bokeh document or external plot CDN.

## Launch

From the repository root, choose the entry point:

- `pixi run local-analysis`: catalog, logbook, reductions, published-result reads,
  ZIP downloads, and confirmed proposal-directory exports. This builds a separate
  analysis frontend and serves no acquisition, QueueServer, or Tiled publishing
  operations, even when beamline credentials are present. For proposal exports,
  run it as your personal OS account on a host with the proposal mount.
- `pixi run local-browser`: the beamline workstation, including the same analysis
  views plus Acquire, QueueServer, and Tiled publishing. This keeps the existing
  launch command and hardware options.

- `./start-finch.sh`: the same workstation for users. It opens two Firefox windows,
  **Control** and **Analysis**, already unlocked. `smi-finch.desktop` starts it from an icon;
  its `Exec` line holds the path of this checkout.

Both are currently single-user Linux launchers and use the sibling source trees
described below. The split does not yet provide standalone cross-platform installs.

```sh
cd ~/git/smi/smi-finch-vibes
pixi run local-browser
```

Open <http://127.0.0.1:5017/browser>. A browser on the same computer and account unlocks by itself
(`local_account.py`). The workstation password stays the
same after a restart (`--new-password` replaces it), so open windows keep working. It keeps other
accounts on the same computer from controlling the beamline through this port. There are two separate Microsoft logins, and neither does the other's job (`signIn.js`): the **data
reading login** in Analysis reads scans and results from Tiled and is kept on this computer until **Log out of
data reading**; the **data taking login** in Control says who takes data, for which proposals.
**Lock workstation** clears the local browser key. Stop
the process with Ctrl-C. `--port` changes the loopback port.

The root task prepares dependencies and builds the frontend as needed. Use a
Linux x86-64 workstation with Pixi and Node/npm (Node 24 LTS or 22.12+).
To build and test manually, run these from `browser/`:

```sh
# From browser/, build this repository's Finch component library first.
(cd ../frontend && npm ci --ignore-scripts && npm run build)
pixi install --locked
bash build.sh
pixi run --locked test
```

The Linux Pixi lock does not contain Panel or Bokeh. The launcher uses local
source modules from `../../smi-browser` (`SMI_BROWSER_SOURCE` can override this)
and `../../smi-tiled/src`. Place these two checkouts beside `smi-finch-vibes`.
Neither sibling is launched. `build.sh` uses the lockfile-installed `node_modules`
and built library in `../frontend` (`FINCH_FRONTEND` can override this).

## Beamline addresses

No EPICS address or IP is kept in this repository, and a test checks that. They are in Redis (db 3,
`swaxsconfig:finch.addresses`), next to the camera settings. To set or change them, keep a file outside
the repository and, from `browser/`, run `pixi run settings import FILE`. `pixi run settings export FILE`
backs up the addresses, camera settings and calibrations. The Redis host name is in
`acquire/shared_redis.py`; its password is read from the workstation.

## Control and Analysis windows

`/browser?window=control` and `/browser?window=analysis` show one side each; `/browser` alone keeps
both on one page. The windows pass work to each other through the browser (`windows.js`): a finished
scan in the queue history or under a bookmark opens in Analysis, and a scan that names its sample
selects it in Control. It does not matter how a window was opened: middle-click **Control** or
**Analysis**, choose **Use two windows**, or paste the address again. A new window takes the key from
one that is already unlocked. They must be in the same browser. If no window shows the other side,
opening a scan opens one.

- **Status bar** (`StatusBar.jsx`, `acquire/beamline_status.py`), in Control: read-only. A reading that is missing
  shows as unknown, never as a safe state. Click an item for details.
- **Staff tools** adds worker open/close, autostart, reload, manual plan entry and settings for 30
  minutes. It guards against accidents only; the server does not enforce it.
- **Stop scan** keeps the data and drops the rest of the scan. **Abort scan** puts it back at the front
  of the queue. Both pause it first, stop the queue and turn autostart off (QueueServer behaviour).
- **Typed positions** go to the worker as `mv` for the piezo. For the Huber they are sent as the
  distance to go (`mvr`), because the worker's Huber axes are laboratory coordinates and the
  readback is the motor. Only the motor's own limits apply. Jogs are at most 10 mm or 1°.
- **Beamline settings** refuse energy changes across 4 keV and WAXS arcs from 10° through 14°.
- While the chamber pumps or vents, sample moves stay available (`motion_blocker`);
  beamline settings wait.
- **Beam marks** (`acquire/overlays.py`) are the camera's own overlays, the same ones Phoebus shows.
  On-axis, the one shown overlay is the beam position for clicks, scans and bookmarks; with none or
  several, clicking to move is refused. Adjusting one writes its ROI (overlays 1 to 4) or the overlay
  itself, and is refused while a plan runs. No other beam position is kept.
- **Zoom** (`acquire/ZoomView.jsx`): scroll or use the buttons, drag to move the view. The magnified
  part is read from the camera at full resolution. Each camera keeps its own zoom.
- **Shutter, chamber, Linkam, project** (`acquire/user_controls.py`): these need the profile's user
  controls. Closing the shutter during a scan asks whether to stop the scan now or pause it after the
  present step; it closes even if the scan cannot be stopped. Pump and vent run at once on an idle
  queue, or join the queue followed by `queue_stop`.
- **Log in to take data** (`acquire/login.py`, in the proposal drop-down of the status bar) runs the profile's own
  `sync-experiment` and shows its Microsoft link and code. Choose every proposal for the night from this cycle's SMI
  list (search by number, title, PI or team), or type a number; the first becomes active. Commissioning proposals show with **Staff tools** on and can only
  be used alone. It is refused while a scan runs or the queue would start one. Finch finds the profile through
  `SMI_PROFILE_SOURCE` or `~/.ipython/profile_collection`; its `terminal` environment must have nslsii 0.14.
- **Proposals of the login** are listed above it. Click one for its PI, team, type, SAFs, cycles and data folder from
  the facility API; **Use** makes it the active one (`proposal_swap`). The API does not
  say whether a SAF is posted, so Finch only reminds people to check with staff.
- **Quick scan** (`acquire/QuickScan.jsx`, `planner.quick`): one image, a line or a grid with the present exposure, around
  the present position, a clicked spot or chosen samples, drawn in the picture. At once when it is alone and nothing
  runs, or through the queue. Around the present position it is relative, so the stage returns. An image here is the
  same run as `%snaps`, `%snapw` and `%snapsw`. A typed **Exposure** is set first with the worker plan `det_exposure_time(t, t)`,
  one image: as a queue item before the scans, and for an immediate scan as its own plan that is waited for. That plan is not in
  the `gui` group of the profile's permissions, so without it the field is greyed out. After a scan **View** opens it in Analysis.
- **Alignment** (`acquire/Alignment.jsx`, `acquire/alignment.py`): a small on-axis camera, **Quick scan**, a line scan of one motor
  (`rel_scan` around where it is, or `scan` between two positions) and the last scan with what was found in it. Users scan the piezo and
  Huber axes; with **Staff tools** on, slits, mirrors and every other movable device of the worker appear, slits first. The browser sends
  `staff` with each request and the server refuses the rest without it, which guards against accidents only. The Huber is scanned relative
  only. The analysis is not made in Finch: `smi_plans.pf` and `LivePF` publish it to Redis db 3 (`swaxsconfig:alignment.pf.latest` and
  `.live`), and Finch shows the newer of the two, or says that none was published. Press a found position or click the picture to choose a
  position; **Move** then goes through `mv` (the Huber through `mvr` by the distance). The server moves only inside what the scan covered, only
  if the stage is still where that scan was, and not further than a jog. **Scan again from here** puts a move and a scan in the queue. Direct beam
  mode (`swaxsstatus:direct_beam`) greys out SAXS and WAXS as readings. The page stays mounted, so the last scan is in view when it is opened again.
- **Measured** (`acquire/QueueDone.jsx`, `acquire/lights.py`): the finished scans of the last hundred queue items with how they ended. One that had
  no beam for half of its time, or a closed photon shutter, says so; Finch knows this only for times it was open. **Repeat** adds the same
  measurement again at the present position of its sample.
- **Queue table** (`acquire/QueueTable.jsx`, `QueueControls.edit`): what waits, one row for a scan and the go-to step before it, with up and
  down, Alt+arrows, drag and drop, and Remove. Steps that take no data (shutter, heater, exposure) stay put and rows move only among
  neighbouring scans, so a scan never crosses what it depends on. The server uses `queue/item/move/batch` and `queue/item/remove/batch`,
  and refuses when `plan_queue_uid` is no longer the one on the screen.
- **Progress** (`acquire/progress.py`): Finch follows the worker's console (`console_output_update`, read only). After a
  `Transient Scan ID` line, the first column of the live table's rows (`| 12 | ...`) counts the images; the queue bar shows
  “image n of N” only when that count and N (from the queued item) are known. The last console line is on the Queue page. Without
  a table in the console there is no number.
- **Filling a bar** (`acquire/fill_bar.py`, `acquire/FillBar.jsx`): from the two placed samples farthest apart **Step to it** moves the
  stage by their spacing, and **Place all by spacing** works out all the others, at that spacing (editable) or from a numeric spreadsheet column such as
  “Slot on bar”. The piezo or the Huber, whichever differs between the two. Axes are checked against the motors' own limits (`.LLM` and `.HLM`
  read from the position records, read only); those beyond are named and not placed. Placed samples carry `md.to_confirm` until someone
  confirms them or places them again; they show ◐ and a dashed ring, and Measure samples warns about them.
- **Spreading a list over bars** (`acquire/spread.py`, `acquire/bars_many.py`, `acquire/SpreadBars.jsx`; resource `bars-many`): **Spread over bars…** on Samples,
  opened by itself after an import that left samples without a bar. Before anything is done it says how many samples fit on one bar (the travel of the
  stage `.LLM`/`.HLM` divided by the distance, from one end or from the first sample if its place is given or the stage is there), how many bars that makes
  and how many the exchanger holds. Order: as in the list, by name or a column, or the chosen first. Each sample gets the slot number in the column “Slot on bar”,
  and, if the first sample's position is known, its position, to be confirmed. Without it each bar is placed on the camera as before. A blank or reference
  can keep a slot on each bar, and the first bars can go into the free places of the exchanger. The **loading sheet** (`LoadingSheet.jsx`) prints, or is saved as CSV.
  **This bar is the other way round** swaps the ends of worked-out positions and keeps the names (`spread.mirror`); **fell off** (`md.gone`) leaves the slot empty,
  renumbers nothing, and the plan refuses the sample.
- **The plan of a night** (`acquire/night.py`, `planner.measure_bars`, `acquire/NightPlan.jsx`): the plan says how many exchanges it needs (each 3 minutes,
  `EXCHANGE_SECONDS`), the alignment and the exposure, and the earliest end as a clock time (moves and readout are not counted). By default each bar is visited
  once, the one on the stage first, which is the fewest exchanges; a bar that the queue that waits already ends on counts as the one on the stage
  (`night.last_bar`). The order of the bars can be changed, and the first N chosen samples can be measured first on whatever bar they are: a bar with both
  is visited twice, and the plan says how many exchanges more that costs. **Stop at the first sample of each bar** (`check_first`, on by itself once bars were ticked in the garage list)
  puts `load_sample` and `queue_stop` after each exchange. One number counts scans everywhere (`state.scans`).
- **Bars in the waiting queue** (`acquire/QueueBars.jsx`, `acquire/fates.py`): the monitor splits the whole queue into blocks, one for each exchange (`state.blocks`), so that
  **Next**, up and down move a bar with all its steps by `queue-edit`, also when the queue is longer than the hundred items that the page lists. What runs or is done stays,
  the bar on the stage stays first, and the steps that tidy up at the end stay at the end.
- **Bars into places, and the garage list** (`acquire/BarPlaces.jsx`, on the Sample exchanger page; op `places` of `acquire/bars_many.py`): the bars with samples as a list, in the
  order wished, and one button that puts the first 8 into places 1 to 8 in one transaction; bars that are pushed out are named. Below it a list for loading by hand, place
  by place (“Place 2: Bar B, first sample …, 12 samples, marked end to the left”) with a tick for each, compared with what the exchanger sees of the place (full, empty,
  not known). Finch cannot see which bar is in a place, and says so. The ticks stay in the browser (`smi.garage`); with a tick, "stop at the first sample of each bar" is on by itself.
  The loading sheet of the places can be printed or saved as CSV. `MARK_SIDE` (`useMany.js`) is the side to which the marked end of a bar is put.
- **What is done** (`acquire/DoneOverview.jsx`, `acquire/fates.py`): **What is done…** on Samples counts, for every bar, the samples that are done, failed, stopped, not aligned, without beam,
  running, waiting or never planned (and those that fell off). It reads the whole history and the whole queue, not only the hundred items that the pages list (`state.fates`,
  `state.waiting_ids`, used by `fatesOf`), and the scans that the catalog has for a sample when it was measured before. **Only what is still to do** hides the rest;
  **Add what is missing to the queue…** chooses the samples that have a position and are not done, waiting or running, and opens the plan with the settings used last.
- **Whose samples** (`acquire/owner.js`, `acquire/OursSwitch.jsx`): one field "Whose samples (group or person)" at the import (or a column such as `owner`), kept as `md.owner` of each sample and
  bar (op `whose` of `acquire/bars_many.py` changes a bar and its samples), shown in Samples, in the plan (`Whose: Lee 40, Ortiz 35`), in the queue rows and the bars waiting
  (`describe` reads it from the item's `md`), in What is done, and written into the `md` of every scan as `owner` (like `sample_id`; no file name changes). A list that names a
  sample again does not take it from its owner. "We are" and "Only ours" are kept in this browser (`smi.ours`, `smi.ours.only`); with it on, the samples and bars of others are hidden and
  left out of a plan. Choosing all, Delete, "Put N here", Remove all and moving a bar in the queue ask first, with the owner's name, when some of it is not ours. It guards against accidents, not against people.
- **Seen or taken over** (`sampleData.positionState`): a position is *seen* (placed on the camera, or confirmed one by one with `confirm`), *worked out* (`md.to_confirm`) or *taken over*
  (`confirm` with `how: taken`, from "Take over the rest without looking…", kept as `md.checked`). Counts say so everywhere ("3 seen, 5 taken over from them"), and the plan's question counts
  what nobody looked at: "68 of 78 positions were never looked at … those films are missed".
- **The question at Start** (`acquire/StartCheck.jsx`, `acquire/night_check.py`, resource `night-check`): before the queue starts Finch counts the positions in it that nobody looked at and the stops
  it will make. If there are any, one sentence with three ways: **look at the first film of each bar now** (a tour put in front of the queue: each bar with unseen positions is brought, the queue stops at
  its first film, and the bar the queue starts with is brought back; the exchanges and minutes are told), **stop at the first film of each bar** (a go-to step and a wait after each bar's exchange), or
  start as it is. The wait is the worker's `wait_for_go`, which ends by itself after `timeout_s` seconds only if the worker's plan names that parameter (`caps.wait_timeout`; the contract is in
  `campaign/exchanger/CONTRACT.md`); else `queue_stop`. The Measure page has the same option (`check_first`, `check_timeout`) and the plan says how often it will wait. **Add and start now** on the Experiment page asks the same question, through the queue bar's Start (`smi:start`).
- **Going home** (`acquire/going_home.py`, `acquire/GoingHome.jsx`, resources `going-home` and `handover-state`): one panel on the Queue page (and "Going home…" in the queue bar): stop after this film, or let the night
  run and do the rest when the queue is empty; close the photon shutter once nothing runs; return the bar if there is an exchanger; and a note for the morning. Finch does the steps in the background,
  also when the window is closed. The note is kept in Redis (db 2, `swaxssamples` + `handover`) with who and when and what is still to do (`left_over`), and is shown on every Control page to the next person until
  they press "I have read it"; older unread notes are kept.
- **The shutter belongs to the exchange** (`acquire/shutters.py`): an exchange needs the photon shutter closed and scans need it open, and neither may depend on what stands next to it in the queue.
  Every `exchange_holder` carries its own `shclose` directly before it and its own `shopen` directly after it (the plan writes them, also when the user did not ask for the shutter); the three are one
  block (`fates.blocks_of`, `exchanger.segments`), so Next/up/down, "after this film, then bar X", Leave this bar out and a colleague's plan added behind move, leave and arrive together.
  `shutters.mend` finds what is missing and runs after every edit and add (`Acquisition.add_mended`, `QueueControls.edit`); `shutters.problems` says in words what would still be wrong, and Start refuses on it.
  The contract asks the worker's `exchange_holder` to close the shutter itself too.
- **Waits for a person, and the dry run** (`night_check.waits`, `release`, `check`, `NightCheck.jsx`): `waits` lists every `wait_for_go` and `queue_stop` of the waiting queue with the clock time it is
  reached: "It will wait at Bar 4 about 23:10 until somebody presses Go, and 5 more times later." (the same line stands in the plan, at Start and in Going home). Going home, with "let the night run", asks:
  go on without looking (the waits at a first film are taken out and a running one is let go), go on by itself after 10 min (only if the worker's `wait_for_go` has `timeout_s`), or leave it; a stop that is
  a change of bar by hand cannot be cancelled and is said so. **Check the night** (Queue page, and in the Start panel) is the dry run: shutter steps, bar on the stage, bars in places, exchanger, special-stage
  question, homing, waits, positions, beam and end time, green only when no line would stop the night. It changes nothing.
- **One Start**: each choice in the Start panel also starts the queue; no second panel and no "Start the queue now?" after it. Steps added to the queue no longer ask about unseen positions (Start does, once).
  **A look counts**: Go at a wait in front of a film, Start at a stop the tour or the stops put there (`Acquisition.count_look`), and the films checked while a photo is filled in (`PhotoFill.seen`) are "seen".
- **After this film, then bar X** (`night_check.bar_now`, "After this film" in Bars waiting): for a change at midnight. The film that runs is finished, then the chosen bar; what is left of the bar
  on the stage waits behind it, and an `exchange_holder` for that bar is put in front of those steps. **Close it** in the queue bar closes the photon shutter that is open while nothing runs (after "Stop after this").
- **Units at the refusal** (`ImportSamples.offers`): where the import says that positions are outside what the stage reaches (or all below 100), it offers the readings that make every
  position fit: millimetres or micrometres, of the coarse or the fine stage, with the conversion said; one click sets the columns and their units. The answers for a heading (its meaning and unit) are
  kept in this browser (`smi.columns`) and used for the next list with the same headings, and the list says so.
- **Energy scans** (`acquire/edges.js`, `planner.measure`): from 3 % below the edge to 10 % above with steps of 5 : 1 : 3, finest
  within 1 %, about 80 energies. Always up or in turn, again backwards to check for damage, and a new spot for each energy.
  The last needs `energy_path` from smi-plans in the worker, and is greyed out without it.
- **Samples from a photo** (`acquire/bar_photo.py`, `BarPhoto.jsx`, `FindBar.jsx`, `useFindBar.js`, `usePhoto.js`): a photo of a bar (JPEG or PNG; the browser turns it upright by its
  EXIF, shrinks it to at most 2500 px and drops the EXIF; at most 3 MB, 40 bars) is kept in Redis db 2 under `swaxsphotos:bar:<holder>:*` with the marks made on it (two corners of one
  long edge, optionally the other two, the samples with a click or a dragged width) and what is about the bar and not the photo (kind, length, width, the names, the names with no film);
  that stays when the photo is removed or replaced. Samples, *Samples from a photo…* works without the beamline and asks nothing about the stage. `Frame` turns pixels into millimetres along the
  bar and across it (a line, or a homography from the four corners). On the Camera page *Find this bar on the camera…* takes the top corners at the two ends of the bar (`click-position`; the
  left one in the picture is the left end, whatever the order), puts the places between the two poses axis by axis as Fill the bar does, goes down from the top edge by the camera's handedness,
  divides what the limits (`read_limits`) do not allow between the stages, and returns how the clicks agree with the typed length and tilt. Which way round the bar is (`flip`: the photo's end B is
  at the left in the camera) is not in the photo: three films (first, middle, last) are looked at, each answered under the mark / clicked / another film. `judge` turns the answers into the error
  found, a shift or drift fitted to it, and the likely cause (opposite order, length, a bend that means a slanted photo, another bar). `problems` (length off by more than 3 %, tilt of more than
  3°, another film under the mark) stop the fill; `photo_fill` marks every place `to_confirm` and `from_photo`, keeps confirmed ones unless asked, and reports places from an earlier fill that
  this photo does not give (`unplace` takes them away). Z is where the stage was at the clicks; the alignment finds the rest. Design and accuracy: `campaign/bar-photo/DESIGN.md`.
  Try it without hardware: `ui-deep-clean/practice-photo` (`make_photo.py` writes the photos, one of another bar, and the true places; `drive2.py` walks through it; `rebar` moves the bar as an exchange does; `truth` measures the filled-in places).
- **Samples on both cameras** (`acquire/SampleMarks.jsx`): the on-axis camera shows X and Y, the one from above X and Z, once
  calibrated for the piezo. An arrow says that the sample is above or below the present position in the third axis.
  Either camera moves to a clicked spot or saves it as a sample; the third axis is then the present one.
- **Direct beam** (staff tools, `acquire/DirectBeam.jsx`): the fast shutter held open by hand, after a question about the YAG. A
  red bar on every page counts down 30 minutes and has the button to close, for everybody. Meanwhile no queue, quick scan or
  sample recall starts. The worker keeps the mode in Redis (`swaxsstatus:direct_beam`), refuses SAXS and WAXS plans and closes
  the shutter at the end of the time, also without a window. Hiding the staff tools closes it at once.
- **Starting a queue with the photon shutter closed** asks first, since the suspenders do not watch it, and can add
  opening it before and closing it after.
- **Camera brightness** (the exposure of the camera picture, not of the detectors) belongs to the large camera. The top-down one needs the worker device `oav2_acquire_time`.
- The **top-down camera** shows the beam path (ROI1) and beam centre (ROI4). Clicks move X and Z once it
  is calibrated: with **Staff tools** on, choose a stack, press **Calibrate**, and click a corner or
  distinct spot. The stage steps X and Z, the spot is tracked, and the stage returns
  (`acquire/top_calibration.py`). The result is saved with the camera settings, one per stack. If phi
  turns by more than 1° clicks are refused until it is calibrated again. For a camera other than SMI's, add a `top_camera` section to
  the camera settings with the same fields as `epics`.

## Notes (the Note button in the queue bar)

A **condition** (what is true now, until changed or ended) and **remarks** (once, with time and name) that the worker records with the
scans. They live in a small IOC; the worker has `note_set(text, kind, who)` (kind `remark` or `condition`, empty condition text ends it) and
`note_status()`. Finch reads the IOC's live values (the optional address names `note_condition`, `note_condition_info`, `note_recent`,
`note_pending`, `note_beat`, in the private table) and never writes them: text goes only through `note_set`, called as `acquire/notes.py`
does it (`note-state` and `note`). The control is shown only while the IOC's clock (`note_beat`) is recent and the worker lists `note_set`
(`functions/allowed`); staff see one line saying why it is off. Where a remark goes: a measurement scan that runs records it itself; with
nothing running, or only an alignment, setup or snapshot run, it waits for the next measurement. The condition of the Experiment page is
what you plan for the scans you add; the Note condition is what is true now and goes with every scan, also those already queued.

In Analysis, Explore shows a small section "Notes kept with this scan" for a scan whose start document has `user_notes` (`RunNotes.jsx`, `run_notes.py`, the action `notes`):
the condition at the start, the remarks typed before it, and from the `user_notes` stream (read like the other streams, `run["user_notes"].base["internal"]`) the remarks typed
while it ran and the changes of the condition, in local time.

## Beam setup (staff)

The page **Beam setup** is visible only with Staff tools on (`acquire/BeamSetup.jsx`, `SetupSteps.jsx`, `SetupPicture.jsx`, service
side in `acquire/beam_setup.py`). The steps are a guide: any can be used at any time. The plans and functions are the worker's
(`setup_*`, `feedback_on`, `feedback_off`, `snapshot_save`); a button whose plan the worker does not list is greyed out with a line
that says so. The worker publishes its state and the last picture of each detector in Redis db 3 (`swaxsstatus:setup`,
`swaxsstatus:setup:image:<det>`), Finch only reads them. Setup places (YAG, AgB, blank, ...) are kept in Redis db 2, not tied to a
holder. The optional address names `xbpm2_sum`, `xbpm3_sum`, `feedback_pitch`, `feedback_roll` (0 is on), `saxs_z` and `saxs_moving`
(the done-moving flag, 0 is moving) go into the private table.

The camera on the left is the Control window's own `Camera` component with `setup` (no samples, no quick scans). The steps are a
checklist: the ticks are shared in Redis db 2 (`setup_steps`, with who and when), the present step and what is open are per browser.
`setup_back` is used twice: Finish (the beamstop in, the foils out) and, with `keep_foils`, Put the beamstop in (only if the worker's
plan has that parameter). Pictures and direct beam shots taken without beam are marked `dark` by the worker: the page never predicts
from them and never offers their centre.

**Reminder after a long move of the 2M.** When `saxs_z` differs by more than `CHECK_MM` (1 mm, in `beam_setup.py`) from the Z of
the last saved beamstop position (the worker's records, kept in Redis db 2 so that they outlive its list of ten) or of the last
"It is fine here", every page of the Control window shows it, and it is among the questions of Add and start now. It never blocks.
It stays until the detector is within 0.8 × the limit, so that a flickering readback cannot switch it on and off. It is not shown
while the detector moves, when nothing was ever saved, or when the distance cannot be read.

## Sample exchanger

The page **Sample exchanger** (`acquire/Exchanger.jsx`, service side `acquire/exchanger.py`) is a page of its own, not part of Samples: users load
whole bars and the garage of 8 places needs the room, while Samples is about the samples in a bar. It is shown to users when the readings
exist and to staff always (with a note that the exchanger is not set up). What the worker and the controller must offer is in
`campaign/exchanger/CONTRACT.md`; the readings go through the optional address names `exchanger_state`, `exchanger_step`, `exchanger_progress`,
`exchanger_slot`, `exchanger_gripper`, `exchanger_slot_1` to `_8`, `exchanger_safe`, `exchanger_ready`, `exchanger_why_not`,
`exchanger_control`, `exchanger_result` and `exchanger_homed` in the private table. Without `exchanger_state` nothing of it is shown to users.

- **Places** are the sample store's: `magazine.slots` and `magazine_slot` of the holder (op `bar_place`, 1 to 8, row `(n-1)//2`, column `(n-1)%2`).
  Loading sets `mounted` when the exchange ends (`exchange_done`); `unmount` clears it. A slot 0 alone does not unmount a bar put on by hand.
- **Commands** go through the worker: plans `exchange_holder(holder_id)` and `return_holder()` by `submit_named`, functions `exchange_hold`,
  `exchange_resume`, `exchange_abort` and `exchange_recover` through `controls.call`. A command that is not possible is refused with the
  reason before anything is sent (`exchanger.preflight`: stage confirmed, chamber pumped, no scan or queue, shutters closed).
- **Banner** on every Control page (`ExchangeBanner.jsx` in the status bar), fed by `beamline-status.exchange`. The progress is the controller's
  percent of the whole command when it publishes one; otherwise it is estimated from the steps (`exchanger.STEPS`, about 165 s) and never goes
  back. While the exchanger moves or is stopped, `state.idle` is false with the banner's reason as `idle_blocker`, so every page greys out what
  moves, and `Commissioning.busy_with` refuses every plan but the exchange's, and direct beam, on the server too.
- **Stage confirmation** (no special stage, the nanopositioner in place) and who/when is kept in Redis db 2 (`exchanger_notes`); a venting seen in
  the chamber state voids it. **Homing**: putting a bar on the stage in Finch (`putOnStage`) asks whether the SmarActs were homed; the answer
  is kept in the sample store (`magazine.homing`, op `homing`), shown as a reminder on Samples and Camera and among the questions of Add
  and start now, and cleared by an exchange, which homes them. Nothing here homes anything.
- **Queue**: `planner.measure_bars(places=...)` refuses a bar in no place; its `exchange_holder` items are named after the bar and counted as
  `EXCHANGE_SECONDS` (180 s).
- **One truth about the stage.** The monitor (`exchange_view`) makes the sample list say what the exchanger measured (`exchanger.reconcile`,
  state in the notes `truth`): the bar of the place in `exchanger_slot` is mounted, a slot 0 unmounts a bar that the exchanger returned but leaves one that
  somebody put there by hand since, an unknown slot decides nothing. When a click was overruled, `told` holds both statements for 30 minutes. Everything
  else (Samples, Next, the plan, the status) reads `mounted` and so agrees; `on_stage` in `beamline-status.exchange` and `StageNote` say it where it matters.
- **What the state means** (`exchanger.safe_sentence`, `level` ok / open / info / bad): "The exchanger is out of the way. Bar 4 is on the stage." plus the open
  points (`open_points`: positions never looked at, the special-stage question, homing, nobody compared the bar). Only `ok` is green; a known bad state (gripper
  unknown or full, chamber not pumped) is `bad`. After a fault the banner reports what happened and at which step (the last step seen is kept in the notes), where
  the bar is, vacuum/detectors/shutter, and the queue (`fault_report`). A cut-off load is kept in the notes (`interrupted`), also when it was an exchange of the
  queue that failed (`history[0]`); `go_on` lists what it will do (`night_lines`), puts `exchange_holder` in front of the waiting scans (never when they are on
  another bar), and starts the queue; `leave_out` removes all steps of a bar at once (`segments` cut the queue at every exchange). `QueueBar` offers a film that
  Stop now cut back in front (`queue-repeat` with `front`, with its move), and shows a red `NightAlarm` over the whole width when a step failed and scans wait.
  The queue's Pause and Stop are refused while the arm moves, and Start while the exchanger holds the stages. Finch has no channel that tells a person: see
  `campaign/exchanger/CONTRACT.md`.
- **Staff and visitors:** `exchange_gripper_checked(holds)` (who and when kept in the notes), `exchange_rescan` for everybody with the time of the last look
  (`exchanger_looked` or the last asked look; fresh for 15 minutes, which makes "really empty" differ from "not looked at since"), "I do not know" for the
  special-stage question (`stage_unknown`: nothing is loaded), and `BarCheck` (`bar_ok`, `bar_other`: swaps the places of two bars, renames nothing, once per
  bar after a venting). The banner is wrapped in an error boundary that keeps a plain row with Hold and Stop, whatever fails on the page.
- **Refusals before anything is sent** (`exchanger.preflight`): chamber, confirmation (not while vented), queue, shutters (with `close_shutter`, one
  confirmation), a controller that is not ready, an unknown gripper, a place the exchanger calls empty. A load of the bar that is on the stage is not an error.
- **Try it** without hardware: `ui-deep-clean/practice-exchanger` (`exbars`, `exqueue`, `fault grip|stage|vacuum`, `stagebad`, `restart`, `setslot N`, `take N` / `put N` for what is really in a place, `gripper 0|N|unknown`). A pick from a really empty place is a fault there.

## Help page and the SMI calendar

**Help** is in both windows (`help/Help.jsx`). Its words and how-tos are in `help/help.json`, which staff may edit: each
word has an `id`, a `term`, an optional list `also` of other words people search for, and a `text`; each how-to has an `id`, a
`group` (the heading it is listed under), a `title`, `also` (more words that find it in the search), an `intro` and `steps`, each with a `text`, and optionally a `picture` (a file in `help/pictures/`) and its `alt`.
The server reads the file for every request, so a reload of the page shows an edit. A small "?" button elsewhere
(`HelpLink` in `help/topic.jsx`) opens the entry with the `id` it names.

The pictures are made, not drawn: from `browser/help`, with the practice beamline (a simulation, with an invented proposal),

```sh
FINCH_DIR=$PWD/.. bash /home/xf12id/agent/ui-deep-clean/practice/run.sh make-pictures.py [GROUP ...] [--shots DIR]
```

It writes `pictures/*.webp` (together about 300 kB). Groups are `place` (also the shift, check and import pictures), `align`, `measure` (also the Queue picture), `energy`, `grazing`,
`heat`, `rotation`, `follow`, `direct`, `nobeam` and `results`. No picture shows real data: the simulation has an invented proposal, and the one Analysis picture
shows only the search panel and the page list, with no scan in it. Never add a picture of a real detector image or scan list to
this public repository.
`--shots`
keeps the whole screen of each picture, to choose a different crop. Where a page changed, a step says which button or text it
did not find; the crops follow the buttons and texts named in the script, not pixels.

**The calendar** (local contact of the day, the scheduled proposal, the week and the cycle) comes from one file per cycle that
staff load. Names, proposals and phone numbers are not in this repository. The file is kept in the beamline's Redis (db 3,
`swaxsconfig:finch.schedule`, the one before it in `swaxsconfig:finch.schedule.previous`), next to the other Finch settings.
Open **Help** in the Control window, switch **Staff tools** on, open **Load the schedule for a cycle**, choose or paste the file,
press **Check the file** (it says what is in it and what it would replace), type the cycle and press the button that names it.
The server checks the file again and refuses a wrong confirmation. Without a file, or without Redis (an analysis-only
computer may have none), the page says "Ask beamline staff" and why there is no calendar. Outside the cycle of the file
it says so and shows no name for today. The standing contacts (below) are always shown from the file.
Reading and loading need the workstation password like every other request (`authorize` in `server.py`, for both servers).
The day changes at 08:00 New York time, whatever the time zone of the browser: the server works out "now" in the file's zone.

The file is JSON. Times are local clock times of `timezone`, without zone or offset; a day runs from 08:00 to 08:00 and
the periods must follow each other without overlap. An invented example:

```json
{
  "format": 1,
  "cycle": "2031-2",
  "timezone": "America/New_York",
  "note": "Days run 08:00 to 08:00. Beam times often start or end at 9 or 10 am.",
  "contacts": {
    "ann": {"name": "Ann Example", "email": "ann@example.org", "phone": "x1111", "role": "Lead beamline scientist"},
    "bo": {"name": "Bo Sample", "email": "bo@example.org", "phone": "x2222"}
  },
  "standing": ["ann"],
  "periods": [
    {"start": "2031-05-05T08:00", "end": "2031-05-06T08:00", "kind": "commissioning", "title": "Setup commissioning"},
    {"start": "2031-05-06T08:00", "end": "2031-05-08T08:00", "kind": "beamtime", "contact": "bo",
     "setup": "Hard", "proposal": "900001", "title": "Doe"},
    {"start": "2031-05-08T08:00", "end": "2031-05-08T16:00", "kind": "interlock"},
    {"start": "2031-05-08T16:00", "end": "2031-05-09T08:00", "kind": "studies"}
  ],
  "notes": [{"at": "2031-05-07T08:00", "text": "Remove the pipe"}]
}
```

- `format` is 1. `cycle` looks like `2031-2`. `timezone` is an IANA name. `note` is optional text shown under the calendar.
- `contacts` is an object from a short key (lower case, digits, `-`, `_`) to `name`, optional `email`, `phone` and `role`.
- `standing` lists the keys of the people who are always shown as backup, such as the lead beamline scientist. The first is the
  contact of every time with beam that names nobody.
- `periods` are in time order. `start` and `end` look like `2031-05-06T08:00`. `kind` is `beamtime`, `commissioning`,
  `development`, `maintenance`, `studies`, `interlock`, `holiday` or `other`. The kinds `maintenance`, `studies`,
  `interlock` and `holiday` are dark: no beam for users. `contact` is a key of `contacts`
  or empty. `setup`, `proposal` and `title` are free text of at most 120 characters, all optional. A part day is a period
  that does not start or end at 08:00.
- `notes` are short texts for a moment, such as a holiday or a pipe change, shown with the day they fall on.
- Anything else is refused, so that a typo does not pass silently; the message says where it is.

## Acquire

Open **Control** and choose **Camera**, **Samples**, **Experiment**, or **QueueServer**. RunEngine is inside QueueServer.
Hover over **Pin bookmarks** to preview the samples on the stage, or click it to keep the panel open as you switch tools.
These tools use the browser's FastAPI process, local password and existing
`QSERVER_HTTP_SERVER_URI` / `QSERVER_HTTP_SERVER_API_KEY`. No Panel app,
second port, separate acquisition interpreter or Tiled sign-in is involved.

- **Queue bar** (`acquire/QueueBar.jsx`), on every Control page: what runs, what waits and for how long, in plain words
  (`acquire/describe.py`), with Start, Pause, Stop after this and Stop now. It warns when a scan runs without beam.
- **Experiment → Measure samples:** one image, images at several WAXS angles, or an energy scan across an absorption
  edge, of the chosen samples (`acquire/Measure.jsx`, `planner.measure`), with one run per sample that names it. The
  settings stay for the next holder and can be saved by name, on this computer. Every other energy scan runs backwards. The batch is added in
  one piece. The arc always moves as `waxs`, so the beamstop follows; `waxs.arc` alone would leave it behind.
- **Experiment → Custom scan:** the guided `acquire_from_spec` builder (`acquire/scan_model.py`) and an approximate
  geometry model (`acquire/q_range.py`). Choose transmission or grazing
  incidence and preview SAXS/WAXS angular, q, and d-spacing coverage. Select changes,
  configure points or energy regions, order nested axes, and review the event count
  and exact queue item. Geometry sliders do not set hardware. For manual plan
  entry, follow **Open Queue → Add Item**. A sample label alone does not
  move the stage. Review the actual plan item and confirm
  **Add acquisition to queue**. A returned UID is a queue receipt. The shared
  queue's existing autostart setting determines whether processing starts.
- **Camera:** displays direct CA/PVA frames and exposure readback. Camera
  settings and calibrations are shared by all workstations in Redis (db 3, `swaxsconfig:finch.cameras`;
  the version before the last change is in `swaxsconfig:finch.cameras.previous`). The first start copies
  them from `BEAM_IMAGE_CONFIG` or `~/smi-acquire/config/microscope.local.yaml`, which is then no longer
  read. `--live-camera-config PATH` uses a file instead, for a test bench.
  The beam outline, XY/Z readbacks, marked positions and paths use display-pixel
  calibration. In **Move**, click for a preview; with reviewed piezo moves
  enabled, click again within one image pixel of that mark to confirm.
  A different click replaces the preview; Esc cancels it.
  Select Piezo or Huber for both the side jog pad and the reviewed camera move.
  Edit the amount between − and + before pressing either button. Linear jogs
  default to 500 µm or 0.5 mm respectively; rotations use degrees.
  Huber clicks need the worker plan `move_huber_xy` and Huber calibration.
  The brightness slider controls **camera
  exposure** on a logarithmic scale and sends one `mv` on release.
- **Microscope scan tools:** choose **Line X**, **Line Y**, or **Grid**. Click
  the image for an absolute piezo center, use the current XY, or check records
  in the Bookmarks panel. Enter the span and point count, inspect the
  overlay, and confirm the queue items. Grid order is outer Y, inner X; only
  the drawing is downsampled. **Sample points** queues a count per checked
  sample. For saved samples Finch submits a batch of `load_sample` plus
  measurement pairs. It requires the recorded mount, versioned lab positions,
  a configured recall cap, and a queue that stops on failure. Markers for
  other holders are references only. The overlays show piezo XY at the current
  stack orientation; they do not reposition the Huber or establish a mount.
- **Camera status strip:** green is ready, blue is running, red is a closed
  worker; disconnected, locked or paused states are labelled separately.
  The photon-shutter graphic reads its actual `Pos-Sts`; **Queue shopen** and
  **Queue shclose** append ordinary plans, independent of the graphic. The
  attenuation factor is calculated from the 24 foil position enums, measured
  Bragg angle and the profile's calibrated SMI tables. Missing readbacks or
  tables show **Unknown**. `SMI_PROFILE_SOURCE` can override the default
  `~/.ipython/profile_collection` location of those tables (no startup run).
- **Samples** (`acquire/Samples.jsx`): all samples of the active proposal, and the holders they go on. Import an
  `.xlsx` or CSV file, or paste cells from a spreadsheet. A green column already has a standard
  name (`sample_name`, `project_name`, `proposal_id`, holder, details); a yellow one probably should, and waits for
  Yes or No. Any can be changed. The others are kept with each sample under their own name. Finch shows what will
  change before it saves. `proposal_id` files each sample under its proposal, after asking the
  facility API whether it exists, is for SMI, is valid this cycle and is open to the present login
  (`acquire/proposals.py`, the same questions as `proposal_swap`), and, with nslsii 0.14, whether it was
  named at login. A proposal that does not exist cannot be imported;
  the others can, with a warning. Importing again matches by name: it updates the details and leaves
  positions and present holders alone. Choose rows and put them on a holder.
  A bar named in the list that has samples already is asked about, and never merged silently: add to it, or make a new bar with another name
  (`bars`, `SampleBook.bar_clashes`). A name that is in the list already, on a bar other than the list names, is asked about with no answer chosen: the same sample, which is updated, or another one, added as `name (2)` (`names`, `need_names`); two new bars cannot get one name. The field for a new bar name keeps its focus while it is typed in (the check stays in view while it is made again). The plan names the placed samples of the chosen bars that are not chosen, such as a renamed one.
  Headings that say their unit, such as `X [mm]` or `Pos X (um)`, choose the stage by the unit and are converted if they count otherwise (`sample_sheet.with_units`,
  `conversions`); the import says what it converted. A list with more than 20 samples and no bar is not put on one bar named after the file.
  Moving a sample with a saved position to another holder clears that position and keeps it in the sample's history.
- **Placing samples on the camera image:** choose the **Holder on the stage** in the bookmarks panel. Its samples then
  come up one at a time above the image: Shift+click (or Ctrl+click) saves the spot under the pointer and goes on to
  the next, with **Back** and **Skip**. A normal click still previews a stage move. When nothing is waiting, or after
  **Stop**, Shift+click opens a small window to add a new sample: type the name, Tab, details, Enter. Another
  Shift+click saves that one and starts the next. Saving never moves anything, and is refused while the stage moves.
- **Sample marks** are drawn at the stage position read with each camera frame, so they move with the image. They
  also follow the Huber if it is calibrated. A saved position is both
  stages, because they are stacked: going to a sample restores the piezo and the Huber, X, Y, Z and all angles, together
  (`load_sample` of the profile). It is refused when the Huber cannot be read while saving.
- **Several proposals in one queue:** if the worker's `load_sample` has the `proposal` argument, each sample's data goes
  to its own proposal: the plan switches before it moves. Every proposal is checked again before anything is queued,
  and a sample without one is refused in such a batch. The last proposal stays active afterwards, and the plan preview
  says so. With an older worker, samples of another proposal are refused until someone switches.
- **Sample records** (`acquire/samples.py`) are the ones worker plans read (`smi_plans.SampleStore`, Redis db 2).
  Finch writes them directly, so samples can be edited while a scan runs. Each edit is one transaction and is refused
  if someone else changed the sample first. A queued scan names the version of its sample, so editing a sample after
  queueing its scan makes that scan stop at `load_sample`. Spreadsheet columns and details are in the run metadata as
  `sample_metadata`. `--bookmarks` enables changes; without it samples can only be viewed.
- **QueueServer → RunEngine:** displays the running item, controls and console output.
  `--queue-controls` enables start, stop after current, cancel stop, pause,
  resume and **Reload profile and permissions** (staff; closes the idle worker, re-reads the permissions file, reopens). The **QueueServer** tile provides
  the existing live console, history editor and autostart control.

Hardware writes use named worker plans. To enable the **commissioned** camera
exposure and piezo jog bindings in the same launcher, for example:

```sh
pixi run local-browser --exposure-device oav_acquire_time --piezo-jogs --huber-jogs --bookmarks --queue-controls
```

`--click-move-max-um` defaults to 10,000 µm per axis (0 selects preview only).
The worker still enforces its installed plan and motor limits. Bookmark recall
has no limit beyond the motor limits unless `--bookmark-goto-max-um` sets one. `pixi run local-browser --help`
lists the single-axis jog and step options. A submitted immediate command is
tracked separately from its eventual history result. If the acknowledgement is
lost, check history; Finch does not retry the write.

This ports the workstation handoff and adds queued experiment composition.
The legacy guided project/interview editor, proposal workflow, script export,
full microscope calibration/region editors and local dry-run workflow are not
part of this slice. No live operation uses a local RunEngine.

## Live QueueServer controls

Select **Control → QueueServer** after unlocking the workstation. No Tiled
sign-in or selected scan is required. The tile shows the manager, queued and
running plans and history on the left. Click a block to select its tab on the
right: **Queue** shows status and pending plans, **RunEngine** shows controls
above the live console, and **History** shows recent outcomes. **Add Item**
is the manual plan form and links to the Experiment scan builder. **Settings**
includes workstation capabilities. Switching tabs keeps the manual draft. The toolbar beside
the manager and worker status has **Open worker environment** and **Close worker
environment**. Close is enabled for an idle worker. Click **Confirm open** or
**Confirm close** in the toolbar; Finch shows when the manager accepts the
request and when its status confirms the change. **Queue autostart** shows the
manager's current setting. Turn it on to process queued items automatically,
including items submitted by other clients. Turning it off does not stop a
running plan. The console checks for output
every two seconds and follows the newest line. Uncheck **Follow latest** to
read older output while polling continues. Use **Add Item** to prepare a plan;
adding it to the queue and executing it immediately are separate actions. The
confirmation shows the requested operation. Opening the tile only reads state.

The Python service uses the launcher account's `QSERVER_HTTP_SERVER_API_KEY`.
It connects to `https://xf12id2-smi-qs1.nsls2.bnl.gov` by default; set
`QSERVER_HTTP_SERVER_URI` before launch to use another HTTPS QueueServer.
The QueueServer key stays on the server. Locking the workstation or leaving
the tile stops the view; it does not stop a plan already running.

## Working with scans

**Analysis → Derived logbook** browses `smi/derived` newest first using the
same Tiled reader as the scan catalog. It works without selecting a scan.
Click a task or product to read all its recorded metadata (including parameters
and results when present); click a stored variable to inspect its values.
Scroll the compact entry list to load older records automatically, or choose
**Load more entries**. Child lists and large array values have page controls.
Use the `smi/derived` breadcrumb to return to your place, or **Refresh data**
to start again at the newest entries.

1. In **Analysis**, use the filters at the top of the Scans panel to browse **cycle → proposal → project → scans**. Each level shows matching
   scans and the choices beneath it. The initial cycle is the current facility
   cycle, or the remembered choice in this browser session. The newest scans show at once; **Proposal** lists yours
   from the facility API (staff: all of SMI's) with their number of scans, and is remembered on this computer. An
   older cycle asks for a proposal first, because Tiled needs up to a minute to go through a whole cycle
   (`catalog.py` has the measurements). Commissioning proposals show all their scans, which carry no real cycle.
   Without the facility API, as at home, type a proposal number; the list then comes from Tiled, later. **Search**
   refines that scope by name or scan number, and **Detector** and **Taken** by what and when. The selection stays while you search,
   so scans of two cycles can be compared; **Find in loaded scans** filters the results already fetched. Scroll near the bottom for another 25 scans, or use **Load more scans**.
   **Select newest matching scans** takes a bounded selection across pages.
   Click a scan to select it; check additional scans for comparison. On analysis
   pages, use **Collapse scans** to reclaim the column, hover to preview it, or use **Pin scans** to keep it beside the current analysis tool.
   **Compare I(q)** (`IqCompare.jsx`) puts the selected scans in one plot: it processes those not done yet with the
   settings of **Process data**, and offers one detector or both, chosen energies of energy scans, a background scan to
   subtract, shifted curves, and a table or picture to download. Selection and page survive a reload.
   **Scan numbers and saved comparisons** (`SelectionTools.jsx`) selects scans by pasted numbers and ranges such as
   `1146050-1146058` (one Tiled question, the reply names the numbers not found), and keeps named selections in this
   browser. **Copy scan numbers** above the page writes the selection in the same form. **Only measurements**
   (`scanKinds.js`) hides what the plan, motors and name say is alignment or a test shot; it is a guess and says how many it hides.
   **Overview** (`Overview.jsx`, `sampleTable.js`) is one sortable row for each sample of the chosen proposal, read in
   pages of 300 rows from the same catalog search, with an opt-in strip of small pictures (`Thumbs.jsx`).
   In **Explore**, many selected scans load their pictures only when scrolled near (`Visible.jsx`); stepping through a long
   scan reads the next image ahead (`Workstation.read_ahead`); once a scan is processed its I(q) is drawn beside the
   picture (`FrameIq.jsx`), and a SAXS picture shows the beam centre and, with Shift + click, q. **Process data** says the
   expected time first (`estimate.js`, replaced by the last run on this computer).
2. **Metadata → Run documents** opens the start and stop documents. Search by
   key or value; with multiple scans selected, you can also show only differences.
   **Metadata → Baseline / Config** compares baseline and configuration values.
   The first selected UID is primary. In **Primary** or **Explore**, choose the stream for per-arc
   data. In **Explore**, click a scalar point to move the detector cursor.
   Detector previews are decimated in display coordinates; ROI statistics and
   line profiles use the original pixel values. Monochrome images default to log
   color. Only negative, missing and masked pixels are grey; 0 is a measurement and gets
   the lowest color. Zooming in loads every pixel of the visible part.
   Images and reduced maps use the mouse like the Phoebus screens (`imageView.js`): drag or scroll zooms, a double
   click shows the whole image, Shift + click puts a cursor with lineouts, Ctrl + drag takes a line profile. **Auto**
   follows the visible part; moving a limit turns it off and keeps the limits for the next frames. **Grey out mask**
   also greys what the reduction would mask. In **Line profile**, drag without Ctrl or click two endpoints. The floating panel can pin and
   save profiles or **Calculate for all frames**. The waterfall overview shows
   up to 24 evenly spaced frames; use pages to inspect every calculated curve.
   **Intensity histogram** measures the displayed frame. Choose **Rectangle ROI**
   and drag for a region histogram and statistics. **Compute ROI scalars** saves
   per-frame statistics; **Calculate stack histogram** then pools valid pixels
   into common intensity bins. Use the CSV buttons to save measurements. Close
   the panel with Escape or reopen it from the image toolbar. A draft doesn't replace a cached ROI until
   you save definitions or compute. Set **Image view → Grid** to page through frames.
3. **Process data** groups **Process**, **Collection**, **Export** and **Published reductions**.
   **Process** uses smi-tiled's own stream and geometry resolution. The
    scalar/Explore stream selector does not override this. For **Transmission**
    and **Grazing incidence**, set bin counts and use the parameter editor for
   masks, line cuts, peak definitions and advanced kwargs. Batch processing uses
   the same settings for all selected UIDs. Cancellation stops at the next
   progress checkpoint. Earlier completed scans remain available.
   A scan that varies several things in one run (incidence angle, rotation, position, temperature, energy among
   arcs) gets a list for each of them: the joined curve and maps hold one value of each (the value of the first
   image unless chosen), WAXS arc angles are always joined, and every image keeps its own curve, named by what
   it is. Time, position and energy with a value of their own for every image are averaged. The choice is
   `select` in the reduction settings (smi-tiled `scan_axes`); the exported per-image files carry the values.
   A time series is never merged unless asked for ('average of all') and is drawn first as a waterfall (an image of q
   against the elapsed time, and curves shifted apart, `Waterfall.jsx`); energy, temperature, rotation and position offer
   the same view, folded. Where a spliced curve is shown (Process, Compare I(q), the export) one switch shows the single,
   unspliced images instead.
   **Backgrounds** (folded, in Compare I(q), `Backgrounds.jsx`, `references.py`): choose scans, then the scan that is
   their background (suggestions: marked `background`, the same sample, a name like `_bkg`, empty or blank). Energy, WAXS
   arc and incidence angle must agree or it says why not. The factor is 1 or suggested from the monitor readings and
   exposure times. A connection is kept in `references.json` in the cache folder (it survives a restart and a cache
   clearing; nothing is written to the raw data), is named wherever the scans are listed, is subtracted in Compare I(q)
   and goes into the export (`background.json`, `iq_background_subtracted.csv`).
4. Draw cuts on reduced maps or select peak ranges without
   repeating integration. **Compare I(q) curves** lets you sample reference and
   probe q values, normalize at the reference and offset curves into a waterfall.
   Frame and scan comparisons use the same controls. Add reduced scans to
   **Collection** to label, pin or overlay I(q).
5. **Export → Publish to Tiled** shows the `smi/processed/<source_uid>` destinations.
   Confirm to publish a new revision for each selected scan. Process alone
   never publishes. Export requires a full transmission reduction in memory
   and the local SMI writing key; disk-cache previews and GI results do not
   contain the same set of products. Tiled reads use your login, and the writer
   copies the migration run's access tags. Collection file exports are separate.
6. **Published reductions** shows how many publications your login can see for
   the first selected UID, including proposal-grouped results. Open it for the
   latest revision, or choose an earlier one by timestamp and revision ID.
   Use **Merged** or the same frame slider and map tools as in Process. Line
   cuts use full-resolution data from the displayed revision and frame. There
   is no raw stream to select on this page. Browsing does not replace your local Process result.

### Technique datasets in Process

Use the sibling `smi-tiled` checkout containing `reduce_all` and `export_dataset`.
These APIs are required for the new techniques, independently of the beamline
publishing API (`UploadSession(reader=...)` with `close()`). A checkout with
only the early upload stub can still analyze data and download local results.
Choose **GIWAXS**, **GISAXS**, **XRR**, **NEXAFS**, **CD-SAXS** or **Transmission ·
sectors & series**. The primary run is the default. Explicitly opt into a group
only when scans belong to one scientific condition, in the intended order.
Frames and raw detector ROIs use zero-based, stop-exclusive bounds. Enter
comma-separated numbers in the form; use arrays in the advanced JSON editor.

Choose **Product** to inspect maps, frame contributions, sectors, XRR factors,
yield, order fits and other returned variables. Map previews sample at most
400 × 400 points; curves sample at most 10,000. Use **Download dataset** before
the next workflow job to retain the full result. Restore it with
`smi_tiled.load_dataset(path)`. These datasets are separate from the standard
transmission/grazing Collection and ZIP export.

The progress bar shows reported steps, or activity when the reducer supplies
no total. Expand **Processing stages** for elapsed times. Cancellation takes
effect at the next callback or when a non-reporting library call returns.

All processed heatmaps use the same toolbar. Turn off **Log color** to see
zero or negative values. Scrub a stack with the slider, arrow buttons or
zero-based frame index. **Merged** returns to the aggregate when available.
An **I(q) frame** slider changes only curves if no detector map stack was saved.

**Horizontal** and **Vertical** start at the middle of the map. Click or use
the position slider to move the cut, set a width in source bins, or drag a
band to average all bin centers inside its bounds. **Straight line** samples
along a drag using bilinear interpolation and distance in source bins. The
profile uses finite, full-resolution values regardless of color scaling.
Hover for both axis coordinates. **Pin curve** holds a reference as you scrub;
**Save CSV** downloads the current profile. **Inspect** restores zoom. Standard
reductions also support **Add to recipe** for compatible axis-aligned cuts and
the rectangle tool for peak ranges and calibration windows.

### Who can write proposal files?

Launch Finch **as your personal OS account with write access to the proposal
folder**. Tiled sign-in grants catalog access only; it cannot change the user,
group memberships or ACLs of the running process. Finch refuses proposal writes
as `xf12id`, or when it cannot identify the OS account. See the facility's
[proposal directory permissions](https://docs.nsls2.bnl.gov/docs/explanations/concepts/storage.html#proposal-directories).

The collection file-export preview shows the selected scans, formats, naming
pattern and destination. Confirm once to write into a fresh folder. A preview
is single-use, expires after ten minutes, and does not create directories.

Frames, ROI products and the cacheable subset of reduction results are stored
in `${XDG_CACHE_HOME:-$HOME/.cache}/smi-browser-finch/scans/`. Full in-memory
results and collections belong to the current workstation session. See the
[acceptance examples and remaining differences](MIGRATION.md).

For completed scans, Finch retains up to 32 run handles per workstation login,
including the active stream's detector handles. Live and unfinished scans resolve
fresh structure. On flat composite streams the bulk scalar-table read is deferred
until a cache miss. Detector requests use a physical tuple path where supported
and apply the frame slice before converting to NumPy. See the [SMI Tiled access
guide](../../smi-tiled/docs/source/reference/scan-loading-performance.md#efficient-tiled-access).
`tests/test_browse_access.py` checks metadata routes, pixel bytes, and exact
frame values using the installed Tiled client and an offline HTTP transport.

The [second-pass backlog](BACKLOG.md) tracks remaining differences against the
[original functional specification](../../smi-knowledge/SMI-BROWSER-FUNCTIONAL-SPEC.md).
`Workstation(backend=...)` selects the reduction adapter in Python.
`reduction_backend.SmiTiledBackend` is the current implementation; it owns
reduction, result projection, calibration, derived analysis, cache restoration
and export of scientific products. The request cannot select an import path.
