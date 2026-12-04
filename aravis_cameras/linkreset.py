"""
aravis-cameras-link-reset: reset USB3 cameras that a computer's restart left
at their USB 2 throughput limit.

A FLIR Blackfly S sets its USB throughput limit (DeviceLinkThroughputLimit) to
43 MB/s whenever it connects at USB 2 speed (FLIR's release notes for firmware
1808, item F-300). A restart leaves the USB ports powered, so a camera left
plugged in keeps running, connects at USB 2 as the computer starts and then
moves to USB 3, and keeps the USB 2 limit until it is reset or unplugged: a
1280x1024 Mono8 camera then runs at 32.8 fps instead of 170.

This checks every camera of a known maker (makers.py) on a USB 3 link, and
resets each one whose limit is at most USB 2's 480 Mbit/s (60 MB/s).
DeviceReset is the same as unplugging the camera: it restarts with its saved
settings, limit included, and is back about 8 s later. Run it once after the
computer starts, before anything opens the cameras (on Linux, from a systemd
service). Exits 1 if a camera did not come back on USB 3 after its reset.

Tested on a GMKtec EVO-X2 (Ubuntu 24.04, Aravis 0.8.30) with three Blackfly S
BFS-U3-13Y3M on 2 December 2026: two set to 43 MB/s were back at 380 MB/s
9.9 s after it started; the third was left alone.
"""
import argparse
import gc
import os
import sys
import time

from . import devices, makers
from .library import AravisMissing, aravis

USB2_MAX = 60_000_000 # bytes/s: USB 2's 480 Mbit/s. No limit a camera sets for USB 2 is above it.
WAIT_S = 30 # for cameras to show up after the computer starts, and after a reset
SETTLE_S = 2 # after the resets, before looking for the cameras again


def connected(root="/sys/bus/usb/devices", vendor_ids=None):
	"""How many USB devices of the known makers the (Linux) kernel has connected; 0 elsewhere."""
	vendor_ids = makers.usb_vendor_ids() if vendor_ids is None else vendor_ids
	count = 0
	try:
		names = os.listdir(root)
	except OSError:
		return 0
	for name in names:
		try:
			with open(os.path.join(root, name, "idVendor")) as f:
				count += f.read().strip().lower() in vendor_ids
		except OSError:
			pass
	return count


def mb(limit):
	return "{:.0f} MB/s".format(limit / 1e6)


def check(serial, speed, limit, say=print):
	"""Says what a camera's link is; whether it needs a reset (a USB 3 link with USB 2's limit)."""
	if limit is None:
		say("{}: {} link, left alone.".format(serial, speed))
		return False
	if limit > USB2_MAX:
		say("{}: {} link, throughput limit {}.".format(serial, speed, mb(limit)))
		return False
	say("{}: {} link, but throughput limit {}, as on USB 2: resetting it.".format(serial, speed, mb(limit)))
	return True


def afterwards(stuck, wait_back, say=print):
	"""Each reset camera once it is back (wait_back(serial): its link speed and limit, or None, None): exit code."""
	time.sleep(SETTLE_S) # until the reset cameras have left the list
	failed = 0
	for serial, before in stuck.items():
		speed, limit = wait_back(serial)
		if speed is None:
			say("{}: not back {} s after its reset.".format(serial, WAIT_S))
			failed += 1
		elif limit is None:
			say("{}: back on a {} link.".format(serial, speed))
			failed += 1
		elif limit == before:
			say("{}: back on a {} link, throughput limit {}: the limit it saved.".format(serial, speed, mb(limit)))
		else:
			say("{}: back on a {} link, throughput limit {}.".format(serial, speed, mb(limit)))
	return 1 if failed else 0


def cameras(want):
	"""[(device ID, serial number)] of the known makers' USB3 cameras, once there are at least `want` or WAIT_S passed."""
	deadline = time.time() + WAIT_S
	while True:
		found = [d for d in devices.list_once().values() if d.protocol == "USB3Vision" and d.maker is not None]
		if len(found) >= want or time.time() > deadline:
			return [(d.id, d.serial) for d in found]
		time.sleep(1)


def link(device_id):
	"""
	(link speed, throughput limit) of a camera, opened briefly; the limit only
	on a USB 3 link, and None where the camera has none. Aravis reads the
	camera's DeviceLinkSpeed (bytes/s), named here as Spinnaker names its
	DeviceCurrentSpeed.
	"""
	cam = aravis().Camera.new(device_id)
	dev = cam.get_device()
	try:
		if dev.get_integer_feature_value("DeviceLinkSpeed") <= USB2_MAX:
			return "HighSpeed", None
		if dev.get_feature("DeviceLinkThroughputLimit") is None:
			return "SuperSpeed", None
		return "SuperSpeed", dev.get_integer_feature_value("DeviceLinkThroughputLimit")
	finally:
		del dev, cam
		gc.collect() # let go of its USB interface now, before the reset or the next camera


def reset(device_id):
	cam = aravis().Camera.new(device_id)
	dev = cam.get_device()
	try:
		dev.execute_command("DeviceReset")
	finally:
		del dev, cam
		gc.collect()


def wait_back(serial):
	"""(link speed, throughput limit) once the camera is listed again and opens, or (None, None) after WAIT_S."""
	deadline = time.time() + WAIT_S
	while time.time() < deadline:
		device_id = devices.find(serial) # lists the cameras again
		if device_id is not None:
			try:
				return link(device_id)
			except Exception:
				pass # still starting up
		time.sleep(1)
	return None, None


def run(say=print, expected=None, access_hint="can you open them? (README: \"Linux: access and USB memory\")"):
	"""
	Every known maker's USB3 camera checked, and reset when stuck at USB 2's
	limit. expected: how many cameras to wait for (default: as many as the
	kernel has connected). Returns the exit code.
	"""
	expected = connected() if expected is None else expected
	found = cameras(expected)
	if len(found) < expected:
		say("{} camera USB device(s) connected, but Aravis sees {}: {}".format(expected, len(found), access_hint))
	if not found:
		say("No cameras.")
		return 0
	stuck = {}
	for device_id, serial in found:
		try:
			speed, limit = link(device_id)
			if check(serial, speed, limit, say):
				reset(device_id)
				stuck[serial] = limit
		except Exception as e:
			say("Camera {}: {}".format(serial, e))
	if not stuck:
		return 0
	return afterwards(stuck, wait_back, say)


def main(argv=None):
	parser = argparse.ArgumentParser(prog="aravis-cameras-link-reset",
		description="Reset USB3 cameras that a computer's restart left at their USB 2 throughput limit (43 MB/s on "
		"FLIR Blackfly S).")
	parser.parse_args(argv)
	try:
		return run(lambda text: print(text, flush=True))
	except AravisMissing as e:
		print(e, flush=True)
		return 1


if __name__ == "__main__":
	sys.exit(main())
