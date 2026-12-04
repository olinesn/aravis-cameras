"""
aravis-cameras: machine-vision cameras through Aravis, the open-source GenICam
library, without the maker's own software. Tested with FLIR Blackfly S USB3
cameras on Linux and Windows. See the README.

	from aravis_cameras import devices, Camera
	found = devices.list_devices()            # {device ID: Device}, each with .serial
	camera = Camera(next(iter(found)))
	camera.prepare(); camera.set_frame_size(1280, 1024); camera.set_exposure(2000)
	camera.allocate_buffers(100); camera.start()
	frame = camera.grab(); image = frame.image(); camera.release(frame)
	camera.close()

Importing it needs no Aravis: Aravis is loaded the first time a camera is
listed or opened (AravisMissing says how to install it).
"""

__version__ = "0.1.1"

from .library import AravisMissing, aravis, version # noqa: F401
from .camera import Camera, CameraLost, Frame, FrameIncomplete, NoFrame, reopen # noqa: F401
from . import devices, makers # noqa: F401
