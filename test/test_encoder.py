"""Hardware-independent checks: python -m unittest discover -s test."""
import unittest
from EncoderCtrl.EncoderCtrl import EncoderDecoder


class DecoderTests(unittest.TestCase):
    def decode(self, sequence, **settings):
        decoder = EncoderDecoder(1, 1, 1, **settings)
        events = []
        for index, (a, b) in enumerate(sequence):
            events.extend(decoder.update(a, b, 1, index * 0.001))
        return [event.delta for event in events]

    def test_both_directions_and_reverse(self):
        forward = [(0, 1), (0, 0), (1, 0), (1, 1)]
        backward = [(1, 0), (0, 0), (0, 1), (1, 1)]
        self.assertEqual(self.decode(forward + backward), [1, -1])
        self.assertEqual(self.decode(forward, reverse=True), [-1])

    def test_partial_reversal(self):
        self.assertEqual(self.decode([(0, 1), (0, 0), (0, 1), (1, 1)]), [])

    def test_invalid_transition_discards_partial_movement(self):
        self.assertEqual(self.decode([(0, 1), (1, 0), (1, 1)]), [])

    def test_detent_resolution(self):
        self.assertEqual(self.decode([(0, 1), (0, 0)], steps_per_detent=2), [1])

    def test_button_edges_are_immediate_and_unchanged_levels_do_not_repeat(self):
        decoder = EncoderDecoder(1, 1, 1)
        self.assertEqual([e.kind for e in decoder.update(1, 1, 0, 0.0)], ['pressed'])
        self.assertEqual(decoder.update(1, 1, 0, 0.001), [])
        self.assertEqual([e.kind for e in decoder.update(1, 1, 1, 0.002)], ['released'])
        self.assertEqual([e.kind for e in decoder.update(1, 1, 0, 0.003)], ['pressed'])
        self.assertEqual(decoder.update(1, 1, 0, 0.004), [])


if __name__ == '__main__':
    unittest.main()
