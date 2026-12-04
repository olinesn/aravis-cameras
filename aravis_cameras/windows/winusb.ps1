# winusb.ps1 (aravis-cameras-winusb) - move USB3 Vision cameras between their maker's own USB driver and Microsoft's
# WinUSB, which the open-source Aravis library needs on Windows.
#
# On Windows, Aravis opens a USB camera only on WinUSB (winusb.inf, part of Windows), and a maker's own library (FLIR's
# Spinnaker, for example) only on the maker's driver. A camera on WinUSB is invisible to the maker's software, and one
# on the maker's driver is invisible to Aravis. Every camera of one model has the same hardware ID, so Zadig or pnputil
# would move every one at once; this moves only the cameras named, and adds no driver package or certificate.
#
# Run it as administrator (Start menu > type "PowerShell" > right-click "Windows PowerShell" > "Run as administrator"):
#   aravis-cameras-winusb list
# or, without the Python package: powershell -NoProfile -ExecutionPolicy Bypass -File <this file> list
#
# Commands (serials as printed on the cameras, e.g. 19490066; or "all"):
#   list                     each camera of that vendor plugged in: serial number, driver, and which library opens it
#   winusb <serial> ...      move these cameras to WinUSB, for Aravis
#   maker <serial> ...       put these cameras back on their maker's driver (Windows reinstalls it; the maker's software
#                            must be installed). "spinnaker" means the same.
# -Vendor <USB vendor ID>    the cameras' maker: 1E10 (FLIR, the default), or another maker's ID (Basler: 2676)
#
# Nothing records while a camera moves: close every program using the cameras first. Moving a camera takes a few
# seconds; putting one back can take up to a minute before it shows up again. The cameras' own settings are not
# touched. Before it moves a camera, it saves the camera's Windows settings in %ProgramData%\aravis-cameras
# (winusb-<USB serial>-before.reg). Running it again for a camera already on the asked-for driver changes nothing.
# Tested on Windows 11 with FLIR Blackfly S BFS-U3-13Y3M cameras (firmware 1608 and 1808), December 2026.

param([Parameter(Position = 0)][string]$Command = 'list', [string]$Vendor = '1E10',
	[Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Serials)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$UsbDeviceClass = '{88bae032-5a81-49f0-bc3d-a4ff138216d6}' # "Universal Serial Bus devices", WinUSB's class
$WinUsbInf = Join-Path $env:windir 'INF\winusb.inf'
$Vendor = $Vendor.ToUpper()
$HexSerial = $Vendor -in '1E10', '1724' # FLIR: the USB serial is the camera's serial number in hex
$Saved = Join-Path $env:ProgramData 'aravis-cameras'
if ($Command -eq 'spinnaker') { $Command = 'maker' }

function Fail($text) { Write-Host "FAILED: $text" -ForegroundColor Red; exit 1 }

# The vendor's cameras plugged in now (-All: also those Windows knows but doesn't see now, e.g. a camera still
# reappearing after its driver changed): serial number, USB instance ID, driver service, status, present
function Cameras([switch]$All) {
	$found = if ($All) { Get-PnpDevice } else { Get-PnpDevice -PresentOnly }
	$found | Where-Object { $_.InstanceId -match ('^USB\\VID_' + $Vendor + '&PID_[0-9A-F]{4}\\([^\\&]+)$') } | ForEach-Object {
		$usb = $Matches[1]
		$service = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_Service -ErrorAction SilentlyContinue).Data
		$serial = if ($HexSerial) { [string][Convert]::ToUInt32($usb, 16) } else { $usb }
		[pscustomobject]@{ Serial = $serial; Usb = $usb; Id = $_.InstanceId
			Service = $service; Status = $_.Status; Name = $_.FriendlyName; Present = [bool]$_.Present }
	}
}

function Library($service) {
	if ($service -eq 'WINUSB') { 'Aravis' } elseif ($service) { "the maker's software" } else { 'none (no driver)' }
}

function Show($cams) {
	if (-not $cams) { Write-Host "No camera with USB vendor ID $Vendor is plugged in."; return }
	Write-Host ('{0,-10}  {1,-9}  {2,-11}  {3,-7}  {4}' -f 'serial', 'USB', 'driver', 'status', 'opened by')
	foreach ($c in $cams | Sort-Object Serial) {
		Write-Host ('{0,-10}  {1,-9}  {2,-11}  {3,-7}  {4}' -f $c.Serial, $c.Usb, $c.Service, $c.Status, (Library $c.Service))
	}
}

$cams = @(Cameras)
if ($Command -eq 'list') { Show $cams; exit 0 }
if ($Command -notin 'winusb', 'maker') { Fail "unknown command '$Command': use list, winusb or maker" }
if (-not $Serials) { Fail "name the cameras: aravis-cameras-winusb $Command <serial> ... (or all)" }
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Fail 'run it as administrator (right-click Windows PowerShell > Run as administrator)' }

if ($Serials -contains 'all') {
	$chosen = $cams
	if ($Command -eq 'maker') {
		# A camera whose driver just changed can be gone from Windows' list for 20 s or more: one still on WinUSB but
		# not seen now is taken off WinUSB too, or it would be left there (seen on a Blackfly S with firmware 1608)
		$chosen = @($cams) + @(Cameras -All | Where-Object { -not $_.Present -and $_.Service -eq 'WINUSB' -and
			$cams.Usb -notcontains $_.Usb })
	}
} else {
	$chosen = foreach ($s in $Serials) {
		$c = $cams | Where-Object { $_.Serial -eq $s.Trim() -or $_.Usb -eq $s.Trim().ToUpper() }
		if (-not $c) { Fail "no camera with serial $s and USB vendor ID $Vendor is plugged in (aravis-cameras-winusb list shows them)" }
		$c
	}
}

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class AravisCamerasWinUsb {
	[StructLayout(LayoutKind.Sequential)] public struct SP_DEVINFO_DATA { public int cbSize; public Guid ClassGuid; public int DevInst; public IntPtr Reserved; }
	[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] public struct SP_DEVINSTALL_PARAMS {
		public int cbSize; public int Flags; public int FlagsEx; public IntPtr hwndParent; public IntPtr InstallMsgHandler;
		public IntPtr InstallMsgHandlerContext; public IntPtr FileQueue; public UIntPtr ClassInstallReserved; public int Reserved;
		[MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string DriverPath; }
	[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] public struct SP_DRVINFO_DATA {
		public int cbSize; public int DriverType; public UIntPtr Reserved;
		[MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string Description;
		[MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string MfgName;
		[MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string ProviderName;
		public long DriverDate; public ulong DriverVersion; }
	[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr SetupDiCreateDeviceInfoList(IntPtr cls, IntPtr hwnd);
	[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool SetupDiOpenDeviceInfo(IntPtr set, string id, IntPtr hwnd, int flags, ref SP_DEVINFO_DATA d);
	[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool SetupDiGetDeviceInstallParams(IntPtr set, ref SP_DEVINFO_DATA d, ref SP_DEVINSTALL_PARAMS p);
	[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool SetupDiSetDeviceInstallParams(IntPtr set, ref SP_DEVINFO_DATA d, ref SP_DEVINSTALL_PARAMS p);
	[DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiBuildDriverInfoList(IntPtr set, ref SP_DEVINFO_DATA d, int type);
	[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool SetupDiEnumDriverInfo(IntPtr set, ref SP_DEVINFO_DATA d, int type, int i, ref SP_DRVINFO_DATA drv);
	[DllImport("setupapi.dll", SetLastError = true)] static extern bool SetupDiDestroyDeviceInfoList(IntPtr set);
	[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool SetupDiSetDeviceRegistryProperty(IntPtr set, ref SP_DEVINFO_DATA d, int prop, byte[] buf, int size);
	[DllImport("newdev.dll", SetLastError = true)] static extern bool DiInstallDevice(IntPtr hwnd, IntPtr set, ref SP_DEVINFO_DATA d, ref SP_DRVINFO_DATA drv, int flags, out bool reboot);
	const int SPDRP_CLASSGUID = 8, SPDIT_CLASSDRIVER = 1, DI_ENUMSINGLEINF = 0x00010000, DI_FLAGSEX_ALLOWEXCLUDEDDRVS = 0x00000800;

	static Exception Error(string what) { return new Exception(what + ": Windows error " + Marshal.GetLastWin32Error()); }

	// WinUSB on this one device: its device class becomes WinUSB's (winusb.inf offers its driver only to that
	// class), then the driver is installed on this device alone (newdev's DiInstallDevice).
	public static string Install(string instance, string classGuid, string inf) {
		IntPtr set = SetupDiCreateDeviceInfoList(IntPtr.Zero, IntPtr.Zero);
		try {
			var d = new SP_DEVINFO_DATA(); d.cbSize = Marshal.SizeOf(d);
			if (!SetupDiOpenDeviceInfo(set, instance, IntPtr.Zero, 0, ref d)) throw Error("finding " + instance);
			byte[] b = Encoding.Unicode.GetBytes(classGuid + "\0");
			if (!SetupDiSetDeviceRegistryProperty(set, ref d, SPDRP_CLASSGUID, b, b.Length)) throw Error("setting its class");
		} finally { SetupDiDestroyDeviceInfoList(set); }
		set = SetupDiCreateDeviceInfoList(IntPtr.Zero, IntPtr.Zero); // a fresh look at it, in its new class
		try {
			var d = new SP_DEVINFO_DATA(); d.cbSize = Marshal.SizeOf(d);
			if (!SetupDiOpenDeviceInfo(set, instance, IntPtr.Zero, 0, ref d)) throw Error("finding " + instance + " again");
			var p = new SP_DEVINSTALL_PARAMS(); p.cbSize = Marshal.SizeOf(p);
			if (!SetupDiGetDeviceInstallParams(set, ref d, ref p)) throw Error("reading its install settings");
			p.DriverPath = inf; p.Flags |= DI_ENUMSINGLEINF; p.FlagsEx |= DI_FLAGSEX_ALLOWEXCLUDEDDRVS;
			if (!SetupDiSetDeviceInstallParams(set, ref d, ref p)) throw Error("pointing it at " + inf);
			if (!SetupDiBuildDriverInfoList(set, ref d, SPDIT_CLASSDRIVER)) throw Error("listing " + inf + "'s drivers");
			var drv = new SP_DRVINFO_DATA(); drv.cbSize = Marshal.SizeOf(drv);
			for (int i = 0; SetupDiEnumDriverInfo(set, ref d, SPDIT_CLASSDRIVER, i, ref drv); i++) {
				if (drv.Description.IndexOf("WinUsb Device", StringComparison.OrdinalIgnoreCase) < 0) continue;
				bool reboot;
				if (!DiInstallDevice(IntPtr.Zero, set, ref d, ref drv, 0, out reboot)) throw Error("installing WinUSB");
				return reboot ? "restart Windows to finish" : "";
			}
			throw new Exception(inf + " offers no WinUsb Device driver");
		} finally { SetupDiDestroyDeviceInfoList(set); }
	}
}
'@

$moved = @()
foreach ($c in $chosen) {
	if ($Command -eq 'winusb') {
		if ($c.Service -eq 'WINUSB') { Write-Host "$($c.Serial): already on WinUSB"; continue }
		New-Item -ItemType Directory -Force $Saved | Out-Null
		& reg export "HKLM\SYSTEM\CurrentControlSet\Enum\$($c.Id)" (Join-Path $Saved "winusb-$($c.Usb)-before.reg") /y | Out-Null
		try { $note = [AravisCamerasWinUsb]::Install($c.Id, $UsbDeviceClass, $WinUsbInf) } catch { Fail "$($c.Serial): $($_.Exception.Message)" }
		Write-Host "$($c.Serial): moved to WinUSB $note"
	} else {
		if ($c.Service -ne 'WINUSB') { Write-Host "$($c.Serial): already on $($c.Service)"; continue }
		& pnputil /remove-device $c.Id | Out-Null
		if ($LASTEXITCODE -ne 0) { Fail "$($c.Serial): pnputil /remove-device gave exit code $LASTEXITCODE" }
		Write-Host "$($c.Serial): taken off WinUSB"
	}
	$moved += $c
}
if ($Command -eq 'winusb' -and $moved) {
	# Each camera disappears and comes back on WinUSB, some only 20 s or more later: wait, so what runs next finds it
	$t0 = Get-Date
	do {
		Start-Sleep 2
		$back = @(Cameras | Where-Object { $moved.Usb -contains $_.Usb -and $_.Service -eq 'WINUSB' -and $_.Status -eq 'OK' })
	} until ($back.Count -ge $moved.Count -or ((Get-Date) - $t0).TotalSeconds -gt 90)
	if ($back.Count -lt $moved.Count) {
		Show @(Cameras)
		Fail "after 90 s, $($moved.Count - $back.Count) camera(s) were not back on WinUSB. Unplugging and replugging a camera makes Windows look at it again."
	}
}
if ($Command -eq 'maker' -and $moved) {
	# Windows finds the cameras again and gives each the best driver it has for it: its maker's
	& pnputil /scan-devices | Out-Null
	$t0 = Get-Date
	do {
		Start-Sleep 2
		$back = @(Cameras | Where-Object { $moved.Usb -contains $_.Usb -and $_.Service -and $_.Service -ne 'WINUSB' -and $_.Status -eq 'OK' })
	} until ($back.Count -ge $moved.Count -or ((Get-Date) - $t0).TotalSeconds -gt 90)
	if ($back.Count -lt $moved.Count) {
		Show @(Cameras)
		Fail "after 90 s, $($moved.Count - $back.Count) camera(s) were not back on their maker's driver: is the maker's software installed? Unplugging and replugging a camera reinstalls its driver too."
	}
}
Write-Host ''
Show @(Cameras)
Write-Host 'DONE' -ForegroundColor Green
