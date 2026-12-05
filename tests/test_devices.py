"""Finding cameras: listings, serial numbers, opening (against the stand-in Aravis)."""

import sys

import pytest

from aravis_cameras import devices, library, makers
from conftest import TOPB, TOPC
import fakes


def test_serial_numbers_are_the_ones_printed_on_the_cameras_on_both_firmwares(arv):
	found = devices.list_devices()
	assert list(found) == [TOPB[0], TOPC[0]]
	# Aravis gives FLIR's USB serial (hex); the camera's own number is decimal. Firmware 1608 says Point Grey.
	assert [d.serial for d in found.values()] == ["19490066", "19060810"]
	assert [d.maker for d in found.values()] == [makers.FLIR, makers.FLIR]
	assert devices.find("19060810") == TOPC[0]
	assert devices.find("0122D84A") == TOPC[0] # the USB serial works too
	assert devices.find("12345") is None


def test_another_makers_serial_is_left_as_it_is(arv):
	arv.devices.append(("Basler-40012345", "Basler", "40012345", fakes.blackfly()))
	d = devices.device("Basler-40012345")
	assert (d.serial, d.maker) == ("40012345", None)


def test_a_camera_missing_from_one_listing_is_still_found(arv):
	# On Windows a camera another process has open that moment is missing from a listing (WinUSB)
	arv.hidden[TOPC[0]] = 2 # missing from the first two listings
	assert list(devices.list_devices()) == [TOPB[0], TOPC[0]]
	assert devices.device(TOPC[0]).serial == "19060810"
	assert arv.updates >= 3 + devices.LIST_QUIET - 1


def test_listing_stops_once_nothing_new_comes(arv):
	devices.list_devices()
	assert arv.updates == 1 + devices.LIST_QUIET


def test_opening_is_tried_again_while_another_process_has_it(arv):
	arv.fail_opens = 3
	assert devices.open_device(TOPB[0]) is not None and arv.opens == 4
	arv.fail_opens = 10
	with pytest.raises(RuntimeError, match="not found"):
		devices.open_device(TOPB[0], retry_s=0.0) # not for ever


def test_a_listing_handed_to_another_process_needs_no_listing_there(arv):
	text = devices.as_text(devices.list_devices())
	devices.seen.clear()
	updates = arv.updates
	adopted = devices.adopt(text)
	assert list(adopted) == [TOPB[0], TOPC[0]] and arv.updates == updates # no listing
	assert [d.serial for d in adopted.values()] == ["19490066", "19060810"]
	assert [d.maker for d in adopted.values()] == [makers.FLIR, makers.FLIR]
	assert devices.device(TOPC[0]).serial == "19060810" and arv.updates == updates
	assert devices.open_device(TOPC[0]) is not None


def test_without_aravis_the_error_says_how_to_install_it(monkeypatch):
	library.use(None)
	monkeypatch.setitem(sys.modules, "gi", None) # import gi fails
	with pytest.raises(library.AravisMissing, match="gir1.2-aravis-0.8"):
		devices.list_once()
	# The package itself imports without it
	import aravis_cameras
	assert aravis_cameras.__version__


def test_version(arv):
	assert library.version() == "0.8.36"
