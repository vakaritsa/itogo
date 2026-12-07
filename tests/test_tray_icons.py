from PIL import Image

from transcriber.tray_icons import icon_for, STATES


def test_every_state_has_icon():
    for name in STATES:
        img = icon_for(name)
        assert isinstance(img, Image.Image)
        assert img.size == (32, 32)
        assert img.mode == "RGBA"


def test_unknown_state_falls_back_to_idle():
    assert icon_for("что-то").tobytes() == icon_for("idle").tobytes()


def test_states_are_visually_distinct():
    # разные состояния — разные картинки (форма несёт смысл)
    seen = {name: icon_for(name).tobytes() for name in STATES}
    assert len(set(seen.values())) == len(STATES)
