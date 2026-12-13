# Bunnycam

**A work-in-progress rabbit litter-box monitoring project for Dippi and Aune.**

Bunnycam is being built around two cameras, one at each litter box. The current Raspberry Pi 5 app collects frames, helps us review and annotate them, and exports camera-specific datasets for training a new detection model.

> **Current status:** the app is a data-collection and annotation MVP. Automated rabbit detection, visit tracking, and health alerts are not connected yet. Do not rely on Bunnycam for health decisions.

## What works today

- ESP32-S3 cameras upload JPEG frames over the local Wi-Fi network.
- The dashboard auto-refreshes each camera's latest frame and connection freshness, plus USB storage capacity and free space. It checks for new uploads every 5 seconds; the current ESP32 firmware sends stills about every 30 seconds, so the previews are not continuous video.
- The dashboard has per-rabbit last-seen timers, ready for the detector to report sightings.
- A sightings scatter plot is ready to show visits by local time of day and observed duration, using the Aune and Dippi illustrations as its point markers. It fills in once the detector is connected.
- The review queue lets us keep or discard frames, filter by camera, and compare kept-frame counts for Aune, Dippi, and empty-box examples.
- The annotator supports bounding boxes for Aune and Dippi, negative examples, and keyboard shortcuts.
- A separate Settings tab stores warning/alert durations and colors, camera settings, model selection, storage thresholds, and opt-in image retention cleanup. Phone notifications are planned after the detector is ready.
- Each camera can export a YOLO-ready ZIP with images, labels, and a dataset YAML file.
- `.pt` model files can be uploaded and selected in the UI, but the selected model does not run inference yet.
- Camera labels, quiet hours, brief and extended visit thresholds, and the optional overstay setting can be saved for later. They do not trigger detections or alerts yet.

The Catppuccin Mauve theme is the default, with Light and Dark themes also available.

## Current architecture

```text
DFRobot ESP32-S3 AI Camera V1.1
        │ JPEG over Wi-Fi
        ▼
FastAPI app on Raspberry Pi 5
   ├── Dashboard and annotation UI
   ├── SQLite metadata
   └── Image and dataset files (configurable USB-backed data directory)

Remote browser access, when enabled, is routed through Cloudflare Tunnel and Cloudflare Access.
```

The Pi receives images and serves the interface. The new detection pipeline is planned, not active. We are creating fresh, separately exportable datasets for the two litter-box cameras; the older YOLO notebooks, checkpoints, and training runs in this repository are experiments and do not power the current app.

## Screenshots and CAD previews

The web UI screenshots use synthetic example frames and a temporary local demo app. Storage and camera status values shown are illustrative; they are not live readings from the Raspberry Pi.

### Web app

![Dashboard with camera previews, model controls, storage health, and last-sighting placeholders](hardware/images/dashboard.png)

![Dashboard settings for quiet hours, visit duration labels, overstay warnings, and health thresholds](hardware/images/dashboard-settings.png)

![Annotation queue with camera filtering, review state, and Aune/Dippi label counts](hardware/images/annotation-queue.png)

![Bounding-box annotator with Aune and Dippi labels and keyboard shortcuts](hardware/images/annotator.png)

### ESP32 camera enclosure and mounts

These are previews of the current OpenSCAD designs. The enclosure and mounts still need a physical fit and strength check after printing.

![Open rear enclosure showing board mounts, USB-C opening, and hinge ears](hardware/images/enclosure-rear.png)

![ESP32 camera enclosure on the adjustable wall mount](hardware/images/adjustable-mount.png)

![ESP32 camera enclosure on the fixed downward-angle wall mount](hardware/images/fixed-down-mount.png)

## Repository map

- [`bunnycam_app/`](bunnycam_app/README.md) — web app, local setup, dataset export, and deployment notes.
- [`ESP32_S3_CAM/BunnycamCapture/`](ESP32_S3_CAM/BunnycamCapture/BunnycamCapture.ino) — camera capture and upload firmware. Put Wi-Fi credentials in your local `secrets.h`; do not commit real credentials.
- [`hardware/`](hardware/README.md) — enclosure and wall-mount CAD/STL files. The designs still need a physical fit check.
- `YOLO/` and `runs/detect/` — earlier training experiments and results.
- `node_red/` — an earlier dashboard prototype; the current dataset app uses FastAPI.

## Run the app locally

Follow the detailed instructions in [`bunnycam_app/README.md`](bunnycam_app/README.md). In brief, the app runs on the Pi at `http://<pi-address>:8081/`; the annotation queue is at `/images`. Configure remote access through Cloudflare Access rather than exposing the app port directly to the internet.

## Next milestone

Collect and review useful frames from both cameras, keep each camera's position stable while its dataset is being collected, then train and evaluate a new model. Detection, visit-duration tracking, sleep-time handling, and alerts will come after the dataset and model pipeline are ready.

