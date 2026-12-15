# Bunnycam web app

The Raspberry Pi receives JPEGs from both cameras, stores frames and labels, and runs an approved detector for each box. The browser provides three views.

| View | What you can do |
| --- | --- |
| Dashboard | Check camera freshness, each rabbit’s last sighting, and visits over the past 4, 8, 12, or 24 hours. |
| Annotations | Filter by camera, date, recurring hours, or confidence. Review the balance of Dippi, Aune, and empty frames before training. |
| Settings | Assign models, adjust preview colors, check USB space, and configure sleep hours and image retention. Phone notifications are planned. |

![Annotations page showing the date, daily-hours, and confidence sliders](../hardware/images/annotation-filters.png)

**Date and time range** is one continuous window. The slider starts at four days ago and expands when you type a date outside it. **Daily hours** repeats within that window and can cross midnight. Both use the timezone in Settings. Each rabbit’s confidence slider filters recorded model scores. Drag on any track to select a range, drag the highlighted band to move it, then choose **Apply filters**.

The dashboard checks for uploads every five seconds. Visits are tracked separately for each rabbit and camera. A confirmed detection starts or reinforces a visit. Weak scores can sustain it, and roughly 90 seconds of analyzed frames with zero confidence closes it. Camera downtime does not count toward decay. The chart shows the span between confirmed frames, so a single-frame visit appears at zero seconds.

Automatic image cleanup is disabled by default. Settings can expire unreviewed frames by age in days, or delete discarded frames eight hours after discard. Existing discarded frames get an eight-hour grace period from the upgrade. Kept frames and their annotations are exempt. Cleanup runs on save and hourly while the app is running.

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

Open `http://<pi-address>:8081/` on the LAN. The current ESP32 sketch can post to `http://<pi-address>:8081/upload?type=sample`; it sends the JPEG as the raw request body. Set `device` in the query string to identify the camera, for example `?type=sample&device=bunnycam-cam-1`.

The app stores images and its SQLite database under `BUNNYCAM_DATA_DIR`, defaulting to `bunnycam_app/data`. A systemd service should set this to a persistent path on the USB drive. Storage health reports the filesystem containing this data directory.

The upload endpoint has a 10 MiB limit and accepts JPEG only. Keep the port on the home LAN; do not expose it directly to the internet. For remote use, put the website behind the configured Cloudflare Access policy.

## Raspberry Pi services

Use separate Python environments for the [web service](deploy/bunnycam-web.service) and the [detector](deploy/bunnycam-pilot.service). Install `requirements.txt` for the web app and `requirements-detector-onnx.txt` alongside Ultralytics in the detector environment. Configure both services with the same `BUNNYCAM_DATA_DIR`.

## Cloudflare Tunnel

The deployed hostname is `bunnycam.org`. One hostname rule forwards the dashboard, `/annotations`, `/settings`, and the app’s API to port 8081 on the Pi. Protect the entire hostname with a Cloudflare Access email policy before forwarding traffic to Bunnycam.

The example [tunnel service](deploy/cloudflared-dataset.service) uses `~/.cloudflared/config.yml` for the tunnel ID, credential path, and ingress rules. Keep the tunnel credentials and Cloudflare account certificate private.
