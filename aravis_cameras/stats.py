"""
A stream test's numbers, from its per-frame arrays (frame IDs, camera
timestamps in ns, host arrival times in ns) and the process's CPU time. Any
other library's stream test (a maker's SDK, say) can save the same arrays and
call summarize(), so the two are compared like for like.
"""
import json

import numpy as np

WARMUP_S = 2.0


def summarize(ids, cam_ns, host_ns, cpu_s, wall_s, incomplete, timeouts, extra=None):
	ids = np.asarray(ids, dtype=np.int64)
	cam_ns = np.asarray(cam_ns, dtype=np.int64)
	host_ns = np.asarray(host_ns, dtype=np.int64)
	n = len(ids)
	out = {"frames": int(n), "incomplete": int(incomplete), "timeouts": int(timeouts),
		"wall_s": round(wall_s, 3)}
	if n < 3:
		out.update(extra or {})
		return out
	d_id = np.diff(ids)
	out["id_gaps"] = int(np.count_nonzero(d_id != 1))
	out["dropped_by_id"] = int(np.sum(np.clip(d_id - 1, 0, None)))
	out["id_backwards"] = int(np.count_nonzero(d_id < 1))
	d_cam = np.diff(cam_ns) / 1e6  # ms
	period = float(np.median(d_cam))
	out["fps_camera"] = round(1000.0 / period, 3) if period > 0 else None
	# frames missing by the camera clock: intervals of ~k periods hide k-1 frames
	k = np.rint(d_cam / period) if period > 0 else np.ones_like(d_cam)
	out["dropped_by_timestamp"] = int(np.sum(np.clip(k - 1, 0, None)))
	out["cam_interval_std_us"] = round(float(np.std(d_cam[k == 1])) * 1e3, 3)
	d_host = np.diff(host_ns) / 1e6
	out["host_interval_std_ms"] = round(float(np.std(d_host)), 4)
	out["host_interval_p99_9_ms"] = round(float(np.percentile(d_host, 99.9)), 3)
	out["host_interval_max_ms"] = round(float(np.max(d_host)), 3)
	# arrival latency relative to the exposure clock: host - camera, drift removed.
	# The first WARMUP_S are left out of the latency numbers (both libraries
	# deliver a backlog as acquisition starts), never out of the drop counts.
	t_all = (cam_ns - cam_ns[0]) / 1e9
	keep = t_all >= WARMUP_S
	if np.count_nonzero(keep) > 10:
		cam_ns, host_ns = cam_ns[keep], host_ns[keep]
		d_host = np.diff(host_ns) / 1e6
		out["after_warmup_host_interval_std_ms"] = round(float(np.std(d_host)), 4)
		out["after_warmup_host_interval_max_ms"] = round(float(np.max(d_host)), 3)
	out["warmup_s_left_out_of_latency"] = WARMUP_S
	t = (cam_ns - cam_ns[0]) / 1e9
	lat = (host_ns - cam_ns).astype(np.float64) / 1e6
	slope, icept = np.polyfit(t, lat, 1)
	res = lat - (slope * t + icept)
	res -= np.min(res)  # 0 = the fastest delivery seen
	out["clock_drift_ppm"] = round(float(slope) * 1e3, 3)  # ms per s -> ppm
	out["latency_jitter_std_ms"] = round(float(np.std(res)), 4)
	out["latency_above_min_p50_ms"] = round(float(np.percentile(res, 50)), 3)
	out["latency_above_min_p99_ms"] = round(float(np.percentile(res, 99)), 3)
	out["latency_above_min_p99_9_ms"] = round(float(np.percentile(res, 99.9)), 3)
	out["latency_above_min_max_ms"] = round(float(np.max(res)), 3)
	out["cpu_s"] = round(cpu_s, 3)
	out["cpu_ms_per_frame"] = round(cpu_s * 1e3 / n, 4)
	out["cpu_cores"] = round(cpu_s / wall_s, 4) if wall_s > 0 else None
	out.update(extra or {})
	return out


def save(path_prefix, ids, cam_ns, host_ns, summary):
	np.savez_compressed(path_prefix + ".npz", ids=np.asarray(ids, np.int64),
		cam_ns=np.asarray(cam_ns, np.int64), host_ns=np.asarray(host_ns, np.int64))
	with open(path_prefix + ".json", "w") as f:
		json.dump(summary, f, indent=1)
	print(json.dumps(summary, indent=1))
