# aravis-cameras

Machine-vision cameras through [Aravis](https://github.com/AravisProject/aravis), the open-source (LGPL) GenICam
library, without the camera maker's own software. It lists cameras with the serial numbers printed on them, opens
them, makes the settings a recording needs, grabs frames, and notices when a camera is lost. It also has command-line
tools for a stream test, the USB 2 link-limit reset, and moving Windows cameras to WinUSB.

FLIR (Teledyne) USB3 Vision cameras are tested: Blackfly S on Linux and Windows, with 1, 3 and 8 cameras at once.
Other makers' USB3 Vision and GigE Vision cameras should mostly work, but are untested: see
[Adding a camera maker](#adding-a-camera-maker). [campy](https://github.com/olinesn/campy) uses it for
`flirBackend: "aravis"`.

## Install

Aravis and its Python bindings (PyGObject) come from your system's packages, then this package from GitHub.

**Linux (Ubuntu 24.04).** Ubuntu's bindings are built for its own Python (3.12), so use that Python, or a virtual
environment made from it with `--system-site-packages`:
```
sudo apt install gir1.2-aravis-0.8 python3-gi python3-numpy python3-venv aravis-tools aravis-tools-cli
pip install "aravis-cameras @ git+https://github.com/olinesn/aravis-cameras@v0.1.4"
aravis-cameras-list
```
A camera's USB device belongs to root unless a udev rule says otherwise, and Linux's default 16 MB of USB buffer
memory loses nearly every frame with more than one camera. A rule like this one (FLIR's vendor ID; use your maker's)
does both, in `/etc/udev/rules.d/39-cameras.rules`:
```
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1e10", TAG+="uaccess", GROUP="plugdev", MODE:="0660"
ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1e10", RUN+="/bin/sh -c 'f=/sys/module/usbcore/parameters/usbfs_memory_mb; v=$$(cat $$f); if [ $$v -ne 0 ] && [ $$v -lt 1000 ]; then echo 1000 > $$f; fi'"
```
then `sudo udevadm control --reload-rules && sudo udevadm trigger`, and add yourself to `plugdev` for ssh logins.
(campy's `campy-linux-setup` installs the same rule for FLIR cameras.)

**Windows.** conda-forge has no Aravis, so use [MSYS2](https://www.msys2.org): in its UCRT64 shell,
```
pacman -S mingw-w64-ucrt-x86_64-aravis mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-python-numpy mingw-w64-ucrt-x86_64-python-pip git
pip install --break-system-packages "aravis-cameras @ git+https://github.com/olinesn/aravis-cameras@v0.1.4"
```
Aravis opens a USB camera only on Microsoft's WinUSB driver, and the maker's own software only on the maker's
driver: on Windows each camera is one or the other. `aravis-cameras-winusb` moves the cameras you name, and only
them (Zadig or `pnputil` would move every camera of that model), as administrator:
```
aravis-cameras-winusb list
aravis-cameras-winusb winusb 19490066 19060810      # to WinUSB, for Aravis
aravis-cameras-winusb maker all                     # back to the maker's driver (its software must be installed)
aravis-cameras-winusb list -Vendor 2676             # another maker's cameras, by USB vendor ID (FLIR's is the default)
```

## Use

```python
from aravis_cameras import Camera, CameraLost, FrameIncomplete, NoFrame, devices

found = devices.list_devices()                  # {device ID: Device}, each with .serial, .vendor, .maker
device_id = next(d.id for d in found.values() if d.serial == "19490066")
camera = Camera(device_id)
camera.prepare()                                # stopped, trigger off: most settings are locked while triggered
camera.set_pixel_format("Mono8")
camera.set_frame_size(1280, 1024)               # centred on the sensor
camera.set_exposure(2000)                       # µs, auto exposure off
camera.set_gain(5)                              # dB, auto gain off (None: no gain in dB, left as it is)
camera.set_chunks()                             # FrameID and Timestamp (False: no chunk data)
camera.set_link_limit("auto", 60)               # raises a USB link limit too low for 60 fps
camera.set_frame_rate(None)                     # triggered: no frame-rate cap (free-running: the rate)
camera.set_trigger("Line3")                     # last: TriggerMode On locks the rest
camera.allocate_buffers(100)
camera.start()
while recording:
	try:
		frame = camera.grab()                   # NoFrame after 50 ms without one
	except (NoFrame, FrameIncomplete):
		continue
	except CameraLost:                          # unplugged: aravis_cameras.reopen(serial, camera) once it's back
		break
	image, frame_id, seconds = frame.image(), frame.frame_id, frame.timestamp
	camera.release(frame)
camera.close()                                  # stops it, puts the frame-rate cap back
```
`camera.lost` counts frames the camera numbered that never arrived; `camera.incomplete` the incomplete ones.

## Commands

| Command | What it does |
|---|---|
| `aravis-cameras-list [--open]` | every camera, its serial number and maker; with `--open`, its firmware, link speed and USB limit |
| `aravis-cameras-stream-test --serial S --fps 60 --seconds 600 --out runs/S-60` | streams one camera as a recording does and saves what was lost, CPU per frame and arrival timing (`--fps max`, or `--trigger Line3`); run one per camera, at once, for several |
| `aravis-cameras-link-reset` | resets cameras a restart left at USB 2's throughput limit (43 MB/s on FLIR Blackfly S); run it at startup, before anything opens the cameras |
| `aravis-cameras-winusb list\|winusb\|maker` | Windows: moves cameras between their maker's driver and WinUSB (above) |

## Tested

FLIR Blackfly S BFS-U3-13Y3M (firmware 1608 and 1808) and BFS-U3-28S5C, November and December 2026. Each run recorded
every frame it should, with nothing dropped or incomplete, through Aravis and through FLIR's Spinnaker alike:

| Computer | Aravis | Cameras at once | Runs |
|---|---|---|---|
| GMKtec EVO-X2, Ubuntu 24.04 | 0.8.30 | 1, 3 | free-running 10 min at 60 fps and at the most (170 fps); triggered 10 min at 60 Hz and 2 min at 150 Hz |
| Jetson AGX Orin, Ubuntu 24.04 (Arm64) | 0.8.30 | 1 | free-running 10 min at 60 fps and at the most |
| Dell Pro Tower Plus, Windows 11 | 0.8.36 (MSYS2) | 1, 3, 8 | free-running 10 min at 60 fps (1 and 3 also at 170 fps); triggered 10 min at 60 Hz |

Aravis took 18–45 % less CPU per frame than Spinnaker on every computer. A camera whose USB port was reset
mid-recording was back in about 2 s.

## What we learned about Aravis and these cameras

- `arv_camera_uv_set_bandwidth()` fails on FLIR: it also writes `DeviceLinkThroughputLimitMode`, which FLIR cameras
  lack. The limit is written directly.
- With chunk data on, the buffer is the image followed by the chunks: the image is its first width × height bytes.
- The USB3 Vision leader's timestamp is the chunk `Timestamp`, and its block ID counts frames (FLIR's `ChunkFrameID`
  is the block ID + 1).
- After a USB port reset, Aravis hands back "missing-packets" buffers without end and never times out: only
  incomplete frames for 2 s counts as a lost camera.
- FLIR's USB serial is the camera's serial number in hex. Firmware 1808 reports the vendor "FLIR", firmware 1608
  "Point Grey Research".
- On Windows, WinUSB lets one process at a time open a camera, and listing the cameras opens each one briefly. With a
  process per camera starting together, a listing missed cameras and opens failed ("USB device with GUID ... not
  found"). Listing until stable and retrying opens helped but still lost a camera in 1 of 2 eight-camera recordings: a
  process that lists after the others have opened their cameras never sees them. What works: list once, in the
  process that starts the others, before any camera is opened, and hand the listing over (`devices.as_text()` in the
  parent, `devices.adopt()` in each child).
- On a colour Blackfly S, Mono8 turns the camera's ISP on, which caps it at 41.7 fps; Bayer formats turn it off.
- On Windows, `time.monotonic_ns()` ticks every ~16 ms: time arrivals with `time.perf_counter_ns()`.
- Three cameras on one USB hub on a 5 Gbit/s link topped out near 85 fps each at 1280 × 1024, whatever the library.

## Adding a camera maker

1. Run `aravis-cameras-list` and `arv-tool-0.8 -n "<device>" features` on the camera, and save both.
2. Add a `Maker` in `aravis_cameras/makers.py`: the vendor names Aravis reports, the USB vendor IDs, how its serial
   number relates to the one printed on the camera, and its Windows driver. Add it to `MAKERS`, with a test in
   `tests/test_makers.py`.
3. Where a setting's feature name differs from the standard one, add it to `NAMES` in `aravis_cameras/camera.py` (after
   the standard name), with a test against the stand-in camera in `tests/fakes.py`.
4. Run `aravis-cameras-stream-test` at 60 fps and at the most, free-running and triggered, with one camera and with
   several, and add a row to "Tested" above.

## Developing

`pip install -e .[test]`, then `pytest`: the tests run against a stand-in for Aravis (`tests/fakes.py`), and
`tests/test_real_aravis.py` against Aravis's own fake camera where Aravis is installed. CI runs both, the stand-in on
Linux and Windows with Python 3.9 to 3.13, the real Aravis on Ubuntu 24.04. `ruff check .` must pass.

## License

MIT. Aravis itself is LGPL.
