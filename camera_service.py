"""Camera I/O producer, MJPEG display and bounded frame buffer for Gemini.
Only the capture thread reads VideoCapture; consumer threads read immutable JPEG bytes.
"""
import os
import threading
import time
from collections import deque
import cv2

class CameraService:
    def __init__(self):
        self.lock=threading.RLock()
        self.thread=None
        self.running=False
        self.error=None
        self.latest=None
        self.sampled=deque(maxlen=36)
        self.index=int(os.getenv('CAMERA_INDEX','0'))
        self.sample_interval=max(1,float(os.getenv('LIVE_SAMPLE_INTERVAL_SEC','3')))
        self.width=max(320,int(os.getenv('CAMERA_WIDTH','640')))
        self.target_fps=max(2,min(30,int(os.getenv('CAMERA_FPS','12'))))
        self.frames=0
        self.last_frame_at=0
        self.started=0
        self.cap=None
        self.frame_callbacks=[]
    def add_frame_callback(self, callback):
        with self.lock:
            if callback not in self.frame_callbacks: self.frame_callbacks.append(callback)
    def remove_frame_callback(self, callback):
        with self.lock:
            if callback in self.frame_callbacks: self.frame_callbacks.remove(callback)
    def start(self):
        with self.lock:
            if self.running: return True
            # A delayed capture thread from a previous stop must finish before
            # a new device is opened; otherwise both may contend for one webcam.
            if self.thread and self.thread.is_alive():
                self.error='Camera cũ chưa giải phóng. Hãy thử bật lại sau khi tác vụ tắt hoàn tất.'
                return False
            self.error=None
            self.latest=None
            self.last_frame_at=0
            self.frames=0
            if os.name=='nt': cap=cv2.VideoCapture(self.index,cv2.CAP_DSHOW)
            else: cap=cv2.VideoCapture(self.index)
            if not cap.isOpened():
                cap.release()
                self.error='Không mở được webcam. Kiểm tra quyền truy cập và ứng dụng khác đang dùng camera.'
                return False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,self.width)
            cap.set(cv2.CAP_PROP_FPS,self.target_fps)
            self.cap=cap
            self.running=True
            self.started=time.monotonic()
            self.sampled.clear()
            self.thread=threading.Thread(target=self._reader,name='camera-reader',daemon=True)
            self.thread.start()
            return True
    def _reader(self):
        failures=0
        last_sample=0
        cap=self.cap
        try:
            while self.running:
                ok,frame=cap.read()
                if not ok or frame is None:
                    failures+=1
                    if failures >= 30:
                        with self.lock:self.error='Webcam mở được nhưng không đọc được khung hình.'
                        break
                    time.sleep(.1)
                    continue
                failures=0
                h,w=frame.shape[:2]
                if w>self.width:
                    frame=cv2.resize(frame,(self.width,round(h*self.width/w)))
                ok,buf=cv2.imencode('.jpg',frame,[int(cv2.IMWRITE_JPEG_QUALITY),78])
                if not ok:continue
                data=buf.tobytes()
                t=time.monotonic()
                with self.lock:
                    self.latest=data
                    self.last_frame_at=t
                    self.frames+=1
                    if t-last_sample>=self.sample_interval:
                        self.sampled.append({'jpeg':data,'t':t})
                        last_sample=t
                    callbacks=tuple(self.frame_callbacks)
                for callback in callbacks:
                    try: callback(frame,t)
                    except Exception:
                        import logging
                        logging.exception("Camera frame callback failed")
                time.sleep(max(0,1/self.target_fps-.005))
        finally:
            cap.release()
            with self.lock:
                self.running=False
                self.cap=None
    def stop(self):
        with self.lock: self.running=False
        th=self.thread
        if th and th.is_alive(): th.join(timeout=3)
        return True
    def status(self):
        with self.lock:
            return {'running':self.running,'error':self.error,
                    'frames_read':self.frames,
                    'frame_available':self.latest is not None and time.monotonic()-self.last_frame_at<5,
                    'sampled_frames':len(self.sampled), 'camera_index':self.index}
    def jpeg_stream(self):
        last_data=None
        while True:
            with self.lock:
                current=self.latest
                active=self.running
            if not active and not current:return
            if current and current is not last_data:
                last_data=current
                yield b'--frame\r\nContent-Type: image/jpeg\r\n\r\n'+current+b'\r\n'
            if not active:return
            time.sleep(.07)
    def samples(self, seconds=15):
        with self.lock:
            if not self.started:return []
            newest=time.monotonic()
            chosen=[{'jpeg':s['jpeg'],'t':round(s['t']-self.started,2)}
                    for s in self.sampled if newest-s['t']<=seconds]
        return chosen[-6:]

camera=CameraService()
