"""Speaker separation by how each voice sounds (GM-14) - local, deterministic,
numpy only, no model and no vendor (Half Brain).

How it works, plainly:

1. **Where anyone is speaking** - short frames (25 ms every 10 ms) whose
   energy stands clearly above the recording's own background.
2. **What each stretch of voice sounds like** - over windows of 0.8 s inside
   speech: the shape of the spectrum (mel-frequency cepstral coefficients,
   their mean and spread) and the voice's pitch (autocorrelation), the two
   things that most distinguish one voice from another.
3. **Which stretches are the same voice** - k-means over those windows for
   each plausible number of voices, kept only where the grouping is clearly
   better than "one voice" (silhouette), or exactly the number the person said.
4. **Turns** - each speech frame takes its nearest window's voice, short
   flickers are smoothed away, and runs become turns.

What it cannot do, said with every result: it cannot tell who anyone is, and
when two people talk at once the louder voice gets the moment.
"""

from __future__ import annotations

import io
import math
import wave
from typing import Any

from src.providers.speakers.contract import (
    SpeakerSeparationError,
    SpeakerSeparationProvider,
    SpeakerTurn,
    SpeakerTurns,
)

RATE = 16000
FRAME = 400          # 25 ms
HOP = 160            # 10 ms
WINDOW_FRAMES = 80   # 0.8 s
WINDOW_HOP = 40      # 0.4 s
MAX_SPEAKERS = 6
SILHOUETTE_FLOOR = 0.15
# Two groups are two voices only when their average spectral shapes differ by
# far more than each varies within itself (a Fisher ratio over the mean
# cepstrum, in its own units, never rescaled): measured on real speech, two
# voices - a man and a woman, or two women - score about 2.4, one voice
# about 0.1.
VOICE_DISTINCTNESS = 0.8
MIN_TURN_SECONDS = 0.3
NOTES = ("voices are told apart by how they sound (spectral shape and pitch) - no one is identified",
         "when two people talk at once, the louder voice is given the moment")


def _np():
    import numpy as np

    return np


def decode(audio: bytes):
    """Mono float samples at 16 kHz from WAV bytes (any PCM width, any rate);
    anything else is converted through the local ffmpeg first."""
    np = _np()
    data = bytes(audio or b"")
    if data[:4] != b"RIFF":
        try:
            from src.providers.media.video import extract_audio_wav

            data = extract_audio_wav(data)
        except Exception as exc:  # noqa: BLE001 - one plain reason for any undecodable input
            raise SpeakerSeparationError(f"that is not audio this machine can read ({exc})") from exc
    try:
        with wave.open(io.BytesIO(data)) as reader:
            rate, width, channels = reader.getframerate(), reader.getsampwidth(), reader.getnchannels()
            raw = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError) as exc:
        raise SpeakerSeparationError(f"that WAV could not be read ({exc})") from exc
    if width == 1:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif width == 2:
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif width == 4:
        samples = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise SpeakerSeparationError(f"{8 * width}-bit audio is not supported")
    if channels > 1:
        samples = samples[: len(samples) // channels * channels].reshape(-1, channels).mean(axis=1)
    if rate != RATE and len(samples):
        duration = len(samples) / rate
        target = np.linspace(0, len(samples) - 1, int(duration * RATE))
        samples = np.interp(target, np.arange(len(samples)), samples)
    return samples


def _frames(samples):
    np = _np()
    count = 1 + max(0, (len(samples) - FRAME) // HOP)
    index = np.arange(FRAME)[None, :] + HOP * np.arange(count)[:, None]
    return samples[np.clip(index, 0, len(samples) - 1)]


def _mel_filters(bands: int = 40, nfft: int = 512):
    np = _np()

    def mel(f):
        return 2595 * np.log10(1 + f / 700.0)

    def hz(m):
        return 700 * (10 ** (m / 2595.0) - 1)

    points = hz(np.linspace(mel(60.0), mel(7600.0), bands + 2))
    bins = np.floor((nfft + 1) * points / RATE).astype(int)
    filters = np.zeros((bands, nfft // 2 + 1))
    for b in range(1, bands + 1):
        left, centre, right = bins[b - 1], bins[b], bins[b + 1]
        for k in range(left, centre):
            filters[b - 1, k] = (k - left) / max(1, centre - left)
        for k in range(centre, right):
            filters[b - 1, k] = (right - k) / max(1, right - centre)
    return filters


def _features(frames):
    """(MFCC c1..c19 per frame, log energy per frame, pitch Hz per frame or 0)."""
    np = _np()
    emphasised = np.concatenate([frames[:, :1], frames[:, 1:] - 0.97 * frames[:, :-1]], axis=1)
    windowed = emphasised * np.hamming(FRAME)[None, :]
    power = np.abs(np.fft.rfft(windowed, n=512, axis=1)) ** 2 / 512
    logmel = np.log(power @ _mel_filters().T + 1e-10)
    n = logmel.shape[1]
    dct = np.cos(np.pi / n * (np.arange(n)[None, :] + 0.5) * np.arange(20)[:, None])
    mfcc = logmel @ dct.T
    energy = 10 * np.log10((frames ** 2).mean(axis=1) + 1e-12)
    # Pitch by autocorrelation over each frame, 70-400 Hz.
    centred = frames - frames.mean(axis=1, keepdims=True)
    spectrum = np.fft.rfft(centred, n=1024, axis=1)
    autocorr = np.fft.irfft(np.abs(spectrum) ** 2, axis=1)[:, :FRAME]
    low, high = RATE // 400, RATE // 70
    lag = low + np.argmax(autocorr[:, low:high], axis=1)
    strength = autocorr[np.arange(len(frames)), lag] / np.maximum(autocorr[:, 0], 1e-12)
    pitch = np.where(strength > 0.35, RATE / lag, 0.0)
    return mfcc[:, 1:], energy, pitch


def _speech(energy):
    """Which frames hold speech: clearly above the background, with short
    gaps filled and isolated blips dropped."""
    np = _np()
    floor = np.percentile(energy, 15)
    peak = np.percentile(energy, 99)
    threshold = max(floor + 0.25 * (peak - floor), peak - 40.0)
    voiced = energy > threshold
    voiced = _close_runs(voiced, value=False, shorter_than=20)   # fill gaps under 0.2 s
    return _close_runs(voiced, value=True, shorter_than=12)      # drop speech under 0.12 s


def _close_runs(mask, *, value: bool, shorter_than: int):
    np = _np()
    out = mask.copy()
    start = None
    for i, v in enumerate(list(mask) + [not value]):
        if v == value and start is None:
            start = i
        elif v != value and start is not None:
            if i - start < shorter_than and start > 0 and i < len(mask):
                out[start:i] = not value
            start = None
    return out


def _kmeans(points, k: int, seed: int):
    np = _np()
    rng = np.random.default_rng(seed)
    centres = [points[rng.integers(len(points))]]
    for _ in range(1, k):
        distance = np.min([((points - c) ** 2).sum(axis=1) for c in centres], axis=0)
        total = distance.sum()
        centres.append(points[rng.choice(len(points), p=distance / total)] if total > 0 else points[rng.integers(len(points))])
    centres = np.array(centres)
    labels = np.zeros(len(points), dtype=int)
    for _ in range(50):
        distances = ((points[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2)
        new = distances.argmin(axis=1)
        if np.array_equal(new, labels) and _ > 0:
            break
        labels = new
        for c in range(k):
            members = points[labels == c]
            if len(members):
                centres[c] = members.mean(axis=0)
    inertia = float(((points - centres[labels]) ** 2).sum())
    return labels, centres, inertia


def _distinctness(timbre, labels) -> float:
    """The least distinct pair of groups: mean over cepstral dimensions of
    (difference of means)^2 / (sum of variances)."""
    np = _np()
    groups = sorted(set(labels.tolist()))
    worst = float("inf")
    for i, a in enumerate(groups):
        for b in groups[i + 1:]:
            x, y = timbre[labels == a], timbre[labels == b]
            ratio = (x.mean(axis=0) - y.mean(axis=0)) ** 2 / (x.var(axis=0) + y.var(axis=0) + 1e-9)
            worst = min(worst, float(ratio.mean()))
    return worst


def _silhouette(points, labels) -> float:
    np = _np()
    groups = sorted(set(labels.tolist()))
    if len(groups) < 2:
        return -1.0
    distances = np.sqrt(((points[:, None, :] - points[None, :, :]) ** 2).sum(axis=2))
    scores = []
    for i in range(len(points)):
        own = labels == labels[i]
        if own.sum() <= 1:
            scores.append(0.0)
            continue
        a = distances[i, own].sum() / (own.sum() - 1)
        b = min(distances[i, labels == g].mean() for g in groups if g != labels[i])
        scores.append((b - a) / max(a, b, 1e-12))
    return float(np.mean(scores))


class VoiceprintSpeakerSeparation(SpeakerSeparationProvider):
    @property
    def name(self) -> str:
        return "voiceprint"

    @property
    def describes(self) -> str:
        return "voices told apart by how they sound (spectral shape and pitch) - local, no model, nobody identified"

    def separate(self, audio: bytes, *, speakers: "int | None" = None) -> SpeakerTurns:
        np = _np()
        samples = decode(audio)
        if len(samples) < RATE:
            raise SpeakerSeparationError("the recording is under a second long - too short to tell voices apart")
        frames = _frames(samples)
        mfcc, energy, pitch = _features(frames)
        speech = _speech(energy)
        if speech.sum() < 50:
            return SpeakerTurns((), self.name, ("no speech was found",))
        starts = list(range(0, max(1, len(frames) - WINDOW_FRAMES + 1), WINDOW_HOP))
        windows, centres = [], []
        for start in starts:
            inside = speech[start:start + WINDOW_FRAMES]
            if inside.mean() < 0.5:
                continue
            chosen = np.arange(start, min(len(frames), start + WINDOW_FRAMES))[inside]
            voiced_pitch = pitch[chosen][pitch[chosen] > 0]
            f0 = math.log(float(np.median(voiced_pitch))) if len(voiced_pitch) >= 5 else math.nan
            windows.append(np.concatenate([mfcc[chosen].mean(axis=0), mfcc[chosen].std(axis=0), [f0]]))
            centres.append(start + WINDOW_FRAMES / 2)
        if len(windows) < 2:
            only = SpeakerTurn(float(np.argmax(speech) * HOP / RATE), float(len(speech) * HOP / RATE), "Speaker 1")
            return SpeakerTurns((only,), self.name, NOTES + ("too little speech to compare voices",))
        data = np.array(windows)
        column = data[:, -1]
        data[:, -1] = np.where(np.isnan(column), np.nanmedian(column) if np.isfinite(column).any() else 0.0, column)
        timbre = data[:, :mfcc.shape[1]].copy()
        spread = data.std(axis=0)
        data = (data - data.mean(axis=0)) / np.where(spread > 1e-9, spread, 1.0)
        data[:, -1] *= 3.0      # pitch is one number among 39; weight it like the spectrum it competes with
        notes = list(NOTES)
        if speakers is not None and speakers >= 1:
            k = min(int(speakers), len(data))
            labels = _kmeans(data, k, 7)[0] if k > 1 else np.zeros(len(data), dtype=int)
            notes.append(f"{k} voice(s), as you said")
        else:
            best_k, best_labels, best_score = 1, np.zeros(len(data), dtype=int), SILHOUETTE_FLOOR
            sample = np.arange(len(data)) if len(data) <= 600 else np.linspace(0, len(data) - 1, 600).astype(int)
            for k in range(2, min(MAX_SPEAKERS, len(data) - 1) + 1):
                runs = [_kmeans(data, k, seed) for seed in (1, 2, 3)]
                labels = min(runs, key=lambda r: r[2])[0]
                if min(np.bincount(labels, minlength=k)) < 2 or _distinctness(timbre, labels) < VOICE_DISTINCTNESS:
                    continue
                score = _silhouette(data[sample], labels[sample])
                if score > best_score + 0.02:
                    best_k, best_labels, best_score = k, labels, score
            labels = best_labels
            notes.append(f"{best_k} voice(s) found" + (f" (separation score {best_score:.2f})" if best_k > 1 else
                                                      " - no second voice stood apart"))
        # Every speech frame takes the voice of the nearest analysed window.
        centre_array = np.array(centres)
        frame_labels = np.full(len(frames), -1)
        speech_index = np.nonzero(speech)[0]
        nearest = np.abs(speech_index[:, None] - centre_array[None, :]).argmin(axis=1)
        frame_labels[speech_index] = labels[nearest]
        turns = _turns(frame_labels)
        names: "dict[int, str]" = {}
        for _start, _end, label in turns:
            names.setdefault(label, f"Speaker {len(names) + 1}")
        return SpeakerTurns(tuple(SpeakerTurn(round(s, 2), round(e, 2), names[l]) for s, e, l in turns), self.name,
                            tuple(notes))


def _turns(frame_labels) -> "list[tuple[float, float, int]]":
    """Runs of one voice, joined across short pauses; a flicker shorter than
    MIN_TURN_SECONDS is merged into the longer turn beside it."""
    runs: "list[list]" = []
    for index, label in enumerate(frame_labels.tolist()):
        if label < 0:
            continue
        t = index * HOP / RATE
        if runs and runs[-1][2] == label and t - runs[-1][1] <= 0.6:
            runs[-1][1] = t + FRAME / RATE
        else:
            runs.append([t, t + FRAME / RATE, label])

    def rejoin(items: "list[list]") -> "list[list]":
        joined: "list[list]" = []
        for run in items:
            if joined and joined[-1][2] == run[2] and run[0] - joined[-1][1] <= 0.6:
                joined[-1][1] = max(joined[-1][1], run[1])
            else:
                joined.append(list(run))
        return joined

    while len(runs) > 1:
        short = [i for i, run in enumerate(runs) if run[1] - run[0] < MIN_TURN_SECONDS]
        if not short:
            break
        i = short[0]
        neighbours = [runs[j] for j in (i - 1, i + 1) if 0 <= j < len(runs)]
        target = max(neighbours, key=lambda run: run[1] - run[0])
        target[0], target[1] = min(target[0], runs[i][0]), max(target[1], runs[i][1])
        del runs[i]
        runs = rejoin(runs)
    return [(float(s), float(e), int(l)) for s, e, l in runs]
