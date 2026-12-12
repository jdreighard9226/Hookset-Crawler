"""Turn RawRecipe into CleanRecipe, using only the vocab and mapping files.

The one rule: never invent a value. If a color, material, part, hook or tag
doesn't map, that piece is left out of the clean record and a ReviewRow says why.
A recipe with no fly type can't be loaded at all (pattern.fly_type_id is NOT NULL),
so it is dropped whole and logged.
"""
from __future__ import annotations

import re

from .mappings import Mappings, Vocab, key
from .models import CleanLine, CleanRecipe, RawRecipe, ReviewRow
from .text import parse_sizes, slugify, split_material

HOOK_MODEL = re.compile(r"([A-Za-z][A-Za-z.\- ]{1,20}?)\s*#?\s*([A-Z]{0,3}\d{2,5}[A-Z]{0,4})\b")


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

        fly_type, water, imitations = self._tags(raw)
        if fly_type is None:
            self._log("fly_type", "; ".join(raw.fly_type) or "(none)", "no fly type mapped, recipe skipped")
            return None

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
            water=water,
            imitations=imitations,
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
                raw.hooks.append(line.text)
                if parse_sizes(line.text) and re.search(r"(?i)size|#", line.text):
                    raw.sizes.append(re.split(r"(?i)sizes?|#", line.text, maxsplit=1)[-1])
            elif target == "@size":
                raw.sizes.append(line.text)
            elif target == "@originator":
                raw.originator = raw.originator or line.text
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
        words = title.split()

        # 1. A known pattern name at the end of the title wins (mappings/pattern_names.csv).
        for k in range(len(words)):
            known = self.maps.pattern_names.get(key(" ".join(words[k:])))
            if known:
                return self._style_check(words[:k], known)

        # 2. When the source states the color ('Royal' for 'Royal Stimulator'), that exact
        #    text at the front is the variant, even if it isn't a color we know.
        i = self._stated_prefix(words, stated_colors or [])

        # 3. Peel further leading color and modifier words off the front.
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
        fly_type, water, imitations = None, "Fresh", []
        waters = set()
        for tag in raw.fly_type + raw.water + raw.imitates:
            hit = self.maps.tags.get(key(tag))
            if hit is None:
                # a type name written exactly as our lookup spells it needs no mapping line
                if tag in self.vocab.fly_types:
                    hit = ("fly_type", tag)
                elif key(tag) in self.vocab.imitations:
                    hit = ("imitation", self.vocab.imitations[key(tag)])
                else:
                    self._log("tag", tag, "tag not in mappings/tags.csv")
                    continue
            kind, value = hit
            if kind == "fly_type" and fly_type is None:
                fly_type = value
            elif kind == "water":
                waters.add(value)
            elif kind == "imitation" and value not in imitations:
                imitations.append(value)
        if waters == {"Salt"}:
            water = "Salt"
        elif len(waters) > 1:
            water = "Both"
        return fly_type, water, imitations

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
            if not matched_any:
                self._log("hook", t, "no brand and model recognised")
        return out

    def _lines(self, raw: RawRecipe) -> list[CleanLine]:
        lines: list[CleanLine] = []
        positions: dict[str, int] = {}
        for line in raw.lines:
            component = self.maps.components.get(key(line.part)) or self.vocab.components.get(key(line.part))
            if component is None:
                self._log("component", line.part, "recipe label not in mappings/components.csv")
                continue
            core, spec, notes = split_material(line.text)
            color, material_text = self._peel_color(core)
            material = self.maps.materials.get(key(material_text)) if material_text else None
            if material is None:
                why = "line names a color but no material" if not material_text else "material not in mappings/materials.csv"
                self._log("material", material_text or line.text, f"{why} (part: {component})")
                continue
            if material.category not in self.vocab.material_categories:
                self._log("material", material.name, f"category {material.category!r} not in lookup")
                continue
            positions[component] = positions.get(component, 0) + 1
            lines.append(CleanLine(component=component, position=positions[component],
                                   material=material.name, material_category=material.category,
                                   material_is_synthetic=material.is_synthetic,
                                   color=color, spec=spec, notes=notes))
        return lines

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
