"""One serial worker for single downloads and the queue. Never wait for network under the lock."""
import json
import os
from pathlib import Path
import re
import threading
import uuid
from flask import jsonify, request

from .config import APP_DIR, app
from .progress import _state, _state_lock, _progress_reset, _progress_update

CANCEL_LOG = Path(APP_DIR) / 'logs' / 'last-cancelled.json'


class Job:
    def __init__(self, aid):
        self.id = aid
        self.control = None
        self.cancelled = False
        self.committed = False

    def attach(self, module):
        with _state_lock:
            self.control = module.DownloadControl() if hasattr(module,'DownloadControl') else None
            self.check()
            return self.control

    def check(self):
        if self.cancelled:
            raise InterruptedError('已取消下载')


class SerialQueue:
    def __init__(self):
        self.session = uuid.uuid4().hex
        self.pending = []
        self.current = None
        self.failures = []
        self.revision = 0
        self.finished = 0

    def snapshot(self):
        with _state_lock:
            return dict(session=self.session,active=self.current.id if self.current else '',
                        cancelling=bool(self.current and self.current.cancelled),
                        items=self.pending.copy(),revision=self.revision,
                        finished=self.finished,failures=self.failures.copy(),
                        recoverable=CANCEL_LOG.is_file())

    def _start(self):
        self.current = Job(self.pending.pop(0))
        _state.update(running=True,album_id=self.current.id,ok=None,message='正在启动…')
        _progress_reset('正在启动…')
        self.revision += 1

    def add(self, ids, single=False):
        with _state_lock:
            if single and _state['running']:
                return jsonify(ok=False,error='已有下载任务在运行中，请稍候'),409
            if self.current and self.current.cancelled:
                return jsonify(ok=False,error='正在结束当前任务，请稍后再试'),409
            existing = set(self.pending)
            if self.current:
                existing.add(self.current.id)
            new = [aid for aid in dict.fromkeys(ids) if aid not in existing]
            if not new:
                return jsonify(ok=False,error='这些编号已在队列中'),409
            self.pending.extend(new)
            self.revision += 1
            if not self.current:
                self.failures.clear()
                self._start()
                try:
                    threading.Thread(target=self._work, daemon=True, name='jm-queue').start()
                except Exception:
                    self.pending.clear()
                    self.current = None
                    _progress_update(phase='error',note='启动失败')
                    _state.update(running=False,ok=False,message='下载线程启动失败')
                    return jsonify(ok=False,error='下载线程启动失败'),500
            return jsonify(ok=True,added=len(new),queue=self.snapshot())

    def _work(self):
        from .downloads import _run_download
        while True:
            job = self.current
            try:
                _run_download(job.id, job)
            except Exception as exc:
                with _state_lock:
                    _state.update(ok=False,message=str(exc))
            with _state_lock:
                if not job.cancelled and _state['ok'] is False:
                    self.failures.append(job.id)
                self.finished += 1
                self.revision += 1
                self.current = None
                if not self.pending:
                    _state['running'] = False
                    return
                self._start()

    def cancel(self):
        with _state_lock:
            job = self.current
            if not job or job.cancelled:
                return jsonify(ok=False,error='当前没有可取消的任务'),409
            ids = ([] if job.committed else [job.id]) + self.pending
            if not ids:
                return jsonify(ok=False,error='任务已完成'),409
            try:
                CANCEL_LOG.parent.mkdir(parents=True, exist_ok=True)
                temp = CANCEL_LOG.with_suffix('.tmp')
                temp.write_text(json.dumps(ids),'utf8')
                os.replace(temp,CANCEL_LOG)
            except OSError:
                return jsonify(ok=False,error='无法保存取消日志，队列未更改'),500
            self.pending.clear()
            if not job.committed:
                job.cancelled = True
                if job.control:
                    job.control.cancel('用户取消')
                _progress_update(phase='meta',note='正在取消…')
            self.revision += 1
            return jsonify(ok=True,queue=self.snapshot())


queue = SerialQueue()


@app.post('/api/queue')
def queue_action():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(ok=False,error='请求格式错误'),400
    action = data.get('action')
    if action=='cancel':
        return queue.cancel()
    if action=='restore':
        with _state_lock:
            try:
                ids=json.loads(CANCEL_LOG.read_text('utf8'))
                if not isinstance(ids,list) or not ids or not all(
                        isinstance(x,str) and re.fullmatch('[0-9]+',x) for x in ids):
                    raise ValueError()
            except (OSError,ValueError):
                return jsonify(ok=False,error='没有可恢复的取消记录'),404
            return queue.add(ids)
    if action=='reorder':
        with _state_lock:
            order=data.get('items')
            if (not isinstance(order,list) or not all(isinstance(x,str) for x in order) or
                    data.get('revision')!=queue.revision or sorted(order)!=sorted(queue.pending)):
                return jsonify(ok=False,error='队列已变化，请重新排序'),409
            queue.pending=order
            queue.revision+=1
            return jsonify(ok=True,queue=queue.snapshot())
    if action=='add':
        ids=re.findall('[0-9]+',str(data.get('text') or ''))
        if not ids:
            return jsonify(ok=False,error='请至少输入一个编号'),400
        return queue.add(ids)
    return jsonify(ok=False,error='未知操作'),400
