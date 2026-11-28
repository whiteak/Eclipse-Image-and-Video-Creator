import threading
import unittest

from freevideo_engine.image_gen.service import Service


def running(**changes):
    service = Service.__new__(Service)
    service.__dict__.update(source=('generate', {'prompt': 'a cat'}), cancel_asked=False, closed=False, yielding=True,
                            pending=[], key='job1', state={'phase': 'progress'}, preview=None, context=object(),
                            _busy=True, queue_thread=threading.current_thread(), queue_wake=threading.Event())
    service.__dict__.update(changes)
    return service


class PictureWaitsTest(unittest.TestCase):
    def test_video_start_queues_the_picture_again(self):
        service = running(pending=[dict(key='job2', state=dict(phase='queued', queue_position=1))])
        self.assertTrue(service.requeue_for_video())
        self.assertEqual([p['key'] for p in service.pending], ['job1', 'job2'])
        self.assertEqual(service.pending[0]['value'], {'prompt': 'a cat'})
        self.assertEqual(service.pending[1]['state']['queue_position'], 2)
        self.assertEqual((service.key, service._busy), (None, False))

    def test_page_cancel_still_cancels(self):
        self.assertFalse(running(cancel_asked=True).requeue_for_video())
        self.assertFalse(running(yielding=False).requeue_for_video())          # stopped for another reason
        self.assertTrue(running(yielding=False).requeue_for_video('busy_video'))


if __name__ == '__main__':
    unittest.main()
