# Design

## D1 Configuration

```yaml
contracts:
  - id: scheduler-api              # [a-z0-9][a-z0-9-]{0,63}, unique
    copy: fixtures/scheduler.openapi.yaml       # a path inside this repository
    format: openapi                # openapi | bytes
    source:
      remote: git@host:group/scheduler.git
      ref: main                    # a branch
      path: api/openapi.yaml       # a path inside the source repository
```

`copy` and `source.path` are relative, without `..`, and `ref` is a plain branch name (no leading `-`, no `:`). `remote` is
`ssh://`, `https://` or the scp form. A remote with a password or token in it, `ext::`, `file://` and a leading `-` are
refused at load. The message never repeats a credential.

## D2 Reading the source

Fetch one commit (`--depth 1`, no tags, no submodules) into a bare repository under `$L4_CACHE/contracts/`, with the
hardened `Git` of `l4.vcs.git`. Credentials are the caller's own; the command never prompts. The blob is read with git and
nothing is checked out. A size limit applies to both files. `--source-dir ID=PATH` reads the source from a local clone
instead (its `refs/remotes/origin/<ref>`), without a fetch; it is for a machine that has the clone.

## D3 The comparison (`format: openapi`)

Pure function: two parsed documents in, a sorted list of differences out. One entry per operation (method, path):

- `missing_in_copy`, `only_in_copy`, or `differs` with a list of JSON pointers and `only in source | only in copy | value`.
- A trailing `/` of a path is ignored.
- Local `$ref`s are resolved, so a renamed schema is no difference. A cycle ends at the second visit. A remote or a dangling
  `$ref` is compared as its text.
- Path-level `parameters` belong to each operation; an operation's own parameter with the same `in` and `name` wins.
- `parameters` are compared by (`in`, `name`); `required`, `enum` and `type` lists as sets; every other list in order.
- Wording is no difference: `description`, `summary`, `example`, `examples`, `title`, `tags`, `operationId`, `externalDocs`
  and `x-*` are dropped **as keywords only**. A property, a parameter, a header or a response with such a name is data and
  is kept: keys directly under `properties`, `patternProperties`, `$defs`, `headers`, `responses`, `content`, `callbacks`,
  `links`, `schemas` are names, not keywords.
- A security requirement counts: the operation's `security`, else the document's.

`format: bytes` gives one entry when the bytes differ.

YAML is parsed with a safe loader; aliases must not let a small file grow without a limit. JSON is YAML here. A file that
does not parse, is not an OpenAPI 3 document or is missing is an error, never "no differences".

## D4 Accepted differences

`.l4/contracts/<id>.json`, sorted, one entry per accepted difference: its key (kind, method, path) and a digest of its
content, plus one `reason`, the source commit and the date. A difference is *new* when no entry has its key and digest: an
accepted operation that changes again is new again. An entry that matches nothing any more is reported as *settled*, which
is no failure. `accept` replaces the file and needs `--reason`. Agents may not run `accept` (`l4.actor`, as the commands that only a
person may run do), and the file is protected like the other files under `.l4/`.

## D5 Output

One block per contract: the source's branch and commit, this repository's commit (and whether the copy has uncommitted
edits), counts of new, accepted and settled, then the new ones, at most 50, each on one line
with at most three pointers. `--json` prints everything. Text from the files is untrusted: control characters are replaced
and lengths are cut, and `redact_text` runs over it. Exit 0: nothing new. A new difference and an unreadable source have two
different exit codes; use existing members of `ExitCode` if they fit.

## D6 Left out

A CI job, a pull request that updates the copy, and formats other than these two.
