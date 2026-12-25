"""Inspect one dictation recording: its container, its codec and its length measured from the audio itself.

The length is never read from a header or from the client: browser recordings (WebM) usually carry none. It is the
larger of two measurements of the audio itself, so that nothing a provider could transcribe is left out:

- the decoded samples, counted by their number; neither the file's timestamps nor its trimming information
  (edit list, samples to skip) shorten the count;
- the time the audio packets cover, because a provider may fill a gap between timestamps with silence.

Both only see what the container lists, so a file that goes on well behind its last audio packet is refused.

Everything runs through pipes: no file of the recording is ever written, and the tools may only read ``pipe:``
(no playlist or URL inside a disguised file is followed). All tool runs of a recording share one deadline.
"""
import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import NamedTuple

from .dictation_errors import DictationError

MAX_SECONDS = 60
TOLERANCE_SECONDS = 2  # the recorder may overshoot the limit a little
MAX_BYTES = 4 * 1024 * 1024
MIN_SECONDS = Decimal("0.1")  # the provider refuses anything shorter
SAMPLE_RATE = 16_000
_DECODE_CAP_SECONDS = MAX_SECONDS + TOLERANCE_SECONDS + 3  # decoding stops here; anything above the limit is too long
_TOOL_SECONDS = 15  # for all tool runs of one recording together
_MAX_PACKETS = 100_000  # bounds the packet listing; 62 seconds in the shortest Opus frames are about 25 000
_MAX_UNLISTED_BYTES = 64 * 1024  # what may follow the last audio packet (index, tags); more was not measured
_TOOLS = ("ffmpeg", "ffprobe")


class _Container(NamedTuple):
    magic: bytes
    offset: int
    demuxer: str
    codecs: frozenset  # what browsers record in this container
    content_type: str  # of the upload to the provider
    extension: str


_OPUS = frozenset({"opus"})
_CONTAINERS = (
    _Container(b"\x1a\x45\xdf\xa3", 0, "matroska", _OPUS, "audio/webm", "webm"),  # Chrome, Edge
    _Container(b"OggS", 0, "ogg", _OPUS, "audio/ogg", "ogg"),  # Firefox
    _Container(b"ftyp", 4, "mov", frozenset({"aac", "opus"}), "audio/mp4", "m4a"),  # Safari: AAC; Chrome: Opus
)


@dataclass(frozen=True)
class Recording:
    data: bytes
    content_type: str
    extension: str
    seconds: Decimal  # measured, rounded up to a millisecond

    def __repr__(self):  # never print the audio
        return f"Recording({self.content_type}, {self.seconds}s)"


def missing_tools():
    """The audio tools that are not on ``PATH``."""
    return [tool for tool in _TOOLS if shutil.which(tool) is None]


def tools_present():
    return not missing_tools()


def _run(args, data, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DictationError("dictation_failed")
    try:
        return subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=remaining, check=False)
    except FileNotFoundError:
        raise DictationError("dictation_unavailable") from None
    except (subprocess.TimeoutExpired, OSError):
        raise DictationError("dictation_failed") from None


def _sniff(data):
    for container in _CONTAINERS:
        if data[container.offset:container.offset + len(container.magic)] == container.magic:
            return container
    raise DictationError("unsupported_audio")


def _input_options(demuxer):
    """How every tool reads the recording: from a pipe only, and for MP4 without applying its edit list."""
    edit_list = ["-ignore_editlist", "1"] if demuxer == "mov" else []
    return ["-protocol_whitelist", "pipe", "-f", demuxer, *edit_list]


def _ffprobe(data, demuxer, deadline, *args):
    """The output of one ``ffprobe`` run; ``unsupported_audio`` when it cannot read the recording."""
    done = _run(["ffprobe", "-v", "error", *_input_options(demuxer), *args, "-i", "pipe:0"], data, deadline)
    if done.returncode != 0:
        raise DictationError("unsupported_audio")
    return done.stdout


def _check_streams(data, container, deadline):
    """Exactly one stream, and it is audio in a codec browsers record in this container."""
    found = _ffprobe(data, container.demuxer, deadline, "-show_entries", "stream=codec_type,codec_name", "-of", "json")
    try:
        (stream,) = json.loads(found)["streams"]
        kind, codec = stream["codec_type"], stream["codec_name"]
    except (ValueError, KeyError, TypeError):
        raise DictationError("unsupported_audio") from None
    if kind != "audio" or codec not in container.codecs:
        raise DictationError("unsupported_audio")


def _decoded_seconds(data, demuxer, deadline):
    """The length of all samples in the recording, decoded up to the cap."""
    # ``skip_manual`` keeps the samples the file asks to drop. ``asetpts`` numbers the samples anew, so that ``-t``
    # caps their count and not the file's timestamps.
    done = _run(["ffmpeg", "-nostdin", "-v", "error", "-flags2", "+skip_manual", *_input_options(demuxer),
                 "-i", "pipe:0", "-map", "0:a:0", "-vn", "-sn", "-dn", "-af", "asetpts=N/SR/TB",
                 "-t", str(_DECODE_CAP_SECONDS), "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"],
                data, deadline)
    if done.returncode != 0:
        raise DictationError("unsupported_audio")
    return Decimal(len(done.stdout) // 2) / SAMPLE_RATE  # 16-bit mono samples


def _audio_packets(data, demuxer, deadline):
    """The fields of every audio packet, from one ``key=value|...`` line per packet."""
    listing = _ffprobe(data, demuxer, deadline, "-select_streams", "a:0", "-read_intervals", f"%+#{_MAX_PACKETS}",
                       "-show_entries", "packet=pts_time,duration_time,size,pos", "-of", "compact=p=0")
    lines = [line for line in listing.decode("ascii", "replace").splitlines() if line]
    if len(lines) >= _MAX_PACKETS:  # the listing stopped here: no browser records such a file
        raise DictationError("unsupported_audio")
    return [{key: value for key, _, value in (field.partition("=") for field in line.split("|"))} for line in lines]


def _packet_time(value):
    """A time ffprobe reports for a packet, or None when there is no usable one."""
    try:
        seconds = Decimal(value)
    except (TypeError, ValueError, ArithmeticError):
        return None
    return seconds if seconds.is_finite() else None


def _timeline_seconds(packets):
    """The time the audio packets cover, from the first start to the last end, gaps included."""
    starts, ends = [], []
    for packet in packets:
        start = _packet_time(packet.get("pts_time"))
        if start is None:
            continue  # the decoded samples still count it
        duration = _packet_time(packet.get("duration_time")) or Decimal(0)
        starts.append(start)
        ends.append(start + max(duration, Decimal(0)))
    return max(ends) - min(starts) if starts else Decimal(0)


def _byte_count(value):
    """A position or size ffprobe reports for a packet, or None when there is no usable one (``N/A``, -1)."""
    return int(value) if value is not None and value.isdigit() else None


def _audio_end(packets):
    """The byte at which the listed audio ends, or None when no packet says where it lies.

    Depending on the container, packets report the start of their page or cluster instead of their own, or no
    position at all. So the sizes of the packets at one position, and of those without one after it, are added up.
    """
    position, held = None, {}
    for packet in packets:
        own = _byte_count(packet.get("pos"))
        position = position if own is None else own
        if position is not None:
            held[position] = held.get(position, 0) + (_byte_count(packet.get("size")) or 0)
    return max((start + length for start, length in held.items()), default=None)


def inspect_recording(data):
    """The accepted ``Recording`` or a ``DictationError`` (``unsupported_audio``, ``audio_too_large``,
    ``audio_too_long``, ``no_speech``) raised before anything is sent to a provider."""
    if len(data) > MAX_BYTES:
        raise DictationError("audio_too_large")
    if not data:
        raise DictationError("unsupported_audio")
    container = _sniff(data)
    deadline = time.monotonic() + _TOOL_SECONDS
    _check_streams(data, container, deadline)
    seconds = _decoded_seconds(data, container.demuxer, deadline)
    if seconds <= MAX_SECONDS + TOLERANCE_SECONDS:  # otherwise too long already: no need to list the packets
        packets = _audio_packets(data, container.demuxer, deadline)
        end = _audio_end(packets)
        if end is not None and len(data) - end > _MAX_UNLISTED_BYTES:
            raise DictationError("unsupported_audio")
        seconds = max(seconds, _timeline_seconds(packets))
    if seconds > MAX_SECONDS + TOLERANCE_SECONDS:
        raise DictationError("audio_too_long")
    if seconds < MIN_SECONDS:
        raise DictationError("no_speech")
    return Recording(data, container.content_type, container.extension,
                     seconds.quantize(Decimal("0.001"), rounding=ROUND_CEILING))
