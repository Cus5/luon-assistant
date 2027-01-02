"""Exercise the desktop listener without a microphone, network, or live assistant."""
import unittest
from unittest.mock import Mock
import numpy as np

from assistant.config import Config, load_config
from assistant.ears import FRAME_SAMPLES, UtteranceDetector, split_wake_word
from ui.session import Session


class RonWakeTest(unittest.TestCase):
    def test_names(self):
        for config in (Config(), load_config()):
            names = config.all_wake_words()
            for heard in ("론", "론아!", "론 야", "루온"):
                self.assertEqual(split_wake_word(heard, names), (True, ""))
            for heard in ("론,지금 몇 시야", "론아 지금 몇 시야", "론…지금 몇 시야"):
                self.assertEqual(split_wake_word(heard,names), (True, "지금 몇 시야"))
            for other in ("물론", "결론부터", "이론", "론칭 일정", "론이 뭐야", "드론"):
                self.assertFalse(split_wake_word(other,names)[0])
        self.assertFalse(split_wake_word("론", ["루온"])[0])

    def test_short_call_only_in_standby(self):
        s = Session(load_config(), mic=True, sound=False)
        s.ears = Mock(detector=UtteranceDetector())
        s.ears.listen.return_value = "론"
        s._cue, s._say, s._ask = Mock(), Mock(), Mock()
        s._listen()
        s._say.assert_called_once_with("네, 듣고 있어요.", "wake")
        s._ask.assert_not_called()
        def detects(length):
            detector = s.ears.detector
            return any(detector.feed(np.full(FRAME_SAMPLES,n,dtype=np.int16)) is not None
                       for n in [0]*24 + [3000]*length + [0]*40)
        self.assertFalse(detects(3))
        self.assertTrue(detects(5))
        s.until = float("inf")
        s.ears.listen.return_value = "론,메모 확인"
        s._listen()
        s._ask.assert_called_once_with("메모 확인")
        self.assertFalse(detects(5))
        self.assertTrue(detects(9))
