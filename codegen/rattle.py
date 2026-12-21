"""Writes the Rattle code of a library."""


from model import camel, snake


class Code:
    def __init__(self, library):
        self.library = library
        # A message that holds itself isn't proved to end, only to do what it says if it ends.
        self.rings = any(message.ring for message in library.own)

    # ---- Names

    def path(self, message):
        return message.name if message.crate == self.library.crate else f"{message.crate}::{message.name}"

    def type_of(self, item, boxed=False):
        if item.scalar:
            return {"String": "string::String", "Vec<u8>": "vec::Vec<u8>"}.get(item.scalar[0], item.scalar[0])
        path = self.path(item.message)
        return f"boxed::Box<{path}>" if boxed else path

    def codec(self, item, boxed=False):
        return f"scalar::{item.scalar[1]}" if item.scalar else "message::Boxed" if boxed else "message::Nested"

    def field_type(self, field):
        if field.shape == "oneof":
            return f"option::Option<{field.type}>"
        its = self.type_of(field.item, field.boxed)
        if field.shape == "map":
            return f"vec::Vec<({self.type_of(field.key)}, {its})>"
        return {"single": its, "member": its, "maybe": f"option::Option<{its}>"}.get(field.shape, f"vec::Vec<{its}>")

    def generics(self, field):
        """The type of the items of a field, and their codec."""
        its, codec = self.type_of(field.item, field.boxed), self.codec(field.item, field.boxed)
        if field.shape == "map":
            return f"({self.type_of(field.key)}, {its}), pair::Pair<{self.codec(field.key)}, {codec}>"
        return f"{its}, {codec}"

    def shape(self, field):
        return {"map": "list", "loose": "list", "member": "one"}.get(field.shape, field.shape)

    # ---- Text

    def text(self):
        parts = [self.head()]
        parts += [self.enum(name, enum) for name, enum in self.library.enums]
        for message in self.library.own:
            total = "#[total]\n" if self.rings and not message.ring else ""
            parts += [self.oneof(message, field, total) for field in message.fields if field.shape == "oneof"]
            parts.append(self.message(message, total))
        parts += [self.service(path, service) for path, service in self.library.services]
        return "\n".join(parts)

    def head(self):
        total = "" if self.rings else "#![total]\n"
        return f"""// Made from .proto files by rattle_proto_library. Don't edit it.

#![targets("x86_64-linux")]
{total}#![never_panics]

use protobuf::codec::{{self, Codec as _}};
use protobuf::message::{{self, Message as _}};
use protobuf::{{error, field, pair, scalar, service, shape}};
use std::{{boxed, future, option, result, string, vec}};
"""

    def enum(self, name, enum):
        cases, numbers = [], {}
        for value in enum.value:
            if value.number not in numbers:
                numbers[value.number] = value.name
                cases.append(value)
        arms = "\n".join(f"            {value.number} => Some({name}::{value.name})," for value in cases)
        gives = "\n".join(f"            {name}::{value.name} => {value.number}," for value in cases)
        lines = "\n".join(f"    {value.name}," for value in cases)
        return f"""
/// A field of this type is an `i32`, since it may hold numbers that aren't here.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum {name} {{
{lines}
}}

impl {name} {{
    pub fn from_number(number: i32) -> option::Option<{name}> {{
        match number {{
{arms}
            _ => option::Option::None,
        }}
    }}

    pub fn number(self) -> i32 {{
        match self {{
{gives}
        }}
    }}
}}
"""

    def oneof(self, message, field, total):
        name, spec = field.type, f"specs.{field.type}-items"
        lines = "\n".join(f"    {it.name}({self.type_of(it.item, it.boxed)})," for it in field.members)
        puts = "\n".join(
            f"        Some({name}::{it.name}(item)) => shape::put_one::<{self.generics(it)}>({it.number}, item, out),"
            for it in field.members
        )
        sizes = "\n".join(
            f"        Some({name}::{it.name}(item)) => shape::size_one::<{self.generics(it)}>({it.number}, item),"
            for it in field.members
        )
        return f"""
#[derive(Clone, Drop, PartialEq, Debug)]
pub enum {name} {{
{lines}
}}

{total}fn put_{name}(item: &option::Option<{name}>, out: &mut vec::Vec<u8>)
    ensures {{ out.new ≡ out.old ++ specs.records ({spec} item.now) }}
{{
    match item {{
        None => {{}}
{puts}
    }}
}}

{total}fn size_{name}(item: &option::Option<{name}>) -> u64
    ensures {{ result ≡ specs.capped (length (specs.records ({spec} item.now))) }}
{{
    match item {{
        None => 0,
{sizes}
    }}
}}
"""

    def read(self, field):
        generics = self.generics(field)
        slot, rest = f"&mut self.{field.name}", "&field.value, depth)"
        if field.shape == "single":
            return f"{self.codec(field.item)}::read({slot}, {rest}"
        shape = "packed" if field.shape == "loose" else self.shape(field)
        return f"shape::read_{shape}::<{generics}>({slot}, {rest}"

    def message(self, message, total):
        name = message.name
        types = "\n".join(f"    pub {it.name}: {self.field_type(it)}," for it in message.fields)
        blanks, sizes, puts, reads = [], [], [], []
        for field in message.fields:
            if field.shape in ("oneof", "maybe"):
                blanks.append(f"{field.name}: None")
            elif field.shape == "single":
                blanks.append(f"{field.name}: {self.codec(field.item)}::blank()")
            else:
                blanks.append(f"{field.name}: vec::Vec::new()")
            if field.shape == "oneof":
                sizes.append(f"size_{field.type}(&self.{field.name})")
                puts.append(f"put_{field.type}(&self.{field.name}, out);")
                for it in field.members:
                    codec = self.codec(it.item, it.boxed)
                    its = f"{field.type}::{it.name}"
                    if message.parts():
                        # One way out, so that the function's proof is one goal.
                        reads.append(
                            f"""        {it.number} => match &mut message.{field.name} {{
            Some({its}(item)) => {codec}::read(item, &field.value, depth),
            _ => {{
                let mut item = <{codec} as codec::Codec<{self.type_of(it.item, it.boxed)}>>::blank();
                let found = {codec}::read(&mut item, &field.value, depth);
                if let Ok(true) = &found {{
                    message.{field.name} = Some({its}(item));
                }}
                found
            }}
        }},"""
                        )
                        continue
                    reads.append(
                        f"""            {it.number} => match &mut self.{field.name} {{
                Some({its}(item)) => {codec}::read(item, &field.value, depth)?,
                _ => {{
                    let mut item = <{codec} as codec::Codec<{self.type_of(it.item, it.boxed)}>>::blank();
                    let found = {codec}::read(&mut item, &field.value, depth)?;
                    if found {{
                        self.{field.name} = Some({its}(item));
                    }}
                    found
                }}
            }},"""
                    )
            else:
                call = f"::<{self.generics(field)}>({field.number}, &self.{field.name}"
                sizes.append(f"shape::size_{self.shape(field)}{call})")
                puts.append(f"shape::put_{self.shape(field)}{call}, out);")
                reads.append(f"            {field.number} => {self.read(field)}?,")
        return self.whole(message, total, types, blanks, sizes, puts, reads)

    def parts(self, message, total, sizes, puts, reads):
        """A function for each part of a message with many fields, and what calls them."""
        name, out, its_sizes, its_puts = message.name, "", [], []
        ring = [it for it in self.library.own if it in message.ring]
        nested = "".join(f"(specs.nested specs.{it.name}-step depth) " for it in ring)
        fields, numbers = 0, 0
        for at, part in enumerate(message.parts(), 1):
            count = sum(len(it.members) if it.shape == "oneof" else 1 for it in part)
            size = "".join(f"    let size = size.saturating_add({it});\n" for it in reversed(sizes[fields : fields + len(part)]))
            put = "".join(f"    {it}\n" for it in puts[fields : fields + len(part)])
            read = "\n".join(it.replace(", depth)?,", ", depth),") for it in reads[numbers : numbers + count])
            fields, numbers = fields + len(part), numbers + count
            others = f"merge_{name}_{at + 1}(message, field, depth)" if at < len(message.parts()) else "Ok(false)"
            text = f"""
{total}fn size_{name}_{at}(message: &{name}) -> u64
    ensures {{ result ≡ specs.capped (length (specs.{name}-part-{at} message.now)) }}
{{
    let size = 0u64;
{size}    size
}}

{total}fn put_{name}_{at}(message: &{name}, out: &mut vec::Vec<u8>)
    ensures {{ out.new ≡ out.old ++ specs.{name}-part-{at} message.now }}
{{
{put}}}

{total}fn merge_{name}_{at}(message: &mut {name}, field: &field::Field<'_>, depth: u32) -> result::Result<bool, error::DecodeError>
    ensures {{ specs.same_slot result message.new message.old (specs.{name}-take-{at} {nested}depth message.old (specs.field_seen field.now)) }}
{{
    match field.number {{
{read}
        _ => {others},
    }}
}}
"""
            out += text.replace("self.", "message.")
            its_sizes.append(f"size_{name}_{at}(self)")
            its_puts.append(f"put_{name}_{at}(self, out);")
        return out, its_sizes, its_puts, f"merge_{name}_1(self, field, depth)?"

    def whole(self, message, total, types, blanks, sizes, puts, reads):
        name, parts, nl = message.name, "", "\n"
        known = f"match field.number {{\n{nl.join(reads)}\n            _ => false,\n        }}" if reads else "false"
        if message.parts():
            parts, sizes, puts, known = self.parts(message, total, sizes, puts, reads)
        sum_of = "".join(f"        let size = size.saturating_add({size});\n" for size in reversed(sizes))
        put_all = "".join(f"        {put}\n" for put in puts)
        return f"""
/// `{message.proto}`
#[derive(Clone, Drop, PartialEq, Debug)]
pub struct {name} {{
{types}
    /// Fields that this type doesn't have, as they came. They are written after the others.
    pub unknown_fields: vec::Vec<u8>,
}}

impl message::Message for {name} {{
    ghost empty = {{ specs.{name}-empty }};
    ghost wire = {{ specs.{name}-wire }};
    ghost step = {{ specs.{name}-step }};

    {total}fn new() -> {name} {{
        {name} {{ {', '.join(blanks + ['unknown_fields: vec::Vec::new()'])} }}
    }}

    {total}fn encoded_len(&self) -> u64 {{
        let size = self.unknown_fields.len() as u64;
{sum_of}        size
    }}

    {total}fn put(&self, out: &mut vec::Vec<u8>) {{
{put_all}        shape::put_unknown(&self.unknown_fields, out);
    }}

    {total}fn merge_field(&mut self, field: &field::Field<'_>, depth: u32) -> result::Result<(), error::DecodeError> {{
        let known = {known};
        if !known {{
            shape::put_unknown(field.raw, &mut self.unknown_fields);
        }}
        Ok(())
    }}
}}
{parts}"""

    def service(self, path, service):
        name, small, methods, arms, asks = service.name, snake(service.name), [], [], []
        for method in service.method:
            takes = self.path(self.library.messages[method.input_type])
            gives = self.path(self.library.messages[method.output_type])
            streams = method.client_streaming or method.server_streaming
            inputs, given, output = [], [], gives
            if method.client_streaming:
                inputs.append(f"requests: service::Requests<'a, C, {takes}>")
                given.append("service::Requests::new(call)")
            else:
                inputs.append(f"request: {takes}")
                given.append("request")
            if method.server_streaming:
                inputs.append(f"replies: service::Replies<'a, C, {gives}>")
                given.append("service::Replies::new(call)")
                output = "()"
            life, call, where = ("<'a>", "&'a C", " where C: 'a") if streams else ("", "&C", "")
            methods.append(
                f"    /// The call `/{path}/{method.name}`.\n    fn {snake(method.name)}{life}"
                f"(&self, call: {call}, {', '.join(inputs)})"
                f" -> impl future::Future<Output = result::Result<{output}, E>> + Drop + Send{where};"
            )
            before = "" if method.client_streaming else f"""
            let request = match service::only_message::<C, {takes}>(call).await {{
                Ok(request) => request,
                Err(closed) => return Err(E::from(closed)),
            }};"""
            run = f"service.{snake(method.name)}(call, {', '.join(given)}).await"
            after = run if method.server_streaming else f"""let reply = {run}?;
            match service::only_reply(call, reply).await {{
                Ok(()) => Ok(()),
                Err(closed) => Err(E::from(closed)),
            }}"""
            one = "" if method.client_streaming else f", request: &{takes}"
            way = "talk" if method.client_streaming else "listen" if method.server_streaming else "unary"
            out = {"talk": f"service::Talk<C::Call, {takes}, {gives}>", "listen": f"service::Listen<C::Call, {gives}>"}.get(way, gives)
            asks.append(
                f"    /// The call `/{path}/{method.name}`.\n    #[partial]\n    pub async fn {snake(method.name)}(&self{one})"
                f" -> result::Result<{out}, C::Error>\n        requires {{ C-Caller.ready self.now.caller }}\n    {{\n        service::{way}::<C, {takes}, {gives}>"
                f"(&self.caller, {name}Call::{camel(method.name)}.path(){', request' if one else ''}).await\n    }}"
            )
            arms.append(f"        {name}Call::{camel(method.name)} => {{{before}\n            {after}\n        }}")
        nl = "\n"
        cases = [(camel(method.name), f"/{path}/{method.name}") for method in service.method]
        enum = nl.join(f"    /// `{full}`\n    {case}," for case, full in cases)
        of = nl.join(f'            "{full}" => Some({name}Call::{case}),' for case, full in cases)
        paths = nl.join(f'            {name}Call::{case} => "{full}",' for case, full in cases)
        return f"""
/// `{path}`, as `protobuf::service` describes it. `C` is a `service::Call`, which a bound here can't say yet.
pub trait {name}<C, E> {{
{(nl + nl).join(methods)}
}}

/// The calls of `{path}`.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum {name}Call {{
{enum}
}}

impl {name}Call {{
    /// The call with this path, or `None` if the service has none.
    #[total]
    pub fn of(path: &str) -> option::Option<{name}Call>
        ensures {{ specs.{name}-Is path.now result }}
    {{
        match path {{
{of}
            _ => None,
        }}
    }}

    #[total]
    pub fn path(self) -> &'static str
        ensures {{ result.now ≡ specs.{name}-path self }}
    {{
        match self {{
{paths}
        }}
    }}
}}

/// Runs a call from its first request to its last reply.
#[partial]
pub async fn run_{small}<S: {name}<C, E> + Sync, C: service::Call, E: From<service::Closed> + Drop + Send>(
    service: &S,
    which: {name}Call,
    call: &C,
) -> result::Result<(), E> {{
    match which {{
{nl.join(arms)}
    }}
}}

/// Runs the call with this path, or gives `None` if the service has none. Then it leaves `service` and `call` alone.
#[partial]
pub async fn serve_{small}<S: {name}<C, E> + Sync, C: service::Call, E: From<service::Closed> + Drop + Send>(
    service: &S,
    path: &str,
    call: &C,
) -> option::Option<result::Result<(), E>>
    ensures {{ specs.{name}-Answers path.now result }}
{{
    match {name}Call::of(path) {{
        Some(which) => Some(run_{small}(service, which, call).await),
        None => None,
    }}
}}

/// Calls `{path}`, as `protobuf::service` describes it.
#[derive(Drop)]
pub struct {name}Client<C> {{
    pub caller: C,
}}

impl<C: service::Caller> {name}Client<C> {{
{(nl + nl).join(asks)}
}}
"""
