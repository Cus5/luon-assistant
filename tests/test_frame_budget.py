from concurrent.futures import Future
from types import SimpleNamespace
from PIL import Image

from ui.orb import Orb, compose_frame
from ui.window import Window


def test_no_render_queue_and_drop_old_page():
    w = Window.__new__(Window)
    w.root = SimpleNamespace(state=lambda:"normal")
    w.s = SimpleNamespace(state="thinking")
    w.last_frame = w.phase = w.smooth = 0.
    w.orb_item, w.orb_zoom = 1, 100
    w.orb = Orb(64)
    w.orb_bg = Image.new("RGB",(64,64))
    jobs = []
    def submit(fn,*args):
        jobs.append((fn,args))
        return Future()
    w.renderer = SimpleNamespace(submit=submit)
    w.pending_frame = None
    w._animate(1)
    w._animate(2)
    assert len(jobs)==1
    fn,args = jobs[0]
    assert fn is compose_frame
    frame = fn(*args)
    assert frame.size == (100,100)
    w.orb_item = 2
    w.pending_frame[1].set_result(frame)
    w._animate(3)
    assert w.pending_frame[0]==2 and len(jobs)==2
    w.root.state = lambda:"iconic"
    w._animate(4)
    assert len(jobs)==2
