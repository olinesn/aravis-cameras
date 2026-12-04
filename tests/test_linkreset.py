"""aravis-cameras-link-reset against the stand-in Aravis: cameras a restart left at USB 2's 43 MB/s."""

import pytest

from aravis_cameras import linkreset


SAVED, USB2 = 380_000_000, 43_000_000
USB2_LINK = 40_000_000 # DeviceLinkSpeed on a USB 2 link, bytes/s


class Clock:
	# time.time and time.sleep: sleeping moves the clock, at once
	def __init__(self):
		self.now = 1000.0

	def time(self):
		return self.now

	def sleep(self, s):
		self.now += s


@pytest.fixture
def reset(arv, monkeypatch):
	monkeypatch.setattr(linkreset, "time", Clock())
	for d in arv.devices:
		d[3].saved = {"DeviceLinkThroughputLimit": SAVED}
	lines = []
	return arv, lines


def say_into(lines):
	return lines.append


def test_a_stuck_camera_is_reset_and_one_with_its_limit_left(reset):
	arv, lines = reset
	arv.devices[0][3].features["DeviceLinkThroughputLimit"] = USB2
	assert linkreset.run(say_into(lines), expected=0) == 0
	assert (arv.devices[0][3].resets, arv.devices[1][3].resets) == (1, 0)
	assert lines == [
		"19490066: SuperSpeed link, but throughput limit 43 MB/s, as on USB 2: resetting it.",
		"19060810: SuperSpeed link, throughput limit 380 MB/s.",
		"19490066: back on a SuperSpeed link, throughput limit 380 MB/s.",
		]


def test_usb2_links_and_cameras_without_the_setting_are_left_alone(reset):
	arv, lines = reset
	arv.devices[0][3].features["DeviceLinkSpeed"] = USB2_LINK
	del arv.devices[1][3].features["DeviceLinkThroughputLimit"]
	assert linkreset.run(say_into(lines), expected=0) == 0
	assert lines == ["19490066: HighSpeed link, left alone.", "19060810: SuperSpeed link, left alone."]
	assert [d[3].resets for d in arv.devices] == [0, 0]


def test_a_low_saved_limit_comes_back_and_is_no_failure(reset):
	arv, lines = reset
	arv.devices[0][3].features["DeviceLinkThroughputLimit"] = 50_000_000
	arv.devices[0][3].saved = {"DeviceLinkThroughputLimit": 50_000_000}
	assert linkreset.run(say_into(lines), expected=0) == 0
	assert "19490066: back on a SuperSpeed link, throughput limit 50 MB/s: the limit it saved." in lines


def test_a_camera_not_back_is_a_failure(reset):
	arv, lines = reset
	arv.devices[0][3].features["DeviceLinkThroughputLimit"] = USB2
	arv.devices[0][3].back = False
	assert linkreset.run(say_into(lines), expected=0) == 1
	assert "19490066: not back 30 s after its reset." in lines


def test_fewer_cameras_than_connected_and_none(reset):
	arv, lines = reset
	assert linkreset.run(say_into(lines), expected=3, access_hint="can you open them?") == 0
	assert lines[0] == "3 camera USB device(s) connected, but Aravis sees 2: can you open them?"
	arv.devices = []
	lines.clear()
	assert linkreset.run(say_into(lines), expected=0) == 0
	assert lines == ["No cameras."]


def test_connected_counts_the_known_makers_devices(tmp_path):
	for name, vendor in [("2-1", "1e10"), ("3-1", "1724"), ("3-4", "046d"), ("usb2", "1d6b")]:
		(tmp_path / name).mkdir()
		(tmp_path / name / "idVendor").write_text(vendor + "\n")
	assert linkreset.connected(str(tmp_path)) == 2
	assert linkreset.connected(str(tmp_path / "nowhere")) == 0
