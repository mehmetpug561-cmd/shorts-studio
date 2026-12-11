"""Klip işleri: tek işçi iş parçacığı, bekleyen istekler kuyrukta."""
from __future__ import annotations

import queue
import threading
import time
import traceback
import uuid

from . import pipeline

FRIENDLY = {
    "DownloadError": "Video indirilemedi. Link herkese açık mı?",
    "TimeoutError": "İşlem çok uzun sürdü. Daha kısa bir video deneyin.",
}


class KlipJob:
    def __init__(
        self,
        url: str,
        count: int,
        min_s: float,
        max_s: float,
        face_region: str | None = None,
        face_size: float = 0.4,
        hook: str | None = None,
    ) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.url = url
        self.count = count
        self.min_s = min_s
        self.max_s = max_s
        self.face_region = face_region
        self.face_size = face_size
        self.hook = hook
        self.status = "queued"
        self.percent = 0.0
        self.message = "Sırada."
        self.result: dict | None = None
        self.error: str | None = None
        self.created = time.time()
        self.finished: float | None = None
        self.log: list[str] = []

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "percent": round(self.percent, 1),
            "message": self.message,
            "error": self.error,
            "result": self.result if self.status == "done" else None,
            "elapsed": round((self.finished or time.time()) - self.created, 1),
            "count": self.count,
            "hook": self.hook,
        }


class KlipManager:
    """Tek işçi iş parçacığı. Yeni istek kuyruğa girer, reddedilmez."""

    def __init__(self) -> None:
        self.jobs: dict[str, KlipJob] = {}
        self.order: list[str] = []
        self.lock = threading.Lock()
        self.queue: queue.Queue[KlipJob] = queue.Queue()  # sınırsız: ikinci istek bekler
        threading.Thread(target=self._loop, daemon=True).start()

    def busy(self) -> bool:
        with self.lock:
            return any(j.status in ("queued", "running") for j in self.jobs.values())

    def waiting(self) -> int:
        with self.lock:
            return sum(1 for j in self.jobs.values() if j.status == "queued")

    def submit(
        self,
        url: str,
        count: int,
        min_s: float,
        max_s: float,
        face_region: str | None = None,
        face_size: float = 0.4,
        hook: str | None = None,
    ) -> KlipJob:
        job = KlipJob(url, count, min_s, max_s, face_region, face_size, hook)
        self.queue.put(job)
        ahead = self.waiting()
        if ahead:
            job.message = f"Sırada ({ahead + 1}. sırada)."
        with self.lock:
            self.jobs[job.id] = job
            self.order.append(job.id)
            while len(self.order) > 10:
                self.jobs.pop(self.order.pop(0), None)
        return job

    def get(self, job_id: str) -> KlipJob | None:
        with self.lock:
            return self.jobs.get(job_id)

    def _update(self, job: KlipJob, **fields) -> None:
        with self.lock:
            for key, value in fields.items():
                setattr(job, key, value)

    def _loop(self) -> None:
        while True:
            job = self.queue.get()
            self._update(job, status="running", message="Başladı.", percent=1)

            def progress(percent: float, message: str) -> None:
                self._update(job, percent=max(0.0, min(100.0, percent)), message=message)

            try:
                result = pipeline.make_clips(
                    job.url, job.count, job.min_s, job.max_s, job.id, progress,
                    face_region=job.face_region,
                    face_size=job.face_size,
                    hook=job.hook,
                )
                self._update(
                    job, status="done", percent=100, result=result,
                    message=result.get("whisper_note", "Bitti."), finished=time.time(),
                )
            except Exception as error:  # noqa: BLE001
                name = type(error).__name__
                text = str(error).strip() or FRIENDLY.get(name, "Bilinmeyen hata.")
                if not text:
                    text = "İşlem başarısız oldu."
                self._update(
                    job, status="error", message="İşlem başarısız.",
                    error=text[:500], finished=time.time(),
                )
                job.log.append(traceback.format_exc())
            finally:
                self.queue.task_done()
