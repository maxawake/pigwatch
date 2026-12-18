# Pigwatch

Run `uv sync --locked` in the checkout and activate it with `source .venv/bin/activate`. The examples use the project root as the working directory. Paths you supply on the command line are relative to your current directory.

- Open the offline pages in `web/`. Move downloaded JSON files to `data/config/` with their original names.
- Keep snapshots, reference images and coat templates in `data/images/`. Image filenames in JSON are relative to this directory. House templates live in `data/images/views/`.
- Recordings and replay output go to `data/videos/`. The database, monitor lock and `settings.env` stay at the project root.

If upgrading from the flat layout, move your existing JSON and image files into these directories before restarting the monitor.

**Teach pigs from a photo or video**

Open web/teach_pigs.html directly in a modern browser. It works offline and starts with five daylight examples from your kitchen clip. The names Fluffy, Stripe and White are editable placeholders for three profiles.

1. If you have saved examples already, import your latest pigs.json first. Open a photo or video from the camera. Dragging pauses playback. The arrow keys step by 0.1 seconds when the frame has focus. If a browser cannot open an AVI recording, use a camera snapshot or convert the clip with FFmpeg using `ffmpeg -i recording.avi -an -pix_fmt yuv420p -c:v libx264 recording.mp4`.
2. Select the pig and lighting. Draw tightly around a distinctive fur pattern. The page scales the whole view to the same 640 by 360 frame as replay. Use an uncropped camera view. Review the thumbnail and choose Add example. Examples can have different sizes. Include several poses. Replace a pig by removing its old samples in both lighting tabs, changing its name and adding new examples.
3. Export pigs.json and place it in `data/config/`. This one file contains names and cropped PNGs. Keep it private. The page does not save edits between sessions. A new export replaces the whole collection when installed. Keep a backup of your previous file.
4. After installation, run the appropriate replay command from the project directory. Daylight is the default. Choose infrared explicitly for night clips. Each run overwrites data/videos/review.avi.

```bash
pigwatch replay day.mp4 --coats
pigwatch replay night.mp4 --coats --infrared
```

For a separate collection use `pigwatch replay day.mp4 --profiles another.json`. Missing examples for one lighting mode skip that profile. If pigs.json is absent, daylight replay uses the original kitchen.json templates. Move pigs.json aside to reproduce the original kitchen experiment. A profile name beside a green box shows which coat matched. Numbers refer to temporary tracks, so a name is a guess about appearance. Matching compares pixel errors averaged over each template. It does not train a neural network. Evaluate on separate recordings. Live monitoring still uses the background or doorway detector.

**House registration after rearranging the cage**

Use the same physical IDs as the included data/images/house-map.jpg. H1 is the dark house, H2 the peaked roof and cross window, H3 the striped roof. These IDs stay with the pads when you move the houses. Check the original numbers if you have already logged time. The tool leaves SQLite untouched.

Install the dependencies below. Use the project directory with settings loaded. Stop monitoring before moving the houses. Take a clean snapshot after the move with no pigs visible, so the same frame can serve as the new background.

```bash
systemctl --user stop pigwatch
pigwatch snapshot
python -m pigwatch.houses data/images/camera.jpg
```

Open data/images/house-map.jpg. Matching runs on demand. The program searches across the enclosure at eight scales using normalized grayscale correlation. The scores are similarities, not probabilities. A missing, ambiguous or conflicting match blocks application. Always check the boxes because an incorrect match can still score well. The included samples come from the daylight video. Infrared, different sides and changes in perspective may need additional examples.

If a house turns or fails to match, open web/teach.html in a browser. Load that same camera.jpg, select its physical ID and drag one box around the house. Download marks.json to `data/config/`. Use the following command and inspect the new map. It adds samples under `data/images/views/` while preserving older ones.

```bash
python -m pigwatch.houses data/images/camera.jpg --teach data/config/marks.json
```

Once satisfied, apply the map using the same empty photo. This backs up an existing areas.json and switches to last-seen tracking with a new background. The service reads changes at startup. Existing pig-hours and occupant counts persist. Correct the counts with set if needed. If running in the foreground, use Ctrl+C to stop and pigwatch run to start.

```bash
python -m pigwatch.houses data/images/camera.jpg --apply
systemctl --user start pigwatch
```

Capture fresh daytime and infrared backgrounds after each rearrangement for 24-hour use. Add the second filename to references in areas.json as described below. Old backgrounds contain the previous furniture positions. Box overlaps stay ambiguous. House outlines can differ from where a pig disappears. Adjust the tracking zones in areas.json if replay shows a systematic offset. Test the map on real entries before trusting the totals.

**Daylight coat matching experiment**

To reproduce the kitchen test, follow installation step 1 below through installing requirements. No camera, Home Assistant, or empty image is needed for this replay. From the pigwatch directory run

```bash
pigwatch replay /path/to/1797159038556_0.mp4 --coats
```

Open data/videos/review.avi. Green boxes mark matching coat patches, not the whole pig. Numbers identify temporary tracks. Blue rectangles are marked house areas for the three houses on the left. If areas.json exists its rectangles override those in kitchen.json. Replay writes no live counts or notifications.

The five tiny PNG samples come from frames 0, 100 and 140 of the supplied daylight clip. OpenCV finds the position with minimum squared color difference, locally within 22 pixels of the previous match or across the enclosure after a miss. The local and global settings in kitchen.json limit the root mean square pixel error. Close matches can merge. Some samples contain background details such as the transparent barrier. Camera movement, changes in posture, lighting and distance can all break a match.

The calibration clip yielded three visible tracks on 931 of 1005 frames, two on 64, one on 8 and zero on the two initial frames. No entries or exits were reported. This measures track count on the same footage used for tuning. It cannot verify identity, doorway crossings or night performance. Try an independent clip with a visible approach, disappearance and return. The --coats option is experimental and replay-only. Live monitoring continues to use the original detector described below.

**Pigwatch on Ubuntu**

Use a fixed camera and the same view for setup and monitoring. The three IDs refer to the three houses on the left. Choose a consistent numbering and ignore the sofa and tunnels. Each pad starts at zero and triggers a Home Assistant persistent notification at 24 cumulative pig-hours. Two pigs sharing a house for one hour add two pig-hours. This is a motion heuristic. It cannot identify animals or see through a wall.

1. Unzip into your home directory so the project is in ~/pigwatch. Use uv and Python 3.14 or later. Run the following in Bash.

```bash
cd ~/pigwatch
uv sync --locked
source .venv/bin/activate
python -m unittest discover -s test
install -m 600 settings.example settings.env
nano settings.env
```

2. Enter the actual camera RTSP URL and your Home Assistant base URL and long-lived access token from your HA profile. The stream path is an example. Percent-encode special characters in camera credentials. Use HTTPS where available. Keep settings.env and camera output private. In each new shell, activate the environment and load the settings.

```bash
cd ~/pigwatch
source .venv/bin/activate
set -a
source settings.env
set +a
pigwatch test-ha
pigwatch snapshot
```

3. Check Home Assistant's notifications panel for the test. This integration uses the REST action persistent_notification.create. It does not configure phone push.

   For last-seen tracking, take the snapshot with the enclosure set up normally and no pigs visible. Rename camera.jpg to empty.jpg and keep it in `data/images/`. Open web/areas.html in a desktop browser and load empty.jpg. On a headless server copy both to your desktop. Drag one rectangle per house around the places where the center of a pig is last visible. Avoid shared paths, tunnels and the sofa. Save areas.json in `data/config/` on Ubuntu. For 24-hour tracking, repeat the empty snapshot in the other lighting mode, name it night.jpg or day.jpg and add the filename to the references list in areas.json. For example, use `"references": ["empty.jpg", "night.jpg"]`. The closest matching reference is selected automatically.

   Green boxes mark pig-sized differences from the reference. Blue boxes show your house areas. A candidate becomes visible after three consecutive frames. After two seconds missing, a track last seen in exactly one house area becomes hidden and starts adding pad time. A disappearance elsewhere stays unknown. Reappearance in the same area is matched to a hidden slot first when no nearby visible track matches. A single remaining hidden house can also be inferred to have lost an occupant if all other tracks are accounted for. Multiple plausible houses can leave a track unresolved. The numbers are temporary tracking slots, not individual animal identities. Status shows the latest positions and timestamps during a run. After a restart, hidden counts persist but positions are relearned. Use set for animals already hidden at startup.

   In areas.json optional top-level settings include delay in seconds (2), contrast in gray levels (24), min_area and max_area in foreground pixels (125 and 2600), and cage as [left, top, width, height] in the resized 640 by 360 image (default [20, 72, 590, 176] based on the supplied screenshot). Tune on replay. A moved bowl, bedding or shadows can resemble a pig. Similar fur and flooring, overlapping animals and missed exits can cause drift. When too much of the scene changes or more than three candidates appear, detection pauses and previously inferred occupancy continues. Check status and refresh reference images after changing the layout.

   For the original doorway mode instead, move areas.json aside and open web/calibrate.html. Mark the approach and threshold in order, close enough that a pig briefly covers both. Place the resulting doors.json in `data/config/`. Having areas.json present selects last-seen mode automatically.

4. Record a short sample when a crossing is likely. Start with the rectangles clear. Replace the filename with the one printed by record. Initial counts are in house order. Replay uses a temporary database and never contacts Home Assistant.

```bash
pigwatch record 60
pigwatch replay data/videos/clip-example.avi --inside 0 0 0
```

Watch data/videos/review.avi and compare every entry and exit with the printed events. In doorway mode only, green means clear and orange means covered. An entry requires outside only, both, doorway only, then clear. Exits reverse the order. Brief approaches should have no effect. If a box never turns orange, move it onto the route or lower the optional contrast setting in that door's JSON object (default 18 gray levels). The optional coverage setting defaults to 0.25 of the box area. Repeat in daylight and infrared. Replay uses frame number divided by nominal FPS. Each replay overwrites data/videos/review.avi.

5. Start with fresh pads. Set any already occupied houses to their actual counts. The example puts one pig in house 2. Omit that command if all houses are empty. Run in the foreground with Ctrl+C to stop.

```bash
pigwatch set 2 1
pigwatch run
```

6. Optionally install the user service after stopping the foreground process. To start at boot without logging in, enable lingering for your account.

```bash
mkdir -p ~/.config/systemd/user
cp pigwatch.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now pigwatch
loginctl enable-linger "$USER"
journalctl --user -u pigwatch -f
```

7. From another shell in the project directory with settings loaded, inspect status and UTC history. After changing pad 2, reset just its usage. Dismiss its HA notification manually. Use set to correct current occupancy independently. These commands work while the service runs.

```bash
pigwatch status
pigwatch history
pigwatch reset 2
pigwatch set 2 0
```

SQLite stores occupancy, pig-seconds and event history in pads.sqlite3. Each interval adds the previous count times elapsed monotonic seconds. Live events use the server's UTC receipt time at crossing confirmation, without reading the camera clock. Normal runs store no video. Pending notifications retry every 15 seconds with a stable ID per house. Restart the service after editing settings or doors.

Check counts at startup and after outages. The monitor reconnects automatically, skips downtime and resumes the last known counts. A crossing during downtime, an infrared switch, two animals moving together, a person cleaning, or a stationary pig at startup can leave counts wrong. In doorway mode, large lighting changes retrain the background after two seconds. Check history for start_or_gap, lighting, blocked, ambiguous and review events. Silent misses are possible. Correcting a count only affects future time. Verify pads manually while evaluating the detector.
