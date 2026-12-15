# Bunnycam

Bunnycam shows when Dippi and Aune last visited either litter box and how long each visit lasted. Two ESP32 cameras send snapshots to a Raspberry Pi 5. From a browser, you can check the boxes, review the detector’s calls, and label frames for the next model.

[Run the app](bunnycam_app/README.md#run-locally) · [Train a model](bunnycam_app/README.md#desktop-training-kit) · [Build a camera mount](hardware/README.md)

![Bunnycam dashboard with camera previews from both litter boxes](hardware/images/dashboard.png)

*Dashboard preview with illustrated demo frames. The cameras in use send a JPEG about every 30 seconds.*

## Reading a visit

Each rabbit has a last-seen timer. On the visit chart, **Now** is at the left. A marker farther right means the visit started longer ago. A higher marker means the camera saw the rabbit over a longer span. A single detected frame appears at zero seconds because it gives only one observation.

Bunnycam runs a pilot detector with a selectable checkpoint for each camera. It can miss or misidentify rabbits. Phone notifications are planned.

## From a camera frame to a model

| Review frames on the Pi | Label the rabbits |
| --- | --- |
| ![Annotation queue with frame previews and review states](hardware/images/annotation-queue.png) | ![Annotation editor with rabbit bounding boxes](hardware/images/annotator.png) |
| Filter by camera, time, or confidence to find misses and uncertain detections. | Draw a box around each visible rabbit. Save an empty frame to teach the model what an unoccupied box looks like. |

Choose **Train a model** to export a labeled dataset for one box. The kit runs on a Linux or Windows desktop. Once the Pi operator approves the resulting checkpoint, select it for that camera in Settings.

## Camera hardware

The printable enclosure keeps the camera angle repeatable between sessions. Choose an indexed adjustable mount or a fixed downward mount. Physical fit and strength still need checking on a printed assembly.

![CAD rendering of the adjustable camera mount](hardware/images/adjustable-mount.png)

[Compare mounts and find the STL files](hardware/README.md) · [Camera capture firmware](ESP32_S3_CAM/BunnycamCapture/BunnycamCapture.ino)

## Project layout

The [web app](bunnycam_app/README.md) handles JPEG uploads, SQLite metadata, USB image storage, and browser access on the LAN. The [training experiments](runs/detect/) contain earlier model results. The [Node-RED prototype](node_red/) preserves the original dashboard work.
