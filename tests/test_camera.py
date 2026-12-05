"""One open camera: settings, frames, a lost camera (against the stand-in Aravis)."""

import numpy as np
import pytest

from aravis_cameras import camera as cammod
from aravis_cameras import devices
from aravis_cameras.camera import Camera, CameraLost, FrameIncomplete, NoFrame, reopen
from conftest import TOPB, TOPC
from fakes import Buffer, MISSING_PACKETS


def opened(arv, device_id=TOPB[0]):
	cam = Camera(device_id)
	cam.prepare()
	return cam


def test_settings_as_campy_makes_them(arv):
	cam = opened(arv)
	f = cam.dev.features
	assert (cam.model, cam.firmware) == ("Blackfly S BFS-U3-13Y3M", "1808.0.120.0")
	assert cam.set_pixel_format("Mono8") is None # a mono camera: no ISP
	# Frame size: centred, offsets on multiples of 4
	assert cam.set_frame_size(1024, 800) == (1024, 800)
	assert (f["OffsetX"], f["OffsetY"]) == (128, 112)
	assert cam.set_exposure(2000) == 2000.0 and f["ExposureAuto"] == "Off"
	assert cam.set_exposure(1e9) == 30e6 # within the camera's range
	assert cam.set_gain(5) == 5.0 and f["GainAuto"] == "Off"
	assert cam.set_gamma(0.6) == 0.6 and f["GammaEnable"] is True
	assert cam.set_gamma("Off") == "Off" and f["GammaEnable"] is False
	assert cam.set_chunks() is True
	assert cam.arv.chunks == "FrameID,Timestamp"
	assert cam.set_frame_rate(None) == {"rate": None, "most": None} # triggered: no cap
	cam.set_trigger("Line3")
	assert (f["TriggerSource"], f["TriggerActivation"], f["TriggerOverlap"], f["TriggerMode"]) == (
		"Line3", "RisingEdge", "ReadOut", "On")
	assert cam.dev.written[-1] == ("TriggerMode", "On") # last: TriggerMode On locks the rest
	cam.allocate_buffers(10)
	assert len(cam.stream.pushed) == 10


def test_a_camera_without_a_gain_in_db_or_chunk_data(arv):
	# As Aravis's fake camera: GainRaw only (its own units, not dB), and no ChunkModeActive. Its gain is left as it
	# is and said (None); chunks are left off (False), and frames still have their IDs and times (the buffer's)
	cam = opened(arv)
	f = cam.dev.features
	for name in ("Gain", "ChunkModeActive"):
		del f[name]
	f["GainRaw"] = 3
	assert cam.set_gain(5) is None and f["GainRaw"] == 3
	assert cam.set_chunks() is False and cam.arv.chunks is None
	f["GainAbs"] = 0.0 # an older camera's name for the gain in dB
	cam.dev.bounds["GainAbs"] = (0.0, 24.0)
	assert cam.set_gain(30) == 24.0


def test_grabbing_before_buffers_says_so(arv):
	cam = opened(arv)
	with pytest.raises(RuntimeError, match="allocate_buffers"):
		cam.grab()


def test_bayer_turns_the_isp_off(arv):
	cam = opened(arv)
	cam.dev.features["IspEnable"] = True
	assert cam.set_pixel_format("BayerRG8") is False
	assert cam.dev.features["PixelFormat"] == "BayerRG8"


def test_a_free_running_camera_is_capped_and_the_cap_put_back(arv):
	cam = opened(arv)
	assert cam.set_frame_rate(100) == {"rate": 100.0, "most": 170.0}
	assert cam.set_frame_rate(500)["rate"] == 170.0 # no higher than the camera's most
	dev = cam.dev
	assert cam.close() == []
	assert dev.features["AcquisitionFrameRateEnable"] is False # as found
	assert cam.arv is None


def test_a_link_left_at_usb_2s_limit_is_raised_and_put_back(arv):
	arv.devices[0][3].features["DeviceLinkThroughputLimit"] = 43_000_000 # after a restart
	cam = opened(arv)
	got = cam.set_link_limit("auto", 150)
	assert got["changed"] and (got["limit"], got["was"]) == (500_000_000, 43_000_000)
	cam.restore_link_limit()
	assert cam.dev.features["DeviceLinkThroughputLimit"] == 43_000_000
	assert cam.set_link_limit("none", 150) is None
	assert cam.set_link_limit(200, 150)["limit"] == 200_000_000


def test_a_link_with_room_is_left(arv):
	got = opened(arv).set_link_limit("auto", 60)
	assert not got["changed"] and got["limit"] == 380_000_000


def test_older_feature_names_are_found(arv):
	features = arv.devices[0][3].features
	features["ResultingFrameRate"] = features.pop("AcquisitionResultingFrameRate")
	features["ExposureTimeAbs"] = features.pop("ExposureTime")
	arv.devices[0][3].bounds["ExposureTimeAbs"] = (10.0, 1e6)
	cam = opened(arv)
	assert cam.set_exposure(1500) == 1500.0
	assert cam.resulting_frame_rate() == 170.2


def test_limits_for_a_launch_check(arv):
	cam = opened(arv)
	cam.set_frame_rate(60)
	limits = cam.limits()
	assert limits["fps"] == 170.2 and limits["throughputLimit"] == 380_000_000
	assert limits["frameSize"] == (1280, 1024) and limits["frameRateCap"] is None


def test_frames_their_ids_times_and_images(arv):
	cam = opened(arv)
	cam.set_frame_size(1280, 1024)
	cam.allocate_buffers(4)
	payload = bytes(range(256)) * (1280 * 1024 // 256) + b"chunk data at the end"
	cam.stream.queue = [Buffer(0, timestamp=1_000_000_000, data=payload), Buffer(1, timestamp=1_016_666_667,
		data=payload), Buffer(4, timestamp=1_066_666_667, data=payload)]
	frames = [cam.grab() for _ in range(3)]
	assert [f.frame_id for f in frames] == [1, 2, 5] # = ChunkFrameID: the block ID + 1
	assert frames[1].timestamp == pytest.approx(1.016666667)
	image = frames[0].image()
	assert image.shape == (1024, 1280) and image.dtype == np.uint8
	assert image[0, :4].tolist() == [0, 1, 2, 3] # the payload's start; its chunk data is left out
	for f in frames:
		cam.release(f)
	assert (cam.lost, cam.counted) == (2, 3) # IDs 2 and 3 never came
	assert cam.statistics()[0] == 7


def test_no_frame_yet_and_a_camera_that_no_longer_answers(arv, monkeypatch):
	cam = opened(arv)
	cam.allocate_buffers(1)
	clock = [1000.0]
	monkeypatch.setattr(cammod.time, "monotonic", lambda: clock[0])
	cam.last_good = cam.last_probe = clock[0]
	with pytest.raises(NoFrame):
		cam.grab()
	clock[0] += 1.5 # a second without frames: asked whether it is there; it answers
	with pytest.raises(NoFrame):
		cam.grab()
	cam.dev.answers = False
	clock[0] += 1.5
	with pytest.raises(CameraLost, match="does not answer"):
		cam.grab()


def test_control_lost_is_a_lost_camera(arv):
	cam = opened(arv)
	cam.allocate_buffers(1)
	cam.dev.lost(cam.dev) # Aravis's control-lost signal: unplugged
	cam.stream.queue = [Buffer(0)]
	with pytest.raises(CameraLost, match="control-lost"):
		cam.grab()
	assert cam.stream.pushed[-1].frame_id == 0 # the frame went back to the stream


def test_only_incomplete_frames_for_two_seconds_is_a_broken_stream(arv, monkeypatch):
	# After a USB port reset Aravis hands back missing-packets buffers without end, never a timeout
	cam = opened(arv)
	cam.allocate_buffers(1)
	clock = [50.0]
	monkeypatch.setattr(cammod.time, "monotonic", lambda: clock[0])
	cam.stream.queue = [Buffer(n, status=MISSING_PACKETS) for n in range(40)]
	for _ in range(20):
		with pytest.raises(FrameIncomplete):
			cam.grab()
		clock[0] += 0.05
	clock[0] = 52.5
	with pytest.raises(CameraLost, match="only incomplete frames .* still answers"):
		cam.grab()
	assert cam.incomplete == 0 # the broken stream's buffers aren't frames the camera sent


def test_one_incomplete_frame_is_counted_and_the_next_good_one_ends_the_streak(arv):
	cam = opened(arv)
	cam.set_frame_size(1280, 1024)
	cam.allocate_buffers(1)
	cam.stream.queue = [Buffer(0, status=MISSING_PACKETS), Buffer(1, data=bytes(1280 * 1024))]
	with pytest.raises(FrameIncomplete) as e:
		cam.grab()
	assert e.value.status == MISSING_PACKETS
	cam.grab()
	assert (cam.incomplete, cam.incomplete_since, cam.streak) == (1, None, 0)


def test_reopen_finds_the_camera_again_by_serial_and_carries_on_its_counts(arv):
	cam = Camera(TOPC[0])
	cam.lost, cam.incomplete, cam.counted = 3, 1, 900
	saved = arv.devices
	arv.devices = [d for d in saved if d[0] != TOPC[0]] # unplugged
	assert reopen("19060810", cam) is None
	arv.devices = saved # plugged back in
	back = reopen("19060810", cam)
	assert back is not None and back.device_id == TOPC[0]
	assert (back.lost, back.incomplete, back.counted) == (3, 1, 900)


def test_opening_waits_for_a_camera_another_process_is_listing(arv, monkeypatch):
	monkeypatch.setattr(devices, "LIST_GAP_S", 0.0)
	arv.fail_opens = 2
	assert Camera(TOPB[0]).model == "Blackfly S BFS-U3-13Y3M"
