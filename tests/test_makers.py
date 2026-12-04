from aravis_cameras import makers


def test_flir():
	flir = makers.FLIR
	assert flir.serial("0171ED31") == "24243505"
	assert flir.serial("not hex") == "not hex"
	assert flir.serial(None) is None
	assert makers.by_vendor_name("FLIR") is flir
	assert makers.by_vendor_name("Point Grey Research") is flir # firmware 1608
	assert makers.by_vendor_name("Basler") is None
	assert makers.by_usb_vendor_id("1E10") is flir and makers.by_usb_vendor_id("1724") is flir
	assert makers.by_usb_vendor_id("2676") is None
	assert set(makers.usb_vendor_ids()) >= {"1e10", "1724"}
	assert flir.display == "FLIR"


def test_a_maker_without_a_serial_rule_keeps_the_usb_serial():
	other = makers.Maker("other", ("other",), ("abcd",))
	assert other.serial("40012345") == "40012345"
