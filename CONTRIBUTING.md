# Contributing

Thanks for helping. You do not need to write code: reports from other panels
and languages are just as useful.

## Problems, new panels, and ideas
[Open an issue](https://github.com/tristangrichard/homeassistant_trueguard/issues/new/choose)
and pick the form that fits. The README describes
[what to collect from the panel](README.md#reporting-a-problem-or-a-new-panel).

Issues are public, so remove names, device IDs, IP addresses, account numbers,
and arming times first. Never post your password. Report security problems
[privately](SECURITY.md).

## Code changes
For anything larger than a small fix, please open an issue first.

1. Fork the repository and make a branch from `main`.
2. Make the change, with a test where it makes sense.
3. Run the tests (see below).
4. Open a pull request. Say which panel you tested on, or that you could not
   test on one.

### Where things are
- `custom_components/trueguard/parser.py` reads the panel's answers, including
  the texts in each language. It has no Home Assistant imports.
- `custom_components/trueguard/receiver.py` handles the push reports.
- `tests` has the tests that run without Home Assistant, and `tests_ha` the ones
  that need it.
- `tests/fixtures` has answers from real panels. Anonymise new ones before you
  commit them: they stay in the git history.

### Running the tests
The tests run on Python 3.14 in CI. Use a virtual environment:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install pytest-homeassistant-custom-component
python -m pytest tests
python -m pytest tests_ha
```

`tests` only needs `pytest`. If `tests_ha` fails on `habluetooth`, install the
version Home Assistant pins, as in
[validate.yml](.github/workflows/validate.yml).

Pull requests are also checked with hassfest and the HACS action.

### Releases
The maintainer makes the releases, so leave `version` in `manifest.json` as it is.

## Conduct and license
Everyone taking part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md).
Contributions are licensed under the [MIT license](LICENSE).
