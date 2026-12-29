# Bunnycam

Bunnycam shows when Dippi and Aune last visited either litter box and how long each visit lasted. Two ESP32 cameras send snapshots to a Raspberry Pi 5. From a browser, you can check the boxes, review the detector’s calls, and label frames for the next model.

[Run the app](bunnycam_app/README.md#run-locally) · [Set up phone alerts](bunnycam_app/README.md#phone-alerts) · [Train a model](bunnycam_app/README.md#desktop-training-kit) · [Build a camera mount](hardware/README.md) · [Run tests](#run-tests-before-pushing)

![Bunnycam dashboard with camera previews from both litter boxes](hardware/images/dashboard.png)

*Dashboard preview with illustrated demo frames. The cameras in use send a JPEG about every 30 seconds.*

## What Bunnycam does

| Watch | Review | Improve |
| --- | --- | --- |
| See the latest snapshot and when each rabbit was last detected. | Filter frames by camera, date, recurring hours, or model confidence. | Train on a desktop, upload an ONNX file, and choose a model for each box. |

The visit chart looks back 4, 8, 12, or 24 hours from **Now** on the left. Marker height shows the observed span between confirmed frames. Switch between **Pixel** and **Classic** rabbit markers independently of the page theme. Bunnycam includes Light, Dark, Catppuccin Mauve, and Retro Pixel themes.

**Phone alerts** use ntfy to tell you when a rabbit is overdue and when it returns to a box. Send **Aune** or **Dippi** to the shared topic to check the time since the last sighting, time counted toward the alert, and last visit duration. The **Alerts** page links to frames you can review when the detector misses or misidentifies a rabbit.

## How Bunnycam works

![Bunnycam flowchart showing camera uploads, Raspberry Pi storage and detection, remote access, and the desktop training loop](docs/images/bunnycam-flowchart.png)

## From a camera frame to a model

![Annotations filters with a date window, overnight slider, and confidence ranges](hardware/images/annotation-filters.png)

*Drag to draw or move a range, or enter exact values. Daily hours repeat within the selected date window.*

1. **Review and label.** Draw a box around each visible rabbit. Save an empty frame as a negative example.
2. **Train and evaluate.** Export one camera’s dataset or training kit. Train on Linux, Windows, or in the included notebook. Compare validation scores and check errors on separate visits.
3. **Deploy.** Upload the kit’s ONNX export in **Settings → Detection model**, assign it to a box, and save.

[See the annotation editor and training instructions](bunnycam_app/README.md#building-a-training-dataset)

## Camera hardware

The printable enclosure keeps the camera angle repeatable between sessions. Choose an indexed adjustable mount or a fixed downward mount. Physical fit and strength still need checking on a printed assembly.

![CAD rendering of the adjustable camera mount](hardware/images/adjustable-mount.png)

[Compare mounts and find the STL files](hardware/README.md) · [Camera capture firmware](ESP32_S3_CAM/BunnycamCapture/BunnycamCapture.ino)

## Run tests before pushing

From the repository root, run `bunnycam-ci` to check your current files, including uncommitted edits. The tests use a temporary SQLite database and a local Firefox browser. GitHub Actions runs the checks again after you push.

With `uv` installed, add this alias to `~/.bashrc` and open a new terminal, or paste it into your current Bash session to use it immediately.

```bash
alias bunnycam-ci='uv run --directory bunnycam_app --no-project --python 3.13 --with-requirements requirements.txt --with-requirements requirements-test.txt python -m pytest -qq -p ci_report -o console_output_style=classic'
```

Install Playwright’s Firefox browser once before your first run, or again if Playwright asks for a newer version.

```bash
uv run --directory bunnycam_app --no-project --python 3.13 \
  --with-requirements requirements.txt --with-requirements requirements-test.txt \
  python -m playwright install firefox
```

## Project layout

The [web app](bunnycam_app/README.md) handles JPEG uploads, SQLite metadata, USB image storage, and browser access on the LAN or through Cloudflare Access. The [training experiments](runs/detect/) contain earlier model results. The [Node-RED prototype](node_red/) preserves the original dashboard work.
