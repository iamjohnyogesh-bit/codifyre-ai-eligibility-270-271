"""Minimal X12 helpers shared by the 270 builder and 271 parser."""


class X12Error(ValueError):
    pass


def split_segments(text):
    """Return (segments, element_sep, component_sep, repetition_sep) from an X12 interchange.

    Delimiters are read from the fixed-width ISA segment: element separator is
    character 4, repetition separator is ISA11, component separator is ISA16 and
    the segment terminator is the character right after ISA16.
    """
    text = text.lstrip("\ufeff \r\n\t")
    if not text.startswith("ISA"):
        raise X12Error("not an X12 file: must start with ISA")
    if len(text) < 106:
        raise X12Error("ISA segment is too short (needs 106 characters)")
    es, rep, comp, term = text[3], text[82], text[104], text[105]
    if len({es, comp, term}) != 3:
        raise X12Error("ISA delimiters are not distinct")
    raw = [s.strip("\r\n ") for s in text.split(term)]
    segs = [s.split(es) for s in raw if s]
    return segs, es, comp, rep


def validate_envelope(segs):
    """Return a list of envelope problems (empty if the control numbers and counts agree)."""
    problems = []
    st_idx = None
    isa13 = gs06 = None
    for i, s in enumerate(segs):
        tag = s[0]
        if tag == "ISA":
            isa13 = s[13] if len(s) > 13 else None
        elif tag == "GS":
            gs06 = s[6] if len(s) > 6 else None
        elif tag == "ST":
            st_idx = i
        elif tag == "SE":
            if st_idx is None:
                problems.append("SE without ST")
                continue
            count = i - st_idx + 1
            declared = s[1] if len(s) > 1 else ""
            if declared != str(count):
                problems.append(f"SE01 says {declared} segments but transaction has {count}")
            if len(s) > 2 and len(segs[st_idx]) > 2 and s[2] != segs[st_idx][2]:
                problems.append("SE02 does not match ST02")
            st_idx = None
        elif tag == "GE":
            if len(s) > 2 and gs06 is not None and s[2] != gs06:
                problems.append("GE02 does not match GS06")
        elif tag == "IEA":
            if len(s) > 2 and isa13 is not None and s[2] != isa13:
                problems.append("IEA02 does not match ISA13")
    if not any(s[0] == "IEA" for s in segs):
        problems.append("missing IEA trailer")
    return problems
