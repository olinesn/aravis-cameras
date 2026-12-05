"""
A stand-in for Aravis's Python bindings (gi.repository.Aravis) and its cameras,
shaped as FLIR Blackfly S cameras behaved through the real one. The real
library is tested against Aravis's own fake camera in test_real_aravis.py.
"""

import types

SUCCESS, MISSING_PACKETS = "success", "missing-packets"


class Status:
	def __init__(self, nick):
		self.value_nick = nick

	def __eq__(self, other):
		return isinstance(other, Status) and other.value_nick == self.value_nick

	def __hash__(self):
		return hash(self.value_nick)


class Node:
	def __init__(self, device, name):
		self.device, self.name = device, name

	def is_available(self):
		return True

	def get_value_as_string(self):
		return str(self.device.features[self.name])


class Device:
	"""A camera's features, as names and values; bounds for the numbers. answers: whether register reads work."""

	def __init__(self, **features):
		self.features = dict(features)
		self.bounds = {"ExposureTime": (10.0, 30e6), "Gain": (0.0, 47.0), "Gamma": (0.25, 4.0),
			"AcquisitionFrameRate": (1.0, 170.0), "DeviceLinkThroughputLimit": (2_000_000, 500_000_000)}
		self.written = [] # (name, value), in order
		self.answers = True
		self.lost = None
		self.resets = 0
		self.away = 0 # listings it is still missing from after a DeviceReset
		self.away_after_reset = 3
		self.back = True # whether it comes back after a reset
		self.saved = {} # features a reset puts back (its saved settings)

	def get_feature(self, name):
		return Node(self, name) if name in self.features else None

	def connect(self, signal, callback):
		assert signal == "control-lost"
		self.lost = callback

	def _set(self, name, value):
		self.written.append((name, value))
		self.features[name] = value

	set_string_feature_value = set_integer_feature_value = set_float_feature_value = _set
	set_boolean_feature_value = _set

	def _get(self, name):
		if not self.answers:
			raise RuntimeError("timeout")
		return self.features[name]

	get_string_feature_value = get_integer_feature_value = get_float_feature_value = _get
	get_boolean_feature_value = _get

	def get_float_feature_bounds(self, name):
		return self.bounds[name]

	def execute_command(self, name):
		assert name == "DeviceReset"
		self.resets += 1
		self.away = self.away_after_reset
		self.features.update(self.saved)

	get_integer_feature_bounds = get_float_feature_bounds


class Buffer:
	def __init__(self, frame_id=0, status=SUCCESS, timestamp=0, data=b""):
		self.frame_id, self.status, self.timestamp, self.data = frame_id, Status(status), timestamp, data

	@staticmethod
	def new_allocate(size):
		return Buffer(data=bytes(size))

	def get_status(self):
		return self.status

	def get_frame_id(self):
		return self.frame_id

	def get_timestamp(self):
		return self.timestamp

	def get_data(self):
		return self.data


class Stream:
	def __init__(self):
		self.queue, self.pushed = [], []

	def push_buffer(self, buffer):
		self.pushed.append(buffer)

	def timeout_pop_buffer(self, us):
		return self.queue.pop(0) if self.queue else None

	def get_statistics(self):
		return (len(self.pushed), 0, 0)


class Camera:
	def __init__(self, device):
		self.device, self.stream = device, None
		self.chunks, self.acquiring = None, False

	def get_device(self):
		return self.device

	def get_model_name(self):
		return "Blackfly S BFS-U3-13Y3M"

	def set_chunks(self, chunks):
		self.chunks = chunks

	def create_stream(self, callback, data):
		self.stream = Stream()
		return self.stream

	def get_payload(self):
		return self.device.features["PayloadSize"]

	def start_acquisition(self):
		self.acquiring = True

	def stop_acquisition(self):
		self.acquiring = False


def blackfly(**changes):
	# A Blackfly S BFS-U3-13Y3M as it powers on
	features = dict(WidthMax=1280, HeightMax=1024, Width=1280, Height=1024, OffsetX=0, OffsetY=0,
		PixelFormat="Mono8", ExposureAuto="Continuous", ExposureTime=5000.0, GainAuto="Continuous", Gain=0.0,
		GammaEnable=False, Gamma=1.0, TriggerMode="Off", TriggerSelector="FrameStart", TriggerSource="Line0",
		TriggerActivation="RisingEdge", TriggerOverlap="Off", AcquisitionMode="Continuous",
		AcquisitionFrameRateEnable=False, AcquisitionFrameRate=60.0, AcquisitionResultingFrameRate=170.2,
		DeviceLinkThroughputLimit=380_000_000, DeviceLinkSpeed=500_000_000, PayloadSize=1280 * 1024 + 52, DeviceUptime=100,
		DeviceFirmwareVersion="1808.0.120.0", ChunkModeActive=False)
	features.update(changes)
	return Device(**features)


class FakeAravis(types.ModuleType):
	"""gi.repository.Aravis: devices is a list of (id, vendor, USB serial, Device)."""

	BufferStatus = types.SimpleNamespace(SUCCESS=Status(SUCCESS))
	Buffer = Buffer

	def __init__(self, devices):
		super().__init__("Aravis")
		self.devices = devices
		self.updates = 0
		self.hidden = {} # device ID -> listings it is missing from (another process has it open, on Windows)
		self.fail_opens = 0 # opens that fail first ("USB device with GUID ... not found")
		self.opens = 0
		this = self

		class CameraClass:
			@staticmethod
			def new(device_id):
				this.opens += 1
				if this.fail_opens > 0:
					this.fail_opens -= 1
					raise RuntimeError("arv-device-error-quark: USB device with GUID {} not found (6)".format(device_id))
				for d in this.listed:
					if d[0] == device_id:
						return Camera(d[3])
				raise RuntimeError("no device " + device_id)
		self.Camera = CameraClass

	@property
	def listed(self):
		return [d for d in self.devices if self.hidden.get(d[0], 0) <= 0 and d[3].away <= 0 and
			(d[3].back or not d[3].resets)]

	def update_device_list(self):
		self.updates += 1
		for device_id in list(self.hidden):
			self.hidden[device_id] -= 1
		for d in self.devices:
			d[3].away -= 1

	def get_n_devices(self):
		return len(self.listed)

	def get_device_id(self, i):
		return self.listed[i][0]

	def get_device_vendor(self, i):
		return self.listed[i][1]

	def get_device_serial_nbr(self, i):
		return self.listed[i][2]

	def get_device_protocol(self, i):
		return "USB3Vision"

	def get_device_model(self, i):
		return "Blackfly S BFS-U3-13Y3M"

	def get_major_version(self):
		return 0

	def get_minor_version(self):
		return 8

	def get_micro_version(self):
		return 36
