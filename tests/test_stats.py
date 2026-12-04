import numpy as np

from aravis_cameras import stats


def test_frames_missing_by_id_and_by_timestamp():
	# 60 fps for 10 s, with frames 100-102 never arriving
	ids = np.array([i for i in range(600) if i not in (100, 101, 102)])
	cam_ns = (ids * 1e9 / 60).astype(np.int64)
	host_ns = cam_ns + 2_000_000 # arrives 2 ms after its exposure
	s = stats.summarize(ids, cam_ns, host_ns, cpu_s=0.6, wall_s=10.0, incomplete=0, timeouts=0)
	assert (s["frames"], s["dropped_by_id"], s["dropped_by_timestamp"], s["id_gaps"]) == (597, 3, 3, 1)
	assert s["fps_camera"] == 60.0
	assert s["cpu_ms_per_frame"] == round(600 / 597, 4)
	assert s["latency_above_min_max_ms"] < 0.01


def test_too_few_frames_says_only_what_it_can():
	s = stats.summarize([1, 2], [0, 1], [0, 1], 0.1, 1.0, 5, 3)
	assert s == {"frames": 2, "incomplete": 5, "timeouts": 3, "wall_s": 1.0}
