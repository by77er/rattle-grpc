"""rattle_proto_library makes a crate of .proto files."""

load("@rattle//bazel:rules.bzl", "rattle_library")

_FILES = [
    "src/lib.rt",
    "specs/Lib.antt",
    "specs/Rounds.antt",
    "proofs/Lib.antt",
    "proofs/Rules.antt",
    "proofs/Large.antt",
    "proofs/Invariants.antt",
]

RattleProtoInfo = provider(
    doc = "The .proto files of a crate and of those below it.",
    fields = {
        "crates": "a depset of `FILE:CRATE`, where FILE is the path that `import` has",
        "files": "a depset of the files",
        "roots": "a depset of the folders that such paths start from",
    },
)

def _generate_impl(ctx):
    roots, names = {}, []
    for file in ctx.files.srcs:
        path = file.short_path
        outside = ""
        if path.startswith("../"):
            repository = path.split("/")[1]
            outside, path = "/" + repository, path.removeprefix("../%s/" % repository)
        prefix = ctx.attr.strip_import_prefix.strip("/") + "/" if ctx.attr.strip_import_prefix else ""
        if not path.startswith(prefix):
            fail("%s isn't in %s" % (path, prefix))
        name = path.removeprefix(prefix)
        names.append(name)
        roots[file.path.removesuffix("/" + name) if file.path != name else "."] = True

    below = [dep[RattleProtoInfo] for dep in ctx.attr.proto_deps]
    all_roots = depset(roots.keys(), transitive = [it.roots for it in below])
    all_files = depset(ctx.files.srcs, transitive = [it.files for it in below])
    crates = depset(transitive = [it.crates for it in below])

    arguments = ctx.actions.args()
    arguments.add("--plugin=protoc-gen-rattle=" + ctx.file._plugin.path)
    arguments.add("--rattle_out=" + ctx.outputs.outs[0].path.removesuffix("/" + _FILES[0]))
    arguments.add("--rattle_opt=crate=" + ctx.attr.crate)
    arguments.add_all(crates, format_each = "--rattle_opt=from=%s")
    arguments.add_all(all_roots, before_each = "-I")
    arguments.add_all(names)
    ctx.actions.run(
        outputs = ctx.outputs.outs,
        inputs = depset([ctx.file._plugin] + ctx.files._generator, transitive = [all_files]),
        executable = ctx.file._protoc,
        arguments = [arguments],
        mnemonic = "RattleProto",
        use_default_shell_env = True,
    )
    return [
        DefaultInfo(files = depset(ctx.outputs.outs)),
        RattleProtoInfo(
            crates = depset(["%s:%s" % (name, ctx.attr.crate) for name in names], transitive = [crates]),
            files = all_files,
            roots = all_roots,
        ),
    ]

_generate = rule(
    implementation = _generate_impl,
    attrs = {
        "crate": attr.string(mandatory = True),
        "outs": attr.output_list(mandatory = True),
        "proto_deps": attr.label_list(providers = [RattleProtoInfo]),
        "srcs": attr.label_list(allow_files = [".proto"], mandatory = True),
        "strip_import_prefix": attr.string(),
        "_generator": attr.label(default = "//codegen:generator"),
        "_plugin": attr.label(default = "//codegen:protoc-gen-rattle.sh", allow_single_file = True),
        "_protoc": attr.label(default = "@protoc//:bin/protoc", allow_single_file = True, cfg = "exec"),
    },
)

def rattle_proto_library(name, srcs, deps = [], strip_import_prefix = None, visibility = None, **kwargs):
    """The crate `name`, with the types and the services of `srcs`, which are proto3 files.

    Files import each other by their paths from the workspace's top, or from `strip_import_prefix` below that.
    `deps` has the rattle_proto_library of each file that they import and that isn't in `srcs`.
    The crate's files go to src/, specs/ and proofs/ of its package, so a package has one such library and no other crate.
    Other attributes, such as `proved`, are rattle_library's.
    """
    deps = [native.package_relative_label(dep) for dep in deps]
    _generate(
        name = name + ".generated",
        crate = name,
        outs = _FILES,
        proto_deps = [dep.same_package_label(dep.name + ".generated") for dep in deps],
        srcs = srcs,
        strip_import_prefix = strip_import_prefix,
        visibility = visibility,
    )
    rattle_library(
        name = name,
        srcs = [_FILES[0]],
        proofs = _FILES[3:],
        root = _FILES[0],
        specs = _FILES[1:3],
        visibility = visibility,
        deps = [Label("//protobuf"), Label("@rattle//library/std")] + deps,
        **kwargs
    )
