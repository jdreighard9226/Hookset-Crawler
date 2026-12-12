"""Cases from the first live FAOL run (Dec 12, 2026, 20 topics).

tests/fixtures/faol_first_run.jsonl holds lines copied from that run's
parsed_faol.jsonl: the adapter's output for each topic (title, tags, the
'Label: value' recipe lines), before mapping. No write-ups or photos.

That run was parsed before the adapter split titles on '|', so each record's
title goes through faol.split_title here, the same as a rerun from the cache.

Run from the crawler/ folder:  python -m unittest tests.test_faol_first_run -v
"""
import json
import re
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from hookset_crawl.adapters import faol
from hookset_crawl.mappings import Mappings, Vocab
from hookset_crawl.models import RawRecipe
from hookset_crawl.normalize import Normalizer
from hookset_crawl.text import hook_sizes, label_lines, title_case

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MAPS = Mappings.load(HERE.parent / "mappings")


def lookup_vocab() -> Vocab:
    """The lookup values from sql/02_lookups.sql, so the tests match a fresh database."""
    sql = (ROOT / "sql" / "02_lookups.sql").read_text(encoding="utf-8")
    names: dict[str, list[str]] = {}
    for m in re.finditer(r"INSERT INTO (\w+) \([^)]*\) VALUES(.*?);", sql, re.S):
        names.setdefault(m.group(1), []).extend(
            v.replace("''", "'") for v in re.findall(r"\(\s*'((?:[^']|'')*)'", m.group(2)))
    low = lambda table: {n.lower(): n for n in names[table]}
    return Vocab(
        fly_types=set(names["fly_type"]),
        colors=low("color"),
        components=low("component"),
        imitations=low("imitation"),
        hook_sizes={str(n) for n in range(1, 33)} | {f"{n}/0" for n in range(1, 6)},
        hook_brands=low("hook_brand"),
        material_categories=set(names["material_category"]),
        hooks=set(),                      # the hook table starts empty
        sources=set(names["source"]),
    )


VOCAB = lookup_vocab()


def load_fixture() -> dict[str, RawRecipe]:
    out = {}
    for line in (HERE / "fixtures" / "faol_first_run.jsonl").read_text(encoding="utf-8").splitlines():
        raw = RawRecipe.model_validate_json(line)
        name, aliases, originator = faol.split_title(raw.title)
        raw = raw.model_copy(update={"title": name, "aliases": aliases, "originator": originator})
        out[raw.source_ref.rsplit("/", 1)[-1]] = raw      # keyed by topic id
    return out


RAWS = load_fixture()


def clean(topic_id: str):
    n = Normalizer(VOCAB, MAPS)
    return n.clean(RAWS[topic_id]), n.review


def parts(c):
    return {(l.component, l.material, l.color) for l in c.lines}


def review(rows, field=None):
    return {(r.field, r.raw_value) for r in rows if field is None or r.field == field}


class FlyTypeTests(unittest.TestCase):
    def test_bass_bug_tag_is_topwater(self):
        c, _ = clean("63178")                       # Gnarly Beast, tag 'bass-bug'
        self.assertEqual(c.fly_type, "Topwater")

    def test_terrestrial_only_is_terrestrial(self):
        c, rows = clean("63154")                    # Grasshopper vatiation, tag 'terrestrial'
        self.assertEqual(c.fly_type, "Terrestrial")
        self.assertEqual(c.imitations, ["Terrestrial"])
        self.assertFalse(review(rows, "tag"))

    def test_pond_tag_is_water_not_a_problem(self):
        c, rows = clean("63108")                    # panfish emerger, tag 'pond'
        self.assertEqual((c.water, c.fly_type), ("Fresh", "Emerger"))
        self.assertNotIn(("tag", "pond"), review(rows))
        # the type came from the title word, and the review CSV says so
        self.assertTrue(any(r.field == "fly_type" and "emerger" in r.reason for r in rows))

    def test_type_from_hook_word(self):
        c, rows = clean("63098")                    # small yellow, pond only, 'Hook: scud 14'
        self.assertEqual(c.fly_type, "Nymph")
        self.assertIn(("fly_type", "hook line: scud 14"), review(rows))

    def test_type_from_known_pattern(self):
        c, _ = clean("63107")                       # Panfish Pat's Rubber Leg, pond only
        self.assertEqual((c.pattern_name, c.variant_name, c.fly_type), ("Pat's Rubber Legs", "Panfish", "Nymph"))

    def test_foam_title_is_foam(self):
        c, rows = clean("63109")                    # foam flies: no tags, 'foam' in the title
        self.assertEqual(c.fly_type, "Foam")
        self.assertTrue(any(r.field == "fly_type" and "Foam" in r.reason for r in rows))

    def test_foam_material_is_foam_only_as_a_last_resort(self):
        raw = RawRecipe(source="Fly Anglers Online", source_ref="x", title="Pond Thing",
                        lines=[{"part": "Body", "text": "black foam"}])
        c = Normalizer(VOCAB, MAPS).clean(raw)
        self.assertEqual(c.fly_type, "Foam")
        # a type from anything else wins: foam bodies on these stay as they were
        self.assertEqual(clean("63178")[0].fly_type, "Topwater")   # Gnarly Beast, bass-bug tag
        self.assertEqual(clean("63154")[0].fly_type, "Terrestrial")  # grasshopper, terrestrial tag
        raw = raw.model_copy(update={"title": "Foam Hopper", "fly_type": ["terrestrial"]})
        self.assertEqual(Normalizer(VOCAB, MAPS).clean(raw).fly_type, "Terrestrial")
        raw = raw.model_copy(update={"title": "Foam Thing", "fly_type": ["beetle"]})
        self.assertEqual(Normalizer(VOCAB, MAPS).clean(raw).fly_type, "Terrestrial")

    def test_a_type_tag_beats_terrestrial(self):
        raw = RawRecipe(source="Fly Anglers Online", source_ref="x", title="Pond Thing",
                        fly_type=["dry", "terrestrial"], lines=[{"part": "Body", "text": "dubbing"}])
        c = Normalizer(VOCAB, MAPS).clean(raw)
        self.assertEqual((c.fly_type, c.imitations), ("Dry", ["Terrestrial"]))

    def test_euro_nymph(self):
        n = Normalizer(VOCAB, MAPS)
        base = RawRecipe(source="Fly Anglers Online", source_ref="x", title="Pond Thing",
                         lines=[{"part": "Body", "text": "dubbing"}])
        self.assertEqual(n.clean(base.model_copy(update={"fly_type": ["euro-nymphing"]})).fly_type, "Euro Nymph")
        self.assertEqual(n.clean(base.model_copy(update={"title": "Pink Perdigon"})).fly_type, "Euro Nymph")
        self.assertEqual(n.clean(base.model_copy(update={"title": "Frenchie"})).fly_type, "Euro Nymph")
        # a plain nymph tag stays Nymph
        self.assertEqual(n.clean(base.model_copy(update={"fly_type": ["nymph"]})).fly_type, "Nymph")

    def test_new_imitation_tags(self):
        raw = RawRecipe(source="Fly Anglers Online", source_ref="x", title="Pond Thing",
                        fly_type=["streamer"], imitates=["crab", "sow-bug", "mouse", "shrimp", "frog", "flesh"],
                        lines=[{"part": "Body", "text": "dubbing"}])
        n = Normalizer(VOCAB, MAPS)
        c = n.clean(raw)
        self.assertEqual(c.imitations, ["Crab", "Sowbug", "Mouse", "Shrimp", "Frog", "Flesh"])
        self.assertFalse(review(n.review, "tag"))

    def test_spinner_and_cripple_words(self):
        n = Normalizer(VOCAB, MAPS)
        base = RawRecipe(source="Fly Anglers Online", source_ref="x", title="Rusty Spinner",
                         lines=[{"part": "Body", "text": "dubbing"}])
        self.assertEqual(n.clean(base).fly_type, "Dry")
        self.assertEqual(n.clean(base.model_copy(update={"title": "Pmd Cripple"})).fly_type, "Emerger")

    def test_migration_adds_every_new_lookup(self):
        mig = (ROOT / "sql" / "03_add_fly_types.sql").read_text(encoding="utf-8")
        for name in ("Foam", "Euro Nymph", "Terrestrial"):
            self.assertIn(name, VOCAB.fly_types)
            self.assertIn(f"'{name}'", mig)
        for name in ("Shrimp", "Crab", "Sowbug", "Frog", "Mouse", "Flesh"):
            self.assertIn(name.lower(), VOCAB.imitations)
            self.assertIn(f"'{name}'", mig)

    def test_no_type_anywhere_is_still_skipped(self):
        raw = RawRecipe(source="Fly Anglers Online", source_ref="x", title="Mystery Bug",
                        lines=[{"part": "Body", "text": "dubbing"}])
        n = Normalizer(VOCAB, MAPS)
        self.assertIsNone(n.clean(raw))
        self.assertIn(("fly_type", "(none)"), review(n.review))


class LineTests(unittest.TestCase):
    def test_metadata_labels_are_not_parts(self):
        c, rows = clean("63144")                    # Goat Parchment: 'Target species: Trout'
        self.assertFalse({v for f, v in review(rows, "component")})

    def test_placeholders_drop_quietly(self):
        c, rows = clean("63095")                    # olive soft hackle: Tail none, Wing none
        self.assertEqual({l.component for l in c.lines}, {"Thread", "Body", "Hackle"})
        self.assertFalse(review(rows, "material"))
        _, rows = clean("63067")                    # Hackle: optional as per video
        self.assertFalse(review(rows, "material"))
        _, rows = clean("63113")                    # Tail: non
        self.assertNotIn(("material", "non"), review(rows))

    def test_thread_line_with_only_a_color(self):
        c, rows = clean("63095")                    # Thread: green
        self.assertIn(("Thread", "Thread", "Green"), parts(c))

    def test_thread_match_body_is_a_note(self):
        c, rows = clean("63178")                    # Thread: match body
        thread = [l for l in c.lines if l.component == "Thread"][0]
        self.assertEqual((thread.material, thread.color, thread.notes), ("Thread", None, "match body"))
        self.assertFalse(review(rows))

    def test_unknown_thread_text_kept_in_notes(self):
        c, rows = clean("63144")                    # Thread: Kimono Silk
        self.assertIn(("Thread", "Thread", None), parts(c))
        self.assertIn(("thread", "Kimono Silk"), review(rows))

    def test_rubber_legs_under_hackle_go_on_legs(self):
        c, _ = clean("63121")                       # panfish fly, Hackle: rubber legs
        self.assertIn(("Legs", "Rubber legs", None), parts(c))
        self.assertNotIn("Hackle", {l.component for l in c.lines})

    def test_flash_rib_under_hackle_goes_on_rib(self):
        c, _ = clean("63129")                       # Hackle: small silver flash rib
        rib = [l for l in c.lines if l.component == "Rib"][0]
        self.assertEqual((rib.material, rib.color, rib.spec), ("Flash", "Silver", "small"))

    def test_new_materials_map(self):
        self.assertIn(("Body", "Alpaca", "Tan"), parts(clean("63091")[0]))          # tan alpaca roving
        self.assertIn(("Tail", "Biots", "White"), parts(clean("63091")[0]))         # white biots
        self.assertIn(("Wing", "Bear hair", "Black"), parts(clean("63113")[0]))     # black bear fur roots…a wisp
        self.assertIn(("Hackle", "Duck body feather", None), parts(clean("63095")[0]))
        self.assertIn(("Wing", "Congo hair", None), parts(clean("63154")[0]))
        self.assertIn(("Body", "Floss", "Red"), parts(clean("63102")[0]))

    def test_count_goes_to_notes(self):
        c, _ = clean("63102")                       # Wingcase: 1 strand black yarn
        wc = [l for l in c.lines if l.component == "Wing case"][0]
        self.assertEqual((wc.material, wc.color, wc.notes), ("Yarn", "Black", "1 strand"))

    def test_either_or_takes_the_choice_that_maps(self):
        c, rows = clean("63110")                    # Body: chocolate or hare's ear dubbing
        body = [l for l in c.lines if l.component == "Body"][0]
        self.assertEqual(body.material, "Hare's ear dubbing")
        self.assertIn("chocolate", body.notes)
        thread = [l for l in c.lines if l.component == "Thread"][0]   # chocolate 6/0 Danville
        self.assertEqual((thread.material, thread.spec, thread.notes), ("Thread", "6/0", "chocolate"))

    def test_your_choice_is_a_note(self):
        c, _ = clean("63113")                       # Body: thread colour your choice
        body = [l for l in c.lines if l.component == "Body"][0]
        self.assertEqual((body.material, body.notes), ("Thread", "colour your choice"))


class HookTests(unittest.TestCase):
    def test_sizes_without_a_brand(self):
        expect = {"63113": ["16"], "63121": ["14"], "63129": ["18"],
                  "63144": ["14"], "63095": ["10"], "63178": ["8"]}
        for topic, sizes in expect.items():
            if topic not in RAWS:
                continue
            c, rows = clean(topic)
            self.assertEqual(c.sizes, sizes, topic)
            self.assertFalse(review(rows, "hook"), topic)

    def test_bead_on_hook_line_becomes_a_bead(self):
        c, _ = clean("63091")                       # Hook: size 10 glass bead head
        self.assertEqual(c.sizes, ["10"])
        self.assertIn(("Bead", "Glass bead", None), parts(c))

    def test_model_not_in_hook_table_is_still_reported(self):
        _, rows = clean("63110")                    # Mustad 94845
        self.assertIn(("hook", "Mustad 94845"), review(rows))

    def test_hook_sizes_text(self):
        self.assertEqual(hook_sizes("Mustad 94845"), None)
        self.assertEqual(hook_sizes("# 16 TO"), ["16"])
        self.assertEqual(hook_sizes("size 19 Aberdeen 3261"), ["19"])
        self.assertEqual(hook_sizes("TMC 2487 2X short #18"), ["18"])
        self.assertEqual(hook_sizes("TMC 100, sizes 12-16"), ["16", "14", "12"])


class NameTests(unittest.TestCase):
    def test_color_isnt_peeled_off_an_unknown_name(self):
        c, rows = clean("63091")                    # tan alpaca
        self.assertEqual((c.pattern_name, c.variant_name, c.colors), ("Tan Alpaca", "Original", []))
        self.assertIn(("pattern_name", "Tan Alpaca"), review(rows))
        c, _ = clean("63095")
        self.assertEqual(c.pattern_name, "Olive Soft Hackle")

    def test_known_name_plural(self):
        c, _ = clean("63102")                       # Panfish Bitch Creeks
        self.assertEqual((c.pattern_name, c.variant_name), ("Bitch Creek", "Panfish"))

    def test_title_with_bars_and_by(self):
        raw = RAWS["63067"]
        self.assertEqual(raw.title, "TAN CADDIS")
        self.assertEqual(raw.aliases, ["Broomstick Caddis", "Bearstick Caddis"])
        self.assertEqual(raw.originator, "John Wilson")
        c, _ = clean("63067")
        self.assertEqual((c.pattern_name, c.originator), ("Tan Caddis", "John Wilson"))

    def test_title_case(self):
        self.assertEqual(title_case("panfish fly"), "Panfish Fly")
        self.assertEqual(title_case("Another small one"), "Another Small One")
        self.assertEqual(title_case("Pat's Rubber Leg"), "Pat's Rubber Leg")
        self.assertEqual(title_case("CDC Caddis"), "CDC Caddis")

    def test_stated_colors_still_split(self):
        # V1 states the color, so it still makes the variant even for an unknown name
        raw = RawRecipe(source="Hookset V1 seed", source_ref="x", title="Olive Sparkle Minnow",
                        fly_type=["Streamer"], colors=["Olive"])
        c = Normalizer(VOCAB, MAPS).clean(raw)
        self.assertEqual((c.pattern_name, c.variant_name, c.colors), ("Sparkle Minnow", "Olive", ["Olive"]))


class AdapterTests(unittest.TestCase):
    def test_bold_label_stays_on_its_line(self):
        html = "<p><strong>Hook:</strong> TMC 100<br><strong>Thread:</strong> Black 8/0</p>"
        self.assertEqual(label_lines(faol.post_text(BeautifulSoup(html, "html.parser"))),
                         [("Hook", "TMC 100"), ("Thread", "Black 8/0")])

    def test_label_on_its_own_line(self):
        html = "<p><b>Hook:</b></p><p>Daiichi 1560 #12</p><ul><li>Body: peacock herl</li></ul>"
        self.assertEqual(label_lines(faol.post_text(BeautifulSoup(html, "html.parser"))),
                         [("Hook", "Daiichi 1560 #12"), ("Body", "peacock herl")])

    def test_quoted_posts_are_left_out(self):
        html = "<aside class='quote'><blockquote>Hook: someone else's</blockquote></aside><p>Body: foam</p>"
        self.assertEqual(label_lines(faol.post_text(BeautifulSoup(html, "html.parser"))), [("Body", "foam")])


if __name__ == "__main__":
    unittest.main()
