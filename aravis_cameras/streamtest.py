"""
aravis-cameras-stream-test: stream one camera for a while the way a recording
program grabs frames (every frame popped, copied to a numpy array, its camera
timestamp and frame ID read, the buffer given back), and count what was lost.

  aravis-cameras-stream-test --serial 19490066 --fps 60 --seconds 600 --out runs/cam1-60
  aravis-cameras-stream-test --serial 19490066 --fps max --seconds 600 --out runs/cam1-max
  aravis-cameras-stream-test --serial 19490066 --trigger Line3 --seconds 600 --out runs/cam1-triggered

Saves <out>.npz (per-frame IDs, camera ns, host arrival ns) and <out>.json
(the summary: frames, frames missing by ID and by timestamp, incomplete
frames, CPU per frame, arrival timing; see stats.py). Several cameras at once:
one process per camera, started together. The settings it changes are put
back at the end.
"""
import argparse
import os
import sys
import time

import numpy as np

from . import devices, stats
from .library import AravisMissing, aravis, version

# What it changes, put back at the end: frame-rate enable before the rate (the rate is writable only with it on)
TOUCHED = ["TriggerMode", "TriggerSource", "TriggerSelector", "TriggerActivation", "AcquisitionFrameRateEnable",
	"AcquisitionFrameRate", "AcquisitionFrameRateAbs", "ExposureAuto", "ExposureTime", "ExposureTimeAbs", "GainAuto",
	"Gain", "PixelFormat", "IspEnable", "DeviceLinkThroughputLimit", "ChunkModeActive"]


def has(dev, name):
	return dev.get_feature(name) is not None


def first(dev, *names):
	return next((n for n in names if has(dev, n)), None)


def snapshot(dev):
	got = {}
	for name in TOUCHED:
		try:
			got[name] = dev.get_feature(name).get_value_as_string()
		except Exception:
			pass
	return got


def restore(dev, saved):
	for name in TOUCHED:
		if name not in saved:
			continue
		try:
			dev.get_feature(name).set_value_from_string(saved[name])
		except Exception as e:
			print("restore {}: {}".format(name, e))


def pick(serial):
	"""The device ID for a serial number (as printed on the camera, or as Aravis reports it), or the first camera."""
	found = devices.list_devices()
	if not serial:
		return next(iter(found), None)
	return next((d.id for d in found.values() if serial in (str(d.serial), str(d.usb_serial))), None)


def main(argv=None):
	ap = argparse.ArgumentParser(prog="aravis-cameras-stream-test", description=__doc__.split("\n\n")[0])
	ap.add_argument("--serial", default=None, help="the camera's serial number; default the first camera")
	ap.add_argument("--fps", default="60", help="free-running at this frame rate, or 'max' (no cap)")
	ap.add_argument("--trigger", default=None, help="triggered instead: Line0..Line3 (rising edge), or Software")
	ap.add_argument("--seconds", type=float, default=600)
	ap.add_argument("--exposure-us", type=float, default=1000)
	ap.add_argument("--pixel-format", default="Mono8")
	ap.add_argument("--buffers", type=int, default=100)
	ap.add_argument("--no-chunks", action="store_true", help="IDs and timestamps from the USB3 Vision leader only")
	ap.add_argument("--out", required=True, help="path prefix for <out>.json and <out>.npz")
	a = ap.parse_args(argv)
	try:
		Aravis = aravis()
	except AravisMissing as e:
		sys.exit(str(e))

	dev_id = pick(a.serial)
	if dev_id is None:
		sys.exit("no camera" + (" with serial " + a.serial if a.serial else "") + " found")
	cam = devices.open_device(dev_id)
	dev = cam.get_device()
	saved = snapshot(dev)
	found = devices.device(dev_id)
	info = {"library": "aravis {}".format(version() or "0.8"), "device": dev_id, "model": cam.get_model_name(),
		"serial": found.serial if found else None, "vendor": found.vendor if found else None,
		"firmware": dev.get_feature("DeviceFirmwareVersion").get_value_as_string() if has(dev, "DeviceFirmwareVersion")
			else None,
		"link_speed": dev.get_feature("DeviceLinkSpeed").get_value_as_string() if has(dev, "DeviceLinkSpeed") else None}
	try:
		dev.set_string_feature_value("TriggerMode", "Off")
		cam.set_pixel_format_from_string(a.pixel_format)
		if a.pixel_format.startswith("Bayer") and has(dev, "IspEnable"):
			dev.set_boolean_feature_value("IspEnable", False) # the ISP caps a colour sensor (41.7 fps on a BFS-U3-28S5C)
		most = [dev.get_integer_feature_value(side + "Max") if has(dev, side + "Max")
			else dev.get_integer_feature_bounds(side)[1] for side in ("Width", "Height")]
		cam.set_region(0, 0, most[0], most[1])
		if has(dev, "ExposureAuto"):
			dev.set_string_feature_value("ExposureAuto", "Off")
		dev.set_float_feature_value(first(dev, "ExposureTime", "ExposureTimeAbs"), a.exposure_us)
		if has(dev, "GainAuto"):
			dev.set_string_feature_value("GainAuto", "Off")
		if has(dev, "Gain"):
			dev.set_float_feature_value("Gain", 0.0)
		if has(dev, "DeviceLinkThroughputLimit"):
			# written directly, not with uv_set_bandwidth(): that also writes DeviceLinkThroughputLimitMode,
			# which FLIR cameras lack
			lo, hi = dev.get_integer_feature_bounds("DeviceLinkThroughputLimit")
			dev.set_integer_feature_value("DeviceLinkThroughputLimit", hi)
		rate = first(dev, "AcquisitionFrameRate", "AcquisitionFrameRateAbs")
		if has(dev, "AcquisitionFrameRateEnable"):
			free = a.trigger is None and a.fps != "max"
			dev.set_boolean_feature_value("AcquisitionFrameRateEnable", free)
			if free:
				dev.set_float_feature_value(rate, float(a.fps))
		elif a.fps != "max" and a.trigger is None and rate:
			dev.set_float_feature_value(rate, float(a.fps))
		parser = None
		if not a.no_chunks:
			try:
				cam.set_chunks("FrameID,Timestamp") # sets ChunkModeActive too
				parser = cam.create_chunk_parser()
			except Exception as e:
				print("no FrameID/Timestamp chunks ({}): IDs and timestamps from the leader".format(e))
		if a.trigger:
			dev.set_string_feature_value("TriggerSelector", "FrameStart")
			if a.trigger.lower() == "software":
				dev.set_string_feature_value("TriggerSource", "Software")
			else:
				dev.set_string_feature_value("TriggerSource", a.trigger)
				dev.set_string_feature_value("TriggerActivation", "RisingEdge")
			dev.set_string_feature_value("TriggerMode", "On")
		x, y, w, h = cam.get_region()
		resulting = first(dev, "AcquisitionResultingFrameRate", "ResultingFrameRate", "ResultingFrameRateAbs")
		info.update({"width": w, "height": h, "pixel_format": cam.get_pixel_format_as_string(),
			"exposure_us": dev.get_float_feature_value(first(dev, "ExposureTime", "ExposureTimeAbs")),
			"throughput_limit": dev.get_integer_feature_value("DeviceLinkThroughputLimit")
				if has(dev, "DeviceLinkThroughputLimit") else None,
			"resulting_fps": round(dev.get_float_feature_value(resulting), 3) if resulting else None,
			"trigger": a.trigger, "buffers": a.buffers, "chunks": parser is not None, "payload": cam.get_payload()})
		print(info, flush=True)

		stream = cam.create_stream(None, None)
		payload = cam.get_payload()
		for _ in range(a.buffers):
			stream.push_buffer(Aravis.Buffer.new_allocate(payload))
		cap = int(a.seconds * 500) + 1000
		ids = np.zeros(cap, np.int64)
		chunk_ids = np.zeros(cap, np.int64)
		cam_ns = np.zeros(cap, np.int64)
		host_ns = np.zeros(cap, np.int64)
		n = incomplete = timeouts = bad_chunk = 0
		statuses = {}
		means = []
		t0c = os.times()
		cam.set_acquisition_mode(Aravis.AcquisitionMode.CONTINUOUS)
		cam.start_acquisition()
		t0 = time.monotonic()
		end = t0 + a.seconds
		while time.monotonic() < end and n < cap:
			buf = stream.timeout_pop_buffer(1000000)
			if buf is None:
				timeouts += 1
				continue
			host = time.perf_counter_ns() # monotonic_ns ticks every ~16 ms on Windows
			st = buf.get_status()
			if st != Aravis.BufferStatus.SUCCESS:
				incomplete += 1
				statuses[st.value_nick] = statuses.get(st.value_nick, 0) + 1
				stream.push_buffer(buf)
				continue
			# get_data() copies the payload; with chunks on, the image is its first w x h bytes
			frame = np.frombuffer(buf.get_data(), np.uint8, count=w * h).reshape(h, w)
			if parser is not None:
				try:
					chunk_ids[n] = parser.get_integer_value(buf, "ChunkFrameID")
					cam_ns[n] = parser.get_integer_value(buf, "ChunkTimestamp")
				except Exception:
					bad_chunk += 1
					cam_ns[n] = buf.get_timestamp()
			else:
				cam_ns[n] = buf.get_timestamp()
			ids[n] = buf.get_frame_id()
			host_ns[n] = host
			if n % 1000 == 0:
				means.append(float(frame[::16, ::16].mean()))
			n += 1
			stream.push_buffer(buf)
		wall = time.monotonic() - t0
		t1c = os.times()
		cam.stop_acquisition()
		completed, failures, underruns = stream.get_statistics()
		cpu = (t1c.user - t0c.user) + (t1c.system - t0c.system)
		extra = dict(info)
		extra.update({"stream_completed": completed, "stream_failures": failures, "stream_underruns": underruns,
			"bad_status": statuses, "chunk_parse_failures": bad_chunk, "image_mean_samples": means[:5],
			"cpu_user_s": round(t1c.user - t0c.user, 3), "cpu_sys_s": round(t1c.system - t0c.system, 3)})
		if parser is not None and n > 1:
			# the chunk FrameID and the USB3 Vision leader's block ID must move together
			extra["chunk_vs_block_id_mismatch"] = int(np.count_nonzero(np.diff(chunk_ids[:n]) != np.diff(ids[:n])))
		summary = stats.summarize(ids[:n], cam_ns[:n], host_ns[:n], cpu, wall, incomplete, timeouts, extra)
		os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
		stats.save(a.out, ids[:n], cam_ns[:n], host_ns[:n], summary)
		del stream
	finally:
		try:
			cam.stop_acquisition()
		except Exception:
			pass
		restore(dev, saved)
	return 0


if __name__ == "__main__":
	sys.exit(main())
