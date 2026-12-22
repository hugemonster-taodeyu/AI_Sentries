import { onBeforeUnmount, provide, reactive, watch, type InjectionKey } from 'vue';
import { useStation, type CameraState } from '../store';

const headers = { 'X-Sentries': 'local', 'Content-Type': 'application/json' };
const playersKey: InjectionKey<Preview[]> = Symbol('live-preview');
export { playersKey };

// The app owns the decoder and WHEP session. A route borrows the video element.
class Preview {
  readonly video = document.createElement('video');
  readonly view = reactive({ message: '正在获取画面…', fps: 0, size: '', live: false });
  private host: HTMLElement | null = null;
  private stream = '';
  private stop?: () => void;
  private since = 0;
  private seen = false;
  private epoch = 0;
  private store = useStation();
  constructor(
    readonly slot: number,
    private parking: HTMLElement,
  ) {
    this.video.autoplay = this.video.muted = this.video.playsInline = true;
    this.video.addEventListener('loadedmetadata', this.measure);
    this.video.addEventListener('resize', this.measure);
    document.addEventListener('visibilitychange', this.visibility);
  }
  get cam(): CameraState {
    return this.store.data.cameras[this.slot - 1];
  }
  get showing() {
    return !!this.host && !document.hidden && this.store.ready;
  }
  measure = () => {
    const { videoWidth: w, videoHeight: h } = this.video;
    if (w && h) this.view.size = w + ' × ' + h;
  };
  invalidate(message = '正在获取画面…') {
    this.epoch++;
    this.since = performance.now();
    this.view.live = false;
    this.view.message = message;
    this.store.playing[this.slot] = false;
  }
  visibility = () => {
    this.invalidate();
    if (this.showing && this.video.srcObject) void this.video.play().catch(() => {});
  };
  attach(host: HTMLElement) {
    this.host = host;
    this.seen = true;
    host.appendChild(this.video);
    this.visibility();
    this.sync();
    return () => {
      if (this.host !== host) return;
      this.host = null;
      this.parking.appendChild(this.video);
      this.invalidate();
      if (this.video.srcObject) void this.video.play().catch(() => {});
    };
  }
  sync() {
    const next = this.seen && this.cam.state === '在线' ? this.cam.stream : '';
    if (this.stream === next) return;
    this.stop?.();
    this.stop = undefined;
    this.stream = next;
    this.invalidate();
    this.view.fps = 0;
    this.view.size = '';
    if (next) this.stop = this.open(next, this.cam.compat);
  }
  dispose() {
    document.removeEventListener('visibilitychange', this.visibility);
    this.stop?.();
    this.invalidate();
    this.stream = '';
    this.video.remove();
  }
  private open(stream: string, compat: boolean) {
    const api = '/api/cameras/' + this.slot;
    const video = this.video;
    let disposed = false;
    let failures = 0;
    let retry = 0;
    let release = () => {};
    let repaired = '';
    const attempt = async () => {
      if (disposed) return;
      let peer: RTCPeerConnection;
      try {
        peer = new RTCPeerConnection({ iceServers: [] });
      } catch {
        this.invalidate('浏览器不支持 WebRTC，请使用新版 Edge 或 Chrome');
        return;
      }
      let session = '';
      let ended = false;
      let check = 0;
      let lastFrame = 0;
      let frameId = 0;
      let frameCount = 0;
      let rendered = 0;
      let ack = false;
      let lastAck = 0;
      let ackEpoch = -1;
      let sample = 0;
      let mismatch = 0;
      let received = -1;
      let lastStats = 0,
        poorSamples = 0;
      let prior: { lost: number; packets: number; frames: number; dropped: number } | undefined;
      let activity = performance.now();
      let inspecting = false;
      function closeSession() {
        if (!session) return;
        void fetch(api + '/whep/' + stream + '/' + session, {
          method: 'DELETE',
          headers,
          keepalive: true,
        }).catch(() => {});
        session = '';
      }
      release = () => {
        ended = true;
        window.clearInterval(check);
        if (frameId) video.cancelVideoFrameCallback(frameId);
        peer.ontrack = null;
        peer.onconnectionstatechange = null;
        peer.close();
        video.srcObject = null;
        closeSession();
      };
      const recover = (format = false) => {
        if (ended || disposed) return;
        release();
        if (!format) failures++;
        this.invalidate(
          format ? '正在同步分辨率…' : failures >= 2 && !compat ? '正在尝试兼容播放…' : '重新连接画面…',
        );
        retry = window.setTimeout(attempt, format ? 100 : Math.min(3000, failures * 500));
      };
      const confirm = async () => {
        if (ack || ended || !this.showing || this.cam.format_pending) return;
        const epoch = this.epoch;
        ack = true;
        try {
          const r = await fetch(api + '/playing/' + stream, {
            method: 'POST',
            headers,
            signal: AbortSignal.timeout(1500),
          });
          if (!ended && epoch === this.epoch && r.ok && this.showing) {
            lastAck = performance.now();
            ackEpoch = epoch;
            this.store.playing[this.slot] = true;
          }
        } catch {
          /* Expiry blocks stale confirmations. */
        } finally {
          ack = false;
        }
      };
      const update = (count: number, when: number) => {
        const now = performance.now();
        lastFrame = activity = now;
        if (!this.showing || when < this.since) return;
        if (!this.view.live) {
          this.measure();
          this.view.live = true;
          this.view.fps = 0;
          sample = now;
          frameCount = 0;
          failures = 0;
          void confirm();
        } else frameCount += count;
        if (now - sample >= 1000) {
          this.measure();
          this.view.fps = Math.round((frameCount * 1000) / (now - sample));
          sample = now;
          frameCount = 0;
        }
      };
      const tick: VideoFrameRequestCallback = (_, frame) => {
        if (ended) return;
        update(Math.max(1, frame.presentedFrames - rendered), frame.presentationTime);
        rendered = frame.presentedFrames;
        frameId = video.requestVideoFrameCallback(tick);
      };
      peer.ontrack = (e) => {
        if (ended) return;
        video.srcObject = new MediaStream([e.track]);
        void video.play().catch(() => {
          if (this.showing && video.paused) recover();
        });
        if (typeof video.requestVideoFrameCallback === 'function')
          frameId = video.requestVideoFrameCallback(tick);
      };
      peer.onconnectionstatechange = () => {
        if (peer.connectionState === 'failed') recover();
      };
      try {
        const receiver = peer.addTransceiver('video', { direction: 'recvonly' }).receiver;
        if ('jitterBufferTarget' in receiver) {
          try {
            receiver.jitterBufferTarget = 100;
          } catch {
            /* Use automatic buffering. */
          }
        }
        await peer.setLocalDescription(await peer.createOffer());
        if (ended) return;
        if (peer.iceGatheringState !== 'complete')
          await new Promise<void>((done) => {
            const timeout = window.setTimeout(done, 850);
            peer.onicegatheringstatechange = () => {
              if (peer.iceGatheringState === 'complete') {
                window.clearTimeout(timeout);
                done();
              }
            };
          });
        if (ended) return;
        const r = await fetch(api + '/whep', {
          method: 'POST',
          headers,
          signal: AbortSignal.timeout(10000),
          body: JSON.stringify({ stream, sdp: peer.localDescription!.sdp, fallback: failures >= 2 && !compat }),
        });
        if (!r.ok) throw Error();
        const answer = await r.json();
        session = answer.session;
        if (ended) {
          closeSession();
          return;
        }
        await peer.setRemoteDescription({ type: 'answer', sdp: answer.sdp });
        if (ended) return;
        const negotiated = performance.now();
        activity = negotiated;
        check = window.setInterval(async () => {
          if (ended || inspecting) return;
          const now = performance.now();
          if (!this.showing) {
            // Hidden documents may throttle rendering even with healthy RTP.
            if (now - activity > 2500) {
              inspecting = true;
              try {
                const stats = await peer.getStats();
                if (ended) return;
                stats.forEach((v) => {
                  if (v.type === 'inbound-rtp' && v.kind === 'video' && v.bytesReceived !== received) {
                    received = v.bytesReceived;
                    activity = performance.now();
                  }
                });
                if (now - activity > 12000) recover();
              } catch {
                /* ICE state handles transport errors. */
              } finally {
                inspecting = false;
              }
            }
            return;
          }
          // Some decoders continue presenting damaged or very sparse frames.
          // Switch only after multiple poor intervals, not a single keyframe burst.
          if (!compat && this.view.live && now - lastStats > 2500) {
            lastStats = now;
            inspecting = true;
            try {
              const stats = await peer.getStats();
              if (ended) return;
              stats.forEach((v) => {
                if (v.type !== 'inbound-rtp' || v.kind !== 'video') return;
                const sample = {
                  lost: v.packetsLost || 0,
                  packets: v.packetsReceived || 0,
                  frames: v.framesDecoded || 0,
                  dropped: v.framesDropped || 0,
                };
                if (prior) {
                  const packets = sample.packets - prior.packets;
                  const frames = sample.frames - prior.frames;
                  const poor =
                    (packets > 100 && sample.lost - prior.lost > packets * 0.015) ||
                    (frames > 0 && sample.dropped - prior.dropped > Math.max(5, frames * 0.25));
                  poorSamples = poor ? poorSamples + 1 : 0;
                }
                prior = sample;
              });
              if (poorSamples >= 3) {
                failures = 2;
                recover();
                return;
              }
            } catch {
              /* Continue monitoring actual frame callbacks. */
            } finally {
              inspecting = false;
            }
          }
          if (!frameId && video.readyState >= 2) {
            const count = video.getVideoPlaybackQuality().totalVideoFrames;
            if (count > rendered && !video.paused) update(count - rendered, now);
            rendered = count;
          }
          if (now - Math.max(this.since, lastFrame || negotiated) > (lastFrame ? 3000 : 8500)) {
            recover();
            return;
          }
          const expected = this.cam.resolution;
          if (this.view.live && expected && expected !== this.view.size && !this.cam.format_pending) {
            mismatch ||= now;
            if (now - mismatch > 3000 && repaired !== expected) {
              repaired = expected;
              recover(true);
              return;
            }
          } else {
            mismatch = 0;
            if (expected === this.view.size) repaired = '';
          }
          if (now - lastAck > 2500 || this.cam.format_pending || now - lastFrame > 2000)
            this.store.playing[this.slot] = false;
          if (this.view.live && now - lastFrame < 1200 && (ackEpoch !== this.epoch || now - lastAck > 900))
            void confirm();
        }, 500);
      } catch {
        recover();
      }
    };
    void attempt();
    return () => {
      disposed = true;
      window.clearTimeout(retry);
      release();
    };
  }
}

export function installPreviews() {
  const parking = document.createElement('div');
  parking.setAttribute('aria-hidden', 'true');
  parking.style.cssText =
    'position:fixed;left:-4px;top:0;width:1px;height:1px;overflow:hidden;pointer-events:none';
  document.body.appendChild(parking);
  const previews = [1, 2].map((slot) => new Preview(slot, parking));
  provide(playersKey, previews);
  for (const preview of previews)
    watch(
      () => [preview.cam.stream, preview.cam.state],
      () => preview.sync(),
    );
  const close = () => previews.forEach((p) => p.dispose());
  const hide = (e: PageTransitionEvent) => {
    if (!e.persisted) close();
  };
  window.addEventListener('pagehide', hide);
  onBeforeUnmount(() => {
    window.removeEventListener('pagehide', hide);
    close();
    parking.remove();
  });
}
