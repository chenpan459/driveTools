"""抓原始帧、转成 RGB 图，并算出图像数据。"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageStat

from analyze.profiles import FOURCC_INFO

PIX_OF = {name: info[0] for name, info in FOURCC_INFO.items()}
BPP_OF = {name: info[1] for name, info in FOURCC_INFO.items()}


@dataclass
class ImageInfo:
    path_id: str
    judgement: str
    width: int = 0
    height: int = 0
    fourcc: str = ""
    requested_fourcc: str = ""
    requested_size: str = ""
    size_source: str = ""
    raw_bytes: int = 0
    frame_bytes: int = 0
    frames: int = 0
    used_frame: int = 0
    top_left: tuple[int, int, int] | None = None
    center: tuple[int, int, int] | None = None
    nonzero: str = ""
    png_path: str = ""
    video_path: str = ""
    raw_path: str = ""
    board_png: str = ""
    note: str = ""
    stream_text: str = ""
    lines: list[str] = field(default_factory=list)

    def render(self) -> str:
        if self.lines:
            return "\n".join(self.lines)
        rows = [
            f"画面判断：{self.judgement}",
            f"分辨率：{self.width}x{self.height}" if self.width else "分辨率：",
            f"四字符码：{self.fourcc or '未读到'}"
            + (f"（设置 {self.requested_fourcc}）" if self.requested_fourcc else ""),
            f"尺寸来源：{self.size_source}",
            f"原始长度：{self.raw_bytes}",
            f"期望一帧：{self.frame_bytes}" if self.frame_bytes else "期望一帧：",
            f"取用帧：第 {self.used_frame} 帧，共 {self.frames} 帧" if self.frames else "取用帧：",
            f"左上角像素：{_rgb(self.top_left)}",
            f"中心像素：{_rgb(self.center)}",
            f"非零比例：{self.nonzero}",
            f"本地文件：{self.png_path}",
        ]
        if self.video_path:
            rows.append(f"视频：{self.video_path}")
        if self.board_png:
            rows.append(f"板上转换：{self.board_png}")
        if self.raw_path:
            rows.append(f"原始帧：{self.raw_path}")
        if self.note:
            rows.append(self.note)
        if self.stream_text and self.judgement not in {"有图像数据", "接近全黑"}:
            rows.append("抓图输出：")
            rows.append(self.stream_text)
        return "\n".join(rows)


def _rgb(pixel: tuple[int, int, int] | None) -> str:
    if pixel is None:
        return ""
    return f"R={pixel[0]} G={pixel[1]} B={pixel[2]}"


def build_grab_script(path: dict, dev: str, width: int, height: int, fourcc: str, frames: int = 3) -> str:
    """只设置采集格式并抓帧。默认 3 帧。不写 EDID、HPD、复位。"""
    pid = path["id"]
    fallback = path["grab_pix_fmt"]
    count = max(1, int(frames))
    wait = 15 if count <= 3 else min(40, 10 + count * 2)
    lines = [
        "export LC_ALL=C",
        "set +e",
        f"dev={dev}",
        f"req_w={int(width)}",
        f"req_h={int(height)}",
        f"req_fourcc={fourcc}",
        f"raw=/tmp/vcheck_{pid}.raw",
        f"png=/tmp/vcheck_{pid}.png",
        "rm -f \"$raw\" \"$png\"",
        f"echo \"===BEGIN {pid} setfmt===\"",
        "v4l2-ctl -d \"$dev\" --set-fmt-video=width=${req_w},height=${req_h},pixelformat=${req_fourcc} 2>&1",
        f"echo \"===END {pid} setfmt $?===\"",
        f"echo \"===BEGIN {pid} format===\"",
        "v4l2-ctl -d \"$dev\" -V 2>&1",
        f"echo \"===END {pid} format $?===\"",
        f"echo \"===BEGIN {pid} stream===\"",
        "if command -v timeout >/dev/null 2>&1; then",
        f"  timeout {wait} v4l2-ctl -d \"$dev\" --stream-no-query --stream-mmap --stream-count={count} --stream-to=\"$raw\" 2>&1",
        "else",
        f"  v4l2-ctl -d \"$dev\" --stream-no-query --stream-mmap --stream-count={count} --stream-to=\"$raw\" 2>&1",
        "fi",
        f"echo \"===END {pid} stream $?===\"",
        f"echo \"===BEGIN {pid} ffmpeg===\"",
        "if ! command -v ffmpeg >/dev/null 2>&1; then",
        "  echo NO_FFMPEG",
        "else",
        "  fmt=$(v4l2-ctl -d \"$dev\" -V 2>&1)",
        "  pix=$(printf '%s\\n' \"$fmt\" | sed -n \"s/.*Pixel Format[^']*'\\([A-Z0-9][A-Z0-9][A-Z0-9][A-Z0-9]\\)'.*/\\1/p\" | head -n 1)",
        "  wh=$(printf '%s\\n' \"$fmt\" | sed -n 's/.*Width\\/Height *: *\\([0-9][0-9]*\\)\\/\\([0-9][0-9]*\\).*/\\1 \\2/p' | head -n 1)",
        "  fw=${req_w}",
        "  fh=${req_h}",
        "  if [ -n \"$wh\" ]; then",
        "    fw=${wh%% *}",
        "    fh=${wh#* }",
        "  fi",
        "  case \"$pix\" in",
        "    UYVY) pix_fmt=uyvy422 ;;",
        "    RGB3) pix_fmt=rgb24 ;;",
        "    BGR3) pix_fmt=bgr24 ;;",
        f"    *) pix_fmt={fallback} ;;",
        "  esac",
        "  echo \"board_pix_fmt=$pix_fmt\"",
        "  echo \"board_size=${fw}x${fh}\"",
        "  ffmpeg -y -f rawvideo -pix_fmt \"$pix_fmt\" -s:v \"${fw}x${fh}\" -i \"$raw\" -vf 'select=eq(n\\,2)' -frames:v 1 \"$png\" 2>&1",
        "fi",
        f"echo \"===END {pid} ffmpeg $?===\"",
        "",
    ]
    if count == 3:
        return "\n".join(lines)
    skipped = [
        f"echo \"===BEGIN {pid} ffmpeg===\"",
        "echo SKIP_FFMPEG",
        f"echo \"===END {pid} ffmpeg 0===\"",
        "",
    ]
    head = []
    for line in lines:
        if line.startswith(f"echo \"===BEGIN {pid} ffmpeg===\""):
            break
        head.append(line)
    return "\n".join(head + skipped)


def choose_size(state, path: dict) -> tuple[int, int, str]:
    """时序优先，其次当前格式，最后 1920x1080。"""
    if state.timing_w > 0 and state.timing_h > 0:
        return state.timing_w, state.timing_h, f"时序 {state.timing_w}x{state.timing_h}"
    if state.width > 0 and state.height > 0:
        return state.width, state.height, f"当前格式 {state.width}x{state.height}"
    return 1920, 1080, "时序未读到，按 1920x1080 抓"


def yuv_to_rgb(y: int, u: int, v: int) -> tuple[int, int, int]:
    """BT.601 全范围。Y 直接使用，U/V 以 128 为中心。"""
    d = u - 128
    e = v - 128
    r = y + 1.402 * e
    g = y - 0.344136 * d - 0.714136 * e
    b = y + 1.772 * d
    return _clamp(r), _clamp(g), _clamp(b)


def _clamp(value: float) -> int:
    if value <= 0:
        return 0
    if value >= 255:
        return 255
    return int(value + 0.5)


def uyvy_to_rgb(frame: bytes, width: int, height: int) -> bytes:
    if width % 2:
        raise ValueError("UYVY 宽度必须是偶数")
    out = bytearray(width * height * 3)
    dest = 0
    for offset in range(0, width * height * 2, 4):
        u, y0, v, y1 = frame[offset:offset + 4]
        r0, g0, b0 = yuv_to_rgb(y0, u, v)
        r1, g1, b1 = yuv_to_rgb(y1, u, v)
        out[dest:dest + 6] = bytes((r0, g0, b0, r1, g1, b1))
        dest += 6
    return bytes(out)


def bgr_to_rgb(frame: bytes) -> bytes:
    pix = bytearray(frame)
    pix[0::3], pix[2::3] = pix[2::3], pix[0::3]
    return bytes(pix)


def frame_to_image(frame: bytes, width: int, height: int, fourcc: str) -> Image.Image:
    if fourcc == "UYVY":
        rgb = uyvy_to_rgb(frame, width, height)
    elif fourcc == "BGR3":
        rgb = bgr_to_rgb(frame)
    elif fourcc == "RGB3":
        rgb = frame
    else:
        raise ValueError(f"无法按该格式转换：{fourcc}")
    return Image.frombytes("RGB", (width, height), rgb)


def parse_v4l_format(text: str) -> tuple[int, int, str]:
    fourcc = ""
    width = 0
    height = 0
    found = re.search(r"Pixel Format\s*:\s*'([A-Z0-9]{4})'", text)
    if found:
        fourcc = found.group(1)
    size = re.search(r"Width/Height\s*:\s*(\d+)\s*/\s*(\d+)", text)
    if size:
        width = int(size.group(1))
        height = int(size.group(2))
    return width, height, fourcc


def analyze_raw(
    raw: bytes,
    width: int,
    height: int,
    fourcc: str,
    png_path: Path | None,
) -> ImageInfo:
    info = ImageInfo(path_id="", judgement="", width=width, height=height, fourcc=fourcc)
    info.raw_bytes = len(raw)
    bpp = BPP_OF.get(fourcc, 0)
    if width <= 0 or height <= 0 or bpp <= 0:
        info.judgement = "数据长度不符"
        info.note = "没有可用的宽高或像素格式"
        return info
    frame_bytes = width * height * bpp
    info.frame_bytes = frame_bytes
    if frame_bytes <= 0 or len(raw) == 0 or len(raw) % frame_bytes != 0:
        info.judgement = "数据长度不符"
        return info
    frames = len(raw) // frame_bytes
    info.frames = frames
    info.used_frame = frames
    frame = raw[(frames - 1) * frame_bytes:frames * frame_bytes]
    try:
        image = frame_to_image(frame, width, height, fourcc)
    except ValueError as exc:
        info.judgement = "无法按该格式转换"
        info.note = str(exc)
        return info
    nonzero = len(frame) - frame.count(b"\x00")
    ratio = nonzero / len(frame)
    info.nonzero = f"{ratio * 100:.1f}%"
    info.top_left = image.getpixel((0, 0))
    info.center = image.getpixel((width // 2, height // 2))
    means = ImageStat.Stat(image).mean
    if ratio < 0.01 or all(channel < 8 for channel in means[:3]):
        info.judgement = "接近全黑"
    else:
        info.judgement = "有图像数据"
    if png_path is not None:
        png_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(png_path, "PNG")
        info.png_path = str(png_path)
    return info


def self_check_convert() -> None:
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="vcheck-") as tmp:
        root = Path(tmp)
        _expect_rgb("RGB3", _solid_rgb(8, 2, (10, 20, 30), only_first=True), (10, 20, 30), root)
        bgr = bytearray(_solid_rgb(8, 2, (0, 0, 0)))
        bgr[0:3] = bytes((30, 20, 10))
        _expect_rgb("BGR3", bytes(bgr), (10, 20, 30), root)
        _expect_rgb("UYVY", _uyvy_neutral(8, 2, 100), (100, 100, 100), root)
        black = analyze_raw(bytes(8 * 2 * 3), 8, 2, "RGB3", root / "black.png")
        if black.judgement != "接近全黑" or not black.png_path:
            raise RuntimeError(f"全黑样本判断错误：{black.judgement}")
        bright = analyze_raw(_solid_rgb(8, 2, (180, 40, 20)), 8, 2, "RGB3", root / "bright.png")
        if bright.judgement != "有图像数据" or bright.top_left != (180, 40, 20):
            raise RuntimeError(f"亮帧样本判断错误：{bright.judgement} {bright.top_left}")
        bad = analyze_raw(b"1234567890", 8, 2, "RGB3", root / "bad.png")
        if bad.judgement != "数据长度不符" or bad.png_path:
            raise RuntimeError("长度不符时不应生成预览")


def _solid_rgb(width: int, height: int, color: tuple[int, int, int], only_first: bool = False) -> bytes:
    pixel = bytes(color)
    if only_first:
        return pixel + bytes((width * height - 1) * 3)
    return pixel * (width * height)


def _uyvy_neutral(width: int, height: int, y: int) -> bytes:
    pair = bytes((128, y, 128, y))
    return pair * ((width * height) // 2)


def _expect_rgb(fourcc: str, raw: bytes, top: tuple[int, int, int], root: Path) -> None:
    png = root / f"{fourcc}.png"
    info = analyze_raw(raw, 8, 2, fourcc, png)
    image = Image.open(png)
    if image.size != (8, 2):
        raise RuntimeError(f"{fourcc} PNG 尺寸是 {image.size}")
    if image.getpixel((0, 0)) != top or info.top_left != top:
        raise RuntimeError(f"{fourcc} 左上角像素是 {image.getpixel((0, 0))}，期望 {top}")


def remote_names(path_id: str) -> tuple[str, str]:
    return f"/tmp/vcheck_{path_id}.raw", f"/tmp/vcheck_{path_id}.png"


def script_forbidden(script: str) -> list[str]:
    bad = []
    for token in ("echo on", "echo off", "echo 1 >", "--set-edid", "--set-dv-bt-timings", "fuser", "> /sys/"):
        if token in script:
            bad.append(token)
    if "--set-fmt-video" not in script:
        bad.append("缺少设格式")
    return bad


def grab_forbidden(script: str) -> list[str]:
    bad = script_forbidden(script)
    if "--stream-count=3" not in script:
        bad.append("缺少设格式或抓 3 帧")
    if "select=eq(n\\,2)" not in script:
        bad.append("缺少最后一帧选择")
    return bad


def capture(
    session,
    path: dict,
    state,
    folder: Path,
    cancel,
    size: tuple[int, int] | None = None,
    stem: str | None = None,
    frames: int = 3,
) -> ImageInfo:
    """抓当前通路。状态异常或被占用时不打开节点。"""
    pid = path["id"]
    if state is None or state.status in {"未查", "未完成"}:
        return _skip(pid, "这一路还没有完成查询")
    if state.status == "异常" or not state.resolved_dev:
        detail = "；".join(state.reasons) if state.reasons else "节点不能用"
        return _skip(pid, "这一路查询结果是异常，不抓图。" + detail)
    if state.busy or state.status == "占用":
        detail = state.fields.get("占用") or "节点被占用"
        return _skip(pid, "节点被占用，不抓图。" + detail)
    if cancel.is_set():
        return _skip(pid, "已停止")
    count = max(1, int(frames))
    if size:
        width, height = int(size[0]), int(size[1])
        source = f"指定 {width}x{height}"
    else:
        width, height, source = choose_size(state, path)
    script = build_grab_script(path, state.resolved_dev, width, height, path["fourcc"], count)
    wait = 15 if count <= 3 else min(40, 10 + count * 2)
    text, timed_out, cancelled = session.run_script(script, 20 if count <= 3 else wait + 90, cancel)
    if cancelled or cancel.is_set():
        _cleanup(session, pid)
        return _skip(pid, "已停止")
    from analyze.probe import parse_markers

    parsed = parse_markers(text)
    format_text = parsed.get((pid, "format"))
    read_w, read_h, read_cc = parse_v4l_format(format_text.text if format_text else "")
    use_w = read_w or width
    use_h = read_h or height
    use_cc = read_cc if read_cc in BPP_OF else path["fourcc"]
    remote_raw, remote_png = remote_names(pid)
    name = stem or pid
    local_raw = folder / f"{name}.raw"
    local_png = folder / f"{name}.png"
    board_png = folder / f"{name}_board.png"
    stream = parsed.get((pid, "stream"))
    stream_code = stream.code if stream else 1
    try:
        session.get_file(remote_raw, local_raw)
        raw = local_raw.read_bytes()
    except Exception as exc:
        _cleanup(session, pid)
        info = _skip(pid, "抓图超时" if timed_out or stream_code == 124 else "没有拿到帧")
        info.note = str(exc).splitlines()[0][:200]
        info.stream_text = _tail(text)
        info.size_source = source
        info.requested_fourcc = path["fourcc"]
        info.requested_size = f"{width}x{height}"
        info.width = width
        info.height = height
        info.fourcc = path["fourcc"]
        info.lines = []
        info.judgement = "抓图超时" if timed_out or stream_code == 124 else "没有拿到帧"
        return info
    got_board = False
    try:
        session.get_file(remote_png, board_png)
        got_board = board_png.exists() and board_png.stat().st_size > 0
    except Exception:
        got_board = False
    _cleanup(session, pid)
    info = analyze_raw(raw, use_w, use_h, use_cc, local_png)
    info.path_id = pid
    info.raw_path = str(local_raw)
    info.size_source = source
    info.requested_fourcc = path["fourcc"]
    info.requested_size = f"{width}x{height}"
    info.board_png = str(board_png) if got_board else ""
    notes = []
    if read_cc and read_cc != path["fourcc"]:
        notes.append(f"读回 {read_cc} {read_w}x{read_h}，设置的是 {path['fourcc']} {width}x{height}")
    elif (read_w and read_w != width) or (read_h and read_h != height):
        notes.append(f"读回 {read_w}x{read_h}，请求的是 {width}x{height}")
    if timed_out or stream_code == 124:
        notes.append("板上抓图命令超时")
        if info.judgement == "数据长度不符":
            info.judgement = "抓图超时"
    if "NO_FFMPEG" in text:
        notes.append("板上没有 ffmpeg，图由本机转换")
    if notes:
        info.note = "；".join(notes)
    if info.judgement not in {"有图像数据", "接近全黑"}:
        info.stream_text = _tail(text)
    return info


def clip_frame_count(width: int, height: int) -> int:
    """分辨率越高，短片帧数越少，避免一次取回过大的原始流。"""
    pixels = width * height
    if pixels >= 3840 * 2160:
        return 4
    if pixels >= 2560 * 1440:
        return 8
    return 12


def capture_clip(session, path: dict, state, folder: Path, cancel, width: int, height: int) -> tuple[ImageInfo, list[Image.Image]]:
    """按指定分辨率抓短片，本机转成可播放的 MJPEG 视频，并留下缩略帧。"""
    from analyze.clip import write_mjpeg_avi

    count = clip_frame_count(width, height)
    stem = f"{path['id']}_{width}x{height}"
    info = capture(session, path, state, folder, cancel, size=(width, height), stem=stem, frames=count)
    if not info.raw_path or info.judgement in {"跳过", "抓图超时", "没有拿到帧", "数据长度不符", "无法按该格式转换"}:
        return info, []
    if cancel.is_set():
        info.judgement = "已停止"
        info.lines = ["已停止"]
        return info, []
    raw = Path(info.raw_path).read_bytes()
    frame_bytes = info.frame_bytes
    if frame_bytes <= 0 or len(raw) < frame_bytes or len(raw) % frame_bytes != 0:
        info.judgement = "数据长度不符"
        return info, []
    thumbs: list[Image.Image] = []
    jpegs: list[bytes] = []
    for offset in range(0, len(raw), frame_bytes):
        if cancel.is_set():
            info.judgement = "已停止"
            info.lines = ["已停止"]
            return info, []
        image = frame_to_image(raw[offset:offset + frame_bytes], info.width, info.height, info.fourcc)
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=80)
        jpegs.append(buf.getvalue())
        thumb = image.copy()
        thumb.thumbnail((960, 540))
        thumbs.append(thumb)
    video = folder / f"{stem}.avi"
    write_mjpeg_avi(video, jpegs, info.width, info.height, 8)
    info.video_path = str(video)
    info.frames = len(thumbs)
    note = f"本机把 {len(thumbs)} 帧转成视频，每秒 8 帧"
    info.note = f"{info.note}；{note}" if info.note else note
    return info, thumbs


def _skip(path_id: str, reason: str) -> ImageInfo:
    return ImageInfo(path_id=path_id, judgement="跳过", lines=[reason])


def _cleanup(session, path_id: str) -> None:
    raw, png = remote_names(path_id)
    try:
        if session.active():
            session.remove_files([raw, png])
    except Exception:
        pass


def _tail(text: str) -> str:
    text = text.strip()
    if len(text) <= 1500:
        return text
    return text[-1500:]
