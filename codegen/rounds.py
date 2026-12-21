"""Writes the theorems of a library: that each message comes back from its bytes just as it was."""

from antt import Specs, in_order, with_types

HEAD = """-- Made from .proto files by rattle_proto_library. Don't edit it.
-- That each message comes back from its bytes just as it was, if it fits: sizes are under 2^64, messages nest up to `depth`
-- levels, and the unknown fields are fields that the message doesn't know.
from Prim.Native.Nat use suc, zero
from Rattle.protobuf.specs.Fields use Field, Value, bytes
use Rattle.protobuf.specs.Fields as fields
from Rattle.protobuf.specs.Lemmas.Messages use onward
from Rattle.protobuf.specs.Lemmas.Rounds use
    each, goes, goes-as, goes-item, goes-list, goes-maybe, goes-packed, goes-single, inside-again, keeps_strange, nest, nest-is,
    nested-again, nested-suc, nested-zero, pair-again, pairs-again, perhaps
use Rattle.protobuf.specs.Lemmas.Values as values
from Rattle.protobuf.specs.Messages use nested
from Rattle.protobuf.specs.Pairs use of_pair, to_pair
from Rattle.protobuf.specs.Readings use Reading, item, mapped, settled
use Rattle.protobuf.specs.Rounds as rounds
from Rattle.protobuf.specs.Rounds use AllFit, Below, Each, Inside, PairFits, Perhaps, Strange, taken, written
use Rattle.protobuf.specs.Scalars as scalars
use Rattle.protobuf.specs.Shapes as shapes
from RattleGenerated.Prelude use Bool, None, Option, Some, false, true, ⊤, ℕ, ℤ, ◌<◌, ◌^◌, ◌≡◌
from RattleIeee.Float use Float
from native.Bool use eqb
from native.List use length
from std.Bool use cond
from std.List use List, [], ◌++◌, ◌∷◌
from std.Path use ap, refl, ◌∙◌
"""

class Rounds:
    def __init__(self, library):
        self.library, self.specs = library, Specs(library, "specs.")

    def of(self, message, what):
        """A name in this file, or in its like of another crate."""
        at = "" if message.crate == self.library.crate else f"{message.crate}-rounds."
        return f"{at}{message.name}-{what}"

    def begin(self, message):
        self.in_parts = bool(message.parts())

    def puts(self, now="now ", before=""):
        """That an item gets into the message once it is read. In a message in parts, all of them have their say."""
        if self.in_parts:
            return f"(λ {now}new value is. grind only {f'({before} ∙ is)' if before else 'is'})"
        return f"(λ {now}new value is. ap (settled _ _) {f'({before} ∙ is)' if before else 'is'})"

    @staticmethod
    def unfolding(messages):
        its = [f"specs.{it.name}-take-{at}" for it in messages for at in range(1, len(it.parts()) + 1)]
        return f"unfolding {' '.join(its)}\n" if its else ""

    def parts(self, message, unknown, items):
        """That the parts of a message are all of it."""
        name, count = message.name, len(message.parts())
        if not count:
            return ""
        its = "".join(f"specs.{name}-part-{at} it ++ (" for at in range(1, count + 1))
        proof = "refl"
        for part in reversed(message.parts()):
            records = ", ".join(f"fields.records ({items(it)})" for it in part)
            proof = f"nest-is [ {records} ] _\n    ∙ ap (nest [ {records} ]) ({proof})"
        return f"""
pub {name}-parts : (it : types.{name}) → {its}{unknown}{')' * count} ≡ specs.{name}-wire it
unfolding {' '.join(f'specs.{name}-part-{at}' for at in range(1, count + 1))}
{name}-parts it =
    {proof}
"""

    # ---- One item

    def fit(self, item):
        if item.scalar:
            return f"rounds.fit_{item.scalar[2]}"
        return f"(Inside {self.of(item.message, 'Fits')} {self.specs.of(item.message, 'wire')} depth)"

    def read(self, item):
        if item.scalar:
            return f"(λ _. scalars.to_{item.scalar[2]})"
        return f"(nested {self.specs.of(item.message, 'step')} depth)"

    def law(self, item):
        if item.scalar:
            return f"values.{item.scalar[2]}-again"
        return f"(nested-again {self.names(item.message)} {self.of(item.message, 'again')} depth)"

    def names(self, message):
        its = [self.specs.of(message, it) for it in ("step", "empty", "wire")]
        return " ".join(its + [self.of(message, "Fits")])

    def blank_law(self, item, it, fit):
        kind = item.scalar[2]
        if kind in ("float", "double"):
            return f"(values.blank_{kind} {it} {fit})"
        which = {"bool": "bool", "string": "list", "bytes": "list"}.get(kind, "int" if item.scalar[0][0] == "i" else "nat")
        return f"(values.blank_{which} {it})"

    # ---- One field

    def field_fit(self, field, it):
        """What a field's value has to be."""
        if field.shape == "oneof":
            return f"{field.type}-Fits depth {it}"
        fit = self.fit(field.item)
        if field.shape == "single":
            return f"{fit} {it}"
        if field.shape == "maybe":
            return f"Perhaps {fit} {it}"
        if field.shape == "map":
            values = f"{self.specs.value_of(field.key)} {self.specs.value_of(field.item)}"
            return f"Each (PairFits {values} {self.fit(field.key)} {fit}) {it}"
        if field.shape == "packed":
            return f"(Each {fit} {it} × (length (shapes.run {self.specs.value_of(field.item)} {it}) < 2 ^ 64))"
        return f"Each {fit} {it}"

    def state_type(self, field):
        if field.shape == "oneof":
            return f"Option types.{field.type}"
        its = self.specs.type_of(field.item)
        if field.shape == "map":
            its = f"({self.specs.type_of(field.key)} × {its})"
        return {"single": its, "maybe": f"Option {its}"}.get(field.shape, f"List {its}")

    def reads(self, field):
        """How a list, a map or an optional message takes in a value."""
        item, read, blank = field.item, self.read(field.item), self.specs.blank(field.item)
        if field.shape == "maybe":
            return f"shapes.read_maybe {blank} {read}"
        if field.shape == "map":
            read, blank = f"(to_pair depth {self.read(field.key)} {read})", f"({self.specs.blank(field.key)}, {blank})"
        if field.shape == "loose":
            return f"shapes.read_packed {self.specs.kind(item)} {blank} {read}"
        return f"shapes.read_list {blank} {read}"

    def copied(self, field, step, state, copy, it, fit):
        """The same for a field whose type has a copy in its message's ring. `it` is a value of that copy."""
        item, number = field.item, f"{field.number} (omega, omega)"
        given = "" if field.shape == "map" else f"{field.number} "
        value_of, blank, read = self.specs.values(field), self.specs.blank(item), self.read(item)
        if field.shape == "map":
            read, blank = f"(to_pair depth {self.read(field.key)} {read})", f"({self.specs.blank(field.key)}, {blank})"
        reads = self.reads(field)
        puts = self.puts(before=f"ap (λ its. {reads} its value) (types.{copy}-view-back now)")
        head, all_so = f"{step} {number} {value_of} {blank} {read}", f"({copy}-again depth {it} {fit})"
        state_of = state.replace("slot :", f"slot : {self.state_type(field)}").replace("SLOT", f"(types.{copy}-back slot)")
        if field.shape == "maybe":
            its = f"goes-maybe {head} {state_of} {puts} (types.{copy}-view {it}) {all_so}"
        else:
            its = f"goes-list {head} {state_of} ({reads}) {puts} (λ _ _. refl) (types.{copy}-view {it}) {all_so}"
        same = state.replace("slot :", f"slot : types.{copy}").replace("SLOT", "slot")
        none = f"types.{copy}-{'none' if field.shape == 'maybe' else 'nil'}"
        return f"goes-as {{step = {step}}} {{old = {same} {none}}} ({copy}-items-view {given}{it}) (ap {same} ({copy}-back-view {it})) ({its})"

    def goes(self, field, step, state, it, fit):
        """The proof that a field's items take a message to one with `it`."""
        if field.shape == "oneof":
            puts = " ".join([self.puts("")] * len(field.members))
            return f"{field.type}-goes {step} depth {state} {puts} {it} {fit}"
        item, number = field.item, f"{field.number} (omega, omega)"
        value_of, blank, read, law = self.specs.values(field), self.specs.blank(item), self.read(item), self.law(item)
        if field.shape == "map":
            key, key_blank = field.key, self.specs.blank(field.key)
            law = (
                f"(pairs-again {self.specs.value_of(key)} {self.specs.value_of(item)} {key_blank} {blank} "
                f"{self.read(key)} {read} depth {self.law(key)} {law})"
            )
            read, blank = f"(to_pair depth {self.read(key)} {read})", f"({key_blank}, {blank})"
        head = f"{step} {number} {value_of} {blank} {read}"
        if field.shape == "single":
            return (
                f"goes-single {head} scalars.out_{item.scalar[2]} {state} {self.puts()} {it} ({law} {it} {fit}) "
                f"{self.blank_law(item, it, fit)}"
            )
        if field.shape == "maybe":
            return f"goes-maybe {head} {state} {self.puts()} {it} (perhaps {law} {it} {fit})"
        kind = self.specs.kind(item) if item.scalar else 0
        if field.shape == "packed":
            return f"goes-packed {head} {kind} (λ _. refl) {state} {self.puts()} {it} (each {law} {it} {fit}.0) {fit}.1"
        reads = f"(shapes.read_list {blank} {read})"
        if field.shape == "loose":
            reads = f"(shapes.read_packed {kind} {blank} {read})"
        return f"goes-list {head} {state} {reads} {self.puts()} (λ _ _. refl) {it} (each {law} {it} {fit})"

    def oneof(self, field, ring=()):
        """What a oneof's fields do. In a ring that holds it, its type is a copy, and its text goes in the ring's blocks."""
        name = field.type
        copy = ring and self.specs.in_ring(field, ring)
        its_type, none = (f"types.{name}-option", f"types.{name}-option-none") if copy else (f"Option types.{name}", "None")
        items = f"specs.{name}-option-items" if copy else f"specs.{name}-items"
        again, returns = [], []
        puts, cases, fits, names = [], [], [], " ".join(f"put-{it.name}" for it in field.members)
        for it in field.members:
            case, read = f"types.{name}.{it.name}", f"{self.read(it.item)} {self.specs.blank(it.item)}"
            if copy:
                case = self.specs.constructor(name, ring, it.name)
            some = (lambda of: f"(types.{name}-option-some ({case} {of}))") if copy else (lambda of: f"(Some ({case} {of}))")
            if it.item.scalar:
                read = f"scalars.to_{it.item.scalar[2]}"
            puts.append(
                f"    → ((new : {self.specs.type_of(it.item)}) (value : Value) → {read} value ≡ item new\n"
                f"        → step (with {none}) (written {it.number} value) ≡ Some (with {some('new')}))\n"
            )
            inside = copy and it.item.message in ring
            fit = self.inside(it.item, "it") if inside else f"{self.fit(it.item)} it"
            law = f"{self.law(it.item)} it fit"
            if copy:
                law = "fit"
                its_law = self.inside_law(it.item, "it", "fit") if inside else f"{self.law(it.item)} it fit"
                again.append(f"{name}-again depth {some('it')} fit = {its_law}\n")
                inner = read if it.item.scalar else f"({read})"
                returns.append(f"{name}-Returns depth {some('it')} = rounds.Returns {self.specs.value_of(it.item)} {inner} it\n")
            fits.append(f"{name}-Fits depth {some('it')} = {fit}\n")
            value = self.specs.applied(it.item, "it")
            cases.append(
                f"{name}-goes step depth with {names} {some('it')} fit =\n"
                f"    let (fits, is) = {law} in\n"
                f"    goes-item step {it.number} ({value}) (with {none}) (with {some('it')}) (omega, omega) fits "
                f"(put-{it.name} it ({value}) is)\n"
            )
        fits_text = f"{name}-Fits : (depth : ℕ) → {its_type} → Type 0\n{name}-Fits depth {none} = ⊤\n{''.join(fits)}"
        goes_text = (
            f"{name}-goes : {{M : Type 0}} (step : M → Field → Option M) (depth : ℕ) (with : {its_type} → M)\n"
            f"{''.join(puts)}    → (it : {its_type}) → {name}-{'Returns' if copy else 'Fits'} depth it\n"
            f"    → AllFit ({items} it) × (taken step (with {none}) ({items} it) ≡ Some (with it))\n"
            f"{name}-goes step depth with {names} {none} fit = (tt, refl)\n{''.join(cases)}"
        )
        if copy:
            returns_text = (
                f"\nabbrev {name}-Returns : (depth : ℕ) → {its_type} → Type 0\n{name}-Returns depth {none} = ⊤\n{''.join(returns)}\n"
            )
            again_text = (
                f"{name}-again : (depth : ℕ) (it : {its_type}) → {name}-Fits depth it → {name}-Returns depth it\n"
                f"{name}-again depth {none} fit = tt\n{''.join(again)}"
            )
            return returns_text + goes_text, fits_text, again_text
        return f"\nabbrev pub {fits_text}\n{goes_text}"

    # ---- Messages that hold themselves

    def inside(self, item, it):
        """What a message of the ring has to be inside another, in a form that a recursion may have."""
        return f"(Below depth (λ below. {item.message.name}-Fits below {it}) × (length (specs.{item.message.name}-wire {it}) < 2 ^ 64))"

    def inside_law(self, item, it, fit):
        name = item.message.name
        return f"inside-again {self.names(item.message)} depth {it} (λ below fit. {name}-again below {it} fit) {fit}"

    def copy(self, field, copy):
        """What a copy's items have to be, that they come back, and that its items are the usual ones."""
        item = field.item
        name, values = item.message.name, self.specs.values(field)
        one = field.shape == "maybe"
        end, more = f"types.{copy}-{'none' if one else 'nil'}", f"types.{copy}-{'some' if one else 'cons'}"
        its, items = f"types.{copy}", f"specs.{copy}-items"
        inside, law = self.inside(item, "it"), self.inside_law(item, "it", "fit")
        value_of, blank, read = self.specs.value_of(item), self.specs.blank(item), self.read(item)
        shape = "maybe" if one else "list"
        number, given, spec = ("", "", field.number) if field.shape == "map" else ("(number : ℕ) ", "number ", "number")
        one_value = self.specs.applied(item, "it")
        if field.shape == "map":
            one_value = f"of_pair {self.specs.value_of(field.key)} {value_of} (key, it)"
        returns = f"rounds.Returns {values} ({read} {blank})"
        if field.shape == "map":
            pair = f"types.{copy.removesuffix('-list')}-make"
            key, key_of, key_blank = field.key, self.specs.value_of(field.key), self.specs.blank(field.key)
            returns = f"rounds.Returns {values} (to_pair depth {self.read(key)} {read} ({key_blank}, {blank}))"
            size = f"(length (fields.records [ (1, {self.specs.applied(key, 'key')}), (2, {self.specs.applied(item, 'it')}) ]) < 2 ^ 64)"
            first, fit = f"({pair} key it)", f"({self.fit(key)} key × {inside} × {size})"
            taken_apart = "(key-fit, fit, size)"
            law = (
                f"(pair-again {key_of} {value_of} {key_blank} {blank} {self.read(key)} {read} depth key it "
                f"({self.law(key)} key key-fit) ({law}) size)"
            )
        else:
            first, fit, taken_apart, law = "it", inside, "fit", f"({law})"
        if one:
            fits = f"{copy}-Fits : (depth : ℕ) → {its} → Type 0\n{copy}-Fits depth {end} = ⊤\n{copy}-Fits depth ({more} it) = {inside}\n"
            again = (
                f"{copy}-again : (depth : ℕ) (its : {its}) → {copy}-Fits depth its → Perhaps ({returns}) (types.{copy}-view its)\n"
                f"{copy}-again depth {end} fit = tt\n{copy}-again depth ({more} it) fit = {law}\n"
            )
            same = (
                f"{copy}-back-view {end} = refl\n{copy}-back-view ({more} it) = refl\n",
                f"{copy}-items-view {given}{end} = refl\n{copy}-items-view {given}({more} it) = refl\n",
            )
        else:
            fits = (
                f"{copy}-Fits : (depth : ℕ) → {its} → Type 0\n{copy}-Fits depth {end} = ⊤\n"
                f"{copy}-Fits depth ({more} {first} rest) = {fit} × {copy}-Fits depth rest\n"
            )
            again = (
                f"{copy}-again : (depth : ℕ) (its : {its}) → {copy}-Fits depth its → Each ({returns}) (types.{copy}-view its)\n"
                f"{copy}-again depth {end} fit = tt\n"
                f"{copy}-again depth ({more} {first} rest) ({taken_apart}, others) = ({law}, {copy}-again depth rest others)\n"
            )
            same = (
                f"{copy}-back-view {end} = refl\n{copy}-back-view ({more} {first} rest) = ap ({more} {first}) ({copy}-back-view rest)\n",
                f"{copy}-items-view {given}{end} = refl\n"
                f"{copy}-items-view {given}({more} {first} rest) = ap (λ its. ({spec}, {one_value}) ∷ its) ({copy}-items-view {given}rest)\n",
            )
        lemmas = (
            f"\n{copy}-back-view : (its : {its}) → types.{copy}-back (types.{copy}-view its) ≡ its\n{same[0]}"
            f"\n{copy}-items-view : {number}(its : {its}) → {items} {given}its ≡ shapes.{shape} {values} {spec} (types.{copy}-view its)\n{same[1]}"
        )
        return lemmas, fits, again

    def ring(self, ring):
        out = "".join(f"\n-- `{message.proto}`" for message in ring) + "\n"
        fits, agains, done = [], [], set()
        for message in ring:
            for field in message.fields:
                copy = self.specs.copy(message, field, ring)
                if field.shape == "oneof" and not copy:
                    out += self.oneof(field)
                elif copy and copy not in done:
                    done.add(copy)
                    if field.shape == "oneof":
                        lemmas, its_fits, its_goes = self.oneof(field, ring)
                    else:
                        lemmas, its_fits, its_goes = self.copy(field, copy)
                    out += lemmas
                    fits.append(its_fits)
                    agains.append(its_goes)
            out += self.knows(message)
        steps, wholes = " ".join(f"(nested specs.{it.name}-step depth)" for it in ring), []
        for message in ring:
            self.begin(message)
            name, fields = message.name, message.fields
            con = self.specs.constructor(name, ring)
            binders = [f"its-{it.name}" for it in fields] + ["its-unknown_fields"]
            it = f"({con} {' '.join(binders)})"
            its_fits, parts, blanks = [], [], []
            for field in fields:
                copy = self.specs.copy(message, field, ring)
                its = f"its-{field.name}"
                if copy:
                    its_name = field.type if field.shape == "oneof" else copy
                    its_fits.append(f"{its_name}-Fits depth {its}")
                    blanks.append(f"types.{copy}-{'none' if field.shape in ('oneof', 'maybe') else 'nil'}")
                else:
                    its_fits.append(self.field_fit(field, its))
                    blanks.append(self.blank(field))
            its_fits.append(f"Strange {name}-knows depth (length its-unknown_fields) its-unknown_fields")
            fits.insert(0, f"{name}-Fits : (depth : ℕ) → types.{name} → Type 0\n{name}-Fits depth {it} = {' × '.join(its_fits)}\n")

            whole = self.parts(message, "UNKNOWN", lambda it: self.specs.ring_items(message, it, ring)).replace("UNKNOWN", f"specs.{name}-unknown it")
            wholes.append(whole.replace(f"{name}-parts it =", f"{name}-parts {it} ="))

            def state(at, its_type, slot="slot"):
                values = binders[:at] + [slot] + blanks[at + 1 :] + (["[]"] if at < len(fields) else [])
                return f"(λ (slot :{its_type}). {con} {' '.join(values)})"

            step = f"(specs.{name}-with {steps} depth)"
            for at, field in enumerate(fields):
                copy, its, fit = self.specs.copy(message, field, ring), f"its-{field.name}", f"fit-{field.name}"
                if copy and field.shape != "oneof":
                    goes = self.copied(field, step, state(at, "", "SLOT"), copy, its, fit)
                else:
                    kind = f"types.{copy}" if copy else self.state_type(field)
                    fit = f"({field.type}-again depth {its} {fit})" if copy else fit
                    goes = self.goes(field, step, state(at, " " + kind), its, fit)
                parts.append(f"goes {step} depth _ _ _ _ ({goes})\n    ∙ ")
            fit_names = ", ".join([f"fit-{field.name}" for field in fields] + ["strange"])
            agains.insert(
                0,
                f"pub {name}-again : (depth : ℕ) (it : types.{name}) → {name}-Fits depth it\n"
                f"    → onward (specs.{name}-step depth) depth specs.{name}-empty (specs.{name}-wire it) ≡ Some it\n"
                f"{name}-again depth {it} ({fit_names}) =\n"
                f"    ap (λ step. onward step depth specs.{name}-empty (specs.{name}-wire {it})) ({name}-step-is depth)\n    ∙ "
                f"{''.join(parts)}keeps_strange {step} depth {name}-knows {state(len(fields), ' List ℕ')}\n"
                f"        (λ kept field not. grind only not) (length its-unknown_fields) [] its-unknown_fields strange\n",
            )
            zeros, sucs = [], []
            for at in range(len(ring)):
                def filled(new, old):
                    return " ".join([new(it) for it in ring[:at]] + ["inside"] + [old(it) for it in ring[at + 1 :]])

                none = "(λ _ it _. Some it)"
                nested_zero = filled(lambda it: f"(nested specs.{it.name}-step zero)", lambda it: f"(nested {none} zero)")
                nested_suc = filled(lambda it: f"(nested specs.{it.name}-step (suc depth))",
                                    lambda it: f"(nested (λ _. specs.{it.name}-step depth) (suc depth))")
                kind = f"types.{ring[at].name}"
                inside = f"(inside : {kind} → Value → Reading {kind})"
                zeros.append(f"ap (λ {inside}. specs.{name}-with {nested_zero} zero) (nested-zero {none} specs.{ring[at].name}-step)")
                sucs.append(f"ap (λ {inside}. specs.{name}-with {nested_suc} (suc depth)) (nested-suc specs.{ring[at].name}-step depth)")
            between = "\n    ∙ "
            out += (
                f"\npub {name}-step-is : (depth : ℕ) → specs.{name}-step depth ≡ specs.{name}-with {steps} depth\n"
                f"{name}-step-is zero = {between.join(zeros)}\n{name}-step-is (suc depth) = {between.join(sucs)}\n"
            )

        def block(texts, before=""):
            lines = "\n".join(texts).splitlines()
            return "".join(f"  {line}\n" if line else "\n" for line in lines)

        fits = [f"pub {text}" for text in fits]
        return out + "\nabbrev mutual\n" + block(fits) + "\nmutual\n" + block([self.unfolding(ring)] if self.unfolding(ring) else []) + block(agains) + "".join(wholes)

    def blank(self, field):
        if field.shape in ("oneof", "maybe"):
            return "None"
        return self.specs.blank(field.item) if field.shape == "single" else "[]"

    # ---- Messages

    def knows(self, message):
        numbers = [it.number for it in message.scalars()]
        name = f"{message.name}-knows"
        its = "".join(f"cond (eqb number {it}) true (" for it in numbers)
        return f"""
abbrev pub {name} : (number : ℕ) → Bool
{name} number = {its}false{')' * len(numbers)}
"""

    def message(self, message):
        self.begin(message)
        name, fields = message.name, message.fields
        oneofs = "".join(self.oneof(field) for field in fields if field.shape == "oneof")
        fits = " × ".join(
            [self.field_fit(it, f"it.{it.name}") for it in fields]
            + [f"Strange {name}-knows depth (length it.unknown_fields) it.unknown_fields"]
        )
        blanks = {}
        for field in fields:
            blanks[field] = self.blank(field)

        def state(at):
            """The message while the fields before `at` are read and the ones after it aren't, by the state of that one."""
            values = [f"{it.name} = " + (f"it.{it.name}" if count < at else "slot" if count == at else blanks[it])
                      for count, it in enumerate(fields)]
            unknown, its = ("slot", "List ℕ") if at == len(fields) else ("[]", self.state_type(fields[at]))
            return f"(λ (slot : {its}). record {{ {'; '.join(values + [f'unknown_fields = {unknown}'])} }})"

        step = f"({self.specs.of(message, 'step')} depth)"
        parts = [
            f"goes {step} depth _ _ _ _ ({self.goes(field, step, state(at), f'it.{field.name}', f'fit-{field.name}')})\n    ∙ "
            for at, field in enumerate(fields)
        ]
        binders = ", ".join([f"fit-{it.name}" for it in fields] + ["strange"])
        return f"""
-- `{message.proto}`
{oneofs}{self.knows(message)}
abbrev pub {name}-Fits : (depth : ℕ) → types.{name} → Type 0
{name}-Fits depth it = {fits}

pub {name}-again : (depth : ℕ) (it : types.{name}) → {name}-Fits depth it
    → onward (specs.{name}-step depth) depth specs.{name}-empty (specs.{name}-wire it) ≡ Some it
{self.unfolding([message])}{name}-again depth it ({binders}) =
    {''.join(parts)}keeps_strange {step} depth {name}-knows {state(len(fields))}
        (λ kept field not. grind only not) (length it.unknown_fields) [] it.unknown_fields strange
{self.parts(message, 'it.unknown_fields', lambda it: self.specs.items(it, f'it.{it.name}'))}"""

    def text(self):
        library = self.library
        out = [HEAD]
        crates = sorted({it.crate for message in library.own for it in message.reaches if it.crate != library.crate})
        for crate in crates:
            out.append(f"use Rattle.{crate}.specs as {crate}-specs\nuse Rattle.{crate}.specs.Rounds as {crate}-rounds\n")
            out.append(f"use Rattle.{crate}.types as {crate}-types\n")
        out.append(f"use Rattle.{library.crate}.specs as specs\nuse Rattle.{library.crate}.types as types\n")
        done = set()
        for message in in_order(library.own):
            if message not in done:
                ring = [it for it in library.own if it is message or it in message.ring]
                done.update(ring)
                out.append(self.ring(ring) if message.ring else self.message(message))
        return with_types(library, "".join(out))
