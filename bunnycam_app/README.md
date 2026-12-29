# Bunnycam web app

The Raspberry Pi receives JPEGs from both cameras, stores frames and labels, and runs an approved detector for each box.

| View | What you can do |
| --- | --- |
| Dashboard | Check camera freshness, each rabbit’s last sighting, and visits over the past 4, 8, 12, or 24 hours. |
| Annotations | Filter by camera, date, recurring hours, or confidence. Review the balance of Dippi, Aune, and empty frames before training. |
| Views | Build a dashboard of visit counts, durations, and time between visits. |
| Visit records | Log or correct visits, query visits, alerts and camera uptime, and export CSV results. |
| Alerts | Check overdue rabbits, active overstays, and camera or detector problems. Open the relevant frames for review. |
| Settings | Assign models, adjust preview colors, check USB space, and configure sleep hours, phone alerts, and image retention. |

![Annotations page showing the date, daily-hours, and confidence sliders](../hardware/images/annotation-filters.png)

**Date and time range** is one continuous window. The slider starts at four days ago and expands when you type a date outside it. **Daily hours** repeats within that window and can cross midnight. Both use the timezone in Settings. Each rabbit’s confidence slider filters recorded model scores. Drag on any track to select a range, drag the highlighted band to move it, then choose **Apply filters**.

The dashboard checks for uploads every five seconds. A visit requires two confident detections of the same rabbit in the last three analyzed frames from the same camera, at most 90 seconds apart. The visit starts at the first detection. The alert timer uses the end of the latest visible visit, including manual entries and corrections. Deleting a false visit restores the previous timer. Weak scores can keep a visit open, but an isolated detection cannot extend it. Roughly 90 seconds of analyzed frames with zero confidence closes the visit. Camera downtime does not count toward decay.

Automatic image cleanup is disabled by default. Settings can expire unreviewed frames by age in days, or delete discarded frames eight hours after discard. Existing discarded frames get an eight-hour grace period from the upgrade. Kept frames and their annotations are exempt. Cleanup runs on save and hourly while the app is running.

## Query current alerts

In **Visit records**, run a read-only SQL query or export its results as CSV. Each query rebuilds the `alerts` table from the issues on the Alerts page. Resolved issues disappear from the next query.

```sql
SELECT kind, severity, rabbit_id, device_id, elapsed_seconds, threshold_seconds
FROM alerts
ORDER BY elapsed_seconds DESC;
```

For `missed_visit`, the timer starts at the last sighting and excludes configured sleep hours. For `overstay`, it measures the observed visit duration. For `camera_offline`, it measures time since the last upload. The `observed_at` column gives the corresponding sighting, visit start or upload time. Fields without a relevant value are NULL.

Join active overstays to their visits using `visit_id`.

## Camera uptime

The dashboard shades periods when a camera stopped uploading. Overlapping outages appear darker. The read-only `uptime` table in **Visit records** lists each camera’s online and offline intervals in UTC. It uses retained uploads and the current camera timeout, so changing the timeout or deleting frames can change the history. The first retained upload starts the timeline. An ongoing interval ends at the query time.

```sql
SELECT device_id, SUM(duration_seconds) AS offline_seconds
FROM uptime
WHERE state = 'offline'
GROUP BY device_id;
```

## Phone alerts

The [ntfy service](deploy/bunnycam-ntfy.service) checks the dashboard’s alert timers every 10 seconds. With automatic alerts enabled, it sends one missed-visit alert per overdue period. The timer excludes configured rabbit sleep hours for the last box visited. A new sighting that brings the rabbit back within range triggers one return update. A return confirms a visit to the box, so eating still needs visual confirmation.

Each camera sends one offline alert when its last upload exceeds the configured timeout, then one recovery update when uploads resume. Cameras that have never uploaded stay quiet. In **Phone notification tests**, choose a box and select **Offline** or **Back online** under **Camera tests**. Tests use the saved priorities and leave the automatic alert state alone.

1. Start the ntfy service on the Pi using the [service instructions below](#raspberry-pi-services).
2. In **Settings → Phone notification tests → Show ntfy topic**, copy the topic. Subscribe each phone to it in the ntfy app using `ntfy.sh`. Keep the topic private because anyone with its name can read and post messages.
3. In **Settings → Phone alerts**, choose priorities and save. Use the test buttons to check delivery. The overstay button sends a test, while active overstays appear on **Alerts**.
4. On Android, open **ntfy → Settings → Channel settings** and choose a sound for each priority. The available categories are **Max, High, Default, Low, and Min**. [Android notification channels](https://docs.ntfy.sh/subscribe/phone/#message-priority)

| Notification | Default priority |
| --- | --- |
| Missed-visit and camera offline alerts, including tests | Max |
| Rabbit return and camera recovery updates, including tests | High |
| Name reply | Default |

Send **Aune** or **Dippi** as the entire message in the topic. Capitalization doesn’t matter. Bunnycam replies with the time since the last sighting, the time counted toward the alert, and the last visit’s duration. Name replies work even when the rabbit is within range or automatic alerts are disabled.

The shared topic allows one name reply every 15 seconds across both rabbits and all phones. Extra requests during that interval are ignored. Settings tests have a separate 15-second limit and return HTTP 429 with a `Retry-After` header if sent too soon. Automatic alerts and return updates run independently.

## Building a training dataset

![Annotation editor with labeled demo rabbits](../hardware/images/annotator.png)

Choose **Annotate**, select Aune or Dippi, and drag a box around each visible rabbit. Saving without boxes keeps the frame as a negative example. Exports exclude discarded frames.

| Shortcut | Action |
| --- | --- |
| `1` / `2` | Select Aune / Dippi |
| `←` / `→` | Move through the current image filter |
| `R` | Reset boxes |
| Space | Save and advance |
| `E` | Discard and advance |

Each camera’s dataset ZIP includes train and validation images, YOLO labels, `dataset.yaml`, and `train_bunnycam.ipynb`. The notebook includes a validation summary for precision, recall, and mAP as well as an ONNX export cell. Use separate visits or footage from another day to compare models, since neighboring frames can be nearly identical.

### Deploy a model

Upload the versioned `.onnx` from the training kit or notebook in **Settings → Detection model**. Select it for the camera and save. The upload expects a fixed 640-pixel YOLO11 export with embedded weights and two classes, Aune and Dippi.

For trusted legacy `.pt` checkpoints, the web app lists uploads from `BUNNYCAM_DATA_DIR/models`. The same filename must be present in `bunnycam_app/pilot_weights` on the Pi before it is selectable.

### Desktop training kit

Choose **Train a model**, then select a box to configure a YOLO11 starter checkpoint and download a training kit. Extract the ZIP on a Linux desktop with Python 3 and venv support, then run `bash train.sh` from the extracted folder. The launcher prints the settings and asks before creating a local environment or downloading packages and weights. Training runs on that desktop and saves a candidate checkpoint, an uploadable ONNX file, and metrics under `model/`. Ultralytics is version-pinned and the runner records the resolved package versions after training. The kit uses the export's image-based validation split, so compare candidates on separate visits before judging accuracy. The dataset and notebook are also available as a separate download.

For Windows, select **Windows (64-bit)** in the training form. Install 64-bit Python 3.10–3.13, extract the ZIP, and run `py -3.12 launch_training.py` from Windows Terminal if using Python 3.12. The launcher runs Python directly inside its own local environment. **Automatic** uses the CPU build on Windows. Select **NVIDIA GPU** for the CUDA 12.8 build with a compatible NVIDIA driver. To reuse a Windows workspace, pass the newly extracted kit path as an argument to the launcher.

After training succeeds, the launcher offers to delete the local `.venv`. Keep it for faster repeat runs, or delete it to reclaim space. Either choice keeps previous models and results.

To train with a new export in the same workspace, extract the new ZIP into a separate folder. From your original training folder, run `bash train.sh "/path/to/newly-extracted-kit"`. After confirmation it replaces the images, labels, dataset YAML, and training config, while preserving the previous runs and any kept environment.

## Run locally

```sh
cd bunnycam_app  # from the repository root
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8081
```

Open `http://127.0.0.1:8081/` on the host running Bunnycam. LAN requests can only use `POST /upload`. The current ESP32 sketch can post to `http://<pi-address>:8081/upload?type=sample`; it sends the JPEG as the raw request body. Set `device` in the query string to identify the camera, for example `?type=sample&device=bunnycam-cam-1`.

The app stores images and its SQLite database under `BUNNYCAM_DATA_DIR`, defaulting to `bunnycam_app/data`. A systemd service should set this to a persistent path on the USB drive. Storage health reports the filesystem containing this data directory.

The upload endpoint has a 10 MiB limit and accepts JPEG only. Keep the port on the home LAN; do not expose it directly to the internet. For remote use, put the website behind the configured Cloudflare Access policy.

## Raspberry Pi services

Use separate Python environments for the [web service](deploy/bunnycam-web.service) and the [detector](deploy/bunnycam-pilot.service). Install `requirements.txt` for the web app and `requirements-detector-onnx.txt` alongside Ultralytics in the detector environment. Configure both services with the same `BUNNYCAM_DATA_DIR`.

The notification service uses the web app’s Python environment and the same data directory. From `bunnycam_app` on the Pi, check the paths in the unit file, then install it for the user running Bunnycam.

```sh
mkdir -p ~/.config/systemd/user
cp deploy/bunnycam-ntfy.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now bunnycam-ntfy.service
```

## Cloudflare Tunnel

The deployed hostname is `bunnycam.org`. Point the tunnel at `http://127.0.0.1:8081` on the Pi. Protect the entire hostname with Cloudflare Access. The dashboard and API require a connection to the loopback address, including requests from the detector.

The example [tunnel service](deploy/cloudflared-dataset.service) uses `~/.cloudflared/config.yml` for the tunnel ID, credential path, and ingress rules. Keep the tunnel credentials and Cloudflare account certificate private.
