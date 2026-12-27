#!/usr/bin/env python3
"""miniurl - parse, normalise and resolve URLs by RFC 3986.

The three jobs a URL library actually has to do:

  parse      split a URI reference into scheme, authority, path, query, fragment
  normalise  put it in a canonical form (case, default ports, dot segments, escapes)
  resolve    turn a relative reference into an absolute one, against a base

Resolution is the part with a published answer: RFC 3986 section 5.4 lists the
examples a conforming implementation must produce, and the test suite here runs
all of them.
"""

import re
import sys

__all__ = ["URL", "URIError", "parse", "normalize", "resolve", "remove_dot_segments"]

# RFC 3986 appendix B. Every group is optional, which is what makes a relative
# reference parseable by the same expression as an absolute one.
_URI_RE = re.compile(r"^(?:([^:/?#]+):)?(?://([^/?#]*))?([^?#]*)(?:\?([^#]*))?(?:#(.*))?$", re.S)

DEFAULT_PORTS = {"http": 80, "https": 443, "ftp": 21, "ws": 80, "wss": 443}

_UNRESERVED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_SUB_DELIMS = set("!$&'()*+,;=")


class URIError(ValueError):
    """A URI reference that does not parse, or a reference that cannot resolve."""


class URL:
    """The five components, plus a port split out of the authority."""

    __slots__ = ("scheme", "userinfo", "host", "port", "path", "query", "fragment",
                 "has_authority")

    def __init__(self, scheme="", userinfo="", host="", port=None,
                 path="", query=None, fragment=None, has_authority=None):
        self.scheme = scheme
        self.userinfo = userinfo
        self.host = host
        self.port = port
        self.path = path
        self.query = query            # None means "no query", "" means "empty query"
        self.fragment = fragment

        # "file:///etc/passwd" and "file:/etc/passwd" are different URIs: the
        # first has an authority that happens to be empty. Remembering that the
        # authority was present is what keeps them apart on the way back out.
        if has_authority is None:
            has_authority = bool(userinfo or host or port is not None)
        self.has_authority = has_authority

    # ---- building the string back up ------------------------------

    @property
    def authority(self):
        if not (self.host or self.userinfo or self.port is not None):
            return ""
        text = ""
        if self.userinfo:
            text += self.userinfo + "@"
        text += self.host
        if self.port is not None:
            text += ":%d" % self.port
        return text

    def __str__(self):
        text = ""
        if self.scheme:
            text += self.scheme + ":"
        if self.has_authority:
            text += "//" + self.authority
        text += self.path
        if self.query is not None:
            text += "?" + self.query
        if self.fragment is not None:
            text += "#" + self.fragment
        return text

    def __repr__(self):
        return "URL(%r)" % str(self)

    def __eq__(self, other):
        return isinstance(other, URL) and str(self) == str(other)

    def __hash__(self):
        return hash(str(self))


def parse(text):
    """Split a URI reference into its components. Never raises on shape alone."""
    match = _URI_RE.match(text)
    if not match:
        raise URIError("%r is not a URI reference" % text)

    scheme, authority, path, query, fragment = match.groups()
    url = URL(scheme=scheme or "", path=path or "", query=query, fragment=fragment,
              has_authority=authority is not None)

    if authority is not None:
        userinfo, host, port = _split_authority(authority)
        url.userinfo = userinfo
        url.host = host
        url.port = port
        if url.host == "" and url.scheme.lower() in ("http", "https", "ftp", "ws", "wss"):
            raise URIError("%r has a %s scheme but no host" % (text, url.scheme))
    return url


def _split_authority(authority):
    userinfo = ""
    host = authority
    if "@" in host:
        userinfo, host = host.rsplit("@", 1)

    port = None
    if host.startswith("["):                       # IPv6 literal
        end = host.find("]")
        if end == -1:
            raise URIError("unterminated IPv6 literal in %r" % authority)
        literal = host[:end + 1]
        rest = host[end + 1:]
        if rest.startswith(":"):
            port = _port_number(rest[1:], authority)
        elif rest:
            raise URIError("junk after an IPv6 literal in %r" % authority)
        host = literal
    elif ":" in host:
        host, port_text = host.rsplit(":", 1)
        port = _port_number(port_text, authority)

    return userinfo, host, port


def _port_number(text, authority):
    if text == "":
        return None
    if not text.isdigit():
        raise URIError("port %r in %r is not a number" % (text, authority))
    number = int(text)
    if not 0 <= number <= 65535:
        raise URIError("port %d in %r is out of range" % (number, authority))
    return number


# ----------------------------------------------------------------------
# dot segments (RFC 3986 section 5.2.4)
# ----------------------------------------------------------------------

def remove_dot_segments(path):
    """The RFC's algorithm, written as the RFC writes it.

    Working on the input and output buffers directly is the whole point: a
    `split('/')` version gets `..` at the start of an absolute path and trailing
    slashes wrong, and those are the cases the section 5.4 examples test.
    """
    input_buffer = path
    output = ""

    while input_buffer:
        if input_buffer.startswith("../"):
            input_buffer = input_buffer[3:]
        elif input_buffer.startswith("./"):
            input_buffer = input_buffer[2:]
        elif input_buffer.startswith("/./"):
            input_buffer = "/" + input_buffer[3:]
        elif input_buffer == "/.":
            input_buffer = "/"
        elif input_buffer.startswith("/../"):
            input_buffer = "/" + input_buffer[4:]
            output = output[:output.rfind("/")] if "/" in output else ""
        elif input_buffer == "/..":
            input_buffer = "/"
            output = output[:output.rfind("/")] if "/" in output else ""
        elif input_buffer in (".", ".."):
            input_buffer = ""
        else:
            start = 1 if input_buffer.startswith("/") else 0
            end = input_buffer.find("/", start)
            if end == -1:
                output += input_buffer
                input_buffer = ""
            else:
                output += input_buffer[:end]
                input_buffer = input_buffer[end:]

    return output


# ----------------------------------------------------------------------
# resolving (RFC 3986 section 5.2.2, strict)
# ----------------------------------------------------------------------

def resolve(base, reference):
    """Resolve `reference` against `base`, following the RFC's strict algorithm."""
    if isinstance(base, str):
        base = parse(base)
    if isinstance(reference, str):
        reference = parse(reference)

    if reference.scheme:
        target = URL(reference.scheme, reference.userinfo, reference.host, reference.port,
                     remove_dot_segments(reference.path), reference.query, reference.fragment,
                     has_authority=reference.has_authority)
    else:
        if reference.has_authority:
            target = URL(base.scheme, reference.userinfo, reference.host, reference.port,
                         remove_dot_segments(reference.path), reference.query, reference.fragment,
                         has_authority=True)
        else:
            if reference.path == "":
                path = base.path
                query = reference.query if reference.query is not None else base.query
            else:
                if reference.path.startswith("/"):
                    path = remove_dot_segments(reference.path)
                else:
                    path = remove_dot_segments(_merge(base, reference.path))
                query = reference.query
            target = URL(base.scheme, base.userinfo, base.host, base.port,
                         path, query, reference.fragment, has_authority=base.has_authority)

    return target


def _merge(base, path):
    """RFC 3986 section 5.3: append a relative path to the base's directory."""
    if base.has_authority:
        if base.path == "":
            return "/" + path
    if "/" in base.path:
        return base.path[:base.path.rfind("/") + 1] + path
    return path


# ----------------------------------------------------------------------
# normalising
# ----------------------------------------------------------------------

def _normalise_escapes(text):
    """Uppercase percent escapes, and decode the ones that never needed encoding."""
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "%" and index + 2 < len(text) + 0 and re.match(r"^[0-9A-Fa-f]{2}$",
                                                                 text[index + 1:index + 3]):
            byte = int(text[index + 1:index + 3], 16)
            decoded = chr(byte)
            if decoded in _UNRESERVED:
                out.append(decoded)
            else:
                out.append("%%%02X" % byte)
            index += 3
            continue
        out.append(char)
        index += 1
    return "".join(out)


def normalize(text):
    """Canonical form: lowercase scheme and host, no default port, no dot segments."""
    url = parse(text) if isinstance(text, str) else text

    scheme = url.scheme.lower()
    host = url.host.lower()
    port = url.port
    if port is not None and DEFAULT_PORTS.get(scheme) == port:
        port = None

    path = remove_dot_segments(url.path) if url.path else url.path
    query = _normalise_escapes(url.query) if url.query is not None else None
    fragment = _normalise_escapes(url.fragment) if url.fragment is not None else None

    return URL(scheme, url.userinfo, host, port, _normalise_escapes(path), query, fragment,
               has_authority=url.has_authority)


# ----------------------------------------------------------------------
# command line
# ----------------------------------------------------------------------

def _usage(stream=sys.stdout):
    print("usage: miniurl.py parse URL | normalize URL | resolve BASE REF", file=stream)


def main(argv):
    if len(argv) < 3:
        _usage(sys.stderr)
        return 2

    command = argv[1]

    try:
        if command == "parse" and len(argv) == 3:
            url = parse(argv[2])
            print("scheme:   %s" % (url.scheme or "(none)"))
            print("userinfo: %s" % (url.userinfo or "(none)"))
            print("host:     %s" % (url.host or "(none)"))
            print("port:     %s" % (url.port if url.port is not None else "(none)"))
            print("path:     %s" % (url.path or "(none)"))
            print("query:    %s" % ("(none)" if url.query is None else (url.query or "(empty)")))
            print("fragment: %s" % ("(none)" if url.fragment is None else (url.fragment or "(empty)")))
            return 0

        if command == "normalize" and len(argv) == 3:
            print(normalize(argv[2]))
            return 0

        if command == "resolve" and len(argv) == 4:
            print(resolve(argv[2], argv[3]))
            return 0

    except URIError as err:
        print("miniurl: %s" % err, file=sys.stderr)
        return 1

    _usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
