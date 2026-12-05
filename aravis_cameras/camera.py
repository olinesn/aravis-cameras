"""
One open camera: its settings, its frames, and whether it is still there.

Settings are made the way campy makes them for FLIR cameras through Spinnaker:
trigger off while setting (most settings are locked while triggered), then
pixel format, frame size (centred), exposure, gain, gamma, chunk data, the USB
link limit and the free-running frame-rate cap, and the trigger last. The
frame-rate cap and the link limit found are put back as it closes.

Feature names: the GenICam standard (SFNC) name is tried first, then the older
names some cameras use (ExposureTimeAbs, AcquisitionFrameRateAbs,
ResultingFrameRate...): see NAMES. Only FLIR cameras have been tested.

Aravis specifics found on FLIR Blackfly S cameras (Aravis 0.8.30-0.8.36):
- arv_camera_uv_set_bandwidth() fails on FLIR (it writes the missing
  DeviceLinkThroughputLimitMode): the limit is written directly.
- with chunks on, the image is the first width x height bytes of the payload.
- the USB3 Vision leader's timestamp is the chunk Timestamp, and its block ID
  counts frames (ChunkFrameID = block ID + 1).
- after a USB port reset, Aravis hands back "missing-packets" buffers without
  end and never times out, so only incomplete buffers for BROKEN_STREAM_S count
  as the camera lost.
"""
import gc
import time

import numpy as np

from . import devices
from .library import aravis

PROBE_EVERY_S = 1.0 # with no frame, how often to ask the camera whether it is still there
# Only incomplete buffers for this long: the stream is broken (seen after a USB port reset). A triggered camera
# waiting for pulses gets timeouts, never incomplete buffers.
BROKEN_STREAM_S = 2.0
LINK_LIMIT_HEADROOM = 1.1 # "auto" link limit: raised when it is below what the frames need x this

# A setting's feature names, tried in order: the standard's first, then older or other makers' names
NAMES = {
	"exposure": ("ExposureTime", "ExposureTimeAbs"),
	"gain": ("Gain", "GainAbs"), # in dB; a camera with only GainRaw (its own units) has none
	"frame_rate": ("AcquisitionFrameRate", "AcquisitionFrameRateAbs"),
	"resulting_frame_rate": ("AcquisitionResultingFrameRate", "ResultingFrameRate", "ResultingFrameRateAbs"),
}


class CameraLost(Exception):
	"""The camera is gone (unplugged, its link lost, its stream broken): reopen it once it is back (reopen())."""


class FrameIncomplete(Exception):
	"""A frame arrived incomplete (status: Aravis's word, e.g. "missing-packets"); the next may be fine."""

	def __init__(self, status):
		super().__init__("frame incomplete ({})".format(status))
		self.status = status


class NoFrame(TimeoutError):
	"""No frame within the timeout (a triggered camera between pulses)."""


class Frame:
	"""A frame from grab(): give it back with Camera.release(frame) once its image is copied."""

	def __init__(self, camera, buffer):
		self.camera = camera
		self.buffer = buffer

	@property
	def frame_id(self):
		return self.buffer.get_frame_id() + 1 # = ChunkFrameID on FLIR

	@property
	def timestamp(self):
		return self.buffer.get_timestamp() * 1e-9 # seconds, the camera's clock (= ChunkTimestamp on FLIR)

	def image(self):
		"""The image as a height x width uint8 array (a copy: get_data() copies the payload)."""
		w, h = self.camera.width, self.camera.height
		return np.frombuffer(self.buffer.get_data(), np.uint8, count=w * h).reshape(h, w)


class Camera:
	"""An open camera: its Aravis objects, stream, and the frames it lost."""

	def __init__(self, device_id, retry_s=None):
		self.device_id = device_id
		self.arv = devices.open_device(device_id, retry_s)
		self.dev = self.arv.get_device()
		self.stream = None
		self.width = self.height = None
		self.found_rate = None # (enabled, rate) of the frame-rate cap as found, put back by restore_frame_rate()
		self.found_limit = None # the link limit as found, put back by restore_link_limit()
		self.last_id = None
		self.lost = 0 # frames the camera numbered that never arrived
		self.incomplete = 0
		self.counted = 0 # frames grabbed
		self.gone = False
		self.last_probe = 0.0
		self.last_good = time.monotonic()
		self.incomplete_since = None
		self.streak = 0 # incomplete buffers in a row
		self.dev.connect("control-lost", self._on_lost)

	def _on_lost(self, device):
		self.gone = True

	# ------------------------------------------------------------------ features

	def feature(self, name):
		"""The feature's node, or None where the camera has none (or it isn't available now)."""
		node = self.dev.get_feature(name)
		if node is None:
			return None
		try:
			return node if node.is_available() else None
		except Exception:
			return node

	def read(self, name):
		"""A feature's value as text, or None."""
		node = self.feature(name)
		if node is None:
			return None
		try:
			return node.get_value_as_string()
		except Exception:
			return None

	def name(self, setting):
		"""The feature name this camera has for a setting in NAMES, or None."""
		for name in NAMES[setting]:
			if self.feature(name) is not None:
				return name
		return None

	def most(self, side):
		"""The largest Width or Height: WidthMax / HeightMax, or the feature's own range where there is none."""
		if self.feature(side + "Max") is not None:
			return self.dev.get_integer_feature_value(side + "Max")
		return self.dev.get_integer_feature_bounds(side)[1]

	@property
	def model(self):
		return self.arv.get_model_name()

	@property
	def firmware(self):
		return self.read("DeviceFirmwareVersion")

	def resulting_frame_rate(self):
		name = self.name("resulting_frame_rate")
		return self.dev.get_float_feature_value(name) if name else None

	# ------------------------------------------------------------------ settings

	def prepare(self):
		"""Stopped, trigger off and continuous: what the settings need (most are locked while triggered)."""
		try:
			self.arv.stop_acquisition() # left acquiring by a run that did not close it
		except Exception:
			pass
		self.dev.set_string_feature_value("TriggerMode", "Off")
		self.dev.set_string_feature_value("AcquisitionMode", "Continuous")

	def set_pixel_format(self, pixel_format):
		"""
		PixelFormat by its GenICam name ("Mono8", "BayerRG8", "RGB8Packed").
		Bayer turns the camera's ISP off (IspEnable), where it has one.
		Returns whether the ISP is on afterwards (None: no ISP): on a colour
		camera, Mono8 turns it on, which caps the frame rate.
		"""
		dev = self.dev
		dev.set_string_feature_value("PixelFormat", pixel_format)
		if self.feature("IspEnable") is None:
			return None
		if pixel_format.startswith("Bayer"):
			dev.set_boolean_feature_value("IspEnable", False)
		return bool(dev.get_boolean_feature_value("IspEnable"))

	def set_frame_size(self, width, height):
		"""Width x height, centred on the sensor (offsets rounded up to a multiple of 4). Returns the size set."""
		dev = self.dev
		wmax, hmax = self.most("Width"), self.most("Height")
		w, h = min(int(width), wmax), min(int(height), hmax)
		dev.set_integer_feature_value("OffsetX", 0)
		dev.set_integer_feature_value("OffsetY", 0)
		dev.set_integer_feature_value("Width", w)
		dev.set_integer_feature_value("Height", h)
		for name, size, most in (("OffsetX", w, wmax), ("OffsetY", h, hmax)):
			offset = (most - size) // 2
			offset += -offset % 4
			if offset + size > most:
				offset -= 4
			dev.set_integer_feature_value(name, max(offset, 0))
		self.width = dev.get_integer_feature_value("Width")
		self.height = dev.get_integer_feature_value("Height")
		return self.width, self.height

	def set_exposure(self, microseconds):
		"""Auto exposure off and the exposure set, within the camera's range. Returns it (µs)."""
		dev = self.dev
		if self.feature("ExposureAuto") is not None:
			dev.set_string_feature_value("ExposureAuto", "Off")
		name = self.name("exposure")
		lo, hi = dev.get_float_feature_bounds(name)
		dev.set_float_feature_value(name, min(max(float(microseconds), lo), hi))
		return dev.get_float_feature_value(name)

	def set_gain(self, db):
		"""
		Auto gain off and the gain set, within the camera's range. Returns it
		(dB), or None on a camera without a gain in dB (only GainRaw, in its
		own units, as Aravis's fake camera and older cameras of other makers):
		its gain is then left as it is.
		"""
		dev = self.dev
		name = self.name("gain")
		if name is None:
			return None
		if self.feature("GainAuto") is not None:
			dev.set_string_feature_value("GainAuto", "Off")
		lo, hi = dev.get_float_feature_bounds(name)
		dev.set_float_feature_value(name, min(max(float(db), lo), hi))
		return dev.get_float_feature_value(name)

	def set_gamma(self, value):
		"""
		Gamma on at this value, or off (value None or "off"), where the camera
		has GammaEnable. Returns the gamma set, "Off", or None (no GammaEnable).
		"""
		dev = self.dev
		if self.feature("GammaEnable") is None:
			return None
		if value is None or str(value).lower() == "off":
			dev.set_boolean_feature_value("GammaEnable", False)
			return "Off"
		dev.set_boolean_feature_value("GammaEnable", True)
		lo, hi = dev.get_float_feature_bounds("Gamma")
		dev.set_float_feature_value("Gamma", min(max(float(value), lo), hi))
		return round(dev.get_float_feature_value("Gamma"), 4)

	def set_chunks(self, chunks="FrameID,Timestamp"):
		"""
		Chunk data on (ChunkModeActive too), with these chunks. Returns False,
		and changes nothing, on a camera without chunk data (ChunkModeActive),
		as Aravis's fake camera: Frame's frame_id and timestamp come from the
		stream's buffer either way.
		"""
		if self.feature("ChunkModeActive") is None:
			return False
		self.arv.set_chunks(chunks)
		return True

	def set_link_limit(self, setting, frame_rate):
		"""
		The USB link limit (DeviceLinkThroughputLimit, bytes/s): setting
		"auto" raises it to the camera's most when it is below what frames at
		frame_rate need (x LINK_LIMIT_HEADROOM), a number sets it to that many
		MB/s, "none" leaves it. Returns None when nothing was looked at (no such
		feature, or "none"), else {"limit", "was", "needed", "changed"}.
		Written directly: Aravis's uv_set_bandwidth() fails on FLIR.
		"""
		setting = str(setting).lower()
		dev = self.dev
		if setting == "none" or self.feature("DeviceLinkThroughputLimit") is None:
			return None
		lo, hi = dev.get_integer_feature_bounds("DeviceLinkThroughputLimit")
		found = dev.get_integer_feature_value("DeviceLinkThroughputLimit")
		if self.found_limit is None: # the limit as found, before any change of ours
			self.found_limit = found
		needed = None
		if setting == "auto":
			needed = dev.get_integer_feature_value("PayloadSize") * float(frame_rate)
			if found >= needed * LINK_LIMIT_HEADROOM:
				return {"limit": found, "was": found, "needed": needed, "changed": False}
			want = hi
		else:
			want = min(max(int(float(setting) * 1e6), lo), hi)
		dev.set_integer_feature_value("DeviceLinkThroughputLimit", want)
		return {"limit": want, "was": found, "needed": needed, "changed": True}

	def restore_link_limit(self):
		if self.found_limit is not None:
			self.dev.set_integer_feature_value("DeviceLinkThroughputLimit", self.found_limit)

	def set_frame_rate(self, rate):
		"""
		rate (fps): a free-running camera capped at it; None: the cap off (a
		triggered camera). The cap found is put back by restore_frame_rate().
		Returns None without AcquisitionFrameRateEnable, else {"rate" (the cap
		set, or None), "most" (the highest cap the camera takes)}.
		"""
		dev = self.dev
		name = self.name("frame_rate")
		if self.feature("AcquisitionFrameRateEnable") is None or name is None:
			return None
		enabled = dev.get_boolean_feature_value("AcquisitionFrameRateEnable")
		if self.found_rate is None: # the cap as found, before any change of ours
			self.found_rate = (enabled, dev.get_float_feature_value(name) if enabled else None)
		if rate is None:
			dev.set_boolean_feature_value("AcquisitionFrameRateEnable", False)
			return {"rate": None, "most": None}
		dev.set_boolean_feature_value("AcquisitionFrameRateEnable", True)
		lo, hi = dev.get_float_feature_bounds(name)
		dev.set_float_feature_value(name, min(float(rate), hi))
		return {"rate": dev.get_float_feature_value(name), "most": hi}

	def restore_frame_rate(self):
		if self.found_rate is None:
			return
		enabled, rate = self.found_rate
		self.dev.set_boolean_feature_value("AcquisitionFrameRateEnable", enabled)
		if enabled and rate:
			self.dev.set_float_feature_value(self.name("frame_rate"), rate)

	def set_trigger(self, source):
		"""
		source None or "none": free-running. "software", or a line ("Line0" ..
		"Line3"): each frame starts on it (rising edge, readout overlapped where
		the camera can). Set it last: TriggerMode On locks most settings.
		"""
		dev = self.dev
		dev.set_string_feature_value("TriggerMode", "Off")
		if source is None or str(source).lower() == "none":
			return
		dev.set_string_feature_value("TriggerSelector", "FrameStart")
		if self.feature("TriggerOverlap") is not None:
			dev.set_string_feature_value("TriggerOverlap", "ReadOut")
		if str(source).lower() == "software":
			dev.set_string_feature_value("TriggerSource", "Software")
		else:
			dev.set_string_feature_value("TriggerSource", str(source))
			dev.set_string_feature_value("TriggerActivation", "RisingEdge")
		dev.set_string_feature_value("TriggerMode", "On")

	def allocate_buffers(self, count):
		"""The stream, with count buffers queued (oldest first)."""
		self.stream = self.arv.create_stream(None, None)
		payload = self.arv.get_payload()
		for _ in range(int(count)):
			self.stream.push_buffer(aravis().Buffer.new_allocate(payload))

	def limits(self, free_running=True):
		"""
		What limits the camera's frame rate with the settings made: the trigger
		off (and, free-running, the cap off) to read the rate it can reach.
		{"fps", "frameBytes", "throughputLimit", "exposureUs", "frameRateCap",
		"frameSize", "maxFrameSize"}. Put the cap back with restore_frame_rate().
		"""
		dev = self.dev
		dev.set_string_feature_value("TriggerMode", "Off")
		if free_running and self.feature("AcquisitionFrameRateEnable") is not None:
			dev.set_boolean_feature_value("AcquisitionFrameRateEnable", False)
		enabled = self.feature("AcquisitionFrameRateEnable") is not None and \
			dev.get_boolean_feature_value("AcquisitionFrameRateEnable")
		limit = None
		if self.feature("DeviceLinkThroughputLimit") is not None:
			limit = dev.get_integer_feature_value("DeviceLinkThroughputLimit")
		return {
			"fps": self.resulting_frame_rate(),
			"frameBytes": dev.get_integer_feature_value("PayloadSize"),
			"throughputLimit": limit,
			"exposureUs": dev.get_float_feature_value(self.name("exposure")),
			"frameRateCap": dev.get_float_feature_value(self.name("frame_rate")) if enabled else None,
			"frameSize": (dev.get_integer_feature_value("Width"), dev.get_integer_feature_value("Height")),
			"maxFrameSize": (self.most("Width"), self.most("Height")),
		}

	# ------------------------------------------------------------------ frames

	def start(self):
		self.arv.start_acquisition()

	def still_there(self):
		"""A register read: fails once the camera is unplugged."""
		try:
			self.dev.get_integer_feature_value("DeviceUptime")
			return True
		except Exception:
			return False

	def grab(self, timeout_us=50000):
		"""
		The next frame (a Frame), or NoFrame within timeout_us, FrameIncomplete,
		or CameraLost: on Aravis's control-lost signal, when the camera no longer
		answers, or after BROKEN_STREAM_S of nothing but incomplete frames.
		"""
		if self.stream is None:
			raise RuntimeError("no stream to grab from: allocate_buffers() first")
		buf = self.stream.timeout_pop_buffer(timeout_us)
		now = time.monotonic()
		if self.gone:
			if buf is not None:
				self.stream.push_buffer(buf)
			raise CameraLost("Aravis lost control of the camera (control-lost)")
		if buf is None:
			if now - self.last_probe >= PROBE_EVERY_S and now - self.last_good >= PROBE_EVERY_S:
				self.last_probe = now
				if not self.still_there():
					self.gone = True
					raise CameraLost("the camera does not answer (unplugged?)")
			raise NoFrame("no frame in {:.0f} ms".format(timeout_us / 1000))
		if buf.get_status() != aravis().BufferStatus.SUCCESS:
			status = buf.get_status().value_nick
			self.stream.push_buffer(buf)
			self.incomplete += 1
			self.streak += 1
			if self.incomplete_since is None:
				self.incomplete_since = now
			elif now - self.incomplete_since >= BROKEN_STREAM_S:
				self.gone = True
				self.incomplete -= self.streak # a broken stream's buffers, not frames the camera sent
				self.streak = 0
				answers = self.still_there()
				raise CameraLost("only incomplete frames ({}) for {:.0f} s; the camera {}".format(
					status, now - self.incomplete_since, "still answers: its stream is broken" if answers
					else "does not answer (unplugged?)"))
			raise FrameIncomplete(status)
		self.last_good = self.last_probe = now
		self.incomplete_since = None
		self.streak = 0
		fid = buf.get_frame_id()
		if self.last_id is not None and fid > self.last_id + 1:
			self.lost += fid - self.last_id - 1
		self.last_id = fid
		self.counted += 1
		return Frame(self, buf)

	def release(self, frame):
		"""Give a frame's buffer back to the stream."""
		if self.stream is not None:
			self.stream.push_buffer(frame.buffer)

	def statistics(self):
		"""Aravis's stream counts: (completed, failures, underruns), or None without a stream."""
		return self.stream.get_statistics() if self.stream is not None else None

	# ------------------------------------------------------------------ closing

	def close(self):
		"""
		Stops it and puts its frame-rate cap back (not when it is gone), then
		lets go of it. Returns [(step, error)] for each step that failed.
		"""
		failed = []
		if self.arv is None:
			return failed
		if not self.gone:
			for step, run in (("stop_acquisition", self.arv.stop_acquisition), ("restore_frame_rate",
					self.restore_frame_rate)):
				try:
					run()
				except Exception as e:
					failed.append((step, e))
		self.let_go()
		return failed

	def let_go(self):
		"""Drop Aravis's objects now, so the USB interfaces are free for the next open."""
		self.stream = None
		self.dev = None
		self.arv = None
		gc.collect()


def reopen(serial, camera, retry_s=None):
	"""
	The camera again once Aravis lists its serial number again (a new Camera,
	its lost, incomplete and counted carried on), or None while it doesn't.
	Make its settings again: they are the camera's saved ones.
	"""
	device_id = devices.find(serial)
	if device_id is None:
		return None
	lost, incomplete, counted = camera.lost, camera.incomplete, camera.counted
	if camera.arv is not None:
		try:
			camera.arv.stop_acquisition()
		except Exception:
			pass
		camera.let_go()
	try:
		back = Camera(device_id, retry_s)
	except Exception:
		gc.collect()
		raise
	back.lost, back.incomplete, back.counted = lost, incomplete, counted
	return back
