import abc
import asyncio
import inspect
import io
import logging
import os
import wave

from collections.abc import Callable
from dataclasses import dataclass

__all__ = (
    "AudioSink",
    "CallbackSink",
    "VoiceData",
    "WaveSink",
)

_log = logging.getLogger(__name__)

# Keeps tasks for async callbacks alive until they finish
_callback_tasks: set[asyncio.Task] = set()


def _schedule_if_awaitable(result: object, label: str) -> None:
    """
    Run ``result`` as a task when a callback returned an awaitable.

    Lets user callbacks be ``async def``, which would otherwise be called and
    never awaited.

    Parameters
    ----------
    result
        What the callback returned.
    label
        What the callback is, for the error log.
    """
    if not inspect.isawaitable(result):
        return

    async def _run() -> None:
        try:
            await result
        except Exception:
            _log.exception(f"Error in {label}")

    task = asyncio.ensure_future(_run())
    _callback_tasks.add(task)
    task.add_done_callback(_callback_tasks.discard)


@dataclass(slots=True)
class VoiceData:
    """ Represents a single chunk of received voice audio for one speaker. """

    user: int | None
    """ The user ID this audio belongs to, or ``None`` if unknown. """

    pcm: bytes | None
    """ The decoded 48kHz 16-bit stereo PCM payload, if available. """

    opus: bytes | None
    """ The raw Opus payload, if available. """

    timestamp: int
    """ The RTP timestamp of the packet this data came from. """

    ssrc: int
    """ The RTP SSRC of the sender this data came from. """


class AudioSink(abc.ABC):
    """ Abstract base class for consumers of received voice audio. """

    def wants_opus(self) -> bool:
        """
        Whether this sink wants raw Opus payloads instead of decoded PCM.

        When ``False`` (the default) the receiver decodes packets to PCM
        before handing them to :meth:`write`.
        """
        return False

    @abc.abstractmethod
    def write(self, user: int | None, data: VoiceData) -> None:
        """
        Consume a single chunk of received voice audio.

        Parameters
        ----------
        user
            The user ID the audio belongs to, or ``None`` if unknown
        data
            The voice data container holding the PCM and/or Opus payload
        """
        raise NotImplementedError

    def cleanup(self) -> None:
        """ Finalize the sink, flushing and releasing any held resources. """
        return


class CallbackSink(AudioSink):
    """ Audio sink that forwards every received chunk to a callback. """

    def __init__(
        self,
        callback: Callable[[int | None, VoiceData], object],
        *,
        opus: bool = False
    ) -> None:
        """
        Create a sink that forwards received audio to a callback.

        Parameters
        ----------
        callback
            The callable invoked as ``callback(user, data)`` for each chunk,
            it can also be ``async def``
        opus
            Whether to request raw Opus payloads instead of decoded PCM
        """
        self.callback = callback
        self.opus = opus

    def wants_opus(self) -> bool:
        """ Whether this sink wants raw Opus payloads instead of decoded PCM. """
        return self.opus

    def write(self, user: int | None, data: VoiceData) -> None:
        """
        Forward the received audio chunk to the callback.

        Parameters
        ----------
        user
            The user ID the audio belongs to, or ``None`` if unknown
        data
            The voice data container holding the PCM and/or Opus payload
        """
        _schedule_if_awaitable(self.callback(user, data), "audio sink callback")


class WaveSink(AudioSink):
    """
    Audio sink that writes received PCM to a single 48kHz 16-bit stereo WAV file.

    Audio from all speakers is appended to the one stream in arrival order; it
    is **not** mixed. With a single speaker this produces a normal recording,
    but simultaneous speakers will have their chunks interleaved back-to-back
    and sound garbled. To handle overlapping speakers, separate the audio per
    user first (for example with a :class:`CallbackSink` that routes each
    ``user`` to its own file) and mix the results afterwards.
    """

    def __init__(self, destination: str | os.PathLike | io.IOBase) -> None:
        """
        Create a sink that writes received PCM to a WAV file.

        Parameters
        ----------
        destination
            A file path or writable binary stream to receive the WAV data
        """
        self.destination = destination
        self._file: wave.Wave_write | None = None
        self._finalized = False

    def wants_opus(self) -> bool:
        """ Whether this sink wants raw Opus payloads instead of decoded PCM. """
        return False

    def _ensure_open(self) -> wave.Wave_write:
        """ Open the wave file lazily, configuring it for 48kHz 16-bit stereo. """
        if self._finalized:
            raise RuntimeError("Cannot write to a WaveSink after it has been finalized")

        file = self._file
        if file is None:
            destination = os.fspath(self.destination) if isinstance(self.destination, os.PathLike) else self.destination
            file = wave.open(destination, "wb")  # noqa: SIM115  # ty: ignore[no-matching-overload]
            file.setnchannels(2)
            file.setsampwidth(2)
            file.setframerate(48000)
            self._file = file
        return file

    def write(self, user: int | None, data: VoiceData) -> None:  # noqa: ARG002
        """
        Append the chunk's PCM payload to the WAV file.

        Parameters
        ----------
        user
            The user ID the audio belongs to, or ``None`` if unknown (unused;
            chunks from all speakers are appended to the same WAV stream in
            arrival order, without mixing)
        data
            The voice data container holding the PCM payload
        """
        if data.pcm is None:
            return
        self._ensure_open().writeframes(data.pcm)

    def cleanup(self) -> None:
        """ Finalize the WAV file, writing headers and closing the stream. """
        if self._finalized:
            return

        self._finalized = True
        if self._file is not None:
            self._file.close()
            self._file = None
