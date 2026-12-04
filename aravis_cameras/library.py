"""
Aravis itself: its GObject module, loaded the first time it is needed, so this
package imports (and its pure parts run) on a computer without Aravis.
"""

INSTALL_HELP = ("aravis-cameras needs Aravis 0.8 and its Python bindings (PyGObject). On Ubuntu: sudo apt install "
	"gir1.2-aravis-0.8 python3-gi, in a Python that sees them. On Windows: MSYS2's mingw-w64-ucrt-x86_64-aravis and "
	"mingw-w64-ucrt-x86_64-python-gobject. See the README, \"Install\"")

_module = None


class AravisMissing(ImportError):
	"""Aravis or its Python bindings aren't installed; the message says how to install them."""


def aravis():
	"""Aravis's GObject module (gi.repository.Aravis), or AravisMissing."""
	global _module
	if _module is None:
		try:
			import gi
			gi.require_version("Aravis", "0.8")
			from gi.repository import Aravis as module
		except (ImportError, ValueError) as e:
			raise AravisMissing("{} ({}).".format(INSTALL_HELP, e)) from e
		_module = module
	return _module


def use(module):
	"""Use this module as Aravis (tests: a stand-in); None loads the real one next time."""
	global _module
	_module = module


def version():
	"""Aravis's version, "0.8.36"; None where the bindings don't say (MSYS2's PyGObject has neither name)."""
	module = aravis()
	for names in (("get_major_version", "get_minor_version", "get_micro_version"),
			("MAJOR_VERSION", "MINOR_VERSION", "MICRO_VERSION")):
		try:
			parts = [getattr(module, n) for n in names]
			return ".".join(str(p() if callable(p) else p) for p in parts)
		except AttributeError:
			pass
	return None
