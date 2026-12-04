"""aravis-cameras-list: every camera Aravis finds, with the serial number printed on it."""
import argparse
import sys

from . import devices
from .library import AravisMissing, version


def list_main(argv=None):
	ap = argparse.ArgumentParser(prog="aravis-cameras-list", description=__doc__)
	ap.add_argument("--open", action="store_true", help="also open each camera and read its firmware and link speed")
	a = ap.parse_args(argv)
	try:
		found = devices.list_devices()
		print("Aravis {}: {} camera{}".format(version() or "0.8", len(found), "" if len(found) == 1 else "s"))
	except AravisMissing as e:
		print(e)
		return 1
	for d in found.values():
		line = "{}  serial {}  ({}, {}, maker {})".format(d.id, d.serial, d.vendor, d.protocol,
			d.maker.name if d.maker else "unknown")
		if a.open:
			try:
				cam = devices.open_device(d.id)
				dev = cam.get_device()
				read = {n: (dev.get_feature(n).get_value_as_string() if dev.get_feature(n) is not None else None)
					for n in ("DeviceFirmwareVersion", "DeviceLinkSpeed", "DeviceLinkThroughputLimit")}
				line += "  firmware {DeviceFirmwareVersion}, link {DeviceLinkSpeed}, limit {DeviceLinkThroughputLimit}"\
					.format(**read)
				del dev, cam
			except Exception as e:
				line += "  (could not open it: {})".format(e)
		print(line)
	return 0


if __name__ == "__main__":
	sys.exit(list_main())
