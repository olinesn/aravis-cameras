"""
Windows: which driver each camera is on, and moving cameras to WinUSB.

Aravis opens a USB camera only on Microsoft's WinUSB driver. A maker's own
library opens it only on the maker's driver (FLIR's Spinnaker: PGRUSBCam3). A
camera on the other one isn't found at all, so a program can say why with
wrong_driver() and driver_advice(), from a list of USB devices it read itself
(vendor ID, USB serial and driver service of each; campy reads them with
Windows' Configuration Manager).

aravis-cameras-winusb runs winusb.ps1 (installed with this package), which
moves the cameras named, and only them, between the maker's driver and
WinUSB. Every camera of one model has the same hardware ID, so Zadig or pnputil
would move them all.
"""
import os
import subprocess
import sys

from . import makers

WINUSB = "winusb"
TOOL = "aravis-cameras-winusb"
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "windows", "winusb.ps1")


def wrong_driver(usb_devices, aravis, serials=None):
	"""
	The cameras of known makers that the library in use can't open, as
	[(serial, driver service, Maker)]: with Aravis (aravis True), those not on
	WinUSB; otherwise those on WinUSB. usb_devices: dicts with "vendor" (USB
	vendor ID, "1e10"), "serial" (the USB serial) and "service" (the driver
	service, None when Windows can't say: left out). serials: the serial
	numbers (as printed on the cameras) to look at, or None for every camera.
	"""
	wanted = None if serials is None else set(str(s).strip() for s in serials)
	wrong = []
	for device in usb_devices:
		maker = makers.by_usb_vendor_id(device.get("vendor"))
		if maker is None or not device.get("service") or not device.get("serial"):
			continue
		serial = maker.serial(device["serial"])
		if wanted is not None and serial not in wanted:
			continue
		if (device["service"].lower() == WINUSB) != bool(aravis):
			wrong.append((serial, device["service"], maker))
	return wrong


def driver_advice(wrong, aravis, why=""):
	"""
	What to do about wrong_driver()'s cameras, in words. why: a few words after
	"which Aravis can't open", for the program's own setting (campy:
	' (flirBackend: "aravis")').
	"""
	serials = " ".join(serial for serial, _, _ in wrong)
	one = len(wrong) == 1
	what = "Camera {} is".format(serials) if one else "Cameras {} are".format(", ".join(s for s, _, _ in wrong))
	it = "it" if one else "them"
	libraries = sorted(set(m.vendor_library or "its maker's library" for _, _, m in wrong))
	names = sorted(set(m.display for _, _, m in wrong))
	maker = "{}'s".format(names[0]) if len(names) == 1 else "the maker's" # "FLIR's own driver"
	if aravis:
		drivers = sorted(set(service for _, service, _ in wrong))
		return ("{} on {} own driver ({}), which Aravis can't open{}. Move {} to Microsoft's WinUSB driver, "
			"as administrator: {} winusb {} ({} then no longer sees {}).".format(
			what, maker, ", ".join(drivers), why, it, TOOL, serials, " and ".join(libraries), it))
	return ("{} on Microsoft's WinUSB driver, so {} doesn't find {}. Put {} back on {} driver, as "
		"administrator: {} maker {}{}".format(what, " and ".join(libraries), it, it, maker, TOOL, serials,
		"; or use Aravis{}.".format(why) if why else "."))


def main(argv=None):
	"""aravis-cameras-winusb list | winusb <serial>... | maker <serial>... [-Vendor 1E10]: runs winusb.ps1."""
	argv = sys.argv[1:] if argv is None else argv
	if sys.platform != "win32":
		print("{} is for Windows: on Linux and macOS no driver needs to change.".format(TOOL))
		return 1
	return subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", SCRIPT] + list(argv))


if __name__ == "__main__":
	sys.exit(main())
