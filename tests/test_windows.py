"""Which cameras are on the wrong Windows driver, and what to do about it."""

import os

from aravis_cameras import windows


def usb(serial, service, vendor="1e10"):
	return {"vendor": vendor, "serial": serial, "service": service}


DEVICES = [usb("01524401", "PGRUSBCam3"), usb("0171ED30", "WINUSB"), usb("ECDA3B60A290", None, "2341"),
	usb("12345678", "usbccgp", "046d")]


def test_the_cameras_on_the_driver_their_library_cant_open():
	# 22168577 (01524401) on FLIR's driver, 24243504 (0171ED30) on WinUSB; other makers' devices left out
	assert [w[:2] for w in windows.wrong_driver(DEVICES, aravis=True)] == [("22168577", "PGRUSBCam3")]
	assert [w[:2] for w in windows.wrong_driver(DEVICES, aravis=False)] == [("24243504", "WINUSB")]
	assert windows.wrong_driver(DEVICES, aravis=True, serials=["24243504"]) == []
	assert [w[0] for w in windows.wrong_driver(DEVICES, aravis=True, serials=["22168577", "1"])] == ["22168577"]


def test_what_to_do_about_them():
	wrong = windows.wrong_driver(DEVICES, aravis=True)
	assert windows.driver_advice(wrong, aravis=True, why=' (flirBackend: "aravis")') == (
		"Camera 22168577 is on the maker's own driver (PGRUSBCam3), which Aravis can't open (flirBackend: "
		"\"aravis\"). Move it to Microsoft's WinUSB driver, as administrator: aravis-cameras-winusb winusb 22168577 "
		"(Spinnaker then no longer sees it).")
	both = windows.wrong_driver([usb("00000001", "WINUSB"), usb("00000002", "WINUSB")], aravis=False)
	text = windows.driver_advice(both, aravis=False)
	assert text.startswith("Cameras 1, 2 are on Microsoft's WinUSB driver, so Spinnaker doesn't find them.")
	assert text.endswith("aravis-cameras-winusb maker 1 2.")


def test_the_tool_is_installed_with_the_package():
	assert os.path.exists(windows.SCRIPT)
	text = open(windows.SCRIPT, encoding="utf-8").read()
	assert "[string]$Vendor = '1E10'" in text and "AravisCamerasWinUsb" in text
