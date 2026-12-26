"""Exercise the actual camera adapters against in-memory SDK calls."""

import ctypes
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from camera import CameraConfig, create_camera, hik, opt


def _hik_grab(handle, ref, timeout):
    frame = ref._obj
    frame.pBufAddr = (ctypes.c_ubyte * 6)()
    frame.stFrameInfo.nWidth, frame.stFrameInfo.nHeight = 3, 2
    frame.stFrameInfo.nFrameLen = 6
    return 0


def _hik_convert(handle, ref):
    params = ref._obj
    params.nDstLen = params.nDstBufferSize
    for i in range(params.nDstLen):
        params.pDstBuffer[i] = i
    return 0


def _opt_pointer(handle, ref):
    ref._obj.value = 42
    return 0


def _opt_info(payload, ref):
    attr = ref._obj
    attr.isComplete, attr.payloadMode = True, 1
    attr.imgAttr.width, attr.imgAttr.height = 3, 2
    return 0


def _opt_convert(attr, source, target, buffer, size, flip):
    if buffer is None:
        size._obj.value = 6 if target == opt.TARGET_MONO else 18
    else:
        buffer[:] = bytes(range(len(buffer)))
    return 0


class TestIndustrialCamera(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = CameraConfig(save_dir=tmp.name)
        self.sdk = Mock()

    def camera(self, name):
        module = hik if name == "hik" else opt
        with patch.object(module, "_get_sdk", return_value=self.sdk):
            return create_camera(name, self.cfg)

    def test_hik_retry_and_failed_save_keep_the_detection_frame(self):
        sdk = self.sdk
        sdk.MV_CC_SetCommandValue.side_effect = [5, 0, 0]
        sdk.MV_CC_GetImageBuffer.side_effect = _hik_grab
        sdk.MV_CC_ConvertPixelType.side_effect = [8, 0]
        sdk.MV_CC_SaveImageToFileEx.return_value = 11
        camera = self.camera("hik")
        with self.assertLogs(camera.log, "WARNING") as logs:
            result = camera.capture_once(9)
        self.assertTrue(result.success)
        self.assertIsNone(result.original_path)
        self.assertIn("0x0000000B", logs.output[0])
        self.assertEqual(result.image.shape, (2, 3, 3))
        self.assertEqual(sdk.MV_CC_FreeImageBuffer.call_count, 2)
        self.assertEqual(sdk.MV_CC_SetCommandValue.call_count, 3)

    def test_hik_save_uses_trigger_day_and_converted_pixels(self):
        sdk = self.sdk
        sdk.MV_CC_SetCommandValue.return_value = 0
        sdk.MV_CC_GetImageBuffer.side_effect = _hik_grab
        sdk.MV_CC_ConvertPixelType.side_effect = _hik_convert
        sdk.MV_CC_SaveImageToFileEx.return_value = 0
        result = self.camera("hik").capture_once(21, datetime(2024, 1, 2, tzinfo=UTC))
        self.assertTrue(result.success)
        self.assertEqual(
            Path(result.original_path).parts[-2:],
            ("2024-01-02", "00-00-00.000Z_00021.bmp"),
        )
        self.assertGreaterEqual(result.timings["grab_ms"], 0)
        np.testing.assert_array_equal(result.image, np.arange(18).reshape(2, 3, 3))
        saved = sdk.MV_CC_SaveImageToFileEx.call_args.args[1]._obj
        self.assertEqual(saved.nDataLen, 18)
        self.assertEqual(saved.enPixelType, hik.MV_GVSP_PIX_BGR8_PACKED)
        sdk.MV_CC_FreeImageBuffer.assert_called_once()

    def test_opt_mono_does_not_save_when_disabled(self):
        self.cfg.save_images = False
        self.cfg.output_pixel_format = "mono8"
        sdk = self.sdk
        sdk.SciCam_SetCommandValueEx.return_value = 0
        sdk.SciCam_Grab.side_effect = _opt_pointer
        sdk.SciCam_Payload_GetAttribute.side_effect = _opt_info
        sdk.SciCam_Payload_GetImage.side_effect = _opt_pointer
        sdk.SciCam_Payload_ConvertImage.side_effect = _opt_convert
        result = self.camera("opt").capture_once(5)
        self.assertTrue(result.success)
        np.testing.assert_array_equal(result.image, np.arange(6).reshape(2, 3))
        sdk.SciCam_FreePayload.assert_called_once()
        sdk.SciCam_Payload_SaveImage.assert_not_called()

    def test_opt_grab_failure_does_not_release_an_unowned_payload(self):
        self.sdk.SciCam_SetCommandValueEx.return_value = 0
        self.sdk.SciCam_Grab.return_value = 7
        camera = self.camera("opt")
        with self.assertLogs(camera.log, "ERROR"):
            result = camera.capture_once(123)
        self.assertFalse(result.success)
        self.assertEqual((result.trigger_seq, result.error), (123, "grab(0x00000007)"))
        self.assertEqual(self.sdk.SciCam_Grab.call_count, self.cfg.max_retry_per_frame)
        self.sdk.SciCam_FreePayload.assert_not_called()

    def test_opt_conversion_exception_releases_payload(self):
        self.sdk.SciCam_SetCommandValueEx.return_value = 0
        self.sdk.SciCam_Grab.side_effect = _opt_pointer
        self.sdk.SciCam_Payload_GetAttribute.side_effect = RuntimeError("disconnected")
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            self.camera("opt").capture_once(1)
        self.sdk.SciCam_FreePayload.assert_called_once()

    def test_hik_session_closes_in_reverse_order_on_interruption(self):
        def discover(layers, ref):
            ref._obj.nDeviceNum = 1
            ref._obj.pDeviceInfo[0] = ctypes.pointer(hik.MV_CC_DEVICE_INFO())
            return 0

        sdk = self.sdk
        sdk.MV_CC_Initialize.return_value = 0
        sdk.MV_CC_EnumDevices.side_effect = discover
        sdk.MV_CC_CreateHandle.return_value = 0
        sdk.MV_CC_OpenDevice.return_value = 0
        sdk.MV_CC_StartGrabbing.return_value = 0
        with (
            self.assertRaisesRegex(RuntimeError, "interrupted"),
            self.camera("hik").session(),
        ):
            raise RuntimeError("interrupted")
        self.assertEqual(
            [call[0] for call in sdk.method_calls[-4:]],
            [
                "MV_CC_StopGrabbing",
                "MV_CC_CloseDevice",
                "MV_CC_DestroyHandle",
                "MV_CC_Finalize",
            ],
        )

    def test_opt_close_and_delete_even_if_stop_fails(self):
        def discover(ref, kind):
            ref._obj.count = 1
            return 0

        sdk = self.sdk
        sdk.SciCam_DiscoveryDevices.side_effect = discover
        sdk.SciCam_CreateDevice.return_value = 0
        sdk.SciCam_OpenDevice.return_value = 0
        sdk.SciCam_SetGrabTimeout.return_value = 0
        sdk.SciCam_StartGrabbing.return_value = 0
        sdk.SciCam_StopGrabbing.side_effect = RuntimeError("stop failed")
        with (
            self.assertRaisesRegex(RuntimeError, "stop failed"),
            self.camera("opt").session(),
        ):
            pass
        self.assertEqual(
            [call[0] for call in sdk.method_calls[-3:]],
            ["SciCam_StopGrabbing", "SciCam_CloseDevice", "SciCam_DeleteDevice"],
        )
