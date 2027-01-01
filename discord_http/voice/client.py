import asyncio
import logging
import struct

from collections.abc import Callable
from typing import TYPE_CHECKING

from .connection import VoiceConnection

if TYPE_CHECKING:
    from ..channel import PartialChannel
    from ..client import Client
    from .opus import Encoder
    from .player import AudioPlayer, AudioSourceInput
    from .receiver import VoiceReceiver
    from .sinks import AudioSink

__all__ = ("VoiceClient",)

_log = logging.getLogger(__name__)


class VoiceClient:
    """ The public handle for an active voice connection in a guild. """

    def __init__(self, client: "Client", channel: "PartialChannel"):
        self.bot: "Client" = client
        """ The bot client that owns this voice client. """

        self.channel: "PartialChannel" = channel
        """ The voice channel this client is connected to. """

        if channel.guild_id is None:
            raise ValueError("Cannot create a voice client for a channel without a guild")

        self.guild_id: int = channel.guild_id
        """ The ID of the guild this voice client is in. """

        self.connection: VoiceConnection = VoiceConnection(self)
        """ The underlying voice connection state machine. """

        self._player: "AudioPlayer | None" = None
        self._encoder: "Encoder | None" = None

        # Packets dropped in a row because DAVE could not encrypt them yet
        self._held_packets: int = 0

        # Built eagerly rather than in listen(): Discord only sends SPEAKING on
        # the leading edge of speech, so a receiver created later would miss the
        # SSRC mapping for anyone already talking, and they would stay unmapped
        # until they stopped and started again. It allocates nothing until a
        # sink is attached, and unpack() returns early while sink is None.
        from .receiver import VoiceReceiver
        self._receiver: "VoiceReceiver" = VoiceReceiver(self)

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        """ The event loop the client runs on. """
        return self.bot.loop

    @property
    def user_id(self) -> int:
        """ The ID of the bot user. """
        return self.bot.user.id

    @property
    def ssrc(self) -> int | None:
        """ The SSRC assigned to this connection. """
        return self.connection.ssrc

    @property
    def secret_key(self) -> bytes | None:
        """ The transport secret key, once known. """
        return self.connection.secret_key

    @property
    def latency(self) -> float:
        """ The latency of the most recent voice heartbeat, in seconds. """
        return self.connection.latency

    @property
    def average_latency(self) -> float:
        """ The average latency of recent voice heartbeats, in seconds. """
        return self.connection.average_latency

    @property
    def voice_privacy_code(self) -> str | None:
        """ The DAVE voice privacy code, if available. """
        return self.connection.voice_privacy_code

    @property
    def endpoint(self) -> str | None:
        """ The voice server endpoint host. """
        return self.connection.endpoint

    @property
    def session_id(self) -> str | None:
        """ The voice session ID. """
        return self.connection.session_id

    def is_connected(self) -> bool:
        """ Whether the voice connection is established. """
        return self.connection.is_connected()

    async def connect(
        self,
        *,
        timeout: float = 30.0,
        reconnect: bool = True,
        reconnect_on_session_invalid: bool = False,
        self_deaf: bool = False,
        self_mute: bool = False
    ) -> None:
        """
        Connect to the voice channel.

        Parameters
        ----------
        timeout
            The maximum time to wait for the handshake, in seconds.
        reconnect
            Whether to attempt reconnection on failure.
        reconnect_on_session_invalid
            Whether to reconnect when Discord invalidates the session (close code
            4006), e.g. after the channel empties and the DAVE session is torn
            down. Defaults to ``False`` (disconnect instead of reconnecting).
        self_deaf
            Whether to join self-deafened.
        self_mute
            Whether to join self-muted.
        """
        await self.connection.connect(
            timeout=timeout,
            reconnect=reconnect,
            reconnect_on_session_invalid=reconnect_on_session_invalid,
            self_deaf=self_deaf,
            self_mute=self_mute,
        )

    def _stop_media(self) -> None:
        """ Stop and discard the player, receiver, and encoder. """
        if self._player is not None:
            self._player.stop()
            self._player = None

        self._receiver.stop()

        if self._encoder is not None:
            self._encoder.cleanup()
            self._encoder = None

    async def disconnect(self, *, force: bool = True) -> None:
        """
        Disconnect from the voice channel and clean up.

        Parameters
        ----------
        force
            Whether to force the disconnect even on error.
        """
        self._stop_media()
        await self.connection.disconnect(force=force)
        self.bot._remove_voice_client(self.guild_id)

    async def _cleanup(self) -> None:
        """ Tear down the voice client locally without relying on the gateway. """
        self._stop_media()
        await self.connection.close_transport()
        self.bot._remove_voice_client(self.guild_id)

    async def move_to(self, channel: "PartialChannel | int", *, timeout: float = 10.0) -> None:
        """
        Move to a different voice channel.

        Returns once Discord confirms the move, the voice connection then follows on its own.

        Parameters
        ----------
        channel
            The channel to move to, either a channel object or its ID.
        timeout
            How long to wait for Discord to confirm the move, in seconds.

        Raises
        ------
        RuntimeError
            If the voice client is not connected.
        TimeoutError
            If Discord didn't move the bot, for example without permission to join the channel.
        """
        if not self.is_connected():
            raise RuntimeError("Not connected to voice")

        if isinstance(channel, int):
            channel = self.bot.get_partial_channel(channel, guild_id=self.guild_id)
        await self.connection.move_to(channel, timeout=timeout)
        self.channel = channel

    def on_voice_state_update(self, data: dict) -> None:
        """
        Forward a VOICE_STATE_UPDATE to the connection.

        Parameters
        ----------
        data
            The raw voice state update payload.
        """
        self.connection.on_voice_state_update(data)

    def on_voice_server_update(self, data: dict) -> None:
        """
        Forward a VOICE_SERVER_UPDATE to the connection.

        Parameters
        ----------
        data
            The raw voice server update payload.
        """
        self.connection.on_voice_server_update(data)

    async def speak(self, speaking: bool = True) -> None:
        """
        Send the SPEAKING frame to the voice gateway.

        Parameters
        ----------
        speaking
            Whether the bot is speaking.
        """
        if self.connection.socket is None or self.connection.ssrc is None:
            return
        await self.connection.socket.send_speaking(1 if speaking else 0, ssrc=self.connection.ssrc)

    def _get_encoder(self) -> "Encoder":
        """ Return the cached Opus encoder, creating it on first use. """
        if self._encoder is None:
            from .opus import Encoder

            self._encoder = Encoder()
        return self._encoder

    def send_audio_packet(self, data: bytes, *, encode: bool = True) -> None:
        """
        Frame, encrypt, and transmit a single audio packet over UDP.

        Parameters
        ----------
        data
            The audio payload: PCM when ``encode`` is ``True`` else a raw Opus packet.
        encode
            Whether ``data`` is PCM that must be Opus-encoded first.
        """
        connection = self.connection
        if connection.encryptor is None or connection.transport is None or connection.ssrc is None:
            return

        opus = self._get_encoder().encode(data) if encode else data

        # DAVE end-to-end encryption applies to the Opus payload before RTP framing.
        if connection.can_encrypt():
            opus = connection.dave_encrypt_opus(opus)
        elif connection.dave_protocol_version > 0:
            # Negotiated but not ready yet (still joining the MLS group). Members
            # drop unencrypted frames anyway, sending them would only show the
            # audio to the voice server
            if not connection.connected_user_ids - {connection.user_id}:
                # Alone in the channel, the MLS group only forms once someone joins
                self._held_packets = 0
                return

            self._held_packets += 1
            if self._held_packets == 250:  # 5 seconds of 20 ms frames
                _log.warning(
                    f"Holding back audio in guild {self.guild_id} for 5s, DAVE end-to-end "
                    "encryption is negotiated but the session can't encrypt yet"
                )
            return

        self._held_packets = 0
        connection.sequence = (connection.sequence + 1) % (2 ** 16)

        header = bytearray(12)
        struct.pack_into(">BBHII", header, 0, 0x80, 0x78, connection.sequence, connection.timestamp, connection.ssrc)

        connection.timestamp = (connection.timestamp + 960) % (2 ** 32)

        packet = connection.encryptor.encrypt(bytes(header), opus)

        try:
            connection.transport.sendto(packet)
        except OSError:
            _log.debug(f"Failed to send audio packet for guild {self.guild_id}")

    def play(
        self,
        audio: "AudioSourceInput",
        *,
        after: Callable[[Exception | None], object] | None = None
    ) -> None:
        """
        Play an audio source over the connection.

        A string is handed to ffmpeg as its input, and ffmpeg opens whatever it
        names: local files, HTTP(S) and every other protocol it was built with.
        Do not pass text a user typed without checking it first, otherwise they
        can make the machine the bot runs on read its own files or reach hosts
        only it can see. ffmpeg can be limited to a set of protocols with
        ``before_options="-protocol_whitelist http,https,tcp,tls,crypto"``
        on :class:`FFmpegOpusAudio` or :class:`FFmpegPCMAudio`.

        Parameters
        ----------
        audio
            The audio source, path, bytes, or stream to play.
        after
            A callback invoked with any error once playback finishes, it can also be ``async def``.

        Raises
        ------
        RuntimeError
            If the voice client is not connected.
        """
        from .player import AudioPlayer, _resolve_source

        if not self.is_connected():
            raise RuntimeError("Not connected to voice")

        if self._player is not None:
            self._player.stop()

        # It still holds the last few ms of the previous song, and starts the next one with them
        self._encoder = None

        source = _resolve_source(audio)
        player = AudioPlayer(source, self, after=after)
        self._player = player
        player.start()

    def pause(self) -> None:
        """ Pause the current playback. """
        if self._player is not None:
            self._player.pause()

    def resume(self) -> None:
        """ Resume paused playback. """
        if self._player is not None:
            self._player.resume()

    def stop(self) -> None:
        """ Stop the current playback. """
        if self._player is not None:
            self._player.stop()
            self._player = None

    def is_playing(self) -> bool:
        """ Whether audio is currently playing. """
        return self._player is not None and self._player.is_playing()

    def is_paused(self) -> bool:
        """ Whether playback is currently paused. """
        return self._player is not None and self._player.is_paused()

    def listen(self, sink: "AudioSink") -> None:
        """
        Start receiving voice into the given sink.

        Parameters
        ----------
        sink
            The audio sink to write received audio into.
        """
        self._receiver.start(sink)

    def stop_listening(self) -> None:
        """ Stop receiving voice. """
        self._receiver.stop()

    def is_listening(self) -> bool:
        """ Whether the client is currently receiving voice. """
        return self._receiver.is_listening()
