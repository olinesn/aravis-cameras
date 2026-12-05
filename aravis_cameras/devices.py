"""
Finding cameras: listing them, their serial numbers, and opening one.

On Windows a USB camera must be on Microsoft's WinUSB driver, and WinUSB lets
one process at a time open a camera. Aravis opens every camera briefly to read
its serial number as it lists them. So when several processes start together
(one per camera, as campy runs them), one listing can miss a camera another
process has open that moment, and opening one can fail with "USB device with
GUID ... not found". list_devices() lists until a listing adds nothing new, and
open_device() tries again for a few seconds. Before this, 1 to 3 of 8 cameras
were left out of each of three recordings on a Windows PC (December 2026).

That still lost a camera in 1 of 2 eight-camera recordings: a process that
lists after the others have opened their cameras never sees those cameras,
however often it lists. So a program that starts a process per camera lists
once, in the process that starts them, before any camera is opened, and hands
the listing to them: as_text() in the parent, adopt() in each child, which then
lists no more. With that, three eight-camera recordings in a row got every
frame on every camera.
"""
import json
import time

from . import makers
from .library import aravis

# Listing: again every LIST_GAP_S until LIST_QUIET listings in a row find no camera not seen yet, for at most
# LIST_FOR_S; and how long opening a camera is tried again
LIST_GAP_S = 0.25
LIST_QUIET = 2
LIST_FOR_S = 3.0
OPEN_RETRY_S = 5.0


class Device:
	"""A camera as Aravis lists it. serial: the number printed on it (its maker's, see makers.py)."""

	def __init__(self, device_id, vendor, model, usb_serial, protocol):
		self.id = device_id
		self.vendor = vendor
		self.model = model
		self.usb_serial = usb_serial
		self.protocol = protocol # "USB3Vision" or "GigEVision"
		self.maker = makers.by_vendor_name(vendor)
		self.serial = self.maker.serial(usb_serial) if self.maker and protocol == "USB3Vision" else usb_serial

	def __repr__(self):
		return "Device({!r}, serial {!r})".format(self.id, self.serial)


# Every camera listed in this process, by device ID: list_devices() keeps a camera it saw once, though a later
# listing misses it (another process had it open)
seen = {}


def list_once():
	"""One listing: {device ID: Device}."""
	arv = aravis()
	arv.update_device_list()
	found = {}
	for i in range(arv.get_n_devices()):
		device_id = arv.get_device_id(i)
		model = arv.get_device_model(i) if hasattr(arv, "get_device_model") else None
		found[device_id] = Device(device_id, arv.get_device_vendor(i), model, arv.get_device_serial_nbr(i),
			arv.get_device_protocol(i))
	seen.update(found)
	return found


def list_devices():
	"""
	Every camera Aravis finds, {device ID: Device}: listed again until
	LIST_QUIET listings in a row add none, for at most LIST_FOR_S, since a
	listing can miss a camera another process has open (module notes).
	"""
	found = list_once()
	quiet, deadline = 0, time.monotonic() + LIST_FOR_S
	while quiet < LIST_QUIET and time.monotonic() < deadline:
		time.sleep(LIST_GAP_S)
		more = {k: v for k, v in list_once().items() if k not in found}
		found.update(more)
		quiet = 0 if more else quiet + 1
	return found


def as_text(found):
	"""
	A listing ({device ID: Device}, as list_devices() gives it) as text, for
	processes this one starts: each reads it back with adopt() instead of
	listing again (module notes). Plain JSON of strings.
	"""
	return json.dumps({d.id: [d.vendor, d.model, d.usb_serial, d.protocol] for d in found.values()})


def adopt(text):
	"""
	The listing as_text() made in another process, as {device ID: Device},
	without listing; each camera is also kept in `seen`, so device() and
	open_device() use it.
	"""
	found = {}
	for device_id, (vendor, model, usb_serial, protocol) in json.loads(text).items():
		found[device_id] = Device(device_id, vendor, model, usb_serial, protocol)
	seen.update(found)
	return found


def device(device_id):
	"""The Device for an ID seen in this process (listing once more if it is new), or None."""
	if device_id not in seen:
		list_once()
	return seen.get(device_id)


def find(serial):
	"""The device ID of the camera with this serial number in one listing, or None (ask again later)."""
	serial = str(serial).strip()
	for device_id, found in list_once().items():
		if str(found.serial).strip() == serial or str(found.usb_serial).strip() == serial:
			return device_id
	return None


def open_device(device_id, retry_s=None):
	"""Aravis's camera (Aravis.Camera) for a device ID, tried again for retry_s
	(OPEN_RETRY_S) while it can't be opened (another process has it open)."""
	retry_s = OPEN_RETRY_S if retry_s is None else retry_s
	deadline = time.monotonic() + retry_s
	while True:
		try:
			return aravis().Camera.new(device_id)
		except Exception:
			if time.monotonic() >= deadline:
				raise
			time.sleep(LIST_GAP_S)
