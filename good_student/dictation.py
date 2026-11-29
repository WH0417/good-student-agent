"""Short microphone dictation using a locally prepared Whisper model."""

from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import sys
from threading import Lock

from .storage import DataError


MAX_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 30
SAMPLE_RATE = 16_000
_engine_lock = Lock()


def _container(data):
    if data.startswith(b'\x1a\x45\xdf\xa3'):
        return 'matroska'
    if data.startswith(b'OggS'):
        return 'ogg'
    if data[4:8] == b'ftyp':
        return 'mov'
    if data.startswith(b'RIFF') and data[8:12] == b'WAVE':
        return 'wav'
    raise DataError('无法读取录音格式，请重新录音。')


def _decode(data):
    import av
    import numpy as np

    name = _container(data)
    resampler = av.AudioResampler(format='flt', layout='mono', rate=SAMPLE_RATE)
    samples = []
    count = 0
    try:
        with av.open(BytesIO(data), format=name, options={'enable_drefs': '0'}) as container:
            if not container.streams.audio:
                raise DataError('该录音没有音轨。')
            for frame in container.decode(audio=0):
                for part in resampler.resample(frame):
                    count += part.samples
                    if count > (MAX_SECONDS + 1) * SAMPLE_RATE:
                        raise DataError('单次听写最多30秒，请分段录音。')
                    samples.append(part.to_ndarray().reshape(-1))
    except (av.error.FFmpegError, OSError, ValueError) as exc:
        if isinstance(exc, DataError):
            raise
        raise DataError('无法解码这段录音，请重新录音。') from exc
    if count < SAMPLE_RATE // 5:
        raise DataError('没有录到足够的语音。')
    return np.concatenate(samples)


@lru_cache(maxsize=1)
def _model(path):
    from faster_whisper import WhisperModel

    return WhisperModel(path, device='cpu', compute_type='int8', local_files_only=True)


def transcribe_dictation(data):
    if not data or len(data) > MAX_BYTES:
        raise DataError('录音为空或体积过大。')
    model = Path(os.environ.get('GOOD_STUDENT_DICTATION_MODEL') or
                 Path(sys.prefix) / 'models/asr/dictation-base')
    if not all((model / name).is_file() for name in ('model.bin', 'config.json', 'tokenizer.json')):
        raise DataError('本地听写模型尚未安装。')
    if not _engine_lock.acquire(blocking=False):
        raise DataError('另一段录音正在识别，请稍后重试。')
    try:
        waveform = _decode(data)
        segments, _ = _model(str(model)).transcribe(
            waveform, language='zh', beam_size=1, vad_filter=True, initial_prompt='以下是简体中文听写。',
            condition_on_previous_text=False,
        )
        text = ''.join(segment.text.strip() for segment in segments).strip()
    except ImportError as exc:
        raise DataError('本地听写组件尚未安装。') from exc
    except (OSError, RuntimeError) as exc:
        raise DataError('本地听写失败，请重试。') from exc
    finally:
        _engine_lock.release()
    if not text:
        raise DataError('没有识别到语音，请再试一次。')
    return text
