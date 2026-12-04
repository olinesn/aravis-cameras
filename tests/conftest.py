import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakes # noqa: E402
from aravis_cameras import devices, library # noqa: E402

# Two cameras as Aravis lists them: firmware 1808 says FLIR, firmware 1608 still says Point Grey
TOPB = ("FLIR-1E1001296512-01296512", "FLIR", "01296512") # 19490066
TOPC = ("Point Grey Research-1E100122D84A-0122D84A", "Point Grey Research", "0122D84A") # 19060810


@pytest.fixture
def arv(monkeypatch):
	"""The stand-in Aravis, with TOPB and TOPC plugged in."""
	fake = fakes.FakeAravis([TOPB + (fakes.blackfly(),), TOPC + (fakes.blackfly(DeviceFirmwareVersion="1608.0.47.0"),)])
	library.use(fake)
	devices.seen.clear()
	monkeypatch.setattr(devices, "LIST_GAP_S", 0.0)
	yield fake
	library.use(None)
	devices.seen.clear()
