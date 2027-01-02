from ui import stage


def test_gradient_is_bounded_and_text_side_stays_dark(monkeypatch):
    sizes = []
    original = stage.backdrop

    def trace(w, h, radius):
        sizes.append((w,h))
        return original(w,h,radius)

    monkeypatch.setattr(stage, "backdrop", trace)
    stage.stage_glow.cache_clear()
    for w,h in [(380,275),(1500,1080),(3000,2160)]:
        args = (w,h,w*.18,w*.8)
        image = stage.stage_glow(*args)
        assert image.size == (w,h)
        assert image.getpixel((w-1,h//2)) == (11,14,24)
        assert image.getpixel((w//2,h//2))[2] > 24
        assert stage.stage_glow(*args) is image
    assert len(sizes)==3
    assert max(max(s) for s in sizes)<=600
    stage.stage_glow.cache_clear()
