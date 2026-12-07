from freevideo_engine import comfy_quit, proxy_identity


class Queue:
    def __init__(self, running=(), pending=()):
        self.value = (list(running), list(pending))

    def get_current_queue(self):
        return self.value


class Films:
    def __init__(self, rows):
        self.rows = rows

    def list(self, status=None, limit=None):
        return self.rows


class Jobs:
    def __init__(self, active=(), films=()):
        self._active = list(active)
        self.productions = Films(list(films))

    def active(self):
        return self._active


def test_only_direct_loopback_with_header():
    ok = {comfy_quit.HEADER: 'yes'}
    assert comfy_quit.from_this_computer('127.0.0.1', ok)
    assert comfy_quit.from_this_computer('::1', ok)
    assert not comfy_quit.from_this_computer('127.0.0.1', {})
    assert not comfy_quit.from_this_computer('192.168.1.20', ok)
    assert not comfy_quit.from_this_computer('', ok)
    assert not comfy_quit.from_this_computer('127.0.0.1', dict(ok, **{proxy_identity.HEADER: 'x'}))


def test_running_work_lists_what_would_be_lost():
    assert comfy_quit.running_work(Queue(), Jobs()) == []
    assert comfy_quit.running_work(None, None) == []
    work = comfy_quit.running_work(Queue(running=[1], pending=[2, 3]),
                                   Jobs(active=[{}], films=[dict(status='shooting', paused=False), dict(status='shooting', paused=True),
                                                               dict(status='needs_choice', paused=False), dict(status='ready'),
                                                               dict(status='joining', stalled=True)]))
    assert work == ['1 picture/video generation running', '2 waiting in the queue',
                    '1 agent job(s) running', '1 film(s) being made']


def test_stop_interrupts_then_hard_stop_is_armed():
    calls = []

    class Loop:
        def call_later(self, delay, fn):
            calls.append(delay)
            fn()

    timer = comfy_quit.stop_process(Loop(), interrupt=lambda: calls.append('int'), hard_exit=lambda: calls.append('exit'))
    timer.cancel()
    assert calls == [comfy_quit.GRACE_SECONDS, 'int']
