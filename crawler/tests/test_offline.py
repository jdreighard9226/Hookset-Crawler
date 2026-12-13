"""Offline checks for the parsers and the normalizer.

The page bodies below are MADE UP to match the shape of a Discourse topic and a
Wikipedia infobox. They are not crawled data and never go in the seed. They only
prove the code paths run; real pages will show what needs changing.

Run from the crawler/ folder:  python -m unittest tests.test_offline -v
"""
import unittest
from pathlib import Path

from hookset_crawl.adapters import faol, wikipedia
from hookset_crawl.mappings import Mappings, Vocab
from hookset_crawl.normalize import Normalizer
from hookset_crawl.text import parse_sizes, slugify, split_material

MAPS = Mappings.load(Path(__file__).resolve().parent.parent / "mappings")

# A vocab with the lookup values, so these tests don't need a database.
VOCAB = Vocab(
    fly_types={"Dry", "Emerger", "Wet", "Nymph", "Streamer", "Topwater", "Egg & Worm", "Salmon & Steelhead"},
    colors={k: v for k, v in ((c.lower(), c) for c in
            ["Black", "Olive", "Tan", "Ginger", "Gold", "Copper", "Light Olive", "Chartreuse", "White", "Natural"])},
    components={c.lower(): c for c in ["Thread", "Bead", "Tail", "Rib", "Body", "Thorax", "Wing", "Hackle", "Head"]},
    imitations={c.lower(): c for c in ["Caddis", "Mayfly", "Leech", "Baitfish"]},
    hook_sizes={str(n) for n in range(1, 33)} | {f"{n}/0" for n in range(1, 6)},
    hook_brands={"tiemco": "Tiemco", "daiichi": "Daiichi"},
    material_categories={"Thread", "Wire", "Hair", "Feather", "Dubbing", "Bead", "Fur", "Chenille & Yarn", "Flash"},
    hooks={("Tiemco", "100")},
    sources={"Fly Anglers Online", "Wikipedia", "Hookset V1 seed"},
)

FAKE_TOPIC = {
    "title": "Olive Elk Hair Caddis",
    "tags": ["dry-fly", {"name": "caddis"}, "trout"],
    "post_stream": {"posts": [{"cooked": (
        "<p>Some write-up we never keep.</p>"
        "<p>Hook: TMC 100, sizes 12-16<br>Thread: Olive 8/0<br>Rib: Gold wire, fine<br>"
        "Body: Light Olive superfine dubbing<br>Hackle: Ginger hackle, palmered<br>"
        "Wing: Elk hair<br>Sparkle: Something odd</p>"
        "<p><a href='https://www.youtube.com/watch?v=abc'>video</a></p>")}]},
}

FAKE_WIKITEXT = """Intro text.
{{Infobox fly
| name = Test Caddis
| type = [[Dry fly]]
| imitates = [[Caddisfly|Caddis]]
| creator = A. Tier
| year = 1957
| othernames = Test Deer Caddis
| sizes = 10-20
| thread = Tan 8/0
| body = Tan dubbing
| wing = Elk hair<ref>a book</ref>
}}
More text."""


class TextTests(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(parse_sizes("#14"), ["14"])
        self.assertEqual(parse_sizes("12-16"), ["16", "14", "12"])
        self.assertEqual(parse_sizes("12, 14 and 18"), ["12", "14", "18"])
        self.assertEqual(parse_sizes("2/0 - 2"), ["2", "1", "1/0", "2/0"])
        self.assertIsNone(parse_sizes("various"))

    def test_slug(self):
        self.assertEqual(slugify("Dave's Hopper"), "daves-hopper")

    def test_split_material(self):
        self.assertEqual(split_material("Olive 8/0"), ("Olive", "8/0", None))
        self.assertEqual(split_material("Ginger hackle, palmered"), ("Ginger hackle", None, "palmered"))


class FaolTests(unittest.TestCase):
    def test_parse_and_normalize(self):
        raw = faol.parse_topic(FAKE_TOPIC, "https://example.invalid/t/x/1")
        self.assertEqual(raw.tutorial_url, "https://www.youtube.com/watch?v=abc")
        self.assertEqual([l.part for l in raw.lines][:2], ["Hook", "Thread"])

        n = Normalizer(VOCAB, MAPS)
        c = n.clean(raw)
        # the color only splits off because Elk Hair Caddis is in pattern_names.csv
        self.assertEqual((c.pattern_name, c.variant_name, c.fly_type), ("Elk Hair Caddis", "Olive", "Dry"))
        self.assertEqual(c.imitations, ["Caddis"])
        self.assertEqual(c.colors, ["Olive"])
        self.assertEqual(c.sizes, ["16", "14", "12"])
        self.assertEqual(c.hooks, [("Tiemco", "100")])
        parts = {(l.component, l.material, l.color) for l in c.lines}
        self.assertIn(("Body", "Superfine dubbing", "Light Olive"), parts)
        self.assertIn(("Hackle", "Rooster hackle", "Ginger"), parts)
        self.assertIn(("Thread", "Thread", "Olive"), parts)
        # 'Sparkle' isn't a known part and 'trout' is an ignored tag, so one review row each kind
        self.assertIn(("component", "Sparkle"), {(r.field, r.raw_value) for r in n.review})


class WikipediaTests(unittest.TestCase):
    def test_infobox(self):
        raw = wikipedia.parse_infobox(FAKE_WIKITEXT, "Test Caddis", "https://example.invalid/wiki/x",
                                      MAPS.wikipedia_fields)
        self.assertEqual(raw.originator, "A. Tier")
        self.assertEqual(raw.aliases, ["Test Deer Caddis"])
        self.assertEqual(raw.typical_sizes, ["10-20"])
        self.assertEqual({l.part: l.text for l in raw.lines}["wing"], "Elk hair")
        c = Normalizer(VOCAB, MAPS).clean(raw)
        self.assertEqual((c.fly_type, c.year, c.typical_small, c.typical_large), ("Dry", 1957, "20", "10"))


if __name__ == "__main__":
    unittest.main()
