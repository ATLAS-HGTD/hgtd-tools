import sys

import hgtd_tools.api as api


def main():
    p = next((c for c in api._candidate_config_api_paths() if c.is_file()), None)
    print("using:", p, p.resolve() if p else None)
    raw = p.read_bytes()
    print("bytes:", len(raw), "| starts:", raw[:6])
    s = api._load_client_secret()
    print("secret len:", len(s))
    print("first 3:", repr(s[:3]), "last 3:", repr(s[-3:]))
    print(
        "has BOM:",
        s.startswith("\ufeff"),
        "| has CR:",
        "\r" in s,
        "| has quote:",
        any(q in s for q in "\"'"),
        "| has space:",
        " " in s,
    )


if __name__ == "__main__":
    sys.exit(main())
