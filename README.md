# mini-url

Parse, normalise and resolve URLs by RFC 3986, in one Python file. The part that
matters is resolution: turning a relative reference into an absolute URL, which is
the one piece of URL handling with a published, testable answer.

```
$ python3 miniurl.py resolve "http://a/b/c/d;p?q" "../g"
http://a/b/g
```

All 42 examples from RFC 3986 section 5.4 are in the test suite and all 42 pass.

## What it does

- **parse**: split a URI reference into scheme, userinfo, host, port, path, query
  and fragment, including IPv6 literals and the difference between "no query" and
  "empty query".
- **normalise**: lowercase the scheme and host, drop default ports, remove dot
  segments, decode percent escapes that never needed encoding and uppercase the
  rest.
- **resolve**: apply RFC 3986 section 5.2.2 (strict) to turn a reference into an
  absolute URL against a base.
- Three commands: `parse`, `normalize`, `resolve`.

## How it works

**Parsing** is one regular expression from the RFC's own appendix B, plus a split
of the authority into userinfo, host and port. Every group is optional, which is
what lets the same expression read `http://a/b` and `../g`:

```
^(?:([^:/?#]+):)?(?://([^/?#]*))?([^?#]*)(?:\?([^#]*))?(?:#(.*))?$
```

**Two distinctions are kept that a careless parser throws away:**

- no query (`?` absent) is not the same as an empty query (`?` present), so
  `URL.query` is `None` versus `""`.
- an authority that is present but empty is not the same as no authority:
  `file:///etc/passwd` and `file:/etc/passwd` are different URIs, and the first is
  the normal form for a local path. That is why `URL` carries `has_authority`
  instead of inferring it from the host being non-empty.

**Dot segments** are removed by the RFC's own algorithm, written the way the RFC
writes it: an input buffer, an output buffer, and six cases in order. A version
built on `path.split("/")` gets `/..` at the start of an absolute path and
trailing slashes wrong, and those are exactly what section 5.4 tests.

**Resolution** is section 5.2.2 in order: if the reference has a scheme, it wins;
else if it has an authority, that wins; else if its path is empty, the base path
and possibly the base query carry over; else the path is merged and dot segments
are removed. The merge rule (section 5.3) is the one people forget: a relative
path is appended to the base's *directory*, and a base with an empty path is
treated as `/`.

## Run it

```bash
python3 miniurl.py parse     "https://user:pass@example.com:8443/a/b?x=1#frag"
python3 miniurl.py normalize "HTTP://Example.COM:80/a/./b/../c"
python3 miniurl.py resolve   "http://a/b/c/d;p?q" "../g"
sh tests/run_tests.sh                        # 23 tests, 42 RFC cases
```

```python
import miniurl
url = miniurl.parse("https://example.com/a/b?x=1")
absolute = miniurl.resolve(url, "../c")
canonical = miniurl.normalize(absolute)
```

No dependencies beyond the Python 3 standard library.

## Real output

```
$ python3 miniurl.py parse "https://user:pass@example.com:8443/a/b?x=1#frag"
scheme:   https
userinfo: user:pass
host:     example.com
port:     8443
path:     /a/b
query:    x=1
fragment: frag

$ python3 miniurl.py normalize "HTTP://Example.COM:80/a/./b/../c?x=1#frag"
http://example.com/a/c?x=1#frag

$ python3 miniurl.py normalize "http://example.com/%7Euser/%2f/x"
http://example.com/~user/%2F/x

$ python3 miniurl.py normalize "file:///etc/passwd"
file:///etc/passwd

$ python3 miniurl.py normalize "http://"
miniurl: 'http://' has a http scheme but no host
$ echo $?
1
```

Normalisation decodes only what is safe to decode: `%7E` becomes `~` because `~`
is unreserved, while `%2f` stays encoded (as `%2F`) because decoding it would turn
a path segment into a path separator.

### Cross-checked against the standard library

Resolution agrees with `urllib.parse.urljoin` on every case I tried:

| base | reference | mini-url | `urllib.parse.urljoin` |
| --- | --- | --- | --- |
| `http://a/b/c/d;p?q` | `g` | `http://a/b/c/g` | same |
| `http://a/b/c/d;p?q` | `../g` | `http://a/b/g` | same |
| `http://a/b/c/d;p?q` | `//g` | `http://g` | same |
| `http://a/b/c/d;p?q` | `?y` | `http://a/b/c/d;p?y` | same |
| `http://a/b/c/d;p?q` | `#s` | `http://a/b/c/d;p?q#s` | same |
| `https://example.com/a/b/` | `../../c` | `https://example.com/c` | same |

8 of 8 agree, and the RFC's 42 examples are the authority for the rest.

## Tests

23 tests in `tests/test_miniurl.py`, run with `sh tests/run_tests.sh`:

- all 42 examples from RFC 3986 sections 5.4.1 and 5.4.2, one subtest each, with
  a test that counts them so the suite cannot quietly lose cases
- parsing: all components, IPv6 hosts, the empty-query and empty-authority
  distinctions, relative references, round-tripping seven shapes, and four error
  messages
- dot segments: ten direct cases, including the relative-path quirk below
- normalising: case, default ports, dot segments, escape decoding and
  uppercasing, trailing slashes, and idempotence
- the command line: `parse`, `normalize`, `resolve`, exit 1 on a bad URL, exit 2
  on bad usage

## Two bugs this caught in itself

**1. `file:///etc/passwd` came back as `file:/etc/passwd`.** The string builder
only wrote `//` when the host was non-empty, so an authority that was present but
empty disappeared on the way out. That silently turns one URI into a different
one, and it only showed up because I probed `file:` URLs after the RFC examples
all passed — section 5.4 never uses an empty authority. `URL` now records whether
an authority was present instead of inferring it.

**2. One of my own expectations was wrong, and the RFC was right.**
`remove_dot_segments("a/../b")` returns `/b`, not `b`: the algorithm replaces
`/../b` with `/b`, so a leading slash appears even though the input had none. I
had written `b` in the test because that is what "resolve the .." feels like it
should do. The RFC's algorithm is only ever fed paths that start with `/` during
resolution, so the asymmetry never shows up in practice — but the test now asserts
what the algorithm does and says why, instead of what I expected.

## Limits

- Strict resolution only. Section 5.2.2 has a non-strict mode where `http:g`
  resolves to `http://a/b/c/g`; this returns `http:g`, which is what the RFC's
  strict examples require.
- No scheme-specific rules: no IDNA/punycode for international hostnames, no
  default paths, no special handling of `mailto:` or `javascript:`.
- Percent-encoding is normalised but not validated: a stray `%` is left alone
  rather than rejected.
- No query-string parsing into key/value pairs, and no encoding of non-ASCII
  characters on the way out.
- No security filtering: no protection against `..` traversal beyond what
  dot-segment removal does, and no homograph or open-redirect checks.
- Not a network client: nothing here fetches anything.

## What I learned

- "Present but empty" is the distinction that breaks URL code. An empty query, an
  empty fragment and an empty authority are each different from an absent one, and
  collapsing them is invisible until something downstream needs the difference.
- The RFC's algorithm is worth implementing literally. My instinct was to split
  on `/` and process segments, which is shorter and wrong in exactly the places
  the examples test.
- A published conformance suite is the best kind of test: 42 cases I did not
  invent, from the document that defines the behaviour, and they caught the shape
  of my code before I had a chance to argue with them.
- Probing outside the suite still matters: the empty-authority bug lived in a
  corner the conformance examples never visit.

## AI assistance

Built with an AI coding agent (Instinct), directed and reviewed by Amrithesh Mt:
the parser, the dot-segment algorithm, the resolver, the tests and this README
were produced in that session, and every output above is copied from real runs of
this code. It is not a copy of an existing library. The bugs listed above were
real failures hit while building it, kept in rather than tidied away.
