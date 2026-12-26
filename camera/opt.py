import ctypes
import os
import platform
from contextlib import ExitStack, contextmanager
from enum import IntEnum
from functools import cache

from .base import CameraConfig, register_camera
from .industrial import ConvertedFrame, IndustrialCamera

SCI_CAMERA_OK = 0


class SciCamTLType(IntEnum):
    SciCam_TLType_Gige = 1


class SciCamDeviceXmlType(IntEnum):
    SciCam_DeviceXml_Camera = 0


class SciCamPixelType(IntEnum):
    Mono1p = 0x01010037
    Mono2p = 0x01020038
    Mono4p = 0x01040039
    Mono8s = 0x01080002
    Mono8 = 0x01080001
    Mono10 = 0x01100003
    Mono10p = 0x010A0046
    Mono12 = 0x01100005
    Mono12p = 0x010C0047
    Mono14 = 0x01100025
    Mono16 = 0x01100007
    RGB8 = 0x02180014
    Mono10Packed = 0x010C0004
    Mono12Packed = 0x010C0006
    Mono14p = 0x010E0104


class SciCamPayloadMode(IntEnum):
    SciCam_PayloadMode_2D = 1


TARGET_MONO = SciCamPixelType.Mono8
TARGET_COLOR = SciCamPixelType.RGB8

system = platform.system()
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SDK_LOADED_PATH = None


def _load_sdk():
    if system == "Windows":
        env_key = f"OPTMV_COMMON_RUNENV{'64' if platform.architecture()[0] == '64bit' else '32'}"
        sdk_path = os.environ.get(env_key)
        lib_path = (
            os.path.join(sdk_path, "SciCamSDK.dll")
            if sdk_path
            else os.path.join(_SCRIPT_DIR, "SciCamSDK.dll")
        )
    elif system == "Darwin":
        lib_path = os.path.join(_SCRIPT_DIR, "libSciCamSDK.dylib")
    else:
        lib_path = os.path.join(_SCRIPT_DIR, "libSciCamSDK.so")

    if not os.path.exists(lib_path):
        raise OSError(f"SDK library not found at {lib_path}")
    return ctypes.CDLL(lib_path), lib_path


class _SCI_DEVICE_GIGE_INFO_(ctypes.Structure):
    _fields_ = [
        ("status", ctypes.c_ubyte),
        ("name", ctypes.c_ubyte * 64),
        ("manufactureName", ctypes.c_ubyte * 32),
        ("modelName", ctypes.c_ubyte * 32),
        ("version", ctypes.c_ubyte * 32),
        ("userDefineName", ctypes.c_ubyte * 16),
        ("serialNumber", ctypes.c_ubyte * 16),
        ("mac", ctypes.c_ubyte * 6),
        ("ip", ctypes.c_uint),
        ("mask", ctypes.c_uint),
        ("gateway", ctypes.c_uint),
        ("adapterIp", ctypes.c_uint),
        ("adapterMask", ctypes.c_uint),
        ("adapterName", ctypes.c_ubyte * 260),
    ]


class _SCI_DEVICE_USB3_INFO_(ctypes.Structure):
    _fields_ = [
        ("status", ctypes.c_ubyte),
        ("name", ctypes.c_ubyte * 64),
        ("manufactureName", ctypes.c_ubyte * 64),
        ("modelName", ctypes.c_ubyte * 64),
        ("version", ctypes.c_ubyte * 64),
        ("userDefineName", ctypes.c_ubyte * 64),
        ("serialNumber", ctypes.c_ubyte * 64),
        ("guid", ctypes.c_ubyte * 64),
        ("U3VVersion", ctypes.c_ubyte * 64),
        ("GenCPVersion", ctypes.c_ubyte * 64),
    ]


class _SCI_DEVICE_CL_INFO_(ctypes.Structure):
    _fields_ = [
        ("cardStatus", ctypes.c_ubyte),
        ("cardName", ctypes.c_ubyte * 64),
        ("cardManufacture", ctypes.c_ubyte * 64),
        ("cardModel", ctypes.c_ubyte * 64),
        ("cardVersion", ctypes.c_ubyte * 64),
        ("cardUserDefineName", ctypes.c_ubyte * 64),
        ("cardSerialNumber", ctypes.c_ubyte * 64),
        ("cameraStatus", ctypes.c_ubyte),
        ("cameraType", ctypes.c_ubyte),
        ("cameraBaud", ctypes.c_uint),
        ("cameraManufacture", ctypes.c_ubyte * 64),
        ("cameraFamily", ctypes.c_ubyte * 64),
        ("cameraModel", ctypes.c_ubyte * 64),
        ("cameraVersion", ctypes.c_ubyte * 64),
        ("cameraSerialNumber", ctypes.c_ubyte * 64),
        ("cameraSerialPort", ctypes.c_ubyte * 64),
        ("cameraProtocol", ctypes.c_ubyte * 256),
    ]


class _SCI_DEVICE_CXP_INFO_(ctypes.Structure):
    _fields_ = [("extend", ctypes.c_ubyte * 2048)]


class SCI_DEVICE_INFO_INFO_UNION(ctypes.Union):
    _fields_ = [
        ("gigeInfo", _SCI_DEVICE_GIGE_INFO_),
        ("usb3Info", _SCI_DEVICE_USB3_INFO_),
        ("clInfo", _SCI_DEVICE_CL_INFO_),
        ("cxpInfo", _SCI_DEVICE_CXP_INFO_),
    ]


class _SCI_DEVICE_INFO_(ctypes.Structure):
    _fields_ = [
        ("tlType", ctypes.c_int),
        ("devType", ctypes.c_int),
        ("reserve", ctypes.c_ubyte * 256),
        ("info", SCI_DEVICE_INFO_INFO_UNION),
    ]


class _SCI_DEVICE_INFO_LIST_(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint), ("pDevInfo", _SCI_DEVICE_INFO_ * 256)]


class _SCI_CAM_IMAGE_ATTRIBUTE_(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_uint64),
        ("height", ctypes.c_uint64),
        ("offsetX", ctypes.c_uint64),
        ("offsetY", ctypes.c_uint64),
        ("paddingX", ctypes.c_uint64),
        ("paddingY", ctypes.c_uint64),
        ("pixelType", ctypes.c_int),
        ("reserve", ctypes.c_ubyte * 32),
    ]


class _SCI_CAM_PAYLOAD_ATTRIBUTE_(ctypes.Structure):
    _fields_ = [
        ("frameID", ctypes.c_uint64),
        ("isComplete", ctypes.c_bool),
        ("hasChunk", ctypes.c_bool),
        ("timeStamp", ctypes.c_uint64),
        ("payloadMode", ctypes.c_int),
        ("imgAttr", _SCI_CAM_IMAGE_ATTRIBUTE_),
        ("reserve", ctypes.c_ubyte * 64),
    ]


SCI_DEVICE_INFO = _SCI_DEVICE_INFO_
SCI_DEVICE_INFO_LIST = _SCI_DEVICE_INFO_LIST_
SCI_CAM_IMAGE_ATTRIBUTE = _SCI_CAM_IMAGE_ATTRIBUTE_
SCI_CAM_PAYLOAD_ATTRIBUTE = _SCI_CAM_PAYLOAD_ATTRIBUTE_

ref = ctypes.byref


@cache
def _get_sdk():
    global SDK_LOADED_PATH
    try:
        sdk, SDK_LOADED_PATH = _load_sdk()
    except OSError as exc:
        raise OSError(f"Failed to load SciCam SDK: {exc}") from exc
    funcs = {
        "SciCam_DiscoveryDevices": (
            (ctypes.POINTER(SCI_DEVICE_INFO_LIST), ctypes.c_uint),
            ctypes.c_uint,
        ),
        "SciCam_CreateDevice": (
            (ctypes.c_void_p, ctypes.POINTER(SCI_DEVICE_INFO)),
            ctypes.c_uint,
        ),
        "SciCam_DeleteDevice": ((ctypes.c_void_p,), ctypes.c_uint),
        "SciCam_OpenDevice": ((ctypes.c_void_p,), ctypes.c_uint),
        "SciCam_CloseDevice": ((ctypes.c_void_p,), ctypes.c_uint),
        "SciCam_SetGrabTimeout": ((ctypes.c_void_p, ctypes.c_uint), ctypes.c_uint),
        "SciCam_StartGrabbing": ((ctypes.c_void_p,), ctypes.c_uint),
        "SciCam_StopGrabbing": ((ctypes.c_void_p,), ctypes.c_uint),
        "SciCam_Grab": (
            (ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)),
            ctypes.c_uint,
        ),
        "SciCam_FreePayload": ((ctypes.c_void_p, ctypes.c_void_p), ctypes.c_uint),
        "SciCam_SetCommandValueEx": (
            (ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p),
            ctypes.c_uint,
        ),
        "SciCam_Payload_GetAttribute": (
            (ctypes.c_void_p, ctypes.POINTER(SCI_CAM_PAYLOAD_ATTRIBUTE)),
            ctypes.c_uint,
        ),
        "SciCam_Payload_GetImage": (
            (ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)),
            ctypes.c_uint,
        ),
        "SciCam_Payload_ConvertImage": (
            (
                ctypes.POINTER(SCI_CAM_IMAGE_ATTRIBUTE),
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_bool,
            ),
            ctypes.c_uint,
        ),
        "SciCam_Payload_SaveImage": (
            (
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_void_p,
                ctypes.c_int64,
                ctypes.c_int64,
            ),
            ctypes.c_uint,
        ),
    }
    for func_name, (argtypes, restype) in funcs.items():
        func = getattr(sdk, func_name)
        func.argtypes = argtypes
        func.restype = restype
    return sdk


def _check(ret, msg):
    if ret != SCI_CAMERA_OK:
        raise RuntimeError(f"{msg} (0x{ret:08X}).")


@register_camera("opt")
class OptSciCamera(IndustrialCamera):
    def __init__(self, cfg: CameraConfig):
        super().__init__(cfg)
        self.sdk = _get_sdk()
        self.handle = ctypes.c_void_p()

    def _trigger(self):
        return self.sdk.SciCam_SetCommandValueEx(
            self.handle,
            ctypes.c_int(SciCamDeviceXmlType.SciCam_DeviceXml_Camera),
            b"TriggerSoftware",
        )

    def _grab(self):
        payload = ctypes.c_void_p()
        ret = self.sdk.SciCam_Grab(self.handle, ref(payload))
        return ret, payload if payload.value else None

    def _release(self, payload):
        self.sdk.SciCam_FreePayload(self.handle, payload)

    def _convert(self, payload):
        dst_type = TARGET_MONO if self.mono else TARGET_COLOR
        attr = SCI_CAM_PAYLOAD_ATTRIBUTE()
        ret = self.sdk.SciCam_Payload_GetAttribute(payload, ref(attr))
        if ret != SCI_CAMERA_OK:
            return None, f"payload_get_attribute(0x{ret:08X})"
        if not (
            attr.isComplete
            and attr.payloadMode == SciCamPayloadMode.SciCam_PayloadMode_2D
        ):
            return None, "payload_incomplete"

        img_ptr = ctypes.c_void_p()
        ret = self.sdk.SciCam_Payload_GetImage(payload, ref(img_ptr))
        if ret != SCI_CAMERA_OK or not img_ptr.value:
            return None, f"payload_get_image(0x{ret:08X})"
        size = ctypes.c_int(0)
        ret = self.sdk.SciCam_Payload_ConvertImage(
            ref(attr.imgAttr), img_ptr, dst_type, None, ref(size), ctypes.c_bool(True)
        )
        if ret != SCI_CAMERA_OK or size.value <= 0:
            return None, f"convert_size(0x{ret:08X})"

        buf = (ctypes.c_ubyte * size.value)()
        ret = self.sdk.SciCam_Payload_ConvertImage(
            ref(attr.imgAttr), img_ptr, dst_type, buf, ref(size), ctypes.c_bool(True)
        )
        if ret != SCI_CAMERA_OK:
            return None, f"convert(0x{ret:08X})"

        width = int(attr.imgAttr.width)
        height = int(attr.imgAttr.height)
        expected = width * height * (1 if self.mono else 3)
        if len(buf) != expected:
            return None, "convert_size"
        return ConvertedFrame(buf, width, height, dst_type, attr.frameID), None

    def _save(self, path: str, frame: ConvertedFrame):
        return self.sdk.SciCam_Payload_SaveImage(
            path.encode("utf-8"),
            frame.pixel_type,
            frame.buffer,
            ctypes.c_int64(frame.width),
            ctypes.c_int64(frame.height),
        )

    @contextmanager
    def session(self):
        sdk = self.sdk
        devices = SCI_DEVICE_INFO_LIST()
        _check(
            sdk.SciCam_DiscoveryDevices(
                ref(devices), ctypes.c_uint(SciCamTLType.SciCam_TLType_Gige)
            ),
            "Discovery failed",
        )
        if devices.count == 0:
            raise RuntimeError("No GigE cameras found")
        index = self.cfg.device_index
        if index >= devices.count:
            raise RuntimeError(
                f"Device index {index} out of range (found {devices.count})"
            )

        info = devices.pDevInfo[index]
        name = (
            bytes(info.info.gigeInfo.name)
            .split(b"\x00", 1)[0]
            .decode(errors="ignore")
            .strip()
        )
        self.log.info("Camera [%d] name=%s", index, name)
        with ExitStack() as cleanup:
            _check(sdk.SciCam_CreateDevice(ref(self.handle), ref(info)), "create")
            cleanup.callback(sdk.SciCam_DeleteDevice, self.handle)
            cleanup.callback(sdk.SciCam_CloseDevice, self.handle)
            cleanup.callback(sdk.SciCam_StopGrabbing, self.handle)
            _check(sdk.SciCam_OpenDevice(self.handle), "open")
            _check(
                sdk.SciCam_SetGrabTimeout(
                    self.handle, ctypes.c_uint(self.cfg.timeout_ms)
                ),
                "set timeout",
            )
            _check(sdk.SciCam_StartGrabbing(self.handle), "start grabbing")
            yield self


__all__ = ["SDK_LOADED_PATH", "OptSciCamera"]
