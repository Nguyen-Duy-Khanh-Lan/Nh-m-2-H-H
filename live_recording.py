"""V9.3 live MP4 recorder; bounded producer/consumer queue independent of Gemini.

Recording is deliberately tied to a monitoring session, NOT to whether AI works.
A single VideoWriter lives on its own thread; OpenCV capture thread only enqueues.
This demo is intended for one locally-controlled webcam / one Flask process.
"""
from __future__ import annotations
import logging
import queue
import threading
import time
from pathlib import Path
import cv2

class LiveRecorder:
    def __init__(self, camera_service, *, fps=12):
        self.camera=camera_service
        self.fps=max(2,min(30,int(fps)))
        self.lock=threading.RLock()
        self.work=None
        self.accepting=False
        self.session_id=None
        self.tmp_path=None
        self.final_path=None
        self.recorded_frames=0
        self.dropped_frames=0
        self.error=None
        self.started_at=None
        self.queue=None
        self.stopping=None

    def start(self, sid: str, root: Path):
        with self.lock:
            if self.work and self.work.is_alive():
                raise RuntimeError('Đang ghi video của phiên khác.')
            root=Path(root);root.mkdir(parents=True,exist_ok=True)
            self.session_id=sid
            self.tmp_path=None
            self.final_path=None
            self.root=root
            self.recorded_frames=0;self.dropped_frames=0;self.error=None
            self.started_at=time.monotonic()
            self.queue=queue.Queue(maxsize=24)
            self.stopping=threading.Event()
            self.accepting=True
            self.work=threading.Thread(target=self._encode,daemon=True,name='live-video-encoder')
            self.work.start()
            self.camera.add_frame_callback(self.on_frame)

    def on_frame(self, frame, stamp):
        with self.lock:
            if not self.accepting or self.queue is None:return
            q=self.queue
            try:q.put_nowait((stamp,frame.copy()))
            except queue.Full:self.dropped_frames+=1

    def _encode(self):
        writer=None;first_t=None;last_frame=None;written=0
        try:
            while not self.stopping.is_set() or not self.queue.empty():
                try:stamp,frame=self.queue.get(timeout=.15)
                except queue.Empty:continue
                if writer is None:
                    height,width=frame.shape[:2]
                    # WebM/VP8 works in current browsers; fallback to MP4/mp4v
                    # if the local OpenCV build cannot encode VP8.
                    for extension,codec in [('webm','VP80'),('mp4','mp4v')]:
                        tmp=self.root/f'{self.session_id}.recording.{extension}'
                        candidate=cv2.VideoWriter(str(tmp),cv2.VideoWriter_fourcc(*codec),
                                                   self.fps,(int(width),int(height)))
                        if candidate.isOpened():
                            writer=candidate
                            self.tmp_path=tmp
                            self.final_path=self.root/f'{self.session_id}.{extension}'
                            break
                        candidate.release()
                        tmp.unlink(missing_ok=True)
                    if writer is None:
                        raise RuntimeError('Không tạo được video WebM/MP4 bằng OpenCV.')
                    first_t=stamp
                    writer.write(frame);written=1;last_frame=frame
                    with self.lock:self.recorded_frames=written
                    continue
                # Compensate bounded dropped frames: time on playback approximates wall clock.
                target=max(written,round((stamp-first_t)*self.fps))
                while written<target and last_frame is not None:
                    writer.write(last_frame);written+=1
                writer.write(frame);written+=1;last_frame=frame
                with self.lock:self.recorded_frames=written
        except Exception as exc:
            logging.exception('Recording failed')
            with self.lock:self.error=str(exc)
        finally:
            if writer:writer.release()

    def stop(self):
        with self.lock:
            self.accepting=False
            self.camera.remove_frame_callback(self.on_frame)
            stopping=self.stopping;worker=self.work
        if stopping:stopping.set()
        if worker and worker.is_alive(): worker.join(timeout=20)
        with self.lock:
            if worker and worker.is_alive():
                self.error='Encoder chưa kết thúc; tệp chưa sẵn sàng. Kiểm tra nhật ký.'
            if self.error or self.recorded_frames<2 or not self.tmp_path or not self.tmp_path.is_file():
                error=self.error or 'Không có đủ khung hình để lưu video.'
                if self.tmp_path and (not worker or not worker.is_alive()):
                    self.tmp_path.unlink(missing_ok=True)
                return {'ok':False,'error':error,'dropped_frames':self.dropped_frames}
            path=self.final_path
            try:
                self.tmp_path.replace(path)
                cap=cv2.VideoCapture(str(path))
                try:
                    fps=cap.get(cv2.CAP_PROP_FPS) or self.fps
                    frames=cap.get(cv2.CAP_PROP_FRAME_COUNT) or self.recorded_frames
                    duration=round(frames/fps,2) if fps else 0
                finally:cap.release()
                return {'ok':True,'filename':path.name,'duration':duration,
                        'fps':fps,'size_bytes':path.stat().st_size,
                        'dropped_frames':self.dropped_frames}
            except Exception as exc:
                self.error=str(exc)
                return {'ok':False,'error':str(exc)}

    def snapshot(self):
        with self.lock:
            return {'recording':self.accepting and self.error is None,
                    'frames_written':self.recorded_frames,'frames_dropped':self.dropped_frames,
                    'error':self.error}
