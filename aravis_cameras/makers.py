"""
What differs from one camera maker to another, as Aravis sees their cameras:
the vendor names it reports, the USB vendor ID, how its serial number relates
to the one printed on the camera, and the driver a camera has on Windows
before it is moved to WinUSB.

Feature names that differ between makers or camera generations are handled
where they are used (camera.py tries the standard name first, then the
others), so a maker needs an entry here only for what can't be guessed.

To add a maker (Basler, say): add a Maker below with what you found on your
cameras, add it to MAKERS, and add a test in tests/test_makers.py.
"""


class Maker:
	def __init__(self, name, vendor_names, usb_vendor_ids, serial_from_usb=None, windows_driver=None,
			vendor_library=None, display=None):
		self.name = name
		self.display = display or name # in messages: "FLIR's own driver"
		self.vendor_names = tuple(v.lower() for v in vendor_names) # substrings of the vendor names Aravis reports
		self.usb_vendor_ids = tuple(v.lower() for v in usb_vendor_ids) # ("1e10", "1724")
		self._serial = serial_from_usb or (lambda serial: serial)
		self.windows_driver = windows_driver # the maker's own driver service on Windows ("PGRUSBCam3")
		self.vendor_library = vendor_library # the maker's own library, which that driver serves ("Spinnaker")

	def serial(self, usb_serial):
		"""The serial number printed on the camera, from the one Aravis reports."""
		if usb_serial is None:
			return None
		try:
			return self._serial(usb_serial)
		except (TypeError, ValueError):
			return usb_serial

	def made(self, vendor_name):
		vendor_name = (vendor_name or "").lower()
		return any(v in vendor_name for v in self.vendor_names)

	def __repr__(self):
		return "Maker({!r})".format(self.name)


def hex_serial(usb_serial):
	# FLIR: the USB serial is the camera's serial number in hex (0171ED31 = 24243505)
	return str(int(usb_serial, 16))


# FLIR (Teledyne) USB3 Vision cameras. Firmware 1808 says "FLIR"; older firmware (1608) still says
# "Point Grey Research". Tested: Blackfly S BFS-U3-13Y3M and BFS-U3-28S5C.
FLIR = Maker("flir", ("flir", "point grey"), ("1e10", "1724"), hex_serial, windows_driver="PGRUSBCam3",
	vendor_library="Spinnaker", display="FLIR")

MAKERS = [FLIR]


def by_vendor_name(vendor_name):
	"""The Maker whose cameras Aravis reports under this vendor name, or None."""
	for maker in MAKERS:
		if maker.made(vendor_name):
			return maker
	return None


def by_usb_vendor_id(vendor_id):
	"""The Maker with this USB vendor ID ("1e10"), or None."""
	vendor_id = (vendor_id or "").lower()
	for maker in MAKERS:
		if vendor_id in maker.usb_vendor_ids:
			return maker
	return None


def usb_vendor_ids():
	"""Every known maker's USB vendor IDs."""
	return tuple(v for maker in MAKERS for v in maker.usb_vendor_ids)
