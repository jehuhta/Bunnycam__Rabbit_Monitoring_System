# Bunnycam web app

The Raspberry Pi receives JPEGs from both cameras, stores frames and labels, and runs an approved detector for each box. The browser provides three views.

| View | What you can do |
| --- | --- |
| Dashboard | Check camera freshness, each rabbit’s last sighting, and visits over the past 4, 8, 12, or 24 hours. |
| Annotations | Filter by camera, date, recurring hours, or confidence. Review the balance of Dippi, Aune, and empty frames before training. |
| Settings | Assign models, adjust preview colors, check USB space, and configure sleep hours and image retention. Phone notifications are planned. |

![Annotation editor showing labeled demo rabbits](../hardware/images/annotator.png)

The dashboard checks for uploads every five seconds. Visits group detections of the same rabbit until a gap exceeds 90 seconds. Marker height shows the observed time between the first and last detected frames.

Automatic image cleanup is disabled by default. Settings can expire unreviewed frames by age in days, or delete discarded frames eight hours after discard. Existing discarded frames get an eight-hour grace period from the upgrade. Kept frames and their annotations are exempt. Cleanup runs on save and hourly while the app is running.

## Building a training dataset

Choose **Annotate** on a captured frame, select Aune or Dippi, and drag a box around each visible rabbit. Saving with no boxes marks a reviewed frame as a negative example and keeps it for training. Discarded frames are excluded from exports. From the Annotations tab, export a ZIP for each camera; it contains `images/train`, `images/val`, `labels/train`, `labels/val`, `dataset.yaml`, a ready-to-run `train_bunnycam.ipynb` notebook, and a README with counts and a sample training command. Open the notebook from the extracted folder and run its cells in order. Empty label files are included for negative examples. The current export uses a deterministic image-ID split for train and validation, so inspect it before training and avoid treating the validation result as final when frames are near-duplicates.

Upload the versioned `.onnx` file from the notebook or desktop training kit in **Settings → Detection model**. Choose it for the camera and save. The app expects the kit’s fixed 640-pixel YOLO11 export with embedded weights and Aune/Dippi labels. Legacy `.pt` checkpoints still require a trusted copy under `bunnycam_app/pilot_weights`.

For a new Pi installation, install `requirements.txt` in the web environment and `requirements-detector-onnx.txt` in the detector environment alongside its existing Ultralytics dependencies.

In the annotator, `1` selects Aune and `2` selects Dippi; use the left mouse button to drag a box. `R` resets all boxes, Space saves and advances, and `E` discards and advances. `←` / `→` moves through the current image filter. Matching buttons are also available.

### Desktop training kit

Choose **Train a model**, then select a box to configure a YOLO11 starter checkpoint and download a training kit. Extract the ZIP on a Linux desktop with Python 3 and venv support, then run `bash train.sh` from the extracted folder. The launcher prints the settings and asks before creating a local environment or downloading packages and weights. Training runs on that desktop and saves a candidate checkpoint and metrics under `model/`. Ultralytics is version-pinned and the runner records the resolved package versions after training. The kit uses the export's image-based validation split, so compare candidates on separate visits before judging accuracy. The dataset and notebook are also available as a separate download.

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

## Cloudflare Tunnel

The Pi can run a locally-managed `cloudflared` tunnel using the user-level unit in `deploy/cloudflared-dataset.service`. The unit reads `/home/bunnycam/.cloudflared/config.yml`, which contains the tunnel UUID, local ingress rules, and path to the tunnel-specific credential JSON. Keep the credential and account certificate private and do not commit them. For `datasets.bunnycam.org`, create an Access application with the desired email policy before adding the DNS route.
