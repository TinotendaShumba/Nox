"""The two ways the player can show a video.

StreamBackend plays a direct stream (found with yt-dlp) through Qt's own media player: no ads, exact controls.
WebBackend loads YouTube's embedded player and drives it with a little JavaScript (needs PyQt6-WebEngine).
Both offer the same methods and signals, so the window doesn't care which one is in use.
"""

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal


class Backend(QObject):
    position = pyqtSignal(int)        # milliseconds
    duration = pyqtSignal(int)
    playing = pyqtSignal(bool)
    ended = pyqtSignal()
    failed = pyqtSignal(str)
    ready = pyqtSignal()


class StreamBackend(Backend):
    name = "stream"

    def __init__(self):
        super().__init__()
        from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PyQt6.QtMultimediaWidgets import QVideoWidget
        self.Player = QMediaPlayer
        self.video = QVideoWidget()
        self.video.setMinimumSize(320, 180)
        self.audio = QAudioOutput()
        self.mp = QMediaPlayer()
        self.mp.setAudioOutput(self.audio)
        self.mp.setVideoOutput(self.video)
        self.start_ms = 0
        self._seeked = False
        self.mp.positionChanged.connect(self.position.emit)
        self.mp.durationChanged.connect(self.duration.emit)
        self.mp.playbackStateChanged.connect(
            lambda st: self.playing.emit(st == QMediaPlayer.PlaybackState.PlayingState))
        self.mp.mediaStatusChanged.connect(self._on_status)
        self.mp.errorOccurred.connect(lambda err, msg: self.failed.emit(msg or "playback error"))

    def widget(self):
        return self.video

    def load(self, url, start_ms=0):
        self.start_ms = int(start_ms or 0)
        self._seeked = False
        self.mp.setSource(QUrl(url))
        self.mp.play()

    def _on_status(self, status):
        S = self.Player.MediaStatus
        if status in (S.LoadedMedia, S.BufferedMedia) and not self._seeked:
            self._seeked = True
            self.ready.emit()
            if self.start_ms > 0:
                self.mp.setPosition(self.start_ms)
        elif status == S.EndOfMedia:
            self.ended.emit()
        elif status == S.InvalidMedia:
            self.failed.emit("this video can't be played")

    def play(self):
        self.mp.play()

    def pause(self):
        self.mp.pause()

    def toggle(self):
        if self.is_playing():
            self.mp.pause()
        else:
            self.mp.play()

    def stop(self):
        self.mp.stop()
        self.mp.setSource(QUrl())

    def seek_ms(self, ms):
        self.mp.setPosition(max(0, int(ms)))

    def position_ms(self):
        return self.mp.position()

    def duration_ms(self):
        return self.mp.duration()

    def set_volume(self, frac):
        self.audio.setVolume(max(0.0, min(1.0, float(frac))))

    def set_muted(self, on):
        self.audio.setMuted(bool(on))

    def is_playing(self):
        return self.mp.playbackState() == self.Player.PlaybackState.PlayingState


class WebBackend(Backend):
    name = "web"

    POLL = ("(function(){var v=document.querySelector('video');"
            "return v?[v.currentTime,v.duration||0,v.paused,v.ended]:null;})()")

    def __init__(self):
        super().__init__()
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        self.view = QWebEngineView()
        self.view.setMinimumSize(320, 180)
        self._playing = False
        self._dur = 0
        self._pos = 0
        self._misses = 0
        self._ended_sent = False
        self._volume = 0.7
        self._muted = False
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._poll)

    def widget(self):
        return self.view

    def _js(self, code, cb=None):
        page = self.view.page()
        if cb:
            page.runJavaScript(code, cb)
        else:
            page.runJavaScript(code)

    def load(self, video_id, start_ms=0):
        self._misses = 0
        self._ended_sent = False
        url = "https://www.youtube.com/embed/%s?autoplay=1&rel=0&start=%d" % (video_id, int(start_ms / 1000))
        self.view.setUrl(QUrl(url))
        self.timer.start()

    def _poll(self):
        self._js(self.POLL, self._on_poll)

    def _on_poll(self, res):
        if not res:
            self._misses += 1
            if self._misses == 16:           # eight seconds and still no video: embedding is blocked
                self.timer.stop()
                self.failed.emit("YouTube won't play this video here")
            return
        self._misses = 0
        pos, dur, paused, ended = res
        self._pos = int(pos * 1000)
        self.position.emit(self._pos)
        if int(dur * 1000) != self._dur:
            self._dur = int(dur * 1000)
            self.duration.emit(self._dur)
            self._js("var v=document.querySelector('video'); if(v){v.volume=%f; v.muted=%s;}"
                     % (self._volume, "true" if self._muted else "false"))
            self.ready.emit()
        now_playing = not paused
        if now_playing != self._playing:
            self._playing = now_playing
            self.playing.emit(now_playing)
        if ended and not self._ended_sent:
            self._ended_sent = True
            self.ended.emit()

    def play(self):
        self._js("var v=document.querySelector('video'); if(v) v.play();")

    def pause(self):
        self._js("var v=document.querySelector('video'); if(v) v.pause();")

    def toggle(self):
        self._js("var v=document.querySelector('video'); if(v){ if(v.paused) v.play(); else v.pause(); }")

    def stop(self):
        self.timer.stop()
        self.view.setUrl(QUrl("about:blank"))

    def seek_ms(self, ms):
        self._js("var v=document.querySelector('video'); if(v) v.currentTime=%f;" % (max(0, ms) / 1000.0))

    def position_ms(self):
        return self._pos

    def duration_ms(self):
        return self._dur

    def set_volume(self, frac):
        self._volume = max(0.0, min(1.0, float(frac)))
        self._js("var v=document.querySelector('video'); if(v) v.volume=%f;" % self._volume)

    def set_muted(self, on):
        self._muted = bool(on)
        self._js("var v=document.querySelector('video'); if(v) v.muted=%s;" % ("true" if on else "false"))

    def is_playing(self):
        return self._playing
