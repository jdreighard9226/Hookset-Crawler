"""Turn RawRecipe into CleanRecipe, using only the vocab and mapping files.

The one rule: never invent a value. If a color, material, part, hook or tag
doesn't map, that piece is left out of the clean record and a ReviewRow says why.
A recipe with no fly type can't be loaded at all (pattern.fly_type_id is NOT NULL),
so it is dropped whole and logged. So is a casual post that isn't one fly pattern
(casual_words.csv): it's held back and flagged for review.
"""
from __future__ import annotations

import re
from typing import NamedTuple

from .mappings import Mappings, Material, Vocab, key
from .models import CleanLine, CleanRecipe, RawLine, RawRecipe, ReviewRow
from .text import hook_sizes, parse_sizes, slugify, split_material, title_case

HOOK_MODEL = re.compile(r"([A-Za-z][A-Za-z.\- ]{1,20}?)\s*#?\s*([A-Z]{0,3}\d{2,5}[A-Z]{0,4})\b")
# 'size 10 glass bead head' names a bead, not a hook. Only the bead words move to a Bead line.
BEAD_ON_HOOK = re.compile(r"(?i)\b((?:(?:glass|brass|tungsten|gold|silver|copper|black|nickel)\s+)*bead)(?:\s*-?\s*head)?\b")
# 'colour your choice', 'or your choice': not a material, kept in the notes
CHOICE = re.compile(r"(?i)\b(?:or\s+)?(?:colou?r\s+)?(?:of\s+)?your\s+choice\b")
# '1 strand black yarn': the count goes to the notes
COUNT = re.compile(r"(?i)^\s*(\d+\s+(?:strands?|pieces?|pairs?|fibers?|fibres?|wraps?|turns?)(?:\s+of)?)\s+")
NOTES_MAX = 200   # recipe_line.notes is VARCHAR(200)


class Normalizer:
    def __init__(self, vocab: Vocab, maps: Mappings):
        self.vocab = vocab
        self.maps = maps
        self.review: list[ReviewRow] = []

    # ---------- entry point ----------

    def clean(self, raw: RawRecipe) -> CleanRecipe | None:
        self._raw = raw
        raw = self._route_lines(raw)
        if raw.source not in self.vocab.sources:
            raise ValueError(f"source {raw.source!r} is not in the source table")

        variant_words, pattern_name = self._split_title(raw.title, raw.colors)
        if not pattern_name:
            self._log("parse", raw.title, "title is only color or modifier words")
            return None
        if self._casual(raw.title):
            return None

        fly_type, water, imitations = self._tags(raw)
        self._styles_from_page(raw)
        if fly_type is None:
            fly_type = self._infer_type(raw, pattern_name)
        if fly_type is None:
            self._log("fly_type", "; ".join(raw.fly_type) or "(none)", "no fly type mapped, recipe skipped")
            return None
        fly_type, passed_over = self._more_specific(fly_type, raw)
        other_types = []
        for t in self._tag_types + ([passed_over] if passed_over else []):
            if t != fly_type and t not in other_types:
                other_types.append(t)

        colors = self._colors(raw.colors) if raw.colors else self._colors_from_words(variant_words)
        sizes = self._sizes(raw.sizes, "size")
        typical = self._sizes(raw.typical_sizes, "typical_size")
        small, large = (_ends(typical) if typical else (None, None))
        variant_name = " ".join(variant_words) or "Original"

        return CleanRecipe(
            source=raw.source,
            source_ref=raw.source_ref,
            pattern_name=pattern_name,
            pattern_slug=slugify(pattern_name),
            variant_name=variant_name,
            variant_slug=slugify(variant_name),
            fly_type=fly_type,
            other_types=other_types,
            water=water,
            imitations=imitations,
            target_fish=self._fish(raw),
            style_tags=self._styles,
            originator=(raw.originator or None),
            year=_year(raw.year),
            aliases=[a for a in raw.aliases if key(a) != key(pattern_name)],
            colors=colors,
            sizes=sizes,
            typical_small=small,
            typical_large=large,
            hooks=self._hooks(raw.hooks),
            lines=self._lines(raw),
            tutorial_url=raw.tutorial_url,
        )

    # ---------- pieces ----------

    def _route_lines(self, raw: RawRecipe) -> RawRecipe:
        """Recipe labels like 'Hook:' or 'Size:' aren't fly parts.

        components.csv maps them to @hook, @size, @originator or @skip, and
        this moves them to the right field before the parts are mapped.
        """
        raw = raw.model_copy(deep=True)
        keep = []
        for line in raw.lines:
            target = self.maps.components.get(key(line.part), "")
            if target == "@hook":
                text = line.text
                bead = BEAD_ON_HOOK.search(text)
                if bead:
                    keep.append(RawLine(part="Bead", text=bead.group(1)))
                    text = re.sub(r"\s+", " ", text[:bead.start()] + text[bead.end():]).strip(" ,")
                raw.hooks.append(text)
                # a size on a Hook line counts with or without the word 'size': 'Nymph 14', '# 16'
                sizes = hook_sizes(text)
                if sizes:
                    raw.sizes.append(", ".join(sizes))
            elif target == "@size":
                raw.sizes.append(line.text)
            elif target == "@originator":
                raw.originator = raw.originator or line.text
            elif target == "@fish":
                raw.target_fish.append(line.text)
            elif target == "@skip":
                continue
            else:
                keep.append(line)
        raw.lines = keep
        return raw

    def _split_title(self, title: str, stated_colors: list[str] | None = None) -> tuple[list[str], str]:
        """'Olive Beadhead Woolly Bugger' -> (['Olive', 'Beadhead'], 'Woolly Bugger').

        Leading words that are colors or modifiers make the variant name.
        Everything after the first other word is the pattern name.
        """
        title = re.sub(r"\s*\(.*?\)\s*", " ", title).strip()      # drop '(Al Troth)'
        title = title_case(title)                                    # 'tan alpaca' -> 'Tan Alpaca'
        words = title.split()
        self._known_type = None
        self._known_name = None

        # 1. A known pattern name at the end of the title wins (mappings/pattern_names.csv).
        #    A plural title matches too: 'Panfish Bitch Creeks'.
        for k in range(len(words)):
            tail = key(" ".join(words[k:]))
            known = self.maps.pattern_names.get(tail)
            if known is None and tail.endswith("s"):
                known = self.maps.pattern_names.get(tail[:-1])
            if known:
                self._known_name = known
                self._known_type = self.maps.pattern_types.get(known)
                return self._style_check(words[:k], known)

        # 2. With no colors stated by the source (FAOL, Wikipedia), the title is the fly's
        #    name as its author wrote it. Peeling color words off an unknown name makes up
        #    pattern names nobody uses ('Tan Alpaca' -> 'Alpaca'), so the title stays whole.
        #    Add the base name to pattern_names.csv to make the color a variant.
        if not stated_colors:
            if len(words) > 1 and self._color(words[0]):
                self._log("pattern_name", title, "starts with a color but the rest isn't in pattern_names.csv: "
                                                 "kept whole (add the base name there to make the color a variant)")
            if len(words) == 1:
                self._log("pattern_name", title, "one-word pattern name: check it, or add it to pattern_names.csv")
            return [], title

        # 3. When the source states the color ('Royal' for 'Royal Stimulator'), that exact
        #    text at the front is the variant, even if it isn't a color we know.
        i = self._stated_prefix(words, stated_colors or [])

        # 4. Peel further leading color and modifier words off the front.
        while i < len(words) - 1:
            two = key(" ".join(words[i:i + 2]))
            if two in self.vocab.colors or two in self.maps.colors:
                i += 2
                continue
            one = key(words[i]).strip(",")
            if one == "and" and i > 0:          # 'Black and Yellow Clouser'
                i += 1
                continue
            if one in self.vocab.colors or one in self.maps.colors or one in self.maps.modifiers:
                i += 1
                continue
            break
        if i and key(words[i - 1]) == "and":      # 'and' only counts between two colors
            i -= 1
        rest = words[i:]
        if len(rest) == 1:
            self._log("pattern_name", rest[0], "one-word pattern name: check it, or add it to pattern_names.csv")
        return self._style_check(words[:i], " ".join(rest))

    def _style_check(self, variant_words: list[str], pattern: str) -> tuple[list[str], str]:
        """'Parachute' in the variant words moves back into the pattern name."""
        for j, w in enumerate(variant_words):
            if key(w) in self.maps.styles:
                return variant_words[:j], " ".join(variant_words[j:] + [pattern])
        return variant_words, pattern

    def _stated_prefix(self, words: list[str], stated: list[str]) -> int:
        for text in stated:
            want = [key(w) for w in re.split(r"[\s/]+", text) if w and key(w) != "and"]
            i, got = 0, 0
            while i < len(words) and got < len(want):
                w = key(words[i])
                if w == "and":
                    i += 1
                    continue
                if w != want[got]:
                    break
                i += 1
                got += 1
            if got == len(want) and want and i < len(words):   # never swallow the whole title
                return i
        return 0

    def _tags(self, raw: RawRecipe):
        """Tags -> (main type, water, imitations). Also sets, for the steps after it:
        _tag_types (every type a tag names, in order), _tag_types_if_none (the default
        types of tags like 'terrestrial' or 'mouse'), _styles and _tag_fish."""
        water, imitations = "Fresh", []
        waters = set()
        self._tag_types, self._tag_types_if_none = [], []
        self._styles, self._tag_fish = [], []
        for tag in raw.fly_type + raw.water + raw.imitates:
            k = key(tag)
            hit = self.maps.tags.get(k)
            if hit is None and "-" in k:                 # FAOL tags are slugs: 'bass-bug', 'wet-fly'
                hit = self.maps.tags.get(k.replace("-", " "))
                k = k.replace("-", " ") if hit else k
            fish = self.maps.target_fish.get(k) or self.maps.target_fish.get(k.replace("-", " "))
            if fish:
                self._add_fish(fish, tag)
            if hit is not None and k in self.maps.tag_type_if_none:
                self._tag_types_if_none.append(self.maps.tag_type_if_none[k])
            if hit is None:
                # a type name written exactly as our lookup spells it needs no mapping line
                if tag in self.vocab.fly_types:
                    hit = ("fly_type", tag)
                elif key(tag) in self.vocab.imitations:
                    hit = ("imitation", self.vocab.imitations[key(tag)])
                elif fish:
                    continue
                else:
                    self._log("tag", tag, "tag not in mappings/tags.csv")
                    continue
            kind, value = hit
            if kind == "fly_type" and value not in self._tag_types:
                self._tag_types.append(value)
            elif kind == "water":
                waters.add(value)
            elif kind == "imitation" and value not in imitations:
                imitations.append(value)
            elif kind == "style":
                self._add_style(value, tag)
        if waters == {"Salt"}:
            water = "Salt"
        elif len(waters) > 1:
            water = "Both"
        return (self._tag_types[0] if self._tag_types else None), water, imitations

    def _add_style(self, name: str, raw_value: str) -> None:
        if key(name) not in self.vocab.style_tags:
            self._log("style_tag", raw_value, f"style tag {name!r} isn't in the style_tag table")
        elif self.vocab.style_tags[key(name)] not in self._styles:
            self._styles.append(self.vocab.style_tags[key(name)])

    def _add_fish(self, name: str, raw_value: str) -> None:
        if key(name) not in self.vocab.target_fish:
            self._log("target_fish", raw_value, f"fish {name!r} isn't in the target_fish table")
        elif self.vocab.target_fish[key(name)] not in self._tag_fish:
            self._tag_fish.append(self.vocab.target_fish[key(name)])

    def _styles_from_page(self, raw: RawRecipe) -> None:
        """Foam: from the word 'foam' in the title or a foam material on a recipe line."""
        if "foam" not in self.vocab.style_tags:
            return
        if re.search(r"(?i)\bfoam\b", raw.title):
            self._add_style("Foam", raw.title)
            return
        for line in raw.lines:
            m = self._map_text(line.text, ending=False)
            if m.material is not None and m.material.category == "Foam":
                self._add_style("Foam", line.text)
                return

    def _fish(self, raw: RawRecipe) -> list[str]:
        """Tag fish, then the fish named on 'Target species:' lines ('trout, bluegill')."""
        names = sorted(self.maps.target_fish, key=len, reverse=True)
        for text in raw.target_fish:
            padded = " " + re.sub(r"[^a-z0-9' ]+", " ", key(text)) + " "
            found = False
            for name in names:
                if f" {name} " in padded:
                    self._add_fish(self.maps.target_fish[name], text)
                    padded = padded.replace(f" {name} ", "  ")
                    found = True
            if not found:
                self._log("target_fish", text, "no fish in mappings/target_fish.csv on this line")
        return self._tag_fish

    def _casual(self, title: str) -> bool:
        """A casual forum post, not one fly pattern: held back and flagged for review."""
        if self._known_name or key(title) in self.maps.casual_ok:
            return False
        words = re.sub(r"[^a-z0-9' ]+", " ", key(title)).split()
        padded = " " + " ".join(words) + " "
        phrase = next((p for p in self.maps.casual_phrases if f" {p} " in padded), None)
        generic = bool(words) and all(w in self.maps.casual_generic or self._color(w) for w in words)
        if phrase or generic:
            why = f"the word '{phrase}'" if phrase else "only general words and colors"
            self._log("casual", title, f"looks like a casual post, not one fly pattern ({why}): held back. "
                                       "To load it, add the title to mappings/casual_ok.csv")
            return True
        return False

    def _infer_type(self, raw: RawRecipe, pattern_name: str) -> str | None:
        """When no tag names a fly type, look for one the page or the mapping files do state.

        In order: the known pattern's type (pattern_names.csv), a type word in the title,
        a type word on the Hook line ('size 12 dry fly', 'scud 14'), a tag's
        type_if_none (tags.csv: terrestrial -> Terrestrial, mouse -> Topwater), then
        Topwater for a foam fly. Word and foam matches go to the review CSV.
        """
        if self._known_type:
            return self._known_type
        for where, texts in (("title", [raw.title]), ("hook line", raw.hooks)):
            for text in texts:
                word = self._type_word(text)
                if word:
                    fly_type = self.maps.type_words[word]
                    self._log("fly_type", f"{where}: {text}",
                              f"no type tag; set to {fly_type} from the word '{word}': check it")
                    return fly_type
        if self._tag_types_if_none:
            return self._tag_types_if_none[0]
        # A foam fly with nothing else to go on floats: Topwater, flagged for review.
        if "Foam" in self._styles and "Topwater" in self.vocab.fly_types:
            self._log("fly_type", raw.title, "no type on the page; foam fly set to Topwater: check it")
            return "Topwater"
        return None

    def _more_specific(self, fly_type: str, raw: RawRecipe) -> tuple[str, str | None]:
        """type_priority.csv: when the page also names a more specific type, that one wins
        and the first is kept as a second type. Dry + terrestrial -> Terrestrial, Dry."""
        for better in self.maps.type_over.get(fly_type, []):
            if better not in self.vocab.fly_types:
                continue
            if better in self._tag_types or better in self._tag_types_if_none or self._known_type == better:
                return better, fly_type
            word = self._type_word(raw.title)
            if word and self.maps.type_words[word] == better:
                self._log("fly_type", f"title: {raw.title}",
                          f"{fly_type} by tag, {better} from the word '{word}': set to {better}, check it")
                return better, fly_type
        return fly_type, None

    def _type_word(self, text: str) -> str | None:
        padded = " " + re.sub(r"[^a-z0-9' ]+", " ", key(text)) + " "
        for word in sorted(self.maps.type_words, key=len, reverse=True):
            if f" {word} " in padded:
                return word
        return None

    def _color(self, text: str) -> str | None:
        k = key(text)
        return self.vocab.colors.get(k) or self.maps.colors.get(k)

    def _colors(self, texts: list[str]) -> list[str]:
        out = []
        for t in texts:
            for part in re.split(r"\s*(?:/|,| and |&)\s*", t):
                if not part:
                    continue
                c = self._color(part)
                if c is None:
                    self._log("color", part, "color not in lookup or mappings/colors.csv")
                elif c not in out:
                    out.append(c)
        return out

    def _colors_from_words(self, words: list[str]) -> list[str]:
        out, i = [], 0
        while i < len(words):
            two = self._color(" ".join(words[i:i + 2])) if i + 1 < len(words) else None
            if two:
                out.append(two); i += 2; continue
            one = self._color(words[i])
            if one and one not in out:
                out.append(one)
            i += 1
        return out

    def _sizes(self, texts: list[str], field: str) -> list[str]:
        out = []
        for t in texts:
            labels = parse_sizes(t)
            if labels is None:
                self._log(field, t, "no hook size found in text")
                continue
            for label in labels:
                if label not in self.vocab.hook_sizes:
                    self._log(field, label, "not a hook size in the lookup")
                elif label not in out:
                    out.append(label)
        return out

    def _hooks(self, texts: list[str]) -> list[tuple[str, str]]:
        out = []
        for t in texts:
            matches = HOOK_MODEL.findall(t)
            matched_any = False
            for brand_text, model in matches:
                brand = self.maps.hook_brands.get(key(brand_text)) or self.vocab.hook_brands.get(key(brand_text))
                if brand is None:
                    continue
                matched_any = True
                if (brand, model) not in self.vocab.hooks:
                    self._log("hook", f"{brand} {model}", "hook model not in hook table yet")
                elif (brand, model) not in out:
                    out.append((brand, model))
            if not matched_any and self._hook_leftover(t):
                self._log("hook", t, "no brand and model recognised")
        return out

    def _hook_leftover(self, text: str) -> str:
        """What's left of a Hook line once sizes, type words and filler are taken out.

        'Klinkhammer size 18' and 'size 12 dry fly' leave nothing: the size is already
        kept and there's no model to look for. 'Aberdeen 3261' leaves '3261'.
        """
        t = re.sub(r"[^a-z0-9/' ]+", " ", key(text))
        t = re.sub(r"\b\d{1,2}/0\b|\b\d{1,2}\b", " ", t)
        padded = f" {t} "
        for word in sorted(set(self.maps.type_words) | self.maps.hook_words, key=len, reverse=True):
            padded = padded.replace(f" {word} ", "  ")
        return " ".join(padded.split())

    def _lines(self, raw: RawRecipe) -> list[CleanLine]:
        lines: list[CleanLine] = []
        positions: dict[str, int] = {}
        thread = self.maps.materials.get("thread")
        components = set(self.vocab.components.values())

        def add(component, material, color, spec, notes):
            if material.category not in self.vocab.material_categories:
                self._log("material", material.name, f"category {material.category!r} not in lookup")
                return
            if material.component:                    # 'rubber legs' under Hackle goes on Legs
                if material.component in components:
                    component = material.component
                else:
                    self._log("component", material.component, f"materials.csv puts {material.name} here, "
                                                                "but it isn't in the component table")
            positions[component] = positions.get(component, 0) + 1
            lines.append(CleanLine(component=component, position=positions[component],
                                   material=material.name, material_category=material.category,
                                   material_is_synthetic=material.is_synthetic,
                                   color=color, spec=spec, notes=_clip(notes)))

        for line in raw.lines:
            component = self.maps.components.get(key(line.part)) or self.vocab.components.get(key(line.part))
            if component is None:
                self._log("component", line.part, "recipe label not in mappings/components.csv")
                continue
            text = re.sub(r"\s+", " ", line.text).strip()

            action = self._placeholder(text)
            if action == "skip":                       # 'Tail: none', 'Hackle: optional as per video'
                continue
            if action == "note":                       # 'Thread: match body'
                if component == "Thread" and thread:
                    add(component, thread, None, None, text)
                continue

            m = self._map_text(text, ending=False)
            if m.material is None and re.search(r"(?i)\sor\s", text):
                # 'chocolate or hare's ear dubbing': the first choice that names a material,
                # with the whole text kept in the notes
                for alt in re.split(r"(?i)\s+or\s+", text):
                    alt_m = self._map_text(alt, ending=False)
                    if alt_m.material is not None:
                        m = alt_m._replace(notes=text)
                        break
            if m.material is None:
                m = self._map_text(text, ending=True)

            if m.material is None:
                if component == "Thread" and thread:
                    # a Thread line is thread whatever else it says ('black', 'Kimono Silk', 'lime, rust...')
                    add(component, thread, m.color, m.spec, None if (m.color and not m.material_text) else text)
                    if m.material_text:
                        self._log("thread", m.material_text, "kept as Thread with the text in notes: if it's a "
                                                             "color, add it to colors.csv or the color table")
                    continue
                why = "line names a color but no material" if not m.material_text else "material not in mappings/materials.csv"
                self._log("material", m.material_text or line.text, f"{why} (part: {component})")
                continue
            if m.prefix:
                self._log("material", m.prefix, f"kept in notes: only the end of '{m.material_text}' "
                                                 f"mapped, to {m.material.name} (part: {component})")
            add(component, m.material, m.color, m.spec, m.notes)
        return lines

    def _placeholder(self, text: str) -> str | None:
        k = key(text).strip(" .")
        if k in self.maps.placeholders:
            return self.maps.placeholders[k]
        first = k.split(" ", 1)[0].strip(",.;:") if k else ""
        if self.maps.placeholders.get(first) == "skip":
            return "skip"
        return None

    def _map_text(self, text: str, ending: bool) -> "Mapped":
        """'small silver flash rib' -> Flash, Silver, spec 'small'. Never guesses a material.

        ending=True also tries the longest ending of the text that maps ('chocolate Danville'
        -> Thread), keeping the words in front in the notes.
        """
        notes: list[str] = []
        choice = CHOICE.search(text)
        if choice:
            notes.append(choice.group(0).strip())
            text = text[:choice.start()] + text[choice.end():]
        core, spec, more = split_material(text)
        if more:
            notes.append(more)
        count = COUNT.match(core)
        if count:
            notes.insert(0, count.group(1))
            core = core[count.end():]
        core = self._peel_descriptors(core, notes)
        color, material_text = self._peel_color(core)
        material_text = self._peel_descriptors(material_text, notes)
        material = self.maps.materials.get(key(material_text)) if material_text else None
        prefix = None
        if material is None and material_text and ending:
            # 'chocolate Danville', 'Pad Turkey tail': the longest ending that maps
            words = material_text.split()
            for j in range(1, len(words)):
                hit = self.maps.materials.get(key(" ".join(words[j:])))
                if hit:
                    material, prefix = hit, " ".join(words[:j])
                    notes.insert(0, prefix)
                    break
        return Mapped(material, color, spec, ", ".join(n for n in notes if n) or None, prefix, material_text)

    def _peel_descriptors(self, text: str, notes: list[str]) -> str:
        words = text.split()
        taken = []
        while len(words) > 1 and key(words[0]) in self.maps.descriptors:
            taken.append(words.pop(0))
        if taken:
            notes.insert(0, " ".join(taken))
        return " ".join(words)

    def _peel_color(self, text: str) -> tuple[str | None, str]:
        """'Light Olive Superfine dubbing' -> ('Light Olive', 'Superfine dubbing').

        Tries the longest color phrase first, at the start of the text, then at the end.
        """
        words = text.split()
        for n in (2, 1):
            if len(words) > n:
                c = self._color(" ".join(words[:n]))
                if c:
                    return c, " ".join(words[n:])
                c = self._color(" ".join(words[-n:]))
                if c:
                    return c, " ".join(words[:-n])
        if len(words) <= 2 and self._color(text):
            return self._color(text), ""
        return None, text

    def _log(self, field: str, raw_value: str, reason: str):
        self.review.append(ReviewRow(source=self._raw.source, source_ref=self._raw.source_ref,
                                     field=field, raw_value=raw_value, reason=reason))


class Mapped(NamedTuple):
    material: Material | None
    color: str | None
    spec: str | None
    notes: str | None
    prefix: str | None          # words in front of the part that mapped, kept in notes
    material_text: str          # the text that was looked up


def _clip(text: str | None) -> str | None:
    if text is None or len(text) <= NOTES_MAX:
        return text
    return text[:NOTES_MAX - 1].rstrip() + "…"


def _ends(labels: list[str]) -> tuple[str, str]:
    def rank(l):
        return 32 + int(l.split("/")[0]) if "/" in l else 33 - int(l)
    ordered = sorted(labels, key=rank)
    return ordered[0], ordered[-1]


def _year(text: str | None) -> int | None:
    if not text:
        return None
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", text)
    return int(m.group(1)) if m else None
