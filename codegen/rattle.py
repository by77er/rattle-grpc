"""Writes the Rattle code of a library."""


from model import snake


class Code:
    def __init__(self, library):
        self.library = library

    # ---- Names

    def path(self, message):
        return message.name if message.crate == self.library.crate else f"{message.crate}::{message.name}"

    def type_of(self, item, boxed=False):
        if item.scalar:
            return item.scalar[0]
        path = self.path(item.message)
        return f"Box<{path}>" if boxed else path

    def codec(self, item, boxed=False):
        return item.scalar[1] if item.scalar else "Boxed" if boxed else "Nested"

    def field_type(self, field):
        if field.shape == "oneof":
            return f"Option<{field.type}>"
        its = self.type_of(field.item, field.boxed)
        if field.shape == "map":
            return f"Vec<({self.type_of(field.key)}, {its})>"
        return {"single": its, "member": its, "maybe": f"Option<{its}>"}.get(field.shape, f"Vec<{its}>")

    def generics(self, field):
        """The type of the items of a field, and their codec."""
        its, codec = self.type_of(field.item, field.boxed), self.codec(field.item, field.boxed)
        if field.shape == "map":
            return f"({self.type_of(field.key)}, {its}), Pair<{self.codec(field.key)}, {codec}>"
        return f"{its}, {codec}"

    def shape(self, field):
        return {"map": "list", "loose": "list", "member": "one"}.get(field.shape, field.shape)

    # ---- Text

    def text(self):
        parts = [self.head()]
        parts += [self.enum(name, enum) for name, enum in self.library.enums]
        for message in self.library.own:
            parts += [self.oneof(message, field) for field in message.fields if field.shape == "oneof"]
            parts.append(self.message(message))
        # parts += [self.service(path, service) for path, service in self.library.services]
        return "\n".join(parts)

    def head(self):
        return """// Made from .proto files by rattle_proto_library. Don't edit it.

#![targets("x86_64-linux")]
#![total]
#![never_panics]

use protobuf::codec::Codec;
use protobuf::error::DecodeError;
use protobuf::field::{Field, Value};
use protobuf::message::{Boxed, Message, Nested};
use protobuf::pair::Pair;
use protobuf::scalar::{
    Boolean, Bytes, Double, Fixed32, Fixed64, Float, Int32, Int64, SFixed32, SFixed64, SInt32, SInt64, Text, UInt32, UInt64,
};
use protobuf::shape;
use std::boxed::Box;
use std::string::String;
use std::vec::Vec;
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
    pub fn from_number(number: i32) -> Option<{name}> {{
        match number {{
{arms}
            _ => None,
        }}
    }}

    pub fn number(self) -> i32 {{
        match self {{
{gives}
        }}
    }}
}}
"""

    def oneof(self, message, field):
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

fn put_{name}(item: &Option<{name}>, out: &mut Vec<u8>)
    ensures {{ out.new ≡ out.old ++ specs.records ({spec} item.now) }}
{{
    match item {{
        None => {{}}
{puts}
    }}
}}

fn size_{name}(item: &Option<{name}>) -> u64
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

    def message(self, message):
        name = message.name
        types = "\n".join(f"    pub {it.name}: {self.field_type(it)}," for it in message.fields)
        blanks, sizes, puts, reads = [], [], [], []
        for field in message.fields:
            if field.shape in ("oneof", "maybe"):
                blanks.append(f"{field.name}: None")
            elif field.shape == "single":
                blanks.append(f"{field.name}: {self.codec(field.item)}::blank()")
            else:
                blanks.append(f"{field.name}: Vec::new()")
            if field.shape == "oneof":
                sizes.append(f"size_{field.type}(&self.{field.name})")
                puts.append(f"put_{field.type}(&self.{field.name}, out);")
                for it in field.members:
                    codec = self.codec(it.item, it.boxed)
                    its = f"{field.type}::{it.name}"
                    reads.append(
                        f"""            {it.number} => match &mut self.{field.name} {{
                Some({its}(item)) => {codec}::read(item, &field.value, depth)?,
                _ => {{
                    let mut item = <{codec} as Codec<{self.type_of(it.item, it.boxed)}>>::blank();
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
        sum_of = "".join(f"        let size = size.saturating_add({size});\n" for size in reversed(sizes))
        put_all = "".join(f"        {put}\n" for put in puts)
        nl = "\n"
        known = f"match field.number {{\n{nl.join(reads)}\n            _ => false,\n        }}" if reads else "false"
        return f"""
/// `{message.proto}`
#[derive(Clone, Drop, PartialEq, Debug)]
pub struct {name} {{
{types}
    /// Fields that this type doesn't have, as they came. They are written after the others.
    pub unknown_fields: Vec<u8>,
}}

impl Message for {name} {{
    ghost empty = {{ specs.{name}-empty }};
    ghost wire = {{ specs.{name}-wire }};
    ghost step = {{ specs.{name}-step }};

    fn new() -> {name} {{
        {name} {{ {', '.join(blanks + ['unknown_fields: Vec::new()'])} }}
    }}

    fn encoded_len(&self) -> u64 {{
        let size = self.unknown_fields.len() as u64;
{sum_of}        size
    }}

    fn put(&self, out: &mut Vec<u8>) {{
{put_all}        shape::put_unknown(&self.unknown_fields, out);
    }}

    fn merge_field(&mut self, field: &Field<'_>, depth: u32) -> Result<(), DecodeError> {{
        let known = {known};
        if !known {{
            shape::put_unknown(field.raw, &mut self.unknown_fields);
        }}
        Ok(())
    }}
}}
"""

    def service(self, path, service):
        methods = []
        for method in service.method:
            takes = self.path(self.library.messages[method.input_type])
            gives = self.path(self.library.messages[method.output_type])
            generics, inputs, output = [], [], gives
            if method.client_streaming:
                generics.append(f"R: Source<{takes}>")
                inputs.append("requests: &mut R")
            else:
                inputs.append(f"request: {takes}")
            if method.server_streaming:
                generics.append(f"W: Sink<{gives}>")
                inputs.append("replies: &mut W")
                output = "()"
            generics = f"<{', '.join(generics)}>" if generics else ""
            methods.append(
                f"    /// `/{path}/{method.name}`\n    async fn {snake(method.name)}{generics}"
                f"(&self, call: &C, {', '.join(inputs)}) -> Result<{output}, E>;"
            )
        body = "\n\n".join(methods)
        return f"""
/// `{path}`. `C` is what the server says of a call, such as its metadata, and `E` is how a call fails.
pub trait {service.name}<C, E> {{
{body}
}}
"""
