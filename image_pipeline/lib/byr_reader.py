"""
byr_reader.py - Parser and unpacker for Tri-Cam .BYR (Bayer RAW12) containers.

Binary Layout (4,096-byte header + 18,495,360-byte payload = 18,501,632 bytes total):
- Section 1 (0..15): Container Format & Dimensions ("BYR1", 4056x3040, RAW12 packed)
- Section 2 (16..155): Project & Sortie UUID (16-byte binary & 36-char string)
- Section 3 (160..287): Camera Hardware Identity & Node Role (Nadir/ObliqueRt/ObliqueFwd)
- Section 4 (288..351): GNSS PPK Timing Reference (seq, week, tow_ms, sub_ns, unix_utc_us)
- Section 5 (352..415): Real-Time Estimated GNSS Position (lat, lon, alt_msl, accuracies)
- Section 6 (416..543): Pre-Allocated PPK Post-Processed Geotagging
- Section 7 (544..607): Optional / Forward-Compatible Exposure & Calibration
"""

import os
import re
import struct
import ctypes
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
import numpy as np

# Header Constants matching byr_format.h
BYR_MAGIC = b"BYR1"
BYR_HEADER_SIZE_BYTES = 4096
BYR_IMAGE_WIDTH_PX = 4056
BYR_IMAGE_HEIGHT_PX = 3040
BYR_RAW_PIXEL_BYTES = 18495360      # 4056 * 3040 * 1.5
BYR_PAYLOAD_ALIGNED_BYTES = 18497536 # 4KB flash-aligned
BYR_TOTAL_FILE_BYTES = 18501632

BYR_COMPRESSION_NONE = 0
BYR_COMPRESSION_BYTEPLANE_LZ4 = 1
BYR_COMPRESSION_DPCM_RICE = 2

# Load C decompressor shared library if available
_libdpcm = None
try:
    _so_path = os.path.join(os.path.dirname(__file__), "libdpcm.so")
    if os.path.isfile(_so_path):
        _libdpcm = ctypes.CDLL(_so_path)
        _libdpcm.decompress_dpcm_rice.argtypes = [
            ctypes.c_char_p, ctypes.c_size_t,
            ctypes.c_char_p, ctypes.c_size_t
        ]
        _libdpcm.decompress_dpcm_rice.restype = ctypes.c_size_t
except Exception as _e:
    _libdpcm = None

def decompress_dpcm_payload(comp_bytes: bytes) -> bytes:
    """
    Decompresses a Bayer DPCM + Rice bitstream back to unpadded RAW12 (18,495,360 bytes).
    """
    if _libdpcm is not None:
        raw_out = ctypes.create_string_buffer(BYR_RAW_PIXEL_BYTES)
        ret = _libdpcm.decompress_dpcm_rice(comp_bytes, len(comp_bytes), raw_out, BYR_RAW_PIXEL_BYTES)
        if ret == BYR_RAW_PIXEL_BYTES:
            return raw_out.raw
        raise RuntimeError(f"DPCM C decompression failed (returned {ret})")
    raise RuntimeError("libdpcm.so not found for DPCM-Rice decompression")

# Header v2 (RP2W r86 and later): which per-frame sensor telemetry items are authentic (sensor_valid_mask, offset 612;
# SENSOR_TLM_* in RP2W src/sensor_telemetry.h)
SENSOR_TLM_EXPOSURE = 1 << 2
SENSOR_TLM_GEOMETRY = 1 << 5
SENSOR_TLM_PIXEL_ORDER = 1 << 6
SENSOR_TLM_PEDESTAL = 1 << 7
SENSOR_TLM_CENTER_TIME = 1 << 12
# What conversion and the crop need (BYR_FORMAT_SPEC 3): a frame without one of these is refused, never guessed at
REQUIRED_TLM = (
    (SENSOR_TLM_EXPOSURE, "actual exposure"),
    (SENSOR_TLM_GEOMETRY, "timing geometry"),
    (SENSOR_TLM_PIXEL_ORDER, "pixel order"),
    (SENSOR_TLM_PEDESTAL, "pedestal"),
    (SENSOR_TLM_CENTER_TIME, "exposure-centre offset"),
)
TRIGGER_MODE_SINK = 2
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
CCS_PIXEL_ORDER_TO_BYR = {0: 2, 1: 0, 2: 1, 3: 3}   # the sensor's CCS order register -> the BYR CFA enum
BYR_LINE_STRIDE_BYTES = 6084                        # the stored stride; the DMA's 6112 is never stored
DPCM_STREAM_HEADER = struct.Struct("<4sHHHBBHI")   # LOSSLESS_COMPRESSION_SUBSYSTEM_SPEC 2: 18 bytes
DPCM_STREAM_FIELDS = (b"DPCM", 1, BYR_IMAGE_WIDTH_PX, BYR_IMAGE_HEIGHT_PX, 5, 14, 0, BYR_RAW_PIXEL_BYTES)


class ProcessingRefused(ValueError):
    """A frame the pipeline does not convert, with what it lacks (BYR_FORMAT_SPEC 3; user, 2026-11-26)."""

# Camera roles. The nodes write the short names (OblqRt, OblqFw); the pipeline uses the long ones. The socket number
# (node_id) is the authority when the text is unknown.
CAMERA_ROLES = ("Nadir", "ObliqueRt", "ObliqueFwd")
ROLE_ALIASES = {"OblqRt": "ObliqueRt", "OblqFw": "ObliqueFwd", "Nadir": "Nadir", "ObliqueRt": "ObliqueRt", "ObliqueFwd": "ObliqueFwd"}
ROLE_BY_NODE_ID = {0: "ObliqueRt", 1: "Nadir", 2: "ObliqueFwd"}
MIN_CROP_ROWS = 6                   # IMAGE_PIPELINE_ARCHITECTURE_PLAN: C = max(6, even-ceil(top_rows_invalid))


def canonical_role(raw: str, node_id: int) -> str:
    role = ROLE_ALIASES.get(raw.strip())
    return role if role else ROLE_BY_NODE_ID.get(node_id, raw)


BAYER_PATTERNS = {
    0: "RGGB",
    1: "BGGR",
    2: "GRBG",
    3: "GBRG",
}


@dataclass
class BYRHeader:
    # Section 1: Container format
    magic: str
    header_version: int
    header_size: int
    width: int
    height: int
    bayer_pattern: int
    bit_depth: int

    # Section 2: Project & Sortie UUID
    task_uuid: bytes
    task_uuid_hex: str
    dronetm_project_num: int
    dronetm_task_num: int
    dronetm_project_name: str
    dronetm_task_name: str

    # Section 3: Camera hardware identity
    node_id: int
    node_role: str
    bcm_cpu_serial: int
    sd_card_cid: bytes
    sensor_model: str
    lens_focal_len_mm: float
    sd_card_csd: bytes
    sd_card_name: str
    sd_manfid: int
    sd_oemid: int
    sd_date: str
    sd_benchmark_mb_s: float
    sd_perf_tier: int

    # Section 4: GNSS PPK timing reference
    seq: int
    gps_week: int
    gps_tow_ms: int
    sub_ns: int
    unix_utc_us: int
    timebase_lock: int

    # Section 5: Real-time estimated GNSS position
    rt_latitude: float
    rt_longitude: float
    rt_altitude_msl: float
    rt_h_acc_m: float
    rt_v_acc_m: float
    rt_fix_type: int

    # Section 6: Pre-allocated PPK geotagging
    ppk_latitude: float
    ppk_longitude: float
    ppk_altitude_ellipsoid: float
    ppk_h_acc_m: float
    ppk_v_acc_m: float
    ppk_fix_status: int

    # Section 7: Compression & Radiometric Sensor Telemetry (Offsets 544..671)
    compression_codec: int = 0
    compression_flags: int = 0
    payload_compressed_bytes: int = 18495360
    line_stride_bytes: int = 6084
    exposure_time_us: int = 1000
    analogue_gain: float = 1.0
    digital_gain: float = 1.0
    iso_equivalent: int = 100
    sensor_temp_deg_c: int = 40
    sensor_hw_frame_count: int = 0
    sensor_model_id: int = 0x0477
    sensor_silicon_rev: int = 1
    sensor_telemetry_flags: int = 0
    camera_serial_num: str = ""
    wb_gain_r: float = 2.1
    wb_gain_b: float = 1.8
    line_length_pck: int = 4056
    frame_length_lines: int = 3040
    # Header v2 (offsets 612..655): authentic per-frame sensor telemetry
    node_role_raw: str = ""                 # the role text as the node wrote it (node_role is canonical)
    sensor_valid_mask: int = 0
    black_pedestal_dn: int = 0
    pixel_order_reg: int = 0
    trigger_mode: int = 0                   # 2 = sink (external trigger)
    sensor_exp_lines: int = 0
    sensor_again_code: int = 0
    sensor_dgain_reg: int = 0
    top_rows_invalid: int = 0               # leading rows over-exposed in sink mode: to be cropped
    exposure_center_offset_us: int = 0      # trigger edge -> exposure centre of the useful field

    @property
    def black_level_dn(self) -> int:
        """The sensor's reported pedestal at the output bit depth (v2), else the IMX477's 256 DN at 12 bits."""
        if self.sensor_valid_mask & SENSOR_TLM_PEDESTAL and 0 < self.black_pedestal_dn < (1 << self.bit_depth):
            return self.black_pedestal_dn
        return 256

    @property
    def photo_time_unix_us(self) -> Optional[int]:
        """Exposure centre of the useful pixel field: the trigger time plus the valid offset; None without either."""
        if self.unix_utc_us > 0 and self.sensor_valid_mask & SENSOR_TLM_CENTER_TIME:
            return self.unix_utc_us + self.exposure_center_offset_us
        return None

    @property
    def crop_rows(self) -> int:
        """This frame's own crop at the top and, symmetrically, at the bottom: max(6, even-ceil(top_rows_invalid)).
        Even, so the Bayer pattern is unchanged. A run uses one crop for all its frames (plan_run)."""
        return max(MIN_CROP_ROWS, self.top_rows_invalid + (self.top_rows_invalid & 1))

    def processing_problems(self) -> List[str]:
        """Why this frame must not be converted (BYR_FORMAT_SPEC 3, 4); empty when it can be.
        Until BYR V2 the files are header version 2 of 2026-11-04 with top_rows_invalid (IMAGE_PIPELINE_ARCHITECTURE_PLAN 1)."""
        p = []
        if self.header_version != 2:
            p.append(f"header version {self.header_version}; only header version 2 is processed")
        if (self.header_size, self.width, self.height, self.bit_depth) != (BYR_HEADER_SIZE_BYTES, BYR_IMAGE_WIDTH_PX,
                                                                           BYR_IMAGE_HEIGHT_PX, 12):
            p.append(f"dimensions {self.width} x {self.height}, {self.bit_depth} bit, header {self.header_size} bytes; "
                     f"expected 4056 x 3040, 12 bit, 4096")
        if self.trigger_mode != TRIGGER_MODE_SINK:
            p.append(f"trigger mode {self.trigger_mode}, not sink (2)")
        missing = [name for bit, name in REQUIRED_TLM if not self.sensor_valid_mask & bit]
        if missing:
            p.append(f"no valid {', '.join(missing)} (sensor_valid_mask 0x{self.sensor_valid_mask:04X})")
        elif CCS_PIXEL_ORDER_TO_BYR.get(self.pixel_order_reg) != self.bayer_pattern:
            p.append(f"pixel order register {self.pixel_order_reg} does not match the CFA {self.bayer_name}")
        if self.line_stride_bytes != BYR_LINE_STRIDE_BYTES:
            p.append(f"stored stride {self.line_stride_bytes}, not {BYR_LINE_STRIDE_BYTES}")
        if self.compression_codec == BYR_COMPRESSION_NONE:
            if self.payload_compressed_bytes != BYR_RAW_PIXEL_BYTES:
                p.append(f"RAW payload of {self.payload_compressed_bytes} bytes, not {BYR_RAW_PIXEL_BYTES}")
        elif self.compression_codec == BYR_COMPRESSION_DPCM_RICE:
            if not DPCM_STREAM_HEADER.size < self.payload_compressed_bytes < BYR_RAW_PIXEL_BYTES:
                p.append(f"DPCM payload of {self.payload_compressed_bytes} bytes (a stored stream is smaller than RAW)")
        else:
            p.append(f"codec {self.compression_codec} unsupported (0 RAW12, 2 DPCM-Rice)")
        if self.unix_utc_us <= 0:
            p.append("no trigger time")
        if 2 * self.crop_rows >= self.height:
            p.append(f"top_rows_invalid {self.top_rows_invalid} leaves no image")
        return p

    @property
    def rt_position_valid(self) -> bool:
        """The real-time position exists only with a 2D, 3D or GNSS+DR fix (SDAT v2: rt_fix_type is the fix and the
        position is written only then; zero coordinates are a valid place, not a missing one)."""
        return 2 <= self.rt_fix_type <= 4

    @property
    def has_position(self) -> bool:
        return self.has_ppk or self.rt_position_valid

    @property
    def bayer_name(self) -> str:
        if self.bayer_pattern not in BAYER_PATTERNS:
            raise ValueError(
                f"Missing or invalid Bayer pattern enum {self.bayer_pattern} in header. "
                f"Valid values: 0=RGGB, 1=BGGR, 2=GRBG, 3=GBRG."
            )
        return BAYER_PATTERNS[self.bayer_pattern]

    @property
    def datetime_utc(self) -> Optional[datetime]:
        """The photo time (exposure centre) in UTC; None when the frame has none (no built-in leap-second constant)."""
        t = self.photo_time_unix_us
        return UNIX_EPOCH + timedelta(microseconds=t) if t is not None else None

    @property
    def has_ppk(self) -> bool:
        return (self.ppk_fix_status > 0 and 
                (abs(self.ppk_latitude) > 1e-6 or abs(self.ppk_longitude) > 1e-6))

    @property
    def best_latitude(self) -> float:
        return self.ppk_latitude if self.has_ppk else self.rt_latitude

    @property
    def best_longitude(self) -> float:
        return self.ppk_longitude if self.has_ppk else self.rt_longitude

    @property
    def best_altitude(self) -> float:
        return self.ppk_altitude_ellipsoid if self.has_ppk else float(self.rt_altitude_msl)

    @classmethod
    def from_bytes(cls, buf: bytes) -> "BYRHeader":
        if len(buf) < BYR_HEADER_SIZE_BYTES:
            raise ValueError(f"Header buffer too short: {len(buf)} bytes, expected {BYR_HEADER_SIZE_BYTES}")

        # Section 1 (0..15)
        magic_bytes = buf[0:4]
        if magic_bytes != BYR_MAGIC:
            raise ValueError(f"Invalid BYR magic: {magic_bytes}, expected {BYR_MAGIC}")
        hdr_version, hdr_size, width, height, bayer, bit_depth = struct.unpack("<HHHHBB", buf[4:14])
        if bayer not in BAYER_PATTERNS:
            raise ValueError(
                f"Missing or invalid Bayer pattern enum {bayer} in .byr header (offset 12). "
                f"Expected 0=RGGB, 1=BGGR, 2=GRBG, 3=GBRG."
            )

        # Section 2 (16..155)
        task_uuid = buf[16:32]
        task_uuid_hex = buf[32:68].decode("ascii", errors="replace").rstrip("\x00")
        dtm_proj_num, dtm_task_num = struct.unpack("<II", buf[68:76])
        dtm_proj_name = buf[76:116].decode("ascii", errors="replace").rstrip("\x00")
        dtm_task_name = buf[116:156].decode("ascii", errors="replace").rstrip("\x00")

        # Section 3 (160..287)
        node_id = buf[160]
        node_role_raw = buf[161:176].decode("ascii", errors="replace").rstrip("\x00")
        node_role = canonical_role(node_role_raw, node_id)
        bcm_cpu_serial = struct.unpack("<Q", buf[176:184])[0]
        sd_cid = buf[184:200]
        sensor_model = buf[200:216].decode("ascii", errors="replace").rstrip("\x00")
        lens_focal_len = struct.unpack("<f", buf[216:220])[0]
        sd_csd = buf[220:236]
        sd_name = buf[236:244].decode("ascii", errors="replace").rstrip("\x00")
        sd_manfid, sd_oemid = struct.unpack("<HH", buf[244:248])
        sd_date = buf[248:256].decode("ascii", errors="replace").rstrip("\x00")
        sd_bench_mb_s = struct.unpack("<f", buf[256:260])[0]
        sd_tier = buf[260]

        # Section 4 (288..351)
        seq, gps_week, gps_tow_ms, sub_ns, unix_utc_us, timebase_lock = struct.unpack(
            "<IHIIQB", buf[288:311]
        )

        # Section 5 (352..415)
        rt_lat, rt_lon, rt_alt, rt_h_acc, rt_v_acc, rt_fix = struct.unpack(
            "<ddfffB", buf[352:381]
        )

        # Section 6 (416..543)
        ppk_lat, ppk_lon, ppk_alt, ppk_h_acc, ppk_v_acc, ppk_status = struct.unpack(
            "<dddffB", buf[416:449]
        )

        # Section 7: Compression & Radiometric Sensor Telemetry (544..671)
        comp_codec, comp_flags = struct.unpack("<BB", buf[544:546])
        comp_bytes, stride_bytes, exp_us, ana_gain, dig_gain, iso_eq, sens_temp, hw_cnt, model_id, sil_rev, telem_flags = struct.unpack(
            "<IIIf f H b B H B B", buf[548:576]
        )
        cam_serial = buf[576:600].decode("ascii", errors="replace").rstrip("\x00")
        wb_r, wb_b, line_len_pck, frame_len_lines = struct.unpack(
            "<ffHH", buf[600:612]
        )

        # Header v2: per-frame sensor telemetry (612..655)
        v2 = {}
        if hdr_version >= 2:
            (v2["sensor_valid_mask"], _ped_reg, v2["black_pedestal_dn"], v2["pixel_order_reg"], _orient,
             v2["trigger_mode"]) = struct.unpack_from("<HHHBBB", buf, 612)
            v2["sensor_exp_lines"], v2["sensor_again_code"], v2["sensor_dgain_reg"] = struct.unpack_from("<HHH", buf, 638)
            v2["top_rows_invalid"], v2["exposure_center_offset_us"] = struct.unpack_from("<Hi", buf, 650)

        # The values as stored: validity is the header's (processing_problems), never a substituted default. Only the
        # white-balance gains, nominal constants by definition (BYR_FORMAT_SPEC 2.7: 2.1 and 1.8), fall back to them.
        if wb_r <= 0.1 or wb_r > 10.0 or np.isnan(wb_r):
            wb_r = 2.1
        if wb_b <= 0.1 or wb_b > 10.0 or np.isnan(wb_b):
            wb_b = 1.8

        return cls(
            magic=magic_bytes.decode("ascii"),
            header_version=hdr_version,
            header_size=hdr_size,
            width=width,
            height=height,
            bayer_pattern=bayer,
            bit_depth=bit_depth,
            task_uuid=task_uuid,
            task_uuid_hex=task_uuid_hex,
            dronetm_project_num=dtm_proj_num,
            dronetm_task_num=dtm_task_num,
            dronetm_project_name=dtm_proj_name,
            dronetm_task_name=dtm_task_name,
            node_id=node_id,
            node_role=node_role,
            bcm_cpu_serial=bcm_cpu_serial,
            sd_card_cid=sd_cid,
            sensor_model=sensor_model,
            lens_focal_len_mm=lens_focal_len,
            sd_card_csd=sd_csd,
            sd_card_name=sd_name,
            sd_manfid=sd_manfid,
            sd_oemid=sd_oemid,
            sd_date=sd_date,
            sd_benchmark_mb_s=sd_bench_mb_s,
            sd_perf_tier=sd_tier,
            seq=seq,
            gps_week=gps_week,
            gps_tow_ms=gps_tow_ms,
            sub_ns=sub_ns,
            unix_utc_us=unix_utc_us,
            timebase_lock=timebase_lock,
            rt_latitude=rt_lat,
            rt_longitude=rt_lon,
            rt_altitude_msl=rt_alt,
            rt_h_acc_m=rt_h_acc,
            rt_v_acc_m=rt_v_acc,
            rt_fix_type=rt_fix,
            ppk_latitude=ppk_lat,
            ppk_longitude=ppk_lon,
            ppk_altitude_ellipsoid=ppk_alt,
            ppk_h_acc_m=ppk_h_acc,
            ppk_v_acc_m=ppk_v_acc,
            ppk_fix_status=ppk_status,
            compression_codec=comp_codec,
            compression_flags=comp_flags,
            payload_compressed_bytes=comp_bytes,
            line_stride_bytes=stride_bytes,
            exposure_time_us=exp_us,
            analogue_gain=ana_gain,
            digital_gain=dig_gain,
            iso_equivalent=iso_eq,
            sensor_temp_deg_c=sens_temp,
            sensor_hw_frame_count=hw_cnt,
            sensor_model_id=model_id,
            sensor_silicon_rev=sil_rev,
            sensor_telemetry_flags=telem_flags,
            camera_serial_num=cam_serial,
            wb_gain_r=wb_r,
            wb_gain_b=wb_b,
            line_length_pck=line_len_pck,
            frame_length_lines=frame_len_lines,
            node_role_raw=node_role_raw,
            **v2,
        )


def unpack_raw12_unicam(raw_bytes: bytes, 
                        width: int = BYR_IMAGE_WIDTH_PX, 
                        height: int = BYR_IMAGE_HEIGHT_PX,
                        stride: Optional[int] = None) -> np.ndarray:
    """
    Vectorized unpacker for Unicam pRCC (V4L2_PIX_FMT_SRGGB12P) packed Bayer data.
    
    Every 3 bytes [B0, B1, B2] encode 2 pixels:
      P0 = (B0 << 4) | (B2 & 0x0F)
      P1 = (B1 << 4) | ((B2 >> 4) & 0x0F)
    The stride is the stored row length (BYR files: 6084 bytes, the node strips the DMA's padding); None means the
    unpadded row. Nothing is inferred and no row is invented: a payload shorter than height rows raises.

    Returns:
      np.ndarray of shape (height, width) with dtype uint16, values in [0, 4095].
    """
    pairs_per_row = width // 2
    row_bytes_unpadded = pairs_per_row * 3 # 6084 bytes
    if stride is None:
        stride = row_bytes_unpadded
    if stride < row_bytes_unpadded:
        raise ValueError(f"Stride {stride} cannot be smaller than unpadded row {row_bytes_unpadded}")
    if len(raw_bytes) < height * stride:
        raise ValueError(f"Payload of {len(raw_bytes)} bytes holds {len(raw_bytes) // stride} of {height} rows "
                         f"at stride {stride}; rows are never invented")

    data = np.frombuffer(raw_bytes[: height * stride], dtype=np.uint8).reshape((height, stride))
    full_data = data[:, :row_bytes_unpadded]

    # Reshape to (height, pairs_per_row, 3)
    data_3d = full_data.reshape((height, pairs_per_row, 3)).astype(np.uint16)

    b0 = data_3d[:, :, 0]
    b1 = data_3d[:, :, 1]
    b2 = data_3d[:, :, 2]

    p0 = (b0 << 4) | (b2 & 0x0F)
    p1 = (b1 << 4) | ((b2 >> 4) & 0x0F)

    # Interleave into output array (height, width)
    pixels = np.empty((height, width), dtype=np.uint16)
    pixels[:, 0::2] = p0
    pixels[:, 1::2] = p1

    return pixels



class BYRFile:
    def __init__(self, file_path: str):
        self.file_path = file_path
        self._header: Optional[BYRHeader] = None
        self._pixels: Optional[np.ndarray] = None

    @property
    def header(self) -> BYRHeader:
        if self._header is None:
            self._header = self.read_header()
        return self._header

    def read_header(self) -> BYRHeader:
        with open(self.file_path, "rb") as f:
            header_buf = f.read(BYR_HEADER_SIZE_BYTES)
        return BYRHeader.from_bytes(header_buf)

    def processing_problems(self) -> List[str]:
        """The header's problems (BYRHeader.processing_problems) and the file's: its size follows from the payload
        length (BYR_FORMAT_SPEC 4: 4096 + the payload rounded up to 4 KB). Empty when the frame can be converted."""
        try:
            p = self.header.processing_problems()
        except ValueError as e:
            return [f"unreadable header: {e}"]
        n = self.header.payload_compressed_bytes
        want = BYR_HEADER_SIZE_BYTES + 4096 * ((n + 4095) // 4096)
        size = os.path.getsize(self.file_path)
        if size != want:
            p.append(f"file of {size} bytes; a {n}-byte payload makes {want}")
        return p

    def require_processable(self) -> None:
        p = self.processing_problems()
        if p:
            raise ProcessingRefused(f"{os.path.basename(self.file_path)}: {'; '.join(p)}")

    def read_pixels(self) -> np.ndarray:
        if self._pixels is not None:
            return self._pixels

        hdr = self.header
        with open(self.file_path, "rb") as f:
            f.seek(BYR_HEADER_SIZE_BYTES)
            if hdr.compression_codec == BYR_COMPRESSION_DPCM_RICE:
                comp_payload = f.read(hdr.payload_compressed_bytes)
                if len(comp_payload) != hdr.payload_compressed_bytes:
                    raise ValueError(f"DPCM payload truncated: {len(comp_payload)} of {hdr.payload_compressed_bytes} bytes")
                fields = DPCM_STREAM_HEADER.unpack_from(comp_payload) if len(comp_payload) >= 18 else None
                if fields != DPCM_STREAM_FIELDS:
                    raise ValueError(f"DPCM stream header {fields} is not {DPCM_STREAM_FIELDS}")
                payload = decompress_dpcm_payload(comp_payload)
            elif hdr.compression_codec == BYR_COMPRESSION_NONE:
                payload = f.read(BYR_RAW_PIXEL_BYTES)
            else:
                raise ValueError(f"codec {hdr.compression_codec} unsupported (0 RAW12, 2 DPCM-Rice)")

        self._pixels = unpack_raw12_unicam(payload, hdr.width, hdr.height, stride=hdr.line_stride_bytes)
        return self._pixels

    def write_ppk_geotags(self, lat: float, lon: float, alt_ellipsoid: float, 
                           h_acc: float = 0.02, v_acc: float = 0.05, 
                           fix_status: int = 1) -> None:
        """
        Updates Section 6 (Pre-Allocated PPK Geotagging) in-place in the 4KB header.
        Does not rewrite or touch the 18.5 MB pixel payload!
        """
        ppk_bytes = struct.pack("<dddffB", lat, lon, alt_ellipsoid, h_acc, v_acc, fix_status)
        with open(self.file_path, "r+b") as f:
            f.seek(416) # Section 6 offset
            f.write(ppk_bytes)

        # Invalidate cached header
        self._header = None


# The sortie of a file, until BYR V2 puts it in the header: from the node's file name (RP2W disk_writer.c writes
# UUID_Role_SORTIE_SEQ.byr; the naming document's order UUID_SORTIE_POSE_SEQ is accepted too) or its SORTIE_UUID8 folder
_SORTIE_IN_NAME = re.compile(r"^[0-9a-fA-F]{32}_(?:[A-Za-z]+_(\d{6}_\d{4})|(\d{6}_\d{4})_[A-Za-z]+)_\d{4,}\.byr$")
_SORTIE_FOLDER = re.compile(r"^(\d{6}_\d{4})_[0-9a-fA-F]{8}$")


def sortie_of(path: str) -> Optional[str]:
    """The sortie ID (YYMMDD_HHMM, UTC at arming) of a node's image file, from its name or its sortie folder."""
    m = _SORTIE_IN_NAME.match(os.path.basename(path))
    if m:
        return m.group(1) or m.group(2)
    m = _SORTIE_FOLDER.match(os.path.basename(os.path.dirname(os.path.abspath(path))))
    return m.group(1) if m else None


@dataclass
class RunPlan:
    """A processing run's header pass (IMAGE_PIPELINE_ARCHITECTURE_PLAN 4; RP2W photogrammetric spec 9.3)."""
    crop_rows: int = MIN_CROP_ROWS                              # C, one for every camera of the run
    max_top_rows_invalid: int = 0                               # N_max over the accepted frames
    accepted: List[str] = field(default_factory=list)
    refused: Dict[str, str] = field(default_factory=dict)       # path -> why
    setters: List[Tuple[str, str, int]] = field(default_factory=list)   # (path, role, top_rows_invalid) at N_max

    @property
    def output_size(self) -> Tuple[int, int]:
        return BYR_IMAGE_WIDTH_PX, BYR_IMAGE_HEIGHT_PX - 2 * self.crop_rows

    def report(self) -> List[Tuple[bool, str]]:
        """The header pass's report as (is_warning, line): the run's crop, the frame(s) that set it (spec 9.3 3.3),
        a warning above 6, the refused frames with their reasons."""
        w, h = self.output_size
        out = [(False, f"Rows cropped top/bottom    : {self.crop_rows} for all three cameras (images {w} x {h}; "
                       f"largest top_rows_invalid {self.max_top_rows_invalid})")]
        out += [(False, f"  set by                   : {role} {os.path.basename(f)} ({n} invalid rows)")
                for f, role, n in self.setters[:3]]
        if len(self.setters) > 3:
            out.append((False, f"  set by                   : ... and {len(self.setters) - 3} more frames"))
        if self.crop_rows > MIN_CROP_ROWS:
            out.append((True, f"WARNING: crop {self.crop_rows} > {MIN_CROP_ROWS}: exposures longer than 1/1000 s in "
                              f"this run; every image loses {2 * self.crop_rows} rows"))
        if self.refused:
            out.append((True, f"REFUSED {len(self.refused)} frame(s) (not converted):"))
            out += [(True, f"  {os.path.basename(f)}: {why}") for f, why in self.refused.items()]
        return out


def plan_run(byr_files: List[str]) -> RunPlan:
    """Header-only pass over a run: refuse what cannot be converted, then one crop for all three cameras
    (C = max(6, N_max rounded up to even); user, 2026-11-26), so every image of the run has the same size and ODM
    keeps one shared camera."""
    plan = RunPlan()
    tops = {}
    for f in byr_files:
        byr = BYRFile(f)
        problems = byr.processing_problems()
        if problems:
            plan.refused[f] = "; ".join(problems)
            continue
        plan.accepted.append(f)
        tops[f] = (byr.header.node_role, byr.header.top_rows_invalid)
    if tops:
        plan.max_top_rows_invalid = max(n for _, n in tops.values())
        plan.crop_rows = max(MIN_CROP_ROWS, plan.max_top_rows_invalid + (plan.max_top_rows_invalid & 1))
        plan.setters = [(f, role, n) for f, (role, n) in tops.items() if n == plan.max_top_rows_invalid]
    return plan
