# Pigwatch

Run `uv sync --locked` in the checkout and activate it with `source .venv/bin/activate`. Run `pigwatch --help`, `pigwatch replay --help` or `python -m pigwatch.houses --help` for command options. The examples use the project root as the working directory. Paths you supply on the command line are relative to your current directory.

- Open the offline pages in `web/`. Move downloaded JSON files to `data/config/` with their original names.
- Keep snapshots, reference images and coat templates in `data/images/`. Image filenames in JSON are relative to this directory. House templates live in `data/images/views/`.
- Recordings and replay output go to `data/videos/`. The database, monitor lock and `settings.env` stay at the project root.

If upgrading from the flat layout, move your existing JSON and image files into these directories before restarting the monitor.

**Coat samples**

Keep cropped images in `data/images/coats/Loki/`, `data/images/coats/Poppy/` and `data/images/coats/Dolly/`. Pigwatch reads all PNG, JPEG, BMP and WebP files in each named directory when tracking starts. The filename has no effect on identity. Infrared crops live in a separate `ir/` subfolder for each pig. The thresholds in config.json still apply to the corresponding name.

1. Open [Teach pigs](web/teach_pigs.html) locally. In a browser with directory access, select **Open coats folder** and choose `data/images/coats/`. The page loads the existing galleries.
2. Open an uncropped camera image or video, choose the pig and lighting, and drag around a distinctive patch. Drawing pauses playback. The arrow keys step by 0.1 seconds. Keep bedding and other pigs out. The page scales the camera view to the tracker’s 640 × 360 coordinates.
3. Choose **Save PNG** to append the next number, such as `Loki/023.png` or `Poppy/ir/001.png`. Hiding a thumbnail only changes the gallery. To retire a sample, move the file out of that folder.
4. If direct folder access is unavailable, choose **Download PNG** and move the downloaded image to the indicated folder. Start a new replay or restart the monitor to load the changes.

For older JSON collections, use `pigwatch replay day.mp4 --profiles data/config/pigs.json` or the same option with `run`. Only an explicit `--profiles` overrides the folders. Use `--infrared` for night recordings. Lighting selection is manual and profiles without samples in that mode are skipped.

**Video files**

Install FFmpeg with libx264 on the machine running `record` or `replay` (on Ubuntu, `sudo apt install ffmpeg`). Both commands write silent H.264 MP4 files at 640 × 360 in `data/videos/`. Existing AVI inputs can still be replayed. Each successful replay replaces `review.mp4`.

**Home Assistant dashboard**

Pigwatch uses native Home Assistant tiles and buttons. SQLite remains the source of the counters. The dashboard is optional and needs no custom frontend resource or inbound connection to Pigwatch.

1. Merge [helpers.yaml](home-assistant/helpers.yaml) into Home Assistant’s `configuration.yaml`. If you already have an `input_button:` section, copy just the three entries under it. Reload input buttons or restart Home Assistant. Alternatively, create three [button helpers](https://www.home-assistant.io/integrations/input_button/) using the exact entity IDs `input_button.pigwatch_reset_h1`, `input_button.pigwatch_reset_h2` and `input_button.pigwatch_reset_h3`.
2. Add `HA_DASHBOARD=1` to Pigwatch’s private `settings.env` alongside HA_URL and HA_TOKEN. The token must have permission to [publish states](https://contributors.home-assistant.io/core/internals/rest-api/#post-apistatesentity_id) and read the buttons. Keep credentials off the dashboard. Restart `pigwatch run` or its user service.
3. Check Developer Tools → States for `sensor.pigwatch_h1`, `sensor.pigwatch_h2` and `sensor.pigwatch_h3`. In your dashboard editor, add a Manual card and paste [card.yaml](home-assistant/card.yaml). Its [tile cards](https://www.home-assistant.io/dashboards/tile/) show pig-hours, occupancy, pad status and update age.
4. After changing a pad, confirm **Reset H1**, **Reset H2** or **Reset H3**. The next sync clears only that pad’s usage, rearms its alert, and requests dismissal of the old notification. Occupancy stays unchanged. Check that the selected total returns to zero or starts increasing again if occupied.

The monitor syncs about every ten seconds. The first successful poll establishes each button’s baseline and ignores older presses. Subsequent timestamps are saved in SQLite so a restart cannot repeat a reset. Wait for the initial sync before pressing a button. A press during an outage can be processed after reconnection. Hours reset when the request is processed. If Pigwatch stops, the last published values can remain visible until it reconnects. Check the update age. A disconnected camera shows “Camera offline” while the dashboard worker is running. Replays never publish states or consume reset requests.

**Search region and timing**

The magenta ROI in review.mp4 shows the coat search rectangle. Edit `cage` in `data/config/config.json` as [left, top, width, height] in the resized 640 × 360 view. The default [20, 75, 560, 170] covers the floor and kitchen. Allow room for the whole coat patch, including when a pig stands near a wall. House recognition runs independently.

| Setting | Default | Effect |
| --- | ---: | --- |
| live_fps | 10 | Target live detection rate. The camera reader keeps only the newest frame. Replay analyzes every frame. |
| delay | 0.5 s | Time missing in a unique house area before entry confirmation. |
| house_interval | 0.2 s | Check near a hidden pig’s house. For the first 0.8 seconds after entry, check every processed frame. |
| unknown_interval | 0.6 s | Search the whole ROI for an unlocated pig. |
| global_interval | 5 s | Recheck the whole ROI for tracked or hidden pigs. |
| layout_interval | 300 s | Refresh automatic house locations. |

Each visible pig gets a local search within 22 pixels of its last match. The search expands during a brief loss. The last successful template goes first. A match with root mean square error at most 65% of its threshold skips the remaining templates. Otherwise Pigwatch checks all examples. Temporary slots account for three animals. If all slots are accounted for, unidentified hidden pigs can be sought near their houses. Three distinct, confident coat matches outside every house for at least one second and three observations clear stale occupancy counts while retaining accumulated usage.

**House registration after rearranging the cage**

Use the same physical IDs as the included data/images/house-map.jpg. H1 is the dark house, H2 the peaked roof and cross window, H3 the striped roof. These IDs stay with the pads when you move the houses. Check the original numbers if you have already logged time. The tool leaves SQLite untouched.

Install the dependencies below. Use the project directory with settings loaded. Stop monitoring before moving the houses. Take a snapshot after the move with the house features visible.

```bash
systemctl --user stop pigwatch
pigwatch snapshot
python -m pigwatch.houses data/images/camera.jpg
```

Open data/images/house-map.jpg. Matching runs on demand. The program searches across the enclosure at eight scales using normalized grayscale correlation. The scores are similarities, not probabilities. A missing, ambiguous or conflicting match blocks application. Always check the boxes because an incorrect match can still score well. The included samples come from the daylight video. Infrared, different sides and changes in perspective may need additional examples.

If a house turns or fails to match, open web/teach_houses.html in a browser. Load that same camera.jpg, select its physical ID and drag one box around the house. Download marks.json to `data/config/`. Use the following command and inspect the new map. It adds samples under `data/images/views/` while preserving older ones.

```bash
python -m pigwatch.houses data/images/camera.jpg --teach data/config/marks.json
```

For automatic recognition, leave `data/config/areas.json` absent and restart monitoring. Pigwatch checks the layout on startup, after a stream gap and periodically. It extends detected boxes by six pixels on each side. An unresolved layout pauses new entry inference and retries after five seconds. Existing occupants continue accumulating time.

To pin areas manually, open `web/manual_house.html` and draw boxes around the last visible positions. Install its areas.json in data/config. Coat matching uses those boxes instead of periodic recognition and ignores the references field. Remove or move that file after rearranging the houses to resume automatic detection. Check current occupancy with `pigwatch status` and correct it with `pigwatch set` if needed.

For optional background subtraction, use an empty photo and run `python -m pigwatch.houses data/images/camera.jpg --apply` to save a reference and fixed areas. Use `pigwatch run --background` or `pigwatch replay clip.mp4 --background`. Refresh the reference after moving furniture. This mode uses the cage and reference settings from areas.json.

**Replay Loki’s short visit to H3**

With the private recording in place, run

```bash
pigwatch replay data/videos/sample01.mp4 --coats --inside 1 0 0
```

Dolly starts hidden in H1. The initial count supplies no identity. Check that Poppy stays in the kitchen, Loki disappears at H3, reappears near the other side and finally disappears at H2. Replay uses an in-memory database and never contacts Home Assistant.

Open data/videos/review.mp4. Blue boxes show house areas. Green boxes mark every detected patch, including tentative detections. Labels show a coat profile or “Pig” for background detections. The numbers are temporary tracking slots. The bottom of the frame shows occupancy and accumulated pig-seconds for each pad. Divide by 3600 for pig-hours.

Entry and exit times are estimates. A shorter disappearance delay increases false-entry risk. The templates and settings were calibrated on the same recordings. Test other footage before trusting the totals. A zero-track warning means there were no confirmed detections. Check the lighting mode, examples and search rectangle before interpreting the occupancy.

**Pigwatch on Ubuntu**

Use a fixed camera and the same view for setup and monitoring. The three IDs refer to the three houses on the left. Choose a consistent numbering and ignore the sofa and tunnels. Each pad starts at zero and triggers a Home Assistant persistent notification at 24 cumulative pig-hours. Two pigs sharing a house for one hour add two pig-hours. Coat matches are estimates. Hidden occupancy is inferred from the last sighting.

1. Unzip into your home directory so the project is in ~/pigwatch. Use uv and Python 3.14 or later. Run the following in Bash.

```bash
cd ~/pigwatch
uv sync --locked
source .venv/bin/activate
python -m unittest discover -s test
test -e settings.env || install -m 600 settings.example settings.env
nano settings.env
```

2. Enter the actual camera RTSP URL and your Home Assistant base URL and long-lived access token from your HA profile. The stream path is an example. Percent-encode special characters in camera credentials. Use HTTPS where available. Keep settings.env and camera output private. Pigwatch reads settings.env from the project root automatically. Exported environment variables take precedence.

```bash
cd ~/pigwatch
source .venv/bin/activate
pigwatch test-ha
pigwatch snapshot
```

3. Check Home Assistant's notifications panel for the test. This integration uses the REST action persistent_notification.create. It does not configure phone push.

   Check the camera view and make sure the physical houses are recognizable. A candidate becomes visible after three consecutive detections. A disappearance outside a unique house stays unknown. A hidden pig’s return takes three detections to confirm. Status shows the latest positions and timestamps during a run. Counts persist across restarts. Positions are relearned.

4. Record a short sample when a crossing is likely. Replace the filename with the one printed by record. Initial counts are in house order. Replay uses a temporary database and never contacts Home Assistant.

```bash
pigwatch record 60
pigwatch replay data/videos/clip-example.mp4 --inside 0 0 0
```

Watch data/videos/review.mp4 and compare every entry and exit with the printed events. Check the track labels during occlusions. Repeat in daylight and infrared. Replay uses video timestamps with a nominal FPS fallback and includes the final frame’s duration. Each replay overwrites data/videos/review.mp4.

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

SQLite stores occupancy, pig-seconds and event history in pads.sqlite3. Each interval adds the previous count times elapsed monotonic seconds. Live events use the server's UTC receipt time at crossing confirmation, without reading the camera clock. Normal runs store no video. Pending notifications retry every 15 seconds with a stable ID per house. Restart the service after editing settings or areas.json.

Check counts at startup and after outages. The monitor reconnects automatically, skips downtime and resumes the last known counts. A crossing during downtime, an infrared switch, two animals moving together, a person cleaning, or a stationary pig at startup can leave counts wrong. Check history for start_or_gap, reference_change and review events. Silent misses are possible. Correcting a count only affects future time. Verify pads manually while evaluating the detector.
