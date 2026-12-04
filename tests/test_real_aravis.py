"""
The real Aravis, against its own fake camera (Aravis.enable_interface("Fake")):
listing, opening, a frame size, and frames, through this package. Skipped
where Aravis or its Python bindings aren't installed; CI installs them
(Ubuntu's gir1.2-aravis-0.8 and python3-gi).
"""

import pytest

from aravis_cameras import Camera, FrameIncomplete, NoFrame, devices, library


@pytest.fixture
def real():
	library.use(None)
	devices.seen.clear()
	try:
		arv = library.aravis()
	except library.AravisMissing as e:
		pytest.skip(str(e))
	arv.enable_interface("Fake")
	yield arv
	devices.seen.clear()


def fake_camera(arv):
	found = devices.list_devices()
	ids = [d for d in found if "Fake" in d]
	assert ids, "Aravis's fake camera isn't listed: {}".format(list(found))
	return found[ids[0]]


def test_the_fake_camera_is_listed_with_its_serial(real):
	d = fake_camera(real)
	assert d.serial and d.maker is None # not a known maker: its serial as Aravis gives it
	v = library.version() # None where the bindings don't say (Ubuntu 24.04's, MSYS2's)
	assert v is None or v.startswith("0.8.")


def test_frames_from_the_fake_camera(real):
	cam = Camera(fake_camera(real).id)
	try:
		cam.prepare()
		w, h = cam.set_frame_size(320, 240)
		assert (w, h) == (320, 240)
		cam.set_trigger(None)
		cam.allocate_buffers(10)
		cam.start()
		frames = []
		for _ in range(50):
			if len(frames) == 5:
				break
			try:
				frame = cam.grab(timeout_us=1_000_000)
			except (NoFrame, FrameIncomplete):
				continue
			frames.append((frame.frame_id, frame.image().shape))
			cam.release(frame)
		assert len(frames) == 5, "5 frames in 50 tries: {} complete, {} incomplete".format(cam.counted, cam.incomplete)
		ids = [fid for fid, _ in frames]
		assert all(b > a for a, b in zip(ids, ids[1:]))
		assert all(shape == (240, 320) for _, shape in frames)
	finally:
		cam.close()
