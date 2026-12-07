"""用 Python 标准库合成“样声” WAV，并提供凭实际文件复核的摘要。

这里没有 TTS、没有外部音频素材：每个字被合成为一段带谐波包络的
音节样音，段首有两声音标，整体是可播放的 16-bit 单声道 PCM WAV。
因此演练中的“一段声音”是磁盘上真实存在、可被 ``wave`` 解析、
可按字节/PCM 摘要核对的文件，而不是内存里的占位字符串。

合成参数由 ``(sample_id, segment_id, segment_text)`` 的摘要确定性派生，
同一指定小段多次合成得到字节一致的样声。
"""

from __future__ import annotations

import hashlib
import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

SAMPLE_RATE = 22050
SAMPLE_WIDTH = 2  # 16-bit
CHANNELS = 1

SYNTHETIC_NOTICE = (
    "FICTIONAL_SYNTHETIC_READING_SAMPLE：标准库确定性合成的样声，"
    "非真实人声、非真实出版物录音"
)

_PUNCTUATION = set("，。；、：？！,.;:?!（）()《》“”\"'…—·")


class DeterministicRng:
    """由种子摘要驱动的 64 位 xorshift，保证合成结果可复现。"""

    def __init__(self, seed: bytes) -> None:
        state = int.from_bytes(hashlib.sha256(seed).digest()[:16], "big")
        self._state = state or 1

    def next_u64(self) -> int:
        x = self._state
        x ^= (x << 13) & 0xFFFFFFFFFFFFFFFF
        x ^= x >> 7
        x ^= (x << 17) & 0xFFFFFFFFFFFFFFFF
        self._state = x & 0xFFFFFFFFFFFFFFFF
        return self._state

    def unit(self) -> float:
        return self.next_u64() / 0xFFFFFFFFFFFFFFFF


@dataclass(frozen=True)
class AudioFileInfo:
    path: Path
    audio_sha256: str
    pcm_sha256: str
    frames: int
    sample_rate: int
    channels: int
    sample_width: int
    duration_seconds: float

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "audio_sha256": self.audio_sha256,
            "pcm_sha256": self.pcm_sha256,
            "frames": self.frames,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "sample_width": self.sample_width,
            "duration_seconds": round(self.duration_seconds, 3),
        }


def _silence(seconds: float, sample_rate: int) -> list[float]:
    return [0.0] * max(1, int(seconds * sample_rate))


def _tone(frequency: float, seconds: float, sample_rate: int, amplitude: float) -> list[float]:
    count = max(1, int(seconds * sample_rate))
    out: list[float] = []
    for i in range(count):
        t = i / sample_rate
        # 首尾各 12ms 淡入淡出，避免爆音。
        fade_in = min(1.0, i / (0.012 * sample_rate))
        fade_out = min(1.0, (count - i) / (0.012 * sample_rate))
        envelope = min(fade_in, fade_out)
        out.append(amplitude * envelope * math.sin(2.0 * math.pi * frequency * t))
    return out


def _syllable(f0: float, seconds: float, sample_rate: int, rng: DeterministicRng) -> list[float]:
    """一个汉字的“朗读样音”：基频加二、三次谐波与轻微颤音。"""

    count = max(1, int(seconds * sample_rate))
    vibrato_rate = 4.0 + rng.unit() * 2.0
    out: list[float] = []
    for i in range(count):
        u = i / count
        t = i / sample_rate
        envelope = math.sin(math.pi * min(1.0, max(0.0, u))) ** 0.7
        f = f0 * (1.0 + 0.012 * math.sin(2.0 * math.pi * vibrato_rate * t))
        wave_value = (
            0.62 * math.sin(2.0 * math.pi * f * t)
            + 0.26 * math.sin(2.0 * math.pi * 2.0 * f * t)
            + 0.10 * math.sin(2.0 * math.pi * 3.0 * f * t)
        )
        out.append(0.34 * envelope * wave_value)
    return out


def build_pcm_samples(
    *,
    sample_id: str,
    segment_id: str,
    segment_text: str,
    sample_rate: int = SAMPLE_RATE,
) -> list[float]:
    seed = f"{sample_id}\0{segment_id}\0{segment_text}".encode("utf-8")
    rng = DeterministicRng(seed)

    samples: list[float] = []
    # 段首合成标记音：两声短标，便于把“样声文件”与普通文本区分开。
    samples.extend(_tone(880.0, 0.12, sample_rate, amplitude=0.18))
    samples.extend(_silence(0.05, sample_rate))
    samples.extend(_tone(660.0, 0.12, sample_rate, amplitude=0.18))
    samples.extend(_silence(0.08, sample_rate))

    for char in segment_text:
        if char in _PUNCTUATION or char.isspace():
            samples.extend(_silence(0.09 + rng.unit() * 0.06, sample_rate))
            continue
        # 音高随字码与确定性随机轻微起伏，模拟朗读语调，不承载真实语音。
        f0 = 158.0 + (ord(char) % 10) * 9.0 + rng.unit() * 26.0
        duration = 0.15 + rng.unit() * 0.10
        samples.extend(_syllable(f0, duration, sample_rate, rng))
        samples.extend(_silence(0.03 + rng.unit() * 0.04, sample_rate))

    return samples


def _encode_pcm(samples: Iterable[float]) -> bytes:
    pcm = bytearray()
    for sample in samples:
        clipped = max(-1.0, min(1.0, sample))
        pcm += struct.pack("<h", int(clipped * 32767.0))
    return bytes(pcm)


def synthesize_reading_wav(
    path: str | Path,
    *,
    sample_id: str,
    segment_id: str,
    segment_text: str,
    sample_rate: int = SAMPLE_RATE,
) -> AudioFileInfo:
    """把指定小段文本合成为真实 WAV 文件并返回实际文件摘要。"""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    samples = build_pcm_samples(
        sample_id=sample_id,
        segment_id=segment_id,
        segment_text=segment_text,
        sample_rate=sample_rate,
    )
    pcm = _encode_pcm(samples)

    with wave.open(str(target), "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)

    file_bytes = target.read_bytes()
    return AudioFileInfo(
        path=target,
        audio_sha256=hashlib.sha256(file_bytes).hexdigest(),
        pcm_sha256=hashlib.sha256(pcm).hexdigest(),
        frames=len(samples),
        sample_rate=sample_rate,
        channels=CHANNELS,
        sample_width=SAMPLE_WIDTH,
        duration_seconds=len(samples) / sample_rate,
    )


def inspect_wav(path: str | Path) -> AudioFileInfo:
    """从磁盘上的实际 WAV 重新解析并计算摘要（交付侧复验用）。"""

    target = Path(path)
    file_bytes = target.read_bytes()
    with wave.open(str(target), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_width = wav_file.getsampwidth()
        sample_rate = wav_file.getframerate()
        frames = wav_file.getnframes()
        pcm = wav_file.readframes(frames)

    return AudioFileInfo(
        path=target,
        audio_sha256=hashlib.sha256(file_bytes).hexdigest(),
        pcm_sha256=hashlib.sha256(pcm).hexdigest(),
        frames=frames,
        sample_rate=sample_rate,
        channels=channels,
        sample_width=sample_width,
        duration_seconds=frames / sample_rate,
    )
