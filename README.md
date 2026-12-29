# Bunnycam

**When did Dippi and Aune last visit a litter box, and how long did they stay?**

Bunnycam uses two ESP32-S3 cameras and a Raspberry Pi 5 to track each rabbit’s visits. You can check both boxes in your browser and get a phone alert when a rabbit is overdue.

<p align="center">
  <img src="docs/images/upright-ears.webp" width="42%" alt="Rabbit with upright ears sitting in a hay-filled litter box">
  <img src="docs/images/lop-ears.webp" width="42%" alt="Rabbit with floppy ears sitting in the same litter box">
  <br>
  <em>Two visits caught by Bunnycam.</em>
</p>

[Run the app](bunnycam_app/README.md#run-locally) · [Set up the Pi](bunnycam_app/README.md#raspberry-pi-services) · [Enable phone alerts](bunnycam_app/README.md#phone-alerts) · [Train a model](bunnycam_app/README.md#desktop-training-kit) · [Print a mount](hardware/README.md) · [Run tests](#run-tests-before-pushing)

## Check the latest visits

| [Dashboard](hardware/images/dashboard.png) | [Settings](hardware/images/dashboard-settings.png) |
| --- | --- |
| ![Dashboard with two camera previews and the latest sightings](hardware/images/dashboard.png) | ![Settings for each box, including quiet hours and visit thresholds](hardware/images/dashboard-settings.png) |
| See the latest snapshot from each box and when each rabbit last appeared. | Set sleep hours and alert thresholds for each box. |

*The app screenshots use illustrated demo frames. Select a screenshot to see it full size.*

- **Read the timeline.** Start at **Now** on the left and look back 4, 8, 12, or 24 hours. Each marker’s height shows the time between the first and last confirmed frames of a visit.
- **Explore patterns.** Use **Views** to compare visit counts, durations, and time between visits. In **Visit records**, correct a visit or export results as CSV.
- **Customize the display.** Choose Pixel or Classic rabbit markers with any of the four themes (Light, Dark, Catppuccin Mauve, or Retro Pixel).

## Get phone alerts

Bunnycam uses [ntfy](bunnycam_app/README.md#phone-alerts) to tell you when a rabbit is overdue and when it returns. You can also get notified when a camera goes offline and when it starts uploading again.

Send **Aune** or **Dippi** to the shared topic to check the time since the last sighting, how much time counts toward the alert, and how long the last visit lasted. If the detector misses or misidentifies a rabbit, open **Alerts** to review the relevant frames.

## How Bunnycam works

![Camera uploads flow through the Raspberry Pi to storage, detection and the dashboard. Labeled frames feed desktop training, and the trained model returns to the Pi.](docs/images/bunnycam-flowchart.png)

1. **Capture.** Each camera sends a JPEG over Wi-Fi about every 30 seconds.
2. **Detect.** The Pi stores images on USB and records metadata in SQLite. It runs the model assigned to each box.
3. **Record a visit.** Two confident detections of the same rabbit in the last three analyzed frames from one camera, at most 90 seconds apart, confirm a visit. Bunnycam counts from the first detection.

Open the [web app](bunnycam_app/README.md) on your local network or connect remotely through [Cloudflare Tunnel and Access](bunnycam_app/README.md#cloudflare-tunnel).

## Train a detector

| [Find frames](hardware/images/annotation-filters.png) | [Label rabbits](hardware/images/annotator.png) |
| --- | --- |
| ![Date, daily hours and confidence sliders in the annotation queue](hardware/images/annotation-filters.png) | ![Annotation editor with a bounding box around each illustrated rabbit](hardware/images/annotator.png) |
| Filter by camera, date, recurring hours, or confidence. Drag to select a range or enter exact values. | Draw a box around each visible rabbit and select its name. Save an empty frame as a negative example. |

1. **Export** one camera’s dataset or [desktop training kit](bunnycam_app/README.md#desktop-training-kit).
2. **Train** on Linux, Windows, or in the included notebook. Compare validation scores and review errors on separate visits.
3. **Deploy** the exported ONNX file in **Settings → Detection model**. Choose the model for the box and save.

[Annotation guide](bunnycam_app/README.md#building-a-training-dataset) · [Model requirements](bunnycam_app/README.md#deploy-a-model) · [Earlier training results](runs/detect/)

## Build a camera mount

The printable enclosure holds the ESP32-S3 camera at a repeatable angle.

| Adjustable mount | Fixed mount |
| --- | --- |
| ![CAD rendering of the adjustable bracket and enclosure](hardware/images/adjustable-mount.png) | ![CAD rendering of the fixed downward bracket and enclosure](hardware/images/fixed-down-mount.png) |
| Choose from five positions between 0° and 40° in 10° steps. | Mount the camera at a fixed 20° downward angle. |

Print the fit gauge first. Check the fit and strength of one assembled mount before printing the second.

[Assembly guide](hardware/README.md) · [STL files](hardware/stl/) · [Camera firmware](ESP32_S3_CAM/BunnycamCapture/BunnycamCapture.ino)

## Run tests before pushing

Run `bunnycam-ci` from the repository root to test your current files, including uncommitted edits. The suite uses a temporary SQLite database and local Firefox. GitHub Actions repeats the checks after you push.

<details>
<summary>Set up the test command with uv and Firefox</summary>

With `uv` installed, run this command once to install Playwright’s Firefox browser. Repeat it if Playwright asks for a newer version.

```bash
uv run --directory bunnycam_app --no-project --python 3.13 \
  --with-requirements requirements.txt --with-requirements requirements-test.txt \
  python -m playwright install firefox
```

Paste the alias into your current Bash session. To keep it for future sessions, add it to `~/.bashrc` and open a new terminal.

```bash
alias bunnycam-ci='uv run --directory bunnycam_app --no-project --python 3.13 --with-requirements requirements.txt --with-requirements requirements-test.txt python -m pytest -qq -p ci_report -o console_output_style=classic'
```

</details>

## Project history

The [Node-RED prototype](node_red/) contains the original dashboard work.
