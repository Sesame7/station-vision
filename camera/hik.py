import ctypes
import os
import platform
from contextlib import ExitStack, contextmanager
from functools import cache

from .base import CameraConfig, register_camera
from .industrial import ConvertedFrame, IndustrialCamera

MV_OK = 0

MV_MAX_DEVICE_NUM = 256

MV_GIGE_DEVICE = 0x00000001
MV_USB_DEVICE = 0x00000004
MV_GENTL_GIGE_DEVICE = 0x00000040
MV_GENTL_CAMERALINK_DEVICE = 0x00000080
MV_GENTL_CXP_DEVICE = 0x00000100
MV_GENTL_XOF_DEVICE = 0x00000200

MV_ACCESS_Exclusive = 1

MV_Image_Bmp = 1
MV_Image_Jpeg = 2
MV_Image_Png = 3

MV_GVSP_PIX_MONO8 = 0x01080001
MV_GVSP_PIX_BGR8_PACKED = 0x02180015

INFO_MAX_BUFFER_SIZE = 64


def _mv_gvsp_pixel_type():
    return ctypes.c_uint if platform.system() == "Windows" else ctypes.c_int64


MvGvspPixelType = _mv_gvsp_pixel_type()
MV_SAVE_IMAGE_TYPE = ctypes.c_int


class MV_GIGE_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("nIpCfgOption", ctypes.c_uint),
        ("nIpCfgCurrent", ctypes.c_uint),
        ("nCurrentIp", ctypes.c_uint),
        ("nCurrentSubNetMask", ctypes.c_uint),
        ("nDefultGateWay", ctypes.c_uint),
        ("chManufacturerName", ctypes.c_ubyte * 32),
        ("chModelName", ctypes.c_ubyte * 32),
        ("chDeviceVersion", ctypes.c_ubyte * 32),
        ("chManufacturerSpecificInfo", ctypes.c_ubyte * 48),
        ("chSerialNumber", ctypes.c_ubyte * 16),
        ("chUserDefinedName", ctypes.c_ubyte * 16),
        ("nNetExport", ctypes.c_uint),
        ("nReserved", ctypes.c_uint * 4),
    ]


class MV_USB3_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("CrtlInEndPoint", ctypes.c_ubyte),
        ("CrtlOutEndPoint", ctypes.c_ubyte),
        ("StreamEndPoint", ctypes.c_ubyte),
        ("EventEndPoint", ctypes.c_ubyte),
        ("idVendor", ctypes.c_ushort),
        ("idProduct", ctypes.c_ushort),
        ("nDeviceNumber", ctypes.c_uint),
        ("chDeviceGUID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chVendorName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chModelName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chFamilyName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceVersion", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chManufacturerName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chSerialNumber", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chUserDefinedName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("nbcdUSB", ctypes.c_uint),
        ("nDeviceAddress", ctypes.c_uint),
        ("nReserved", ctypes.c_uint * 2),
    ]


class MV_CamL_DEV_INFO(ctypes.Structure):
    _fields_ = [
        ("chPortID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chModelName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chFamilyName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceVersion", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chManufacturerName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chSerialNumber", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("nReserved", ctypes.c_uint * 38),
    ]


class MV_CML_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("chInterfaceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chVendorName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chModelName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chManufacturerInfo", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceVersion", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chSerialNumber", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chUserDefinedName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("nReserved", ctypes.c_uint * 7),
    ]


class MV_CXP_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("chInterfaceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chVendorName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chModelName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chManufacturerInfo", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceVersion", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chSerialNumber", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chUserDefinedName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("nReserved", ctypes.c_uint * 7),
    ]


class MV_XOF_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("chInterfaceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chVendorName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chModelName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chManufacturerInfo", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceVersion", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chSerialNumber", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chUserDefinedName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("nReserved", ctypes.c_uint * 7),
    ]


class MV_GENTL_VIR_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("chInterfaceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chVendorName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chModelName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chManufacturerInfo", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceVersion", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chSerialNumber", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chUserDefinedName", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chDeviceID", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("chTLType", ctypes.c_ubyte * INFO_MAX_BUFFER_SIZE),
        ("nReserved", ctypes.c_uint * 7),
    ]


class _MV_CC_DEVICE_INFO_SPECIAL(ctypes.Union):
    _fields_ = [
        ("stGigEInfo", MV_GIGE_DEVICE_INFO),
        ("stUsb3VInfo", MV_USB3_DEVICE_INFO),
        ("stCamLInfo", MV_CamL_DEV_INFO),
        ("stCMLInfo", MV_CML_DEVICE_INFO),
        ("stCXPInfo", MV_CXP_DEVICE_INFO),
        ("stXoFInfo", MV_XOF_DEVICE_INFO),
        ("stVirInfo", MV_GENTL_VIR_DEVICE_INFO),
    ]


class MV_CC_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("nMajorVer", ctypes.c_ushort),
        ("nMinorVer", ctypes.c_ushort),
        ("nMacAddrHigh", ctypes.c_uint),
        ("nMacAddrLow", ctypes.c_uint),
        ("nTLayerType", ctypes.c_uint),
        ("nDevTypeInfo", ctypes.c_uint),
        ("nReserved", ctypes.c_uint * 3),
        ("SpecialInfo", _MV_CC_DEVICE_INFO_SPECIAL),
    ]


class MV_CC_DEVICE_INFO_LIST(ctypes.Structure):
    _fields_ = [
        ("nDeviceNum", ctypes.c_uint),
        ("pDeviceInfo", ctypes.POINTER(MV_CC_DEVICE_INFO) * MV_MAX_DEVICE_NUM),
    ]


class MV_CHUNK_DATA_CONTENT(ctypes.Structure):
    _fields_ = [
        ("pChunkData", ctypes.POINTER(ctypes.c_ubyte)),
        ("nChunkID", ctypes.c_uint),
        ("nChunkLen", ctypes.c_uint),
        ("nReserved", ctypes.c_uint * 8),
    ]


class MV_CC_IMAGE(ctypes.Structure):
    _fields_ = [
        ("nWidth", ctypes.c_uint),
        ("nHeight", ctypes.c_uint),
        ("enPixelType", MvGvspPixelType),
        ("pImageBuf", ctypes.POINTER(ctypes.c_ubyte)),
        ("nImageBufSize", ctypes.c_uint64),
        ("nImageLen", ctypes.c_uint64),
        ("nReserved", ctypes.c_uint * 4),
    ]


class _MV_FRAME_OUT_INFO_EX_UNPARSED(ctypes.Union):
    _fields_ = [
        ("pUnparsedChunkContent", ctypes.POINTER(MV_CHUNK_DATA_CONTENT)),
        ("nAligning", ctypes.c_int64),
    ]


class _MV_FRAME_OUT_INFO_EX_SUBIMAGE(ctypes.Union):
    _fields_ = [
        ("pstSubImage", ctypes.POINTER(MV_CC_IMAGE)),
        ("nAligning", ctypes.c_int64),
    ]


class _MV_FRAME_OUT_INFO_EX_USERPTR(ctypes.Union):
    _fields_ = [
        ("pUser", ctypes.c_void_p),
        ("nAligning", ctypes.c_int64),
    ]


class MV_FRAME_OUT_INFO_EX(ctypes.Structure):
    _fields_ = [
        ("nWidth", ctypes.c_ushort),
        ("nHeight", ctypes.c_ushort),
        ("enPixelType", MvGvspPixelType),
        ("nFrameNum", ctypes.c_uint),
        ("nDevTimeStampHigh", ctypes.c_uint),
        ("nDevTimeStampLow", ctypes.c_uint),
        ("nReserved0", ctypes.c_uint),
        ("nHostTimeStamp", ctypes.c_int64),
        ("nFrameLen", ctypes.c_uint),
        ("nSecondCount", ctypes.c_uint),
        ("nCycleCount", ctypes.c_uint),
        ("nCycleOffset", ctypes.c_uint),
        ("fGain", ctypes.c_float),
        ("fExposureTime", ctypes.c_float),
        ("nAverageBrightness", ctypes.c_uint),
        ("nRed", ctypes.c_uint),
        ("nGreen", ctypes.c_uint),
        ("nBlue", ctypes.c_uint),
        ("nFrameCounter", ctypes.c_uint),
        ("nTriggerIndex", ctypes.c_uint),
        ("nInput", ctypes.c_uint),
        ("nOutput", ctypes.c_uint),
        ("nOffsetX", ctypes.c_ushort),
        ("nOffsetY", ctypes.c_ushort),
        ("nChunkWidth", ctypes.c_ushort),
        ("nChunkHeight", ctypes.c_ushort),
        ("nLostPacket", ctypes.c_uint),
        ("nUnparsedChunkNum", ctypes.c_uint),
        ("UnparsedChunkList", _MV_FRAME_OUT_INFO_EX_UNPARSED),
        ("nExtendWidth", ctypes.c_uint),
        ("nExtendHeight", ctypes.c_uint),
        ("nFrameLenEx", ctypes.c_uint64),
        ("nReserved1", ctypes.c_uint),
        ("nSubImageNum", ctypes.c_uint),
        ("SubImageList", _MV_FRAME_OUT_INFO_EX_SUBIMAGE),
        ("UserPtr", _MV_FRAME_OUT_INFO_EX_USERPTR),
        ("nReserved", ctypes.c_uint * 26),
    ]


class MV_FRAME_OUT(ctypes.Structure):
    _fields_ = [
        ("pBufAddr", ctypes.POINTER(ctypes.c_ubyte)),
        ("stFrameInfo", MV_FRAME_OUT_INFO_EX),
        ("nRes", ctypes.c_uint * 16),
    ]


class MV_SAVE_IMAGE_TO_FILE_PARAM_EX(ctypes.Structure):
    _fields_ = [
        ("nWidth", ctypes.c_uint),
        ("nHeight", ctypes.c_uint),
        ("enPixelType", MvGvspPixelType),
        ("pData", ctypes.POINTER(ctypes.c_ubyte)),
        ("nDataLen", ctypes.c_uint),
        ("enImageType", MV_SAVE_IMAGE_TYPE),
        ("pcImagePath", ctypes.POINTER(ctypes.c_char)),
        ("nQuality", ctypes.c_uint),
        ("iMethodValue", ctypes.c_int),
        ("nReserved", ctypes.c_uint * 8),
    ]


class MV_CC_PIXEL_CONVERT_PARAM(ctypes.Structure):
    _fields_ = [
        ("nWidth", ctypes.c_ushort),
        ("nHeight", ctypes.c_ushort),
        ("enSrcPixelType", MvGvspPixelType),
        ("pSrcData", ctypes.POINTER(ctypes.c_ubyte)),
        ("nSrcDataLen", ctypes.c_uint),
        ("enDstPixelType", MvGvspPixelType),
        ("pDstBuffer", ctypes.POINTER(ctypes.c_ubyte)),
        ("nDstLen", ctypes.c_uint),
        ("nDstBufferSize", ctypes.c_uint),
        ("nRes", ctypes.c_uint * 4),
    ]


def _load_sdk():
    system = platform.system()
    if system == "Windows":
        if "winmode" in ctypes.WinDLL.__init__.__code__.co_varnames:
            return ctypes.WinDLL("MvCameraControl.dll", winmode=0)
        return ctypes.WinDLL("MvCameraControl.dll")

    base = os.getenv("MVCAM_COMMON_RUNENV")
    if not base:
        raise RuntimeError("MVCAM_COMMON_RUNENV is not set")

    arch = platform.machine()
    if arch == "aarch64":
        path = os.path.join(base, "aarch64", "libMvCameraControl.so")
    elif arch == "x86_64":
        subdir = "32" if platform.architecture()[0] == "32bit" else "64"
        path = os.path.join(base, subdir, "libMvCameraControl.so")
    elif arch == "armhf":
        path = os.path.join(base, "armhf", "libMvCameraControl.so")
    elif arch == "arm-none":
        path = os.path.join(base, "arm-none", "libMvCameraControl.so")
    else:
        raise RuntimeError(f"machine: {arch}, not support.")

    return ctypes.cdll.LoadLibrary(path)


@cache
def _get_sdk():
    sdk = _load_sdk()
    funcs = {
        "MV_CC_Initialize": ((), ctypes.c_int),
        "MV_CC_Finalize": ((), ctypes.c_int),
        "MV_CC_EnumDevices": ((ctypes.c_uint, ctypes.c_void_p), ctypes.c_uint),
        "MV_CC_CreateHandle": ((ctypes.c_void_p, ctypes.c_void_p), ctypes.c_uint),
        "MV_CC_DestroyHandle": ((ctypes.c_void_p,), ctypes.c_uint),
        "MV_CC_OpenDevice": (
            (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint16),
            ctypes.c_uint,
        ),
        "MV_CC_CloseDevice": ((ctypes.c_void_p,), ctypes.c_uint),
        "MV_CC_StartGrabbing": ((ctypes.c_void_p,), ctypes.c_uint),
        "MV_CC_StopGrabbing": ((ctypes.c_void_p,), ctypes.c_uint),
        "MV_CC_GetImageBuffer": (
            (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint),
            ctypes.c_uint,
        ),
        "MV_CC_FreeImageBuffer": ((ctypes.c_void_p, ctypes.c_void_p), ctypes.c_uint),
        "MV_CC_SetCommandValue": ((ctypes.c_void_p, ctypes.c_void_p), ctypes.c_uint),
        "MV_CC_ConvertPixelType": ((ctypes.c_void_p, ctypes.c_void_p), ctypes.c_uint),
        "MV_CC_SaveImageToFileEx": ((ctypes.c_void_p, ctypes.c_void_p), ctypes.c_uint),
    }
    for name, (argtypes, restype) in funcs.items():
        func = getattr(sdk, name)
        func.argtypes = argtypes
        func.restype = restype
    return sdk


def _decode_char_array(buf):
    return bytes(buf).split(b"\x00", 1)[0].decode("ascii", errors="ignore")


def _format_ip(ip_value):
    return ".".join(str((ip_value >> shift) & 0xFF) for shift in (24, 16, 8, 0))


def _device_summary(device_info):
    if device_info.nTLayerType in (MV_GIGE_DEVICE, MV_GENTL_GIGE_DEVICE):
        model = _decode_char_array(device_info.SpecialInfo.stGigEInfo.chModelName)
        ip = _format_ip(device_info.SpecialInfo.stGigEInfo.nCurrentIp)
        return f"GigE {model} ({ip})"
    if device_info.nTLayerType == MV_USB_DEVICE:
        model = _decode_char_array(device_info.SpecialInfo.stUsb3VInfo.chModelName)
        serial = _decode_char_array(device_info.SpecialInfo.stUsb3VInfo.chSerialNumber)
        return f"USB {model} ({serial})"
    if device_info.nTLayerType == MV_GENTL_CAMERALINK_DEVICE:
        model = _decode_char_array(device_info.SpecialInfo.stCMLInfo.chModelName)
        serial = _decode_char_array(device_info.SpecialInfo.stCMLInfo.chSerialNumber)
        return f"CML {model} ({serial})"
    if device_info.nTLayerType == MV_GENTL_CXP_DEVICE:
        model = _decode_char_array(device_info.SpecialInfo.stCXPInfo.chModelName)
        serial = _decode_char_array(device_info.SpecialInfo.stCXPInfo.chSerialNumber)
        return f"CXP {model} ({serial})"
    if device_info.nTLayerType == MV_GENTL_XOF_DEVICE:
        model = _decode_char_array(device_info.SpecialInfo.stXoFInfo.chModelName)
        serial = _decode_char_array(device_info.SpecialInfo.stXoFInfo.chSerialNumber)
        return f"XoF {model} ({serial})"
    return f"TLayer 0x{device_info.nTLayerType:x}"


def _check(ret: int, stage: str) -> None:
    if ret != MV_OK:
        raise RuntimeError(f"{stage}(0x{ret:08X})")


def _image_type_from_path(path: str) -> int:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jpg", ".jpeg"):
        return MV_Image_Jpeg
    if ext == ".png":
        return MV_Image_Png
    return MV_Image_Bmp


@register_camera("hik")
class HikCamera(IndustrialCamera):
    def __init__(self, cfg: CameraConfig):
        super().__init__(cfg)
        self.sdk = _get_sdk()
        self._handle = ctypes.c_void_p()
        self.handle = ctypes.pointer(self._handle)

    def _trigger(self):
        return self.sdk.MV_CC_SetCommandValue(self.handle, b"TriggerSoftware")

    def _grab(self):
        frame = MV_FRAME_OUT()
        ret = self.sdk.MV_CC_GetImageBuffer(
            self.handle, ctypes.byref(frame), self.cfg.timeout_ms
        )
        return ret, frame if frame.pBufAddr else None

    def _release(self, frame: MV_FRAME_OUT):
        self.sdk.MV_CC_FreeImageBuffer(self.handle, ctypes.byref(frame))

    def _convert(self, frame: MV_FRAME_OUT):
        info = frame.stFrameInfo
        width = int(info.nWidth or info.nExtendWidth)
        height = int(info.nHeight or info.nExtendHeight)
        if width <= 0 or height <= 0:
            return None, "invalid_frame_size"
        if width > 0xFFFF or height > 0xFFFF:
            return None, "frame_size_exceeds_ushort"

        dst_type = MV_GVSP_PIX_MONO8 if self.mono else MV_GVSP_PIX_BGR8_PACKED
        expected = width * height * (1 if self.mono else 3)
        buf = (ctypes.c_ubyte * expected)()
        param = MV_CC_PIXEL_CONVERT_PARAM()
        param.nWidth = width
        param.nHeight = height
        param.enSrcPixelType = info.enPixelType
        param.pSrcData = frame.pBufAddr
        param.nSrcDataLen = int(info.nFrameLenEx or info.nFrameLen)
        param.enDstPixelType = dst_type
        param.pDstBuffer = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        param.nDstBufferSize = expected
        ret = self.sdk.MV_CC_ConvertPixelType(self.handle, ctypes.byref(param))
        if ret != MV_OK:
            return None, f"convert(0x{ret:08X})"
        if 0 < param.nDstLen < expected:
            return None, "convert_size"
        return ConvertedFrame(buf, width, height, dst_type, info.nFrameNum), None

    def _save(self, path: str, frame: ConvertedFrame):
        param = MV_SAVE_IMAGE_TO_FILE_PARAM_EX()
        param.enPixelType = frame.pixel_type
        param.nWidth = frame.width
        param.nHeight = frame.height
        param.nDataLen = len(frame.buffer)
        param.pData = ctypes.cast(frame.buffer, ctypes.POINTER(ctypes.c_ubyte))
        param.enImageType = _image_type_from_path(path)
        param.pcImagePath = ctypes.create_string_buffer(os.fsencode(path))
        param.nQuality = 80
        param.iMethodValue = 1
        return self.sdk.MV_CC_SaveImageToFileEx(self.handle, ctypes.byref(param))

    @contextmanager
    def session(self):
        sdk = self.sdk
        with ExitStack() as cleanup:
            _check(sdk.MV_CC_Initialize(), "initialize")
            cleanup.callback(sdk.MV_CC_Finalize)
            devices = MV_CC_DEVICE_INFO_LIST()
            layers = (
                MV_GIGE_DEVICE
                | MV_USB_DEVICE
                | MV_GENTL_GIGE_DEVICE
                | MV_GENTL_CAMERALINK_DEVICE
                | MV_GENTL_CXP_DEVICE
                | MV_GENTL_XOF_DEVICE
            )
            _check(
                sdk.MV_CC_EnumDevices(ctypes.c_uint(layers), ctypes.byref(devices)),
                "enum_devices",
            )
            if devices.nDeviceNum == 0:
                raise RuntimeError("No cameras found")
            index = self.cfg.device_index
            if index >= devices.nDeviceNum:
                raise RuntimeError(
                    f"Device index {index} out of range (found {devices.nDeviceNum})"
                )
            info = ctypes.cast(
                devices.pDeviceInfo[index], ctypes.POINTER(MV_CC_DEVICE_INFO)
            ).contents
            self.log.info("Camera [%d] %s", index, _device_summary(info))
            _check(
                sdk.MV_CC_CreateHandle(ctypes.byref(self.handle), ctypes.byref(info)),
                "create_handle",
            )
            cleanup.callback(sdk.MV_CC_DestroyHandle, self.handle)
            cleanup.callback(sdk.MV_CC_CloseDevice, self.handle)
            cleanup.callback(sdk.MV_CC_StopGrabbing, self.handle)
            _check(
                sdk.MV_CC_OpenDevice(self.handle, MV_ACCESS_Exclusive, 0), "open_device"
            )
            _check(sdk.MV_CC_StartGrabbing(self.handle), "start_grabbing")
            yield self


__all__ = ["HikCamera"]
