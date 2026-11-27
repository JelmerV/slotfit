# Corpus of real files

Every file here runs in `tests/test_corpus.py` against an expectation file next to it, `<name>.expect.yaml`:

```yaml
parts: 6                 # number of parts after repair
design: 3.0              # design thickness of the first group [mm]
features:                # features per kind
  finger_edge: 24
quality: normal          # optional: the Drawing quality to open it with
```

The first entries are copies of the two shipped samples. Add real downloaded designs (with their owners' permission)
by dropping the file and its expectation file here — no code change needed.
