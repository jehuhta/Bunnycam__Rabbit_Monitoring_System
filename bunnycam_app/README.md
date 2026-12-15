# Bunnycam Rabbit Monitor

A small Raspberry Pi web app for receiving ESP32 JPEG frames, checking camera and storage health, and reviewing frames for a future labeled dataset. It uses FastAPI, SQLite, and Pillow. Rabbit detection and alerts are not connected yet; the dashboard labels those values as unavailable rather than guessing.

## Dashboard features

- Dashboard, Annotations, and Settings tabs for camera/sighting status, frame review/balance, and app preferences.
- Auto-updating latest-frame previews and upload freshness for each camera; the dashboard checks for new frames every 5 seconds. The current ESP32 firmware sends stills about every 30 seconds, so previews are refreshed snapshots rather than continuous video.
- Per-rabbit last-seen timers and warning/alert colors and thresholds. The detector is not connected yet; a future detector can report sightings to `PUT /api/captures/{capture_id}/detections`.
- The annotation queue summarizes kept reviewed frames with Aune, Dippi, and empty-frame counts, including a per-camera filter. Frames with both rabbits count in each rabbit total; unlabeled kept frames are reported separately.
- USB/filesystem capacity, free space, mount point, and a configurable low-space warning threshold.
- Per-box display names, quiet-hour preferences, and brief, extended, and optional overstay thresholds in seconds.
- Per-rabbit warning and alert durations and color choices. Phone notification delivery is not connected; ntfy is planned for after the detector is ready.
- Keep/discard review queue for collected images.
- Manual Aune/Dippi bounding-box labeling and camera-specific YOLO dataset export.
- Versioned `.pt` model upload and selection from the dashboard. The selected checkpoint is stored for the future detector; inference is not connected yet.

Catppuccin Mauve is the default theme; Light and Dark are also available. Theme choice is saved in the browser.

Quiet hours, visit thresholds, overstay preferences, and rabbit warning/alert thresholds are saved settings for the future detection and alert system. Dashboard sighting timers stay empty until a detector posts results. Phone notifications are not configured yet.

The dashboard also groups detector frames into visit sessions (90 seconds between frames starts a new visit) and plots visits from the previous 30 days by local start time and observed duration. A single-frame visit has a zero-second observed span. The chart remains empty until sightings are recorded.

Automatic image cleanup is disabled by default. Settings can expire unreviewed frames by age in days, or delete discarded frames eight hours after discard. Existing discarded frames get an eight-hour grace period from the upgrade. Kept frames and their annotations are exempt. Cleanup runs on save and hourly while the app is running.

## Building a training dataset

Choose **Annotate** on a captured frame, select Aune or Dippi, and drag a box around each visible rabbit. Saving with no boxes marks a reviewed frame as a negative example and keeps it for training. Discarded frames are excluded from exports. From the Annotations tab, export a ZIP for each camera; it contains `images/train`, `images/val`, `labels/train`, `labels/val`, `dataset.yaml`, a ready-to-run `train_bunnycam.ipynb` notebook, and a README with counts and a sample training command. Open the notebook from the extracted folder and run its cells in order. Empty label files are included for negative examples. The current export uses a deterministic image-ID split for train and validation, so inspect it before training and avoid treating the validation result as final when frames are near-duplicates.

Upload versioned checkpoints from **Settings → Detection model**. Each box has its own model selection; choose **No model selected** to pause that box. The worker only loads trusted checkpoints placed by the Pi operator in `bunnycam_app/pilot_weights`, outside the upload directory. A checkpoint in the upload list stays disabled until it is approved on the Pi.

In the annotator, `1` selects Aune and `2` selects Dippi; use the left mouse button to drag a box. `R` resets all boxes, Space saves and advances, and `E` discards and advances. `←` / `→` moves through the current image filter. Matching buttons are also available.

### Desktop training kit

Choose **Train a model**, then select a box to configure a YOLO11 starter checkpoint and download a training kit. Extract the ZIP on a Linux desktop with Python 3 and venv support, then run `bash train.sh` from the extracted folder. The launcher prints the settings and asks before creating a local environment or downloading packages and weights. Training runs on that desktop and saves a candidate checkpoint and metrics under `model/`. Ultralytics is version-pinned and the runner records the resolved package versions after training. The kit uses the export's image-based validation split, so compare candidates on separate visits before judging accuracy. The dataset and notebook are also available as a separate download.

For Windows, select **Windows (64-bit)** in the training form. Install 64-bit Python 3.10–3.13, extract the ZIP, and run `py -3.12 launch_training.py` from Windows Terminal if using Python 3.12. The launcher runs Python directly inside its own local environment. **Automatic** uses the CPU build on Windows. Select **NVIDIA GPU** for the CUDA 12.8 build with a compatible NVIDIA driver. To reuse a Windows workspace, pass the newly extracted kit path as an argument to the launcher.

After training succeeds, the launcher offers to delete the local `.venv`. Keep it for faster repeat runs, or delete it to reclaim space. Either choice keeps previous models and results.

To train with a new export in the same workspace, extract the new ZIP into a separate folder. From your original training folder, run `bash train.sh "/path/to/newly-extracted-kit"`. After confirmation it replaces the images, labels, dataset YAML, and training config, while preserving the previous runs and any kept environment.

## Run locally

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8081
```

Open `http://<pi-address>:8081/` on the LAN or use `https://bunnycam.org/images` through Cloudflare Access. The current ESP32 sketch can post to `http://<pi-address>:8081/upload?type=normal`; it sends the JPEG as the raw request body. Set `device` in the query string to identify the camera, for example `?type=normal&device=camera1`.

The app stores images and its SQLite database under `BUNNYCAM_DATA_DIR`, defaulting to `bunnycam_app/data`. A systemd service should set this to a persistent path on the USB drive. Storage health reports the filesystem containing this data directory.

The upload endpoint has a 10 MiB limit and accepts JPEG only. Keep the port on the home LAN; do not expose it directly to the internet. For remote use, put the website behind the configured Cloudflare Access policy.

## Cloudflare Tunnel

The Pi can run a locally-managed `cloudflared` tunnel using the user-level unit in `deploy/cloudflared-dataset.service`. The unit reads `/home/bunnycam/.cloudflared/config.yml`, which contains the tunnel UUID, local ingress rules, and path to the tunnel-specific credential JSON. Keep the credential and account certificate private and do not commit them. For `datasets.bunnycam.org`, create an Access application with the desired email policy before adding the DNS route.
