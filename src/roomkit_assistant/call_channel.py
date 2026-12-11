"""A desktop call has two transcription streams, one conversation and one playback device."""

from roomkit import VoiceChannel
from roomkit.models import ChannelBinding
from roomkit.voice import VoiceSession


class CallVoiceChannel(VoiceChannel):
    """Adapt RoomKit's per-participant playback and idle handling to a shared call."""

    def _find_sessions(self, room_id: str, binding: ChannelBinding) -> list[VoiceSession]:
        return [
            session
            for session in super()._find_sessions(room_id, binding)
            if session.metadata.get("audio_direction") != "inbound"
        ]

    def _note_heard(self, session_id: str) -> None:
        # Either person's words count as activity for both streams' silence timers.
        session = self._session_by_id(session_id)
        if session is not None:
            for member in self._room_sessions(session.room_id):
                super()._note_heard(member.id)

    def _assistant_busy(self, session: VoiceSession) -> bool:
        busy = super()._assistant_busy
        return any(busy(member) for member in self._room_sessions(session.room_id))

    def _caller_speaking(self, session: VoiceSession) -> bool:
        speaking = super()._caller_speaking
        return any(speaking(member) for member in self._room_sessions(session.room_id))
