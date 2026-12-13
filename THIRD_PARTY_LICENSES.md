# Third-party components

| Component | Use | License |
|---|---|---|
| YuNet face detector (`models/face_detection_yunet.onnx`, from ShiqiYu/libfacedetection.train) | Face detection | BSD 3-Clause, © Shiqi Yu |
| SFace face recognition model (OpenCV Zoo, downloaded on first use) | Face embeddings | Apache 2.0 |
| AuraFace (optional, `face_model: auraface`) | Face embeddings (heavier, more accurate) | Apache 2.0 |
| OpenCV (`opencv-python-headless`) | Image processing | Apache 2.0 |
| ONNX Runtime | Model inference (CPU / CUDA / CoreML) | MIT |
| NumPy, Pillow, xxhash, pillow-heif | Utilities | BSD / HPND / BSD / BSD-3 (libheif LGPL) |
| FFmpeg (installed separately) | Frame extraction | LGPL/GPL (separate program) |
| ExifTool by Phil Harvey (installed separately) | Metadata reading | Perl Artistic / GPL (separate program) |

In the one-click installers, FFmpeg (Windows: LGPL build from BtbN/FFmpeg-Builds; Mac: build from ffmpeg.martin-riedl.de) and ExifTool are bundled
unchanged as separate programs in the app's `tools` folder, with their licence notes. They are not linked into the app. Source code: https://ffmpeg.org, https://exiftool.org.
The SFace model is bundled in the installers.
