"""Транскрипция видео через GigaAM-v3 + диаризация pyannote.

Архитектура (надёжный порядок: diarize-then-ASR):
  1. ffmpeg → mono 16kHz wav
  2. загрузка моделей (GigaAM + pyannote)
  3. диаризация всего аудио → список turns [(start, end, speaker), ...]
  4. ASR прогоняется на каждом turn-е отдельно (батчами)
  5. запись .txt и .srt — каждый блок физически принадлежит одному спикеру

API:
    transcribe(video, *, out_dir=None, speakers=None, on_phase=..., on_progress=..., is_cancelled=...)
        -> (txt_path, srt_path, meta)
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple


PHASES_DIARIZE = ["Извлекаю аудио", "Гружу модели", "Разделяю спикеров", "Распознаю речь", "Сохраняю результат"]
PHASES_NO_DIARIZE = ["Извлекаю аудио", "Гружу модели", "Распознаю речь", "Сохраняю результат"]
# alias для совместимости
PHASES = PHASES_DIARIZE


class Cancelled(Exception):
    pass


@dataclass
class TranscriptionMeta:
    duration_sec: float
    num_speakers: int
    num_segments: int


PhaseCb = Callable[[int, int, str], None]  # phase_num, total_phases, label
ProgressCb = Callable[[float], None]
CancelCb = Callable[[], bool]
Turn = Tuple[float, float, Optional[str]]
Block = Tuple[float, float, Optional[str], str]  # start, end, speaker (None если без диаризации), text


def _check(is_cancelled: Optional[CancelCb]) -> None:
    if is_cancelled and is_cancelled():
        raise Cancelled()


def _count_audio_streams(video: Path) -> int:
    """Сколько отдельных аудио-стримов в файле (Azayaka может писать сис.звук и мик
    как два разных stream-а — тогда дефолтный ffmpeg возьмёт только первый)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True,
    )
    return len([l for l in out.stdout.strip().splitlines() if l.strip()])


def extract_audio(video: Path, out_wav: Path) -> None:
    """Извлекает аудио в mono 16kHz wav.

    - Если в файле несколько аудио-стримов (часто бывает в записях Azayaka:
      сис.звук + микрофон отдельно) — все мерджатся через amix.
    - Применяется speechnorm для выравнивания тихой/громкой речи.
    """
    n = _count_audio_streams(video)
    # speechnorm: e=12.5 — макс. подъём дБ, l=1 чтоб корректно работать с короткими паузами
    speechnorm = "speechnorm=e=12.5:r=0.0001:l=1"

    if n > 1:
        af = f"amix=inputs={n}:duration=longest:dropout_transition=0,{speechnorm}"
        cmd = ["ffmpeg", "-y", "-i", str(video),
               "-filter_complex", f"[0:a]{af}",
               "-ac", "1", "-ar", "16000", "-vn", str(out_wav)]
    else:
        cmd = ["ffmpeg", "-y", "-i", str(video),
               "-af", speechnorm,
               "-ac", "1", "-ar", "16000", "-vn", str(out_wav)]

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        # Fallback без speechnorm если фильтр недоступен в старом ffmpeg
        if n > 1:
            cmd2 = ["ffmpeg", "-y", "-i", str(video),
                    "-filter_complex", f"[0:a]amix=inputs={n}:duration=longest",
                    "-ac", "1", "-ar", "16000", "-vn", str(out_wav)]
        else:
            cmd2 = ["ffmpeg", "-y", "-i", str(video),
                    "-ac", "1", "-ar", "16000", "-vn", str(out_wav)]
        subprocess.run(cmd2, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def fmt_ts(seconds: float, srt: bool = False) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds - h * 3600 - m * 60
    if srt:
        return f"{h:02d}:{m:02d}:{int(s):02d},{int((s - int(s)) * 1000):03d}"
    return f"{h:02d}:{m:02d}:{int(s):02d}"


def _audio_duration(wav: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(wav)],
        capture_output=True, text=True,
    )
    try:
        return float(out.stdout.strip())
    except (ValueError, AttributeError):
        return 0.0


def _diarize(wav: Path, hf_token: str, num_speakers, min_speakers, max_speakers,
             on_progress: Optional[ProgressCb], is_cancelled: Optional[CancelCb]) -> List[Turn]:
    import threading
    import time
    import math
    from pyannote.audio import Pipeline
    import torch

    pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-community-1", token=hf_token)
    if torch.backends.mps.is_available():
        pipe.to(torch.device("mps"))
    elif torch.cuda.is_available():
        pipe.to(torch.device("cuda"))

    kwargs = {}
    if num_speakers is not None:
        kwargs["num_speakers"] = num_speakers
    if min_speakers is not None:
        kwargs["min_speakers"] = min_speakers
    if max_speakers is not None:
        kwargs["max_speakers"] = max_speakers

    # Пульс прогресса во время диаризации (приближается к 0.95 асимптотически)
    diar_done = threading.Event()

    def _pulse():
        t0 = time.time()
        while not diar_done.is_set():
            elapsed = time.time() - t0
            p = (1.0 - math.exp(-elapsed / 30.0)) * 0.95
            if on_progress:
                on_progress(p)
            time.sleep(0.5)

    pulse_thread = threading.Thread(target=_pulse, daemon=True)
    if on_progress:
        pulse_thread.start()

    try:
        diar = pipe(str(wav), **kwargs)
    finally:
        diar_done.set()

    _check(is_cancelled)

    # Используем exclusive_speaker_diarization — не перекрывается, каждый момент времени
    # принадлежит ровно одному спикеру. Это безопасно: каждый turn — отдельный кусок,
    # ASR прогонится только по нему.
    annotation = (getattr(diar, "exclusive_speaker_diarization", None)
                  or getattr(diar, "speaker_diarization", None) or diar)
    turns = [(t.start, t.end, spk) for t, _, spk in annotation.itertracks(yield_label=True)]

    if on_progress:
        on_progress(1.0)
    return turns


def _transcribe_per_turn(model, wav_file: str, turns: List[Turn],
                         on_progress: Optional[ProgressCb],
                         is_cancelled: Optional[CancelCb],
                         batch_size: int = 4) -> List[Block]:
    """ASR прогоняется на каждом turn-е → блоки (start, end, speaker, text)."""
    import torch
    import torchaudio
    from torch.utils.data import DataLoader
    from gigaam.preprocess import SAMPLE_RATE
    from gigaam.model import AudioDataset

    if not turns:
        return []

    # Загружаем аудио целиком, дальше нарезаем тензором — без I/O на каждый turn
    audio, sr = torchaudio.load(wav_file)
    audio = audio.mean(dim=0) if audio.ndim > 1 else audio
    if sr != SAMPLE_RATE:
        audio = torchaudio.functional.resample(audio, sr, SAMPLE_RATE)

    # Слишком короткие кусочки (<200мс) пропускать смысла нет — модель может вернуть пусто.
    # Но мы их сохраняем как пустой текст для целостности тайминга, либо просто скипаем.
    MIN_DUR = 0.2

    segments = []
    valid_turns = []
    for s, e, spk in turns:
        if e - s < MIN_DUR:
            continue
        s_idx = max(0, int(s * SAMPLE_RATE))
        e_idx = min(len(audio), int(e * SAMPLE_RATE))
        chunk = audio[s_idx:e_idx]
        if chunk.numel() == 0:
            continue
        segments.append(chunk)
        valid_turns.append((s, e, spk))

    if not segments:
        return []

    ds = AudioDataset(segments, tokenizer=None)
    dl = DataLoader(ds, batch_size=batch_size, shuffle=False, collate_fn=AudioDataset.collate)

    blocks: List[Block] = []
    idx = 0
    total = len(valid_turns)

    with torch.inference_mode():
        for wav_pad, wav_lens in dl:
            _check(is_cancelled)
            if on_progress:
                on_progress(idx / total)
            wav_pad = wav_pad.to(model._device).to(model._dtype)
            wav_lens = wav_lens.to(model._device)
            encoded, encoded_len = model.forward(wav_pad, wav_lens)
            for text, _ in model._decode(encoded, encoded_len, wav_lens, False):
                start, end, spk = valid_turns[idx]
                idx += 1
                if text and text.strip():
                    blocks.append((start, end, spk, text.strip()))
            if on_progress:
                on_progress(idx / total)
    return blocks


def _merge_consecutive(blocks: List[Block]) -> List[Block]:
    """Склеиваем подряд идущие блоки одного спикера. Когда speaker=None — НЕ склеиваем,
    чтобы в выводе без диаризации тайминги оставались более гранулярными."""
    if not blocks:
        return []
    merged: List[Block] = []
    cur = list(blocks[0])
    for s, e, spk, text in blocks[1:]:
        if spk is not None and spk == cur[2]:
            cur[1] = e
            cur[3] = (cur[3] + " " + text).strip()
        else:
            merged.append(tuple(cur))  # type: ignore
            cur = [s, e, spk, text]
    merged.append(tuple(cur))  # type: ignore
    return merged


def _vad_turns(wav_file: str, model) -> List[Turn]:
    """Чанки от VAD для случая «без диаризации» — речь разрезана на сегменты, спикер None."""
    from gigaam.vad_utils import segment_audio_file
    from gigaam.preprocess import SAMPLE_RATE
    _, boundaries = segment_audio_file(wav_file, SAMPLE_RATE, device=model._device)
    return [(s, e, None) for (s, e) in boundaries]


def transcribe(
    video: Path,
    *,
    out_dir: Optional[Path] = None,
    model_name: str = "v3_ctc",
    speakers: Optional[int] = None,
    min_speakers: Optional[int] = None,
    max_speakers: Optional[int] = None,
    diarize: bool = True,
    hf_token: Optional[str] = None,
    on_phase: Optional[PhaseCb] = None,
    on_progress: Optional[ProgressCb] = None,
    is_cancelled: Optional[CancelCb] = None,
) -> tuple[Path, Path, TranscriptionMeta]:
    video = Path(video).resolve()
    if not video.exists():
        raise FileNotFoundError(video)

    hf_token = hf_token or os.environ.get("HF_TOKEN")
    if diarize and not hf_token:
        raise RuntimeError("HF_TOKEN не задан (нужен для диаризации)")

    if out_dir is not None:
        out_dir = Path(out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        out_base = out_dir / video.stem
    else:
        out_base = video.with_suffix("")

    labels = PHASES_DIARIZE if diarize else PHASES_NO_DIARIZE
    total_phases = len(labels)

    def phase(n: int) -> None:
        if on_phase:
            on_phase(n, total_phases, labels[n - 1])
        if on_progress:
            on_progress(0.0)

    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "audio.wav"

        phase(1)
        extract_audio(video, wav)
        duration = _audio_duration(wav)
        _check(is_cancelled)

        phase(2)
        import gigaam
        model = gigaam.load_model(model_name)
        _check(is_cancelled)

        if diarize:
            phase(3)  # Разделяю спикеров
            turns = _diarize(wav, hf_token, speakers, min_speakers, max_speakers,
                             on_progress, is_cancelled)
            phase(4)  # Распознаю речь
            blocks = _transcribe_per_turn(model, str(wav), turns, on_progress, is_cancelled)
        else:
            phase(3)  # Распознаю речь (без диаризации)
            turns = _vad_turns(str(wav), model)
            blocks = _transcribe_per_turn(model, str(wav), turns, on_progress, is_cancelled)

    phase(total_phases)  # Сохраняю результат

    blocks = _merge_consecutive(blocks)

    speaker_map: dict[str, str] = {}

    def label(s: Optional[str]) -> str:
        if s is None:
            return ""
        if s not in speaker_map:
            speaker_map[s] = f"Speaker {len(speaker_map) + 1}"
        return speaker_map[s]

    txt_path = Path(f"{out_base}.txt")
    srt_path = Path(f"{out_base}.srt")

    with txt_path.open("w", encoding="utf-8") as ftxt, srt_path.open("w", encoding="utf-8") as fsrt:
        for i, (start, end, spk, text) in enumerate(blocks, 1):
            spk_label = label(spk) if diarize else ""
            if spk_label:
                ftxt.write(f"[{fmt_ts(start)}] {spk_label}:\n  {text}\n\n")
                fsrt.write(f"{i}\n{fmt_ts(start, True)} --> {fmt_ts(end, True)}\n{spk_label}: {text}\n\n")
            else:
                ftxt.write(f"[{fmt_ts(start)}] {text}\n")
                fsrt.write(f"{i}\n{fmt_ts(start, True)} --> {fmt_ts(end, True)}\n{text}\n\n")

    if on_progress:
        on_progress(1.0)

    meta = TranscriptionMeta(
        duration_sec=duration,
        num_speakers=len(speaker_map) if diarize else 0,
        num_segments=len(blocks),
    )
    return txt_path, srt_path, meta
