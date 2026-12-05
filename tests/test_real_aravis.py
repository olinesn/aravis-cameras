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


def test_every_setting_campy_makes_on_the_fake_camera(real):
	# The order campy makes them in (campy/cameras/flir_aravis.py LoadSettings), through the real bindings: each
	# either made or left as it is where the fake camera has no such feature (no gain in dB, no chunk data, no link
	# limit, no frame-rate cap switch, no gamma)
	cam = Camera(fake_camera(real).id)
	try:
		cam.prepare()
		assert cam.set_pixel_format("Mono8") is None
		assert cam.set_frame_size(320, 240) == (320, 240)
		assert cam.set_exposure(2000) == pytest.approx(2000, rel=0.01)
		assert cam.set_gain(0) is None # GainRaw only
		assert cam.set_gamma(0.6) is None
		assert cam.set_chunks() is False
		assert cam.set_link_limit("auto", 25) is None
		assert cam.set_frame_rate(25) is None
		cam.set_trigger(None)
		assert cam.read("TriggerMode") == "Off"
		cam.allocate_buffers(10)
	finally:
		cam.close()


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
