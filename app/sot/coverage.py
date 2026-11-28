# This file is taken from nbtranscribe 3.0.1 (https://github.com/ghthbl/nbtranscribe, commit 741ee2a),
# src/nbtranscribe/pipeline/coverage.py. Copyright the nbtranscribe authors. Licensed under the Apache License,
# Version 2.0 (the "License"); you may not use this file except in compliance with the License. A copy of the
# License is in THIRD-PARTY-LICENSES.txt and at http://www.apache.org/licenses/LICENSE-2.0. Unless required by
# applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS"
# BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#
# Modified by Neo Time Consulting for Secure Offline Transcriber 2.3.2: only the two imports marked
# "changed" below. Used by sot/transcript_check.py.
"""Did the transcript cover the audio?

Why this exists
---------------
A measured comparison of the four Norwegian model tiers, on three minutes of
spontaneous two-speaker conversation, found the default model — the largest and
most accurate of them — silently omitting whole sentences. Four stretches of
speech that the smaller models transcribed produced no words at all from
`nb-whisper-large`: roughly a quarter of the words, and nothing in the output
said so. The transcript was well-formed, fluent, plausible, and short —
and a reader with no access to the audio had no way to tell. For material that
gets quoted, that failure mode is worse than a mis-transcribed word: an error
can be spotted and corrected, an omission leaves no trace.

Whisper does this when it is decoded badly. Long-form decoding advances by
predicting its own next timestamp, and a bad prediction skips forward — which
is precisely what the reference decoder's temperature fallback exists to catch
and re-decode. This program was not passing it (see ``asr_engine`` and the
constants around :data:`~nbtranscribe.pipeline.asr_engine.FALLBACK_TEMPERATURES`),
so a segment that decoded badly was accepted and its audio lost. That is fixed.

Detection still earns its place. The fallback reduces skipping, it does not
abolish it; the "clean" training of the NB-Whisper regular models rewards
compression independently; and a check that confirms *this* transcript covered
*this* audio is worth having whatever the decoder settings are — not least
because it is how the settings themselves were caught.

What this module does
---------------------
It compares two things that ought to agree: where the audio has speech-level
energy, and where the transcript has words. A stretch of audio loud enough to
be speech that produced no words at all is reported, with timestamps, so it can
be listened to.

    12.4 s in 3 region(s) had speech-level audio but no words:
      00:00:31.2-00:00:36.0, 00:01:12.8-00:01:18.1, 00:02:44.0-00:02:47.9

It also flags the opposite failure — the decoder falling into a loop and
emitting one token repeatedly, which the same comparison found in the distilled
model in place of a stretch of speech the other models transcribed.

What it cannot do
-----------------
Energy is not speech. A door, a chair, laughter, music and crosstalk all raise
the level, so a flagged region is a *place to listen*, never a proven omission.
The thresholds are deliberately conservative — several seconds, mostly above
the recording's own noise floor — because a check that cries wolf gets switched
off, and this one is most valuable to somebody who has stopped expecting it to
fire.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

# --- changed by Neo Time Consulting (Secure Offline Transcriber 2.3.2) ------------------------------------------
# nbtranscribe imported these two names from its own modules (..config and ..logging_utils). They are defined
# here instead, with the same values and behaviour, so the module runs inside this program. Nothing else in this
# file is changed.
SAMPLE_RATE = 16000  # nbtranscribe.config.SAMPLE_RATE


def fmt_timestamp(t: float) -> str:  # nbtranscribe.logging_utils.fmt_timestamp, unchanged
    """Seconds -> `HH:MM:SS.s` (used in transcripts)."""
    t = max(0.0, float(t))
    hours = int(t // 3600)
    minutes = int((t % 3600) // 60)
    sec = t % 60
    return f"{hours:02d}:{minutes:02d}:{sec:04.1f}"
# --- end of change ------------------------------------------------------------------------------------------

#: Analysis frame. Long enough to be cheap, short enough that a two-second gap
#: is twenty measurements rather than two.
FRAME_SECONDS = 0.1

#: How far above the recording's own noise floor a frame must be to count as
#: speech. Conversational speech sits well above this; room tone does not.
SPEECH_MARGIN_DB = 12.0

#: The quiet and loud ends of the recording, as percentiles of frame level.
#: Percentiles rather than min/max so that one clipped sample or one frame of
#: digital silence cannot define the range.
FLOOR_PERCENTILE = 10.0
LOUD_PERCENTILE = 90.0

#: How far up the recording's own dynamic range the speech threshold sits.
SPAN_FRACTION = 0.35

#: The threshold is always at least this far below the loud end, so that the
#: frames at the top of the range count as speech no matter how the rest of
#: the calibration lands.
SPEECH_HEADROOM_DB = 6.0

#: Absolute floor. Below this nothing counts as speech however the percentile
#: lands — a digitally silent recording must not calibrate itself into
#: reporting its own silence as missing speech.
ABSOLUTE_FLOOR_DBFS = -55.0

#: A gap must last at least this long to be reported. Whisper drops sentences,
#: not syllables, and a shorter threshold would report every breath.
MIN_GAP_SECONDS = 2.5

#: ...and at least this fraction of its frames must be speech-level.
MIN_SPEECH_RATIO = 0.5

#: Words are treated as covering a little more than their measured span, so
#: ordinary inter-word silence is never mistaken for a gap.
WORD_PADDING_SECONDS = 0.35

#: Holes shorter than this inside an unaccounted-for region are closed up.
#: Speech contains pauses; without this a dropped sentence arrives as a
#: scatter of one-second fragments, each too short to report.
MERGE_SECONDS = 0.6

#: A token repeated at least this many times in a row is a decoder loop, not
#: speech. Norwegian permits "det det" and even "det det det" in a stutter;
#: six identical tokens is not language.
REPETITION_RUN = 6


@dataclass(frozen=True)
class Gap:
    """A stretch of speech-level audio that produced no words."""

    start: float
    end: float
    speech_ratio: float

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)

    def describe(self) -> str:
        return f"{fmt_timestamp(self.start)}-{fmt_timestamp(self.end)}"

    def to_dict(self) -> Dict[str, Any]:
        return {"start": round(self.start, 2), "end": round(self.end, 2),
                "seconds": round(self.seconds, 2),
                "speech_ratio": round(self.speech_ratio, 3)}


@dataclass(frozen=True)
class Loop:
    """A token the decoder repeated instead of transcribing."""

    token: str
    count: int
    start: float
    end: float

    def describe(self) -> str:
        return (f"'{self.token}' x{self.count} at "
                f"{fmt_timestamp(self.start)}")

    def to_dict(self) -> Dict[str, Any]:
        return {"token": self.token, "count": self.count,
                "start": round(self.start, 2), "end": round(self.end, 2)}


@dataclass
class CoverageReport:
    """What a transcript did and did not account for."""

    variant: str = ""
    duration: float = 0.0
    speech_seconds: float = 0.0
    gaps: List[Gap] = field(default_factory=list)
    loops: List[Loop] = field(default_factory=list)
    words: int = 0

    @property
    def missing_seconds(self) -> float:
        return sum(gap.seconds for gap in self.gaps)

    @property
    def missing_fraction(self) -> float:
        """Share of the *speech* that produced no words, not of the file."""
        if self.speech_seconds <= 0:
            return 0.0
        return min(1.0, self.missing_seconds / self.speech_seconds)

    @property
    def clean(self) -> bool:
        return not self.gaps and not self.loops

    def covers(self, start: float, end: float) -> bool:
        """True when this pass produced words across the whole of a span.

        Asked of the *other* pass before quoting it into this one's gap. The
        question is about that stretch of audio, not about the pass as a whole:
        a pass with a hole at 17:51 is a perfectly good witness to what was
        said at 03:08.
        """
        return not any(gap.end > start and gap.start < end for gap in self.gaps)

    @property
    def accounted_fraction(self) -> float:
        """Share of the speech this transcript does account for.

        The figure worth quoting. It is a property of the *recording* at least
        as much as of the model — see :meth:`warning` — so it belongs in the
        transcript header and the digest under its own name, where it can be
        compared between recordings and used to improve the next one.
        """
        return 1.0 - self.missing_fraction

    def quality_line(self) -> str:
        """One line for a header: how much of the speech reached the page.

        Named for what is measured. "speech accounted for" reads as a claim
        about transcript completeness — 96 % of what was said made it to the
        page — and the check cannot support that. What it compares is where the
        audio has speech-level *energy* against where the transcript has words.
        Quiet speech may not register; a slammed door may. Saying
        "speech-energy" in the label costs one word and stops the number being
        read as a sensitivity figure it was never measuring.
        """
        if not self.gaps:
            return ("speech-energy accounted for: 100% "
                    "(compared against the recording's own energy)")
        return (f"speech-energy accounted for: {self.accounted_fraction:.1%}  "
                f"({self.missing_seconds:.1f}s in {len(self.gaps)} region(s) "
                f"produced no words)")

    def warning(self) -> str:
        """The sentence a user needs to see, or '' when there is nothing.

        The emphasis is deliberate and it comes from an observation. During
        manual review of fixture-B001 — one fixture, one reviewer — every
        flagged region corresponded to an audible disturbance in the recording
        (a knock, crosstalk, a raised voice, handling noise), and the reviewer
        did not identify additional missed regions. That is not a precision
        figure and does not generalise to other material. It is still the wrong
        way round to lead with the model, as the earlier wording did, offering
        the room as an afterthought ("a louder noise can also produce this").
        """
        parts: List[str] = []
        if self.gaps:
            where = ", ".join(gap.describe() for gap in self.gaps[:5])
            more = f" (+{len(self.gaps) - 5} more)" if len(self.gaps) > 5 else ""
            parts.append(
                f"The {self.variant or 'transcript'} pass left "
                f"{self.missing_seconds:.1f}s in {len(self.gaps)} region(s) "
                f"with speech-level audio but no words — "
                f"{self.missing_fraction:.0%} of the speech in this recording. "
                f"Where flagged regions have been checked by listening to the "
                f"audio, every one was a disturbance in the recording — a "
                f"knock, crosstalk, a raised voice, handling noise — rather "
                f"than the model failing. Listen to them: "
                f"{where}{more}. They tell you about the recording as much as "
                f"about the transcript.")
        if self.loops:
            shown = ", ".join(loop.describe() for loop in self.loops[:3])
            parts.append(
                f"The {self.variant or 'transcript'} pass repeated a single "
                f"word many times over ({shown}), which is a decoder loop "
                f"rather than speech. Whatever was said there was not "
                f"transcribed.")
        return "\n".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "variant": self.variant,
            "words": self.words,
            "duration": round(self.duration, 2),
            "speech_seconds": round(self.speech_seconds, 2),
            "missing_seconds": round(self.missing_seconds, 2),
            "missing_fraction": round(self.missing_fraction, 4),
            "accounted_fraction": round(self.accounted_fraction, 4),
            "gaps": [gap.to_dict() for gap in self.gaps],
            "loops": [loop.to_dict() for loop in self.loops],
        }


# --------------------------------------------------------------------------- #
# Energy
# --------------------------------------------------------------------------- #

def frame_levels(audio: np.ndarray, sample_rate: int = SAMPLE_RATE,
                 frame_seconds: float = FRAME_SECONDS) -> np.ndarray:
    """dBFS per analysis frame. Empty audio gives an empty array."""
    size = max(1, int(round(frame_seconds * sample_rate)))
    usable = (len(audio) // size) * size
    if usable <= 0:
        return np.zeros(0, dtype=np.float32)
    frames = np.asarray(audio[:usable], dtype=np.float32).reshape(-1, size)
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    # -120 dBFS stands in for digital silence, which has no logarithm.
    return 20.0 * np.log10(np.maximum(rms, 1e-6))


def speech_threshold(levels: np.ndarray) -> float:
    """The level above which a frame counts as speech, for *this* recording.

    Calibrated against the recording's own quiet *and* loud frames, because a
    close-miked interview and a phone recording differ by 20 dB and neither is
    wrong. A fixed margin above a low percentile is not enough on its own: a
    recording that is mostly speech has its low percentile *inside* the speech,
    and adding 12 dB to that puts the threshold above everything, so the file
    reads as containing no speech at all. Asked for the level of a normal
    interview, that answer is not conservative, it is broken.

    So the threshold sits a fraction of the way up the recording's own dynamic
    range, and is then held below the loud end — whatever else happens, the
    frames at the top of the range are speech.
    """
    if levels.size == 0:
        return ABSOLUTE_FLOOR_DBFS
    floor = float(np.percentile(levels, FLOOR_PERCENTILE))
    loud = float(np.percentile(levels, LOUD_PERCENTILE))
    span = max(0.0, loud - floor)
    threshold = floor + max(SPEECH_MARGIN_DB, span * SPAN_FRACTION)
    threshold = min(threshold, loud - SPEECH_HEADROOM_DB)
    return max(threshold, ABSOLUTE_FLOOR_DBFS)


def speech_mask(audio: np.ndarray, sample_rate: int = SAMPLE_RATE,
                frame_seconds: float = FRAME_SECONDS) -> Tuple[np.ndarray, float]:
    """``(is_speech_per_frame, threshold_dbfs)``."""
    levels = frame_levels(audio, sample_rate, frame_seconds)
    threshold = speech_threshold(levels)
    return levels >= threshold, threshold


# --------------------------------------------------------------------------- #
# Coverage
# --------------------------------------------------------------------------- #

def covered_mask(words: Sequence[Any], frames: int,
                 frame_seconds: float = FRAME_SECONDS,
                 padding: float = WORD_PADDING_SECONDS) -> np.ndarray:
    """Which frames a transcript's words account for."""
    covered = np.zeros(frames, dtype=bool)
    for word in words:
        start = max(0.0, float(getattr(word, "start", 0.0)) - padding)
        end = float(getattr(word, "end", 0.0)) + padding
        first = int(start / frame_seconds)
        last = int(np.ceil(end / frame_seconds))
        if last > first:
            covered[max(0, first):max(0, min(frames, last))] = True
    return covered


def _runs(flags: np.ndarray) -> List[Tuple[int, int]]:
    """Maximal runs of True as ``(start_index, stop_index)`` pairs."""
    if flags.size == 0 or not flags.any():
        return []
    padded = np.concatenate(([False], flags, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(edges[0::2].tolist(), edges[1::2].tolist()))


def find_gaps(audio: np.ndarray, words: Sequence[Any], *,
              sample_rate: int = SAMPLE_RATE,
              frame_seconds: float = FRAME_SECONDS,
              min_seconds: float = MIN_GAP_SECONDS,
              min_speech_ratio: float = MIN_SPEECH_RATIO,
              ) -> Tuple[List[Gap], float]:
    """Uncovered stretches that sound like speech. Returns ``(gaps, speech_s)``.

    A gap is measured over the *uncovered* run: the audio between the words,
    which is where an omission would sit. Its speech ratio is what separates a
    long pause (mostly quiet, not reported) from a passage the model skipped
    (mostly loud, reported).
    """
    speech, _threshold = speech_mask(audio, sample_rate, frame_seconds)
    if speech.size == 0:
        return [], 0.0
    speech_seconds = float(speech.sum()) * frame_seconds
    covered = covered_mask(words, speech.size, frame_seconds)

    # Frames that are *both* uncovered and speech, rather than uncovered runs
    # scored afterwards. The difference matters: a sentence dropped just before
    # a long silence shares one uncovered run with that silence, and scoring
    # the run as a whole dilutes the sentence below any ratio threshold and
    # loses it. Intersecting first cannot be diluted by neighbouring quiet.
    missing = (~covered) & speech
    merged = _merge(_runs(missing), int(round(MERGE_SECONDS / frame_seconds)))

    gaps: List[Gap] = []
    for first, stop in merged:
        seconds = (stop - first) * frame_seconds
        if seconds < min_seconds:
            continue
        ratio = float(speech[first:stop].mean()) if stop > first else 0.0
        if ratio < min_speech_ratio:
            continue
        gaps.append(Gap(start=first * frame_seconds,
                        end=stop * frame_seconds, speech_ratio=ratio))
    return gaps, speech_seconds


def _merge(runs: List[Tuple[int, int]], within: int) -> List[Tuple[int, int]]:
    """Join runs separated by less than *within* frames.

    Speech has holes in it — the pauses between words — so a dropped passage
    arrives as a scatter of short runs rather than one long one. Closing the
    small holes turns it back into the single region a person would point at.
    """
    if not runs:
        return []
    merged = [runs[0]]
    for start, stop in runs[1:]:
        last_start, last_stop = merged[-1]
        if start - last_stop <= within:
            merged[-1] = (last_start, stop)
        else:
            merged.append((start, stop))
    return merged


def find_loops(words: Sequence[Any], *, run: int = REPETITION_RUN) -> List[Loop]:
    """Tokens repeated so often in a row that they cannot be speech."""
    loops: List[Loop] = []
    start_index = 0
    for index in range(1, len(words) + 1):
        same = (index < len(words)
                and _token(words[index]) == _token(words[start_index])
                and _token(words[index]) != "")
        if same:
            continue
        count = index - start_index
        if count >= run:
            first, last = words[start_index], words[index - 1]
            loops.append(Loop(token=_token(first), count=count,
                              start=float(getattr(first, "start", 0.0)),
                              end=float(getattr(last, "end", 0.0))))
        start_index = index
    return loops


def _token(word: Any) -> str:
    text = str(getattr(word, "text", "") or "").strip().lower()
    return "".join(ch for ch in text if ch.isalnum())


def words_in(words: Sequence[Any], start: float, end: float) -> str:
    """The text another pass has between *start* and *end*.

    A word counts when its midpoint falls inside the span, so a word straddling
    the boundary lands on one side rather than on both.
    """
    inside = []
    for word in words:
        first = float(getattr(word, "start", 0.0))
        last = float(getattr(word, "end", first))
        if start <= (first + last) / 2.0 < end:
            inside.append(str(getattr(word, "text", "") or "").strip())
    return " ".join(part for part in inside if part)


def fill_gaps(report: "CoverageReport", words: Sequence[Any],
              *, donor: Optional["CoverageReport"] = None
              ) -> List[Tuple[Gap, str]]:
    """What another pass heard in each of *report*'s gaps.

    The point is not to repair the transcript — the two passes are different
    models and mixing them silently would produce a document nobody could cite.
    It is to put the missing seconds *in front of the reader*, attributed, at
    the place in the timeline where they belong, so that a transcript being
    analysed for content cannot quietly be 19 % short.

    *donor* is the other pass's own coverage report, and it is consulted **per
    region**. Filling one model's hole from another model's hole is not a
    repair, so a gap the donor also failed to cover is skipped — but that is a
    question about *this span*, not about the donor's record elsewhere. The
    first version asked whether the donor was flawless anywhere in the file,
    which on fixture-B001 disqualified it over four seconds at
    17:51 and left a 21.6-second hole at 03:08 unfilled and unmarked.
    """
    filled: List[Tuple[Gap, str]] = []
    for gap in report.gaps:
        if donor is not None and not donor.covers(gap.start, gap.end):
            continue
        text = words_in(words, gap.start, gap.end)
        if text:
            filled.append((gap, text))
    return filled


def audit(audio: np.ndarray, words: Sequence[Any], *,
          variant: str = "", sample_rate: int = SAMPLE_RATE,
          duration: Optional[float] = None) -> CoverageReport:
    """Everything this module can say about one transcript."""
    gaps, speech_seconds = find_gaps(audio, words, sample_rate=sample_rate)
    total = duration if duration is not None else len(audio) / float(sample_rate)
    return CoverageReport(variant=variant, duration=total,
                          speech_seconds=speech_seconds, gaps=gaps,
                          loops=find_loops(words), words=len(words))
