"""Stand-ins for pyusb and mido, put into sys.modules so the tools under test touch no USB or MIDI device."""
import sys
import types

HX, XL, DFU, LOADER = (0x0E41, 0x4246), (0x0E41, 0x4253), (0x1FC9, 0x000C), (0x1209, 0x0001)
SPACED_SERIAL, BLANK_SERIAL = "   1234567", "4294967295"     # leading spaces as some units send; an empty ID chip


class USBError(OSError):
    pass


class USBTimeoutError(USBError):
    pass


class NoBackendError(ValueError):
    """pyusb's, when libusb is missing."""


class Endpoint:
    def __init__(self, address):
        self.bEndpointAddress, self.bmAttributes, self.wMaxPacketSize = address, 2, 512


class Interface(list):
    bInterfaceClass = 0xFF


class Device:
    def __init__(self, owner, ident, path, serial=None, serial_error=None, info=None):
        self.owner = owner
        self.idVendor, self.idProduct = ident
        b, ports = path.split("-")
        self.bus, self.port_numbers = int(b), tuple(int(p) for p in ports.split("."))
        self._serial, self._serial_error, self.info = serial, serial_error, info
        self.serial_reads, self.claimed, self.disposed = 0, False, False

    @property
    def serial_number(self):
        self.serial_reads += 1
        if self._serial_error is not None:
            raise self._serial_error
        return self._serial

    def get_active_configuration(self):
        return {(0, 0): Interface([Endpoint(0x81), Endpoint(0x01)])}

    def set_configuration(self):
        pass

    def is_kernel_driver_active(self, i):
        return False

    def ctrl_transfer(self, request_type, request, value, index, data_or_length, timeout=None):
        self.owner.requests.append((self, request, value, index))
        if request == 0x20:                                   # REQ_INFO
            return self.info
        if request == 0x26:                                   # REQ_GO: the loader leaves USB
            self.owner.devices.remove(self)
        return b""


class Bus:
    """The devices on a fake USB; install() puts the fake pyusb modules over them."""

    def __init__(self):
        self.devices, self.requests = [], []
        self.errors = {}        # vendor ID (None: any) -> the exception find raises, as a guard or a missing libusb would

    def add(self, ident, path, **kw):
        d = Device(self, ident, path, **kw)
        self.devices.append(d)
        return d

    def find(self, find_all=False, idVendor=None, idProduct=None, **kw):
        error = self.errors.get(idVendor, self.errors.get(None))
        if error is not None:
            raise error
        found = [d for d in self.devices if (idVendor is None or d.idVendor == idVendor)
                 and (idProduct is None or d.idProduct == idProduct)]
        return iter(found) if find_all else (found[0] if found else None)

    def install(self, monkeypatch):
        usb = types.ModuleType("usb")
        core = types.ModuleType("usb.core")
        util = types.ModuleType("usb.util")
        core.find, core.USBError, core.USBTimeoutError = self.find, USBError, USBTimeoutError
        core.NoBackendError = NoBackendError
        util.ENDPOINT_TYPE_BULK, util.ENDPOINT_IN, util.ENDPOINT_OUT = 2, 0x80, 0
        util.endpoint_type = lambda attributes: attributes & 3
        util.endpoint_direction = lambda address: address & 0x80
        util.claim_interface = lambda dev, i: setattr(dev, "claimed", True)
        util.release_interface = lambda dev, i: setattr(dev, "claimed", False)
        util.dispose_resources = lambda dev: setattr(dev, "disposed", True)
        usb.core, usb.util = core, util
        for name, mod in (("usb", usb), ("usb.core", core), ("usb.util", util)):
            monkeypatch.setitem(sys.modules, name, mod)
        return core


class Midi:
    """A fake mido: output names, and the messages sent to each."""

    def __init__(self, outputs):
        self.outputs, self.sent = list(outputs), []

    def install(self, monkeypatch):
        mido = types.ModuleType("mido")
        midi = self

        class Port:
            def __init__(self, name):
                self.name = name

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def send(self, msg):
                midi.sent.append((self.name, msg))

        mido.get_output_names = lambda: list(self.outputs)
        mido.open_output = Port
        mido.Message = lambda kind, **kw: (kind, kw)
        monkeypatch.setitem(sys.modules, "mido", mido)
        return mido
